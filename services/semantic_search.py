# ========================================================================
#   About This File
# ========================================================================

"""
The search box's AI-assisted fallback, for a query whose own words never
appear anywhere in the library. "Playground in the Met" never matches
81st Street Studio under plain keyword search (services/map_keywords.py),
because the listing's own text says "playroom" and "Metropolitan Museum
of Art," not "playground" or "the Met." This asks Claude to read a
compact catalog of the whole library and pick the place ids that fit the
query, which only runs once services/map_keywords.keyword_match_ids has
already come back empty.

Grounded, not generative: Claude only ever returns ids pulled from the
catalog it was handed, so it can point at a real listing it reads
differently than the query was typed, but it can never invent one. The
answer is cached per query, keyed to a cheap fingerprint of the places
table, so an unchanged query never pays for a second call, and any edit
to the library invalidates the cache for free rather than needing its
own clearing step.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re
import sqlite3

# Local
from services import llm, mail



# ========================================================================
#   Global Variables
# ========================================================================

# Caps real calls per hour, a runaway-storm guard
RATE_LIMIT_PER_HOUR = 30

MAX_CATALOG_CHARS = 200  # Per place, so one bloated field can't blow up the prompt

# Its own table, created lazily, not in db.py
_TABLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS semantic_search_cache (
    query_norm   TEXT NOT NULL,
    fingerprint  TEXT NOT NULL,
    place_ids    TEXT NOT NULL,
    cost_cents   REAL NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (query_norm, fingerprint)
)
"""

SYSTEM_PROMPT = (
    "You match a short search phrase to real places in a travel app's "
    "saved library. You will be given a catalog, one line per place, "
    "formatted as: id | name | type | tags | notes. Read the phrase and "
    "return the ids of every place it genuinely describes, even when "
    "the phrase uses different words than the catalog does (a 'playground' "
    "can be a museum's play space; 'the Met' can be the Metropolitan "
    "Museum of Art). Reply with exactly one line of JSON and nothing "
    'else: {"ids": [123, 456]}. Use ids from the catalog only -- never '
    "invent one. An empty list is a correct answer when nothing truly "
    "fits. Return at most 20 ids, best matches first."
)

# Which month the budget-cap email was last sent for
ALERT_MONTH_KEY = "semantic_search_budget_alert_month"

DASHBOARD_URL = "https://www.annielytics.com/tools/treks-and-the-city/manage/chat-usage/"



# ========================================================================
#   The Catalog
# ========================================================================

def _catalog_fingerprint(conn: sqlite3.Connection) -> str:
    """
    Reads a cheap summary of the places table's current state

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        str: The row count and the latest update time, joined into one key. Any insert, edit, or delete changes one of the two, which is all a cache key needs to self-invalidate
    """

    row = conn.execute(
        "SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM places"
    ).fetchone()
    return f"{row[0]}:{row[1]}"


def _flatten(text: str | None) -> str:
    """
    Collapses a field's own newlines and runs of whitespace to single spaces

    Args:
        text (str | None): Raw field text, which may itself carry line breaks (a multi-paragraph note, say)

    Returns:
        str: The text as one line, so it can never be mistaken for more than one catalog entry
    """

    return " ".join((text or "").split())


def _build_catalog(conn: sqlite3.Connection) -> str:
    """
    Builds the one-line-per-place catalog Claude reads to answer a query

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        str: The catalog text, one place per line
    """

    rows = conn.execute(
        """
        SELECT p.id, p.name, p.primary_type_label, p.note, p.description,
               p.generative_summary, p.review_summary,
               (SELECT GROUP_CONCAT(t.name, ', ')
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id = p.id) AS tag_names
          FROM places p
        """
    ).fetchall()

    lines = []
    for row in rows:
        notes = _flatten(" ".join(
            text for text in (row["note"], row["description"], row["generative_summary"],
                               row["review_summary"])
            if text
        ))[:MAX_CATALOG_CHARS]

        lines.append(
            f"{row['id']} | {_flatten(row['name'])} | {_flatten(row['primary_type_label'])} | "
            f"{_flatten(row['tag_names'])} | {notes}"
        )

    return "\n".join(lines)



# ========================================================================
#   The Cache
# ========================================================================

def _ensure_table(conn: sqlite3.Connection) -> None:
    """
    Creates the cache table on first use, same as services/db.py's own tables

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """

    conn.execute(_TABLE_SCHEMA)


def _cache_get(conn: sqlite3.Connection, query_norm: str, fingerprint: str) -> list | None:
    """
    Looks up a previously-cached answer for this exact query and library state

    Args:
        conn (sqlite3.Connection): Open database connection
        query_norm (str): The normalized query text
        fingerprint (str): The library's current fingerprint, from _catalog_fingerprint

    Returns:
        list | None: The cached place ids (possibly empty, a real "no match" answer), or None on a cache miss
    """

    _ensure_table(conn)

    row = conn.execute(
        "SELECT place_ids FROM semantic_search_cache WHERE query_norm = ? AND fingerprint = ?",
        (query_norm, fingerprint),
    ).fetchone()

    return json.loads(row["place_ids"]) if row else None


def _cache_put(
    conn:        sqlite3.Connection,
    query_norm:  str,
    fingerprint: str,
    place_ids:   list,
    cost_cents:  float,
) -> None:
    """
    Records an answer so the same query never pays for a second call

    Args:
        conn (sqlite3.Connection): Open database connection
        query_norm (str): The normalized query text
        fingerprint (str): The library's fingerprint this answer was computed against
        place_ids (list): The matching place ids Claude returned
        cost_cents (float): What the call cost, for curiosity more than budgeting (see RATE_LIMIT_PER_HOUR)

    Returns:
        None
    """

    _ensure_table(conn)

    conn.execute(
        """
        INSERT INTO semantic_search_cache (query_norm, fingerprint, place_ids, cost_cents)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (query_norm, fingerprint)
        DO UPDATE SET place_ids = excluded.place_ids, cost_cents = excluded.cost_cents,
                      created_at = datetime('now')
        """,
        (query_norm, fingerprint, json.dumps(place_ids), cost_cents),
    )
    conn.commit()


def _recent_call_count(conn: sqlite3.Connection) -> int:
    """
    Counts real API calls (not cache hits) made in the last hour

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: Rows written to the cache in the last hour, each one a real call
    """

    _ensure_table(conn)

    row = conn.execute(
        "SELECT COUNT(*) FROM semantic_search_cache WHERE created_at > datetime('now', '-1 hour')"
    ).fetchone()
    return row[0]



# ========================================================================
#   The Budget
# ========================================================================

def month_spend_cents(conn: sqlite3.Connection) -> float:
    """
    Totals what the fallback has cost so far this calendar month

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        float: Cents spent since the 1st of the current month
    """

    _ensure_table(conn)

    row = conn.execute(
        "SELECT COALESCE(SUM(cost_cents), 0) FROM semantic_search_cache"
        " WHERE created_at >= date('now', 'start of month')"
    ).fetchone()
    return row[0] or 0.0


def check_budget(conn: sqlite3.Connection, budget_cents: float) -> bool:
    """
    Reports whether the month's spend is still under the configured cap

    Args:
        conn (sqlite3.Connection): Open database connection
        budget_cents (float): The configured monthly cap

    Returns:
        bool: True when there's budget left
    """

    return month_spend_cents(conn) < budget_cents


def _already_alerted_this_month(conn: sqlite3.Connection) -> bool:
    """
    Checks whether the cap-reached email already went out this month

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        bool: True if the email for the current month was already sent
    """

    row = conn.execute(
        "SELECT value FROM app_state WHERE key = ?", (ALERT_MONTH_KEY,)
    ).fetchone()
    current_month = conn.execute("SELECT strftime('%Y-%m', 'now')").fetchone()[0]

    return bool(row) and row["value"] == current_month


def _mark_alerted_this_month(conn: sqlite3.Connection) -> None:
    """
    Records that the cap-reached email went out, so it sends once a month

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """

    current_month = conn.execute("SELECT strftime('%Y-%m', 'now')").fetchone()[0]

    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (ALERT_MONTH_KEY, current_month),
    )
    conn.commit()


def _send_budget_alert(conn: sqlite3.Connection, config: dict) -> None:
    """
    Emails once per month that the cap was hit, with a link to the spend breakdown

    Args:
        conn (sqlite3.Connection): Open database connection
        config (dict): The Flask app's config mapping

    Returns:
        None
    """

    if _already_alerted_this_month(conn):
        return

    spend  = month_spend_cents(conn) / 100
    budget = config["SEMANTIC_SEARCH_MONTHLY_BUDGET_CENTS"] / 100

    sent = mail.send_email(
        host       = config["SMTP_HOST"],
        port       = config["SMTP_PORT"],
        user       = config["SMTP_USER"],
        password   = config["SMTP_PASSWORD"],
        from_email = config["SMTP_FROM_EMAIL"],
        from_name  = config["SMTP_FROM_NAME"],
        to         = sorted(config["ADMIN_EMAILS"]),
        subject    = "Treks and the City: search fallback hit its monthly cap",
        body       = (
            f"The search box's AI-assisted fallback has spent ${spend:.2f} "
            f"this month, at or past its ${budget:.2f} cap, so it has "
            "stopped making new calls until next month. Plain keyword "
            f"search keeps working as usual.\n\nFull breakdown: {DASHBOARD_URL}"
        ),
    )

    if sent:
        _mark_alerted_this_month(conn)



# ========================================================================
#   The Match
# ========================================================================

def _parse_ids(text: str, valid_ids: set) -> list | None:
    """
    Pulls the id list out of Claude's reply, dropping anything not in the catalog

    Args:
        text (str): Claude's raw reply text
        valid_ids (set): Every id actually offered in the catalog, as a hallucination guard

    Returns:
        list | None: The matching ids, in the order given, or None when the reply carried no parseable JSON
    """

    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None

    try:
        parsed = json.loads(match.group(0))
    except ValueError:
        return None

    ids = parsed.get("ids")
    if not isinstance(ids, list):
        return None

    seen = set()
    kept = []
    for raw_id in ids:
        try:
            place_id = int(raw_id)
        except (TypeError, ValueError):
            continue

        if place_id in valid_ids and place_id not in seen:
            seen.add(place_id)
            kept.append(place_id)

    return kept


def semantic_match_ids(conn: sqlite3.Connection, query: str, config: dict) -> list | None:
    """
    Asks Claude which saved places a query describes, grounded in the real library

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The search box text, already known to miss every place under keyword_match_ids
        config (dict): The Flask app's config mapping (ANTHROPIC_API_KEY, SEMANTIC_SEARCH_MONTHLY_BUDGET_CENTS, and the SMTP_* / ADMIN_EMAILS settings the budget-cap email uses)

    Returns:
        list | None: Matching place ids (possibly empty, a real "no match" answer), or None when the fallback could not run at all (no key, over budget, rate limited, or the call failed), which the caller reads as "show the ordinary empty-results state"
    """

    api_key = config.get("ANTHROPIC_API_KEY")

    query_norm = query.strip().lower()
    if not query_norm or not api_key:
        return None

    fingerprint = _catalog_fingerprint(conn)
    cached      = _cache_get(conn, query_norm, fingerprint)
    if cached is not None:
        return cached

    if not check_budget(conn, config["SEMANTIC_SEARCH_MONTHLY_BUDGET_CENTS"]):
        _send_budget_alert(conn, config)
        return None

    if _recent_call_count(conn) >= RATE_LIMIT_PER_HOUR:
        return None

    catalog = _build_catalog(conn)
    if not catalog:
        return None

    try:
        import anthropic
    except ImportError:
        return None

    try:
        client   = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model      = llm.HAIKU_MODEL,
            max_tokens = 1024,
            system     = SYSTEM_PROMPT,
            messages   = [{"role": "user", "content": f"{catalog}\n\nPhrase: {query}"}],
        )
    except Exception:
        return None

    text = "".join(
        block.text for block in response.content
        if getattr(block, "type", "") == "text"
    )

    valid_ids = {int(line.split(" | ", 1)[0]) for line in catalog.splitlines() if line}
    ids       = _parse_ids(text, valid_ids)
    if ids is None:
        return None

    cost = llm.usage_cost_cents(llm.HAIKU_MODEL, response.usage) if response.usage else 0.0
    _cache_put(conn, query_norm, fingerprint, ids, cost)

    return ids