# ========================================================================
#   About This File
# ========================================================================

"""
Turns a saved list into an ordered walking tour.

A walk is an ordinary list whose stops carry a position. Every edit in
the walk editor (reorder, remove, add a stop, intro, name) saves straight
into the walk itself. Saving a copy makes a separate list with the same
stops, order, and intro, for a variation that leaves the original alone.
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
#   Editing a Walk's Details
# ========================================================================

def set_description(conn: sqlite3.Connection, list_id: int, description: str | None) -> None:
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


def rename_walk(conn: sqlite3.Connection, list_id: int, new_name: str | None) -> dict:
    """
    Renames a walk and moves its URL to match, leaving the old URL as a redirect

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id
        new_name (str | None): The name to use from now on

    Returns:
        dict: {"now": "...", "slug": "..."} on success, or {"error": "..."}
    """

    from services.lists import rename_list

    result = rename_list(conn, list_id, new_name or "")
    if "error" in result:
        return result

    return {"now": result["now"], "slug": result["slug"]}


def copy_walk(conn: sqlite3.Connection, list_id: int, new_name: str | None) -> dict:
    """
    Saves a copy of a walk under a new name, with the same stops, order, and intro

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk being copied
        new_name (str | None): The copy's name

    Returns:
        dict: {"slug": "..."} on success, or {"error": "..."}
    """

    from services.list_slugs import ensure_list_slug

    name = (new_name or "").strip()
    if not name:
        return {"error": "Give the copy a name"}

    if conn.execute(
        "SELECT 1 FROM lists WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone():
        return {"error": f"You already have a list called {name!r}"}

    ensure_positions(conn, list_id)
    original = conn.execute("SELECT description FROM lists WHERE id = ?", (list_id,)).fetchone()

    copy_id = conn.execute(
        "INSERT INTO lists (name, kind, description, is_walk) VALUES (?, 'saved_list', ?, 1)",
        (name, original["description"] if original else None),
    ).lastrowid
    slug = ensure_list_slug(conn, copy_id, name)

    conn.execute(
        "INSERT INTO place_lists (place_id, list_id, position)"
        " SELECT place_id, ?, position FROM place_lists WHERE list_id = ?",
        (copy_id, list_id),
    )
    conn.commit()

    return {"slug": slug}


def set_on_walks_page(conn: sqlite3.Connection, list_id: int, on: bool) -> None:
    """
    Shows a walk on the Walks page, or takes it off

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The walk's list row id
        on (bool): Whether it belongs on the Walks page

    Returns:
        None
    """

    conn.execute("UPDATE lists SET is_walk = ? WHERE id = ?", (1 if on else 0, list_id))
    conn.commit()



# ========================================================================
#   The Walks Page
# ========================================================================

def list_walks(conn: sqlite3.Connection) -> list:
    """
    Reads every walk on the Walks page, with its stop count and length

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Walk dicts (name, slug, description, stop_count, total_miles), by name
    """

    walks = []
    for row in conn.execute(
        "SELECT id, name, slug, description FROM lists"
        " WHERE is_walk = 1 AND draft_of IS NULL ORDER BY name COLLATE NOCASE"
    ).fetchall():
        stops = ordered_stops(conn, row["id"])
        walks.append({
            "name":        row["name"],
            "slug":        row["slug"],
            "description": row["description"],
            "stop_count":  len(stops),
            "total_miles": total_miles(stops),
        })
    return walks