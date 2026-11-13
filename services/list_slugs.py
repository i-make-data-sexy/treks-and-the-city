# ========================================================================
#   About This File
# ========================================================================

"""
Turns a list's name into a stable, keyword-based URL, the same way
services/slugs.py does for a place.

A list's slug is assigned the first time anything looks at the row,
either right after it is created or by the boot-time backfill below.
Renaming a list re-derives its slug from the new name and keeps the old
one in list_slug_redirects, so a link to /lists/nyc-sledding/ you have
already bookmarked or shared keeps working after the rename.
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



# ========================================================================
#   Renames and Redirects
# ========================================================================

def reslug_list(conn: sqlite3.Connection, list_id: int, new_name: str) -> str:
    """
    Re-derives a list's slug from a new name, keeping the old one as a redirect

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list row id
        new_name (str): The list's new name

    Returns:
        str: The slug now on the row
    """

    row = conn.execute("SELECT slug FROM lists WHERE id = ?", (list_id,)).fetchone()
    old = row["slug"] if row else None
    new = unique_list_slug(conn, new_name, list_id)

    if new == old:
        return new

    conn.execute("DELETE FROM list_slug_redirects WHERE old_slug = ?", (new,))
    if old:
        conn.execute(
            "INSERT OR REPLACE INTO list_slug_redirects (old_slug, list_id) VALUES (?, ?)",
            (old, list_id),
        )
    conn.execute("UPDATE lists SET slug = ? WHERE id = ?", (new, list_id))
    return new


def current_slug(conn: sqlite3.Connection, slug: str) -> str | None:
    """
    Follows an old list slug to the slug that list uses now

    Args:
        conn (sqlite3.Connection): Open database connection
        slug (str): A slug from a URL

    Returns:
        str | None: The same slug when a list holds it, the list's current slug when it is an old one, otherwise None
    """

    if conn.execute("SELECT 1 FROM lists WHERE slug = ?", (slug,)).fetchone():
        return slug

    row = conn.execute(
        "SELECT l.slug FROM list_slug_redirects r JOIN lists l ON l.id = r.list_id"
        " WHERE r.old_slug = ?",
        (slug,),
    ).fetchone()
    return row["slug"] if row else None