# ========================================================================
#   About This File
# ========================================================================

"""
Turns a list's name into a stable, keyword-based URL, the same way
services/slugs.py does for a place.

A list's slug is assigned the first time anything looks at the row,
either right after it is created or by the boot-time backfill below, and
is never re-derived after that, so a link to /lists/nyc-sledding/ you
have already bookmarked or shared keeps working even after the list is
renamed.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Local
from services.slugs import base_slug



# ========================================================================
#   List Slugs
# ========================================================================

def unique_list_slug(conn: sqlite3.Connection, name: str, list_id: int | None = None) -> str:
    """
    Builds a slug for a list, guaranteed not to collide with another one

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The list name to slugify
        list_id (int | None): The list this slug is for, or None for a new row

    Returns:
        str: A slug no other list currently holds
    """

    stem      = base_slug(name)
    candidate = stem
    suffix    = 1

    while True:
        owner = conn.execute(
            "SELECT id FROM lists WHERE slug = ? AND id != ?",
            (candidate, list_id or -1),
        ).fetchone()

        if not owner:
            return candidate

        suffix += 1
        candidate = f"{stem}-{suffix}"


def ensure_list_slug(conn: sqlite3.Connection, list_id: int, name: str) -> str:
    """
    Assigns a slug to one list if it does not already have one

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list row id
        name (str): The list's current name

    Returns:
        str: The slug now on the row, existing or newly assigned
    """

    row = conn.execute(
        "SELECT slug FROM lists WHERE id = ?", (list_id,)
    ).fetchone()

    if row and row["slug"]:
        return row["slug"]

    slug = unique_list_slug(conn, name, list_id)
    conn.execute("UPDATE lists SET slug = ? WHERE id = ?", (slug, list_id))
    return slug


def backfill_list_slugs(conn: sqlite3.Connection) -> int:
    """
    Assigns a slug to every list that does not have one yet

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many lists were assigned a slug
    """

    rows = conn.execute(
        "SELECT id, name FROM lists WHERE slug IS NULL ORDER BY id"
    ).fetchall()

    for row in rows:
        ensure_list_slug(conn, row["id"], row["name"])

    if rows:
        conn.commit()

    return len(rows)