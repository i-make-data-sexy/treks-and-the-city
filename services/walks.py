# ========================================================================
#   About This File
# ========================================================================

"""
Turns a saved list into an ordered walking tour.

Opening the walk editor forks the list into a draft (a normal list row
flagged with draft_of, carrying the same places and positions), and
every edit from then on (reorder, remove, add a stop) writes straight
into that draft. The list you forked from is never touched. Publishing
the draft renames it and clears the flag, so it becomes an ordinary
list a visitor can see on its own walk page; discarding it deletes the
draft outright.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Local
from services import geo



# ========================================================================
#   Positions
# ========================================================================

def ensure_positions(conn: sqlite3.Connection, list_id: int) -> None:
    """
    Backfills a sequential position for every stop in a list missing one

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list row id

    Returns:
        None
    """

    rows = conn.execute(
        """
        SELECT p.id
          FROM places p JOIN place_lists pl ON pl.place_id = p.id
         WHERE pl.list_id = ? AND pl.position IS NULL
         ORDER BY p.name COLLATE NOCASE
        """,
        (list_id,),
    ).fetchall()

    if not rows:
        return

    start = conn.execute(
        "SELECT COALESCE(MAX(position), -1) FROM place_lists WHERE list_id = ?",
        (list_id,),
    ).fetchone()[0]

    for offset, row in enumerate(rows, start=1):
        conn.execute(
            "UPDATE place_lists SET position = ? WHERE list_id = ? AND place_id = ?",
            (start + offset, list_id, row["id"]),
        )

    conn.commit()


def append_stop_position(conn: sqlite3.Connection, list_id: int, place_id: int) -> int:
    """
    Gives a stop the next position at the end of a walk

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id
        place_id (int): The stop being positioned

    Returns:
        int: The position it was given
    """

    next_position = (conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 FROM place_lists WHERE list_id = ?",
        (list_id,),
    ).fetchone()[0])

    conn.execute(
        "UPDATE place_lists SET position = ? WHERE list_id = ? AND place_id = ?",
        (next_position, list_id, place_id),
    )
    conn.commit()

    return next_position



# ========================================================================
#   Reading a Walk's Stops
# ========================================================================

def ordered_stops(conn: sqlite3.Connection, list_id: int) -> list:
    """
    Reads a walk's stops in their current order, each with the facts a map needs

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id

    Returns:
        list: Stop dicts (id, name, lat, lng, address, note, rating, position, distance_from_last), in position order
    """

    ensure_positions(conn, list_id)

    rows = [
        dict(row) for row in conn.execute(
            """
            SELECT p.id, p.name, p.lat, p.lng, p.address, p.note, p.rating,
                   pl.position
              FROM places p JOIN place_lists pl ON pl.place_id = p.id
             WHERE pl.list_id = ?
             ORDER BY pl.position, p.name COLLATE NOCASE
            """,
            (list_id,),
        )
    ]

    previous = None
    for stop in rows:
        stop["distance_from_last"] = (
            geo.miles_between(previous["lat"], previous["lng"], stop["lat"], stop["lng"])
            if previous and previous["lat"] is not None and stop["lat"] is not None
            else None
        )
        previous = stop

    return rows


def total_miles(stops: list) -> float | None:
    """
    Adds up the distance between every stop that has one

    Args:
        stops (list): Stop dicts from ordered_stops(), each carrying distance_from_last

    Returns:
        float | None: The walk's total length in miles, or None when no two stops are both pinned
    """

    legs = [s["distance_from_last"] for s in stops if s.get("distance_from_last") is not None]
    return round(sum(legs), 1) if legs else None



# ========================================================================
#   Editing a Walk's Stops
# ========================================================================

def reorder_stops(conn: sqlite3.Connection, list_id: int, place_id_order: list) -> None:
    """
    Renumbers a walk's stops to match a new order

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id
        place_id_order (list): Every stop's place id, in its new order

    Returns:
        None
    """

    for position, place_id in enumerate(place_id_order):
        conn.execute(
            "UPDATE place_lists SET position = ? WHERE list_id = ? AND place_id = ?",
            (position, list_id, int(place_id)),
        )

    conn.commit()


def remove_stop(conn: sqlite3.Connection, list_id: int, place_id: int) -> None:
    """
    Drops one stop from a walk, without touching the place itself

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id
        place_id (int): The stop to drop

    Returns:
        None
    """

    conn.execute(
        "DELETE FROM place_lists WHERE list_id = ? AND place_id = ?",
        (list_id, place_id),
    )
    conn.commit()



# ========================================================================
#   Drafts
# ========================================================================

def _unique_draft_name(conn: sqlite3.Connection, base_name: str) -> str:
    """
    Finds a free "(draft)" name for a fork, trying "(draft 2)" and on if taken

    Args:
        conn (sqlite3.Connection): Open database connection
        base_name (str): The original list's name

    Returns:
        str: A name no current list holds
    """

    candidate = f"{base_name} (draft)"
    suffix    = 2

    while conn.execute(
        "SELECT 1 FROM lists WHERE name = ? COLLATE NOCASE", (candidate,)
    ).fetchone():
        candidate = f"{base_name} (draft {suffix})"
        suffix += 1

    return candidate


def get_or_create_draft(conn: sqlite3.Connection, original_list_id: int) -> dict:
    """
    Resumes a walk's in-progress draft, or forks a fresh one from it

    Args:
        conn (sqlite3.Connection): Open database connection
        original_list_id (int): The list row id being turned into a walk

    Returns:
        dict: The draft list's own row
    """

    existing = conn.execute(
        "SELECT * FROM lists WHERE draft_of = ?", (original_list_id,)
    ).fetchone()

    if existing:
        return dict(existing)

    ensure_positions(conn, original_list_id)

    original = dict(conn.execute(
        "SELECT * FROM lists WHERE id = ?", (original_list_id,)
    ).fetchone())

    draft_name = _unique_draft_name(conn, original["name"])

    cursor = conn.execute(
        "INSERT INTO lists (name, kind, description, draft_of)"
        " VALUES (?, 'saved_list', ?, ?)",
        (draft_name, original["description"], original_list_id),
    )
    draft_id = cursor.lastrowid

    # Slugs are stable, so name it from the original
    from services.list_slugs import ensure_list_slug
    ensure_list_slug(conn, draft_id, original["name"])

    conn.execute(
        "INSERT INTO place_lists (place_id, list_id, position)"
        " SELECT place_id, ?, position FROM place_lists WHERE list_id = ?",
        (draft_id, original_list_id),
    )
    conn.commit()

    return dict(conn.execute(
        "SELECT * FROM lists WHERE id = ?", (draft_id,)
    ).fetchone())


def set_draft_description(conn: sqlite3.Connection, list_id: int, description: str | None) -> None:
    """
    Saves a walk's intro paragraph

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id
        description (str | None): The new text, or None to clear it

    Returns:
        None
    """

    conn.execute(
        "UPDATE lists SET description = ? WHERE id = ?",
        ((description or "").strip() or None, list_id),
    )
    conn.commit()


def rename_walk(conn: sqlite3.Connection, original_list_id: int, new_name: str | None) -> dict:
    """
    Renames a walk in place, keeping its link, and renames its draft to match

    Args:
        conn (sqlite3.Connection): Open database connection
        original_list_id (int): The real walk's list row id
        new_name (str | None): The name to use from now on

    Returns:
        dict: {"now": "..."} on success, or {"error": "..."}
    """

    from services.lists import rename_list

    result = rename_list(conn, original_list_id, new_name or "")
    if "error" in result:
        return result

    draft = conn.execute(
        "SELECT id FROM lists WHERE draft_of = ?", (original_list_id,)
    ).fetchone()
    if draft:
        conn.execute(
            "UPDATE lists SET name = ? WHERE id = ?",
            (_unique_draft_name(conn, result["now"]), draft["id"]),
        )
        conn.commit()

    return {"now": result["now"]}


def publish_draft(conn: sqlite3.Connection, draft_list_id: int, new_name: str | None) -> dict:
    """
    Turns a draft into a real, visible walk

    Args:
        conn (sqlite3.Connection): Open database connection
        draft_list_id (int): The draft's own list row id
        new_name (str | None): A name to give it, or None to keep the draft's own

    Returns:
        dict: {"slug": "..."} on success, or {"error": "..."}
    """

    row = conn.execute(
        "SELECT * FROM lists WHERE id = ? AND draft_of IS NOT NULL", (draft_list_id,)
    ).fetchone()

    if not row:
        return {"error": "That draft is gone"}

    name = (new_name or "").strip() or row["name"].replace(" (draft)", "")

    clash = conn.execute(
        "SELECT id FROM lists WHERE name = ? COLLATE NOCASE AND id != ?",
        (name, draft_list_id),
    ).fetchone()
    if clash:
        return {"error": f"You already have a list called {name!r}"}

    conn.execute(
        "UPDATE lists SET name = ?, draft_of = NULL WHERE id = ?",
        (name, draft_list_id),
    )
    conn.commit()

    return dict(conn.execute(
        "SELECT slug FROM lists WHERE id = ?", (draft_list_id,)
    ).fetchone())


def discard_draft(conn: sqlite3.Connection, draft_list_id: int) -> None:
    """
    Deletes a draft outright, along with its own place_lists rows

    Args:
        conn (sqlite3.Connection): Open database connection
        draft_list_id (int): The draft's own list row id

    Returns:
        None
    """

    conn.execute(
        "DELETE FROM lists WHERE id = ? AND draft_of IS NOT NULL", (draft_list_id,)
    )
    conn.commit()