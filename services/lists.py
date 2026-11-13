# ========================================================================
#   About This File
# ========================================================================

"""
List inclusion, and the guesswork behind the list picker.

Eighty lists is a lot to sort by hand, so the picker pre-sorts them into
three buckets and pre-ticks a sensible starting state. Every guess is a
checkbox you can override, and nothing is ever deleted. Excluding a list
hides it from the filter chips, keeps its places out of the tagging queue,
and drops them from search results, while leaving every row intact.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re
import sqlite3
from collections.abc import Iterable
from pathlib         import Path



# ========================================================================
#   Global Variables
# ========================================================================

# Local-area tokens
LOCAL_TOKENS = [
    "nyc", "new york", "manhattan", "brooklyn", "queens", "bronx",
    "staten", "nj", "new jersey", "bayonne", "hoboken", "jersey city",
    "mt arlington", "long island",
]

# Travel-area tokens
TRAVEL_TOKENS = [
    "trip", "athens", "atlantic city", "augusta", "boise", "boston",
    "copenhagen", "dublin", "germany", "kerrville", "london", "ocean city",
    "paris", "philly", "philadelphia", "poconos", "seattle", "vegas",
    "phoenix", "ct ", "connecticut", "texas", "tx ",
]

OUTING_TOKENS  = ["hiking", "restroom", "favorite places", "want to go",
                  "picnic", "bucket list", "vegan"]

UTILITY_TOKENS = [
    "church", "family", "friends", "work", "medical", "move", "services",
    "transportation", "images", "screenshots", "former address", "con edison",
    "jobs", "grocery", "necessities", "seo week", "childhood", "history",
    "remote work",
]

BUCKETS = [
    {
        "slug": "local",
        "name": "Local",
        "blurb":            "Your New York and New Jersey lists. Ticked for you, since "
                            "these are the outings the app is for.",
        "default_included": True,
    },
    {
        "slug": "travel",
        "name": "Other cities and countries",
        "blurb":            "Trips and destinations somewhere else. Unticked for you, "
                            "though tick any you still want on hand.",
        "default_included": False,
    },
    {
        "slug": "utility",
        "name": "Records and logistics",
        "blurb":            "Addresses, appointments, and admin rather than places to "
                            "go. Unticked for you, but worth a glance since these are "
                            "a guess from the list name.",
        "default_included": False,
    },
    {
        "slug": "unsorted",
        "name": "I could not tell",
        "blurb":            "The name told me nothing either way, so these are ticked "
                            "rather than risk dropping something real. Untick what does "
                            "not belong.",
        "default_included": True,
    },
]

SELECTIONS_FILE = "list_selections.json"



# ========================================================================
#   Classifying Lists
# ========================================================================

def classify(name: str) -> str:
    """
    Guesses which bucket a list belongs in

    Args:
        name (str): The list name

    Returns:
        str: One of local, travel, or utility
    """

    lowered = " " + (name or "").lower() + " "

    def hit(tokens: Iterable) -> bool:
        """
        Checks whether any of the tokens appears as a word start in the lowercased list name

        Args:
            tokens (Iterable): Word fragments to look for

        Returns:
            bool: True when at least one token matches
        """

        return any(re.search(r"\b" + re.escape(t.strip()), lowered)
                   for t in tokens)

    if hit(OUTING_TOKENS):
        return "local" if hit(LOCAL_TOKENS) else "unsorted"

    # Local wins over travel
    if hit(LOCAL_TOKENS):
        return "utility" if hit(UTILITY_TOKENS) else "local"

    if hit(TRAVEL_TOKENS):
        return "travel"

    if hit(UTILITY_TOKENS):
        return "utility"

    return "unsorted"



# ========================================================================
#   The Picker
# ========================================================================

def picker_buckets(conn: sqlite3.Connection) -> list:
    """
    Returns every list sorted into its bucket, ready for the picker

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Bucket dicts, each holding its lists
    """

    decided = {
        row["id"] for row in conn.execute(
            "SELECT id FROM lists WHERE decided = 1"
        )
    }

    buckets = {b["slug"]: dict(b, lists=[], count=0) for b in BUCKETS}

    for row in conn.execute(
        """
        SELECT l.id, l.name, l.slug, l.archived,
               COUNT(pl.place_id) AS place_count,
               GROUP_CONCAT(pl.place_id) AS place_ids
          FROM lists l LEFT JOIN place_lists pl ON pl.list_id = l.id
         GROUP BY l.id ORDER BY l.name COLLATE NOCASE
        """
    ):
        entry  = dict(row)
        entry["place_ids"] = entry["place_ids"] or ""
        bucket = buckets[classify(entry["name"])]

        entry["included"] = (not entry["archived"] if entry["id"] in decided
                             else bucket["default_included"])
        bucket["lists"].append(entry)
        bucket["count"] += entry["place_count"]

    return [buckets[b["slug"]] for b in BUCKETS]



# ========================================================================
#   Saved Selections
# ========================================================================

def selections_path(conn: sqlite3.Connection) -> Path:
    """
    Works out where the selections backup lives, beside the database

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        Path: Location of the selections file
    """

    row     = conn.execute("PRAGMA database_list").fetchone()
    db_path = Path(row[2]) if row and row[2] else Path("data/places.db")
    return db_path.parent / SELECTIONS_FILE


def write_selections(conn: sqlite3.Connection) -> None:
    """
    Saves the current include or exclude choice for every list

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """

    picks = {
        row["name"]: not row["archived"]
        for row in conn.execute(
            "SELECT name, archived FROM lists WHERE decided = 1"
        )
    }

    try:
        path = selections_path(conn)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(picks, indent=2, sort_keys=True) + "\n")
    except OSError:
        # Never let a failed backup crash the app
        pass


def restore_selections(conn: sqlite3.Connection) -> int:
    """
    Reapplies saved choices to any list that has not been decided yet

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many lists were restored
    """

    path = selections_path(conn)

    if not path.exists():
        return 0

    try:
        picks = json.loads(path.read_text())
    except (OSError, ValueError):
        return 0

    restored = 0
    for name, included in picks.items():
        cursor = conn.execute(
            "UPDATE lists SET archived = ?, decided = 1"
            " WHERE name = ? AND decided = 0",
            (0 if included else 1, name),
        )
        restored += cursor.rowcount

    if restored:
        conn.commit()

    return restored


def save_picks(conn: sqlite3.Connection, included_ids: set) -> dict:
    """
    Records which lists are in and which are out

    Args:
        conn (sqlite3.Connection): Open database connection
        included_ids (set): Ids of the lists to keep included

    Returns:
        dict: Counts of lists included and excluded
    """

    rows = conn.execute("SELECT id FROM lists").fetchall()

    for row in rows:
        keep = row["id"] in included_ids
        conn.execute(
            "UPDATE lists SET archived = ?, decided = 1 WHERE id = ?",
            (0 if keep else 1, row["id"]),
        )

    conn.commit()
    write_selections(conn)

    return {"included": len(included_ids),
            "excluded": len(rows) - len(included_ids)}



# ========================================================================
#   List Maintenance
# ========================================================================

def inclusion_stats(conn: sqlite3.Connection) -> dict:
    """
    Returns how much of the library is currently in scope

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Counts of included lists and the places they reach
    """

    lists_in = conn.execute(
        "SELECT COUNT(*) FROM lists WHERE archived = 0"
    ).fetchone()[0]
    lists_all = conn.execute("SELECT COUNT(*) FROM lists").fetchone()[0]

    places_in = conn.execute(
        """
        SELECT COUNT(*) FROM places p
         WHERE EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
        """
    ).fetchone()[0]
    places_all = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]

    return {"lists_in": lists_in, "lists_all": lists_all,
            "places_in": places_in, "places_all": places_all,
            "decided": bool(conn.execute(
                "SELECT COUNT(*) FROM lists WHERE decided = 1").fetchone()[0])}


def rename_list(
    conn:        sqlite3.Connection,
    list_id:     int,
    new_name:    str,
    description: str | None = None,
) -> dict:
    """
    Renames a list, moves its URL to match, and carries its saved include or exclude choice across

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list row id
        new_name (str): The name to use from now on
        description (str | None): A blurb, or None to leave it alone

    Returns:
        dict: The old and new names and the new slug, or an error
    """

    row = conn.execute(
        "SELECT name, original_name, archived FROM lists WHERE id = ?", (list_id,)
    ).fetchone()

    if not row:
        return {"error": "No such list"}

    new_name = (new_name or "").strip()

    if not new_name:
        return {"error": "A list needs a name"}

    clash = conn.execute(
        "SELECT id FROM lists WHERE name = ? COLLATE NOCASE AND id != ?",
        (new_name, list_id),
    ).fetchone()

    if clash:
        return {"error": f"You already have a list called {new_name!r}"}

    old_name = row["name"]
    original = row["original_name"] or old_name

    conn.execute(
        "UPDATE lists SET name = ?, original_name = ?, description = COALESCE(?, description)"
        " WHERE id = ?",
        (new_name, original, description, list_id),
    )

    from services.list_slugs import reslug_list
    slug = reslug_list(conn, list_id, new_name)
    conn.commit()

    # Carry the saved choice to the new name
    path = selections_path(conn)

    if path.exists():
        try:
            picks = json.loads(path.read_text())
            if old_name in picks:
                picks[new_name] = picks.pop(old_name)
                path.write_text(json.dumps(picks, indent=2, sort_keys=True) + "\n")
        except (OSError, ValueError):
            pass

    write_selections(conn)
    return {"was": old_name, "now": new_name, "original": original, "slug": slug}