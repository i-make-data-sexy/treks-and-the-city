# ========================================================================
#   About This File
# ========================================================================

"""
Turns a place's name into a stable, keyword-based URL, instead of a bare
numeric id or a search query string.

A slug is assigned once and kept. Two places sharing a name (two branches
of the same chain, say) get a numeric suffix on the second one rather than
colliding, so every place ends up with exactly one permanent, readable
path.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import difflib
import re
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

SUGGEST_CUTOFF = 0.72

SUGGEST_MARGIN = 0.03



# ========================================================================
#   Slugs
# ========================================================================

def base_slug(name: str) -> str:
    """
    Reduces a name to the URL-safe form a slug starts from

    Args:
        name (str): A place name

    Returns:
        str: Lowercase and hyphenated, with no leading or trailing hyphen
    """

    text = (name or "").strip().lower()
    text = text.replace("'", "").replace("’", "")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "place"


def unique_slug(conn: sqlite3.Connection, name: str, place_id: int | None = None) -> str:
    """
    Builds a slug for a place, guaranteed not to collide with another one

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The place name to slugify
        place_id (int | None): The place this slug is for, or None for a new row

    Returns:
        str: A slug no other place currently holds
    """

    stem      = base_slug(name)
    candidate = stem
    suffix    = 1

    while True:
        owner = conn.execute(
            "SELECT id FROM places WHERE slug = ? AND id != ?",
            (candidate, place_id or -1),
        ).fetchone()

        if not owner:
            return candidate

        suffix += 1
        candidate = f"{stem}-{suffix}"


def ensure_slug(conn: sqlite3.Connection, place_id: int, name: str) -> str:
    """
    Assigns a slug to one place immediately

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        name (str): The place's current name

    Returns:
        str: The slug that was assigned
    """

    slug = unique_slug(conn, name, place_id)
    conn.execute("UPDATE places SET slug = ? WHERE id = ?", (slug, place_id))
    return slug


def backfill_slugs(conn: sqlite3.Connection) -> int:
    """
    Assigns a slug to every place that does not have one yet

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many places were assigned a slug
    """

    rows = conn.execute(
        "SELECT id, name FROM places WHERE slug IS NULL ORDER BY id"
    ).fetchall()

    for row in rows:
        ensure_slug(conn, row["id"], row["name"])

    if rows:
        conn.commit()

    return len(rows)



# ========================================================================
#   Did You Mean
# ========================================================================

def _slug_tokens(slug: str) -> set:
    """
    Splits a slug into its words, without the numeric suffix

    Args:
        slug (str): A place slug

    Returns:
        set: The hyphen-separated words, without purely numeric ones
    """

    return {t for t in (slug or "").split("-") if t and not t.isdigit()}


def slug_similarity(stale: str, candidate: str) -> float:
    """
    Scores how alike two slugs are, from 0 (nothing in common) to 1 (same)

    Args:
        stale (str): The slug from the URL that matched nothing
        candidate (str): A real place's slug

    Returns:
        float: The similarity score
    """

    by_characters = difflib.SequenceMatcher(None, stale, candidate).ratio()
    a, b = _slug_tokens(stale), _slug_tokens(candidate)
    by_words = len(a & b) / len(a | b) if a and b else 0.0
    return max(by_characters, by_words)


def suggest_place(
    conn:       sqlite3.Connection,
    stale_slug: str,
    cutoff:     float = SUGGEST_CUTOFF,
    margin:     float = SUGGEST_MARGIN,
) -> dict | None:
    """
    Finds the saved place a stale or mistyped listing slug most likely meant

    Args:
        conn (sqlite3.Connection): Open database connection
        stale_slug (str): The slug from the URL that matched nothing
        cutoff (float): The lowest similarity worth offering
        margin (float): How far the best match must lead the next one

    Returns:
        dict | None: {"slug": ..., "name": ...} for the best match, or None
    """

    stale = base_slug(stale_slug) if stale_slug else ""
    if not stale or stale == "place":
        return None

    scored = []
    rows   = conn.execute(
        "SELECT slug, name FROM places "
        "WHERE excluded = 0 AND slug IS NOT NULL AND slug != ''"
    ).fetchall()
    for row in rows:
        if row["slug"] == stale:
            continue
        score = slug_similarity(stale, row["slug"])
        if score >= cutoff:
            scored.append((score, row["slug"], row["name"]))

    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < margin:
        return None
    return {"slug": scored[0][1], "name": scored[0][2]}