# ========================================================================
#   About This File
# ========================================================================

"""
Which lists a place belongs to, and changing that.

Takeout gives you whatever lists you had at export time, but a place often
belongs somewhere you never filed it. A bathroom saved as a dropped pin on
NYC Exercise belongs on Public Restrooms, and until you can say so the app
can only reflect the filing you already did rather than improve on it.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3



# ========================================================================
#   List Membership
# ========================================================================

def lists_for_place(conn: sqlite3.Connection, place_id: int) -> list:
    """
    Returns the lists a place currently sits on

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        list: List rows, hidden ones flagged
    """

    rows = conn.execute(
        """
        SELECT l.id, l.name, l.archived
          FROM place_lists pl JOIN lists l ON l.id = pl.list_id
         WHERE pl.place_id = ?
         ORDER BY l.archived, l.name COLLATE NOCASE
        """,
        (place_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def addable_lists(conn: sqlite3.Connection, place_id: int) -> list:
    """
    Returns the lists a place is not already on

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        list: List rows available to add to
    """

    rows = conn.execute(
        """
        SELECT l.id, l.name FROM lists l
         WHERE l.archived = 0
           AND l.id NOT IN (SELECT list_id FROM place_lists WHERE place_id = ?)
         ORDER BY l.name COLLATE NOCASE
        """,
        (place_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def add_to_list(conn: sqlite3.Connection, place_id: int, list_id: int) -> bool:
    """
    Files a place onto a list

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        list_id (int): The list row id

    Returns:
        bool: True when it was added, False when it was already there
    """

    cursor = conn.execute(
        "INSERT OR IGNORE INTO place_lists (place_id, list_id) VALUES (?, ?)",
        (place_id, list_id),
    )
    conn.commit()
    return bool(cursor.rowcount)


def remove_from_list(conn: sqlite3.Connection, place_id: int, list_id: int) -> dict:
    """
    Takes a place off a list

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        list_id (int): The list row id

    Returns:
        dict: What happened, with an error when it was refused
    """

    count = conn.execute(
        "SELECT COUNT(*) FROM place_lists WHERE place_id = ?", (place_id,)
    ).fetchone()[0]

    if count <= 1:
        return {"error": "That is the only list this place is on. Add it to "
                         "another first, or remove the place itself."}

    conn.execute(
        "DELETE FROM place_lists WHERE place_id = ? AND list_id = ?",
        (place_id, list_id),
    )
    conn.commit()
    return {"removed": True}


def create_list_with(conn: sqlite3.Connection, name: str, place_id: int) -> dict:
    """
    Creates a new list and files a place onto it

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The new list's name
        place_id (int): The place to file onto it

    Returns:
        dict: The new list id and name, or an error
    """

    name = (name or "").strip()

    if not name:
        return {"error": "A list needs a name"}

    existing = conn.execute(
        "SELECT id, name FROM lists WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone()

    if existing:
        add_to_list(conn, place_id, existing["id"])
        return {"id": existing["id"], "name": existing["name"], "existed": True}

    cursor = conn.execute(
        "INSERT INTO lists (name, kind, source_file, archived, decided)"
        " VALUES (?, 'saved_list', 'made in the app', 0, 1)",
        (name,),
    )
    conn.commit()

    from services.list_slugs import ensure_list_slug
    ensure_list_slug(conn, cursor.lastrowid, name)

    add_to_list(conn, place_id, cursor.lastrowid)
    return {"id": cursor.lastrowid, "name": name, "existed": False}