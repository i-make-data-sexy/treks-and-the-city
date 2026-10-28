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


def list_ids_for_place_ids(conn: sqlite3.Connection, place_ids: list) -> list:
    """
    Returns the list ids that every one of the given places sits on

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): The place row ids

    Returns:
        list: Distinct list ids
    """

    place_ids = list(dict.fromkeys(place_ids))
    if not place_ids:
        return []

    placeholders = ",".join("?" for _ in place_ids)
    rows         = conn.execute(
        f"""
        SELECT pl.list_id
          FROM place_lists pl
         WHERE pl.place_id IN ({placeholders})
         GROUP BY pl.list_id
        HAVING COUNT(DISTINCT pl.place_id) = ?
        """,
        place_ids + [len(place_ids)],
    ).fetchall()
    return [row["list_id"] for row in rows]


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



# ========================================================================
#   Bulk List Membership
# ========================================================================

def active_lists(conn: sqlite3.Connection) -> list:
    """
    Returns every list currently in use, for a picker not scoped to one place

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Active list rows (id, name), alphabetical
    """

    rows = conn.execute(
        "SELECT id, name FROM lists WHERE archived = 0 ORDER BY name COLLATE NOCASE"
    ).fetchall()
    return [dict(row) for row in rows]


def add_places_to_list(conn: sqlite3.Connection, place_ids: list, list_id: int) -> dict:
    """
    Files several places onto a list in one action, e.g. a lassoed selection

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): The place row ids
        list_id (int): The list row id

    Returns:
        dict: How many places were passed in and how many were newly added
    """

    added = 0
    for place_id in place_ids:
        if add_to_list(conn, place_id, list_id):
            added += 1
    return {"places": len(place_ids), "added": added}


def remove_places_from_list(conn: sqlite3.Connection, place_ids: list, list_id: int) -> dict:
    """
    Takes several places off a list in one action, respecting the one-list-left guard per place

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): The place row ids
        list_id (int): The list row id

    Returns:
        dict: How many were removed, skipped (would be left on no list), or weren't on the list to begin with
    """

    removed     = 0
    skipped     = 0
    not_on_list = 0

    for place_id in place_ids:
        on_list = conn.execute(
            "SELECT 1 FROM place_lists WHERE place_id = ? AND list_id = ?",
            (place_id, list_id),
        ).fetchone()

        if not on_list:
            not_on_list += 1
            continue

        result = remove_from_list(conn, place_id, list_id)
        if result.get("removed"):
            removed += 1
        else:
            skipped += 1

    return {"places": len(place_ids), "removed": removed,
            "skipped": skipped, "not_on_list": not_on_list}


def create_list_with_many(conn: sqlite3.Connection, name: str, place_ids: list) -> dict:
    """
    Creates a new list, or reuses one with the same name, and files several places onto it

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The list's name
        place_ids (list): The place row ids to file onto it

    Returns:
        dict: The list id, name, whether it already existed, and how many places were newly added, or an error
    """

    name = (name or "").strip()

    if not name:
        return {"error": "A list needs a name"}

    existing = conn.execute(
        "SELECT id, name FROM lists WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone()

    if existing:
        list_id, list_name, existed = existing["id"], existing["name"], True
    else:
        cursor = conn.execute(
            "INSERT INTO lists (name, kind, source_file, archived, decided)"
            " VALUES (?, 'saved_list', 'made in the app', 0, 1)",
            (name,),
        )
        conn.commit()

        from services.list_slugs import ensure_list_slug
        ensure_list_slug(conn, cursor.lastrowid, name)

        list_id, list_name, existed = cursor.lastrowid, name, False

    added = 0
    for place_id in place_ids:
        if add_to_list(conn, place_id, list_id):
            added += 1

    return {"id": list_id, "name": list_name, "existed": existed, "added": added}