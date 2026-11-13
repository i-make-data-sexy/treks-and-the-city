# ========================================================================
#   About This File
# ========================================================================

"""
Walks: named walking tours, each an ordered set of stops drawn from the
library. A walk is its own record, separate from lists, so it never shows
up among your lists or filters. Every edit in the walk editor saves
straight into the walk, and renaming one moves its URL while the old URL
keeps working as a redirect. Moving a walk between environments is
services/walk_sync.py.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Local
from services       import geo
from services.slugs import base_slug



# ========================================================================
#   Global Variables
# ========================================================================

RESERVED_SLUGS = {"new"}

WALK_SCHEMA = """
-- A walking tour, kept apart from lists. uid is its identity across
-- environments (local, staging, production each keep their own id
-- column), and edited_at is what the sync compares to decide which
-- side's copy is newer. See services/walk_sync.py.
CREATE TABLE IF NOT EXISTS walks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    uid             TEXT UNIQUE,
    name            TEXT NOT NULL,
    slug            TEXT UNIQUE,
    description     TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    edited_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

-- A walk's stops, in order
CREATE TABLE IF NOT EXISTS walk_stops (
    walk_id         INTEGER NOT NULL REFERENCES walks(id) ON DELETE CASCADE,
    place_id        INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    position        INTEGER,
    PRIMARY KEY (walk_id, place_id)
);

-- A renamed walk's old keyword URLs, so shared links still land
CREATE TABLE IF NOT EXISTS walk_slug_redirects (
    old_slug        TEXT PRIMARY KEY,
    walk_id         INTEGER NOT NULL REFERENCES walks(id) ON DELETE CASCADE
);

-- One row per walk deleted for good, so the deletion travels the same
-- way a place's does. See services/walk_sync.py for the pattern this
-- borrows; a walk only ever has the one identity (its uid), so there is
-- no second key to reconcile.
CREATE TABLE IF NOT EXISTS deleted_walks (
    uid             TEXT PRIMARY KEY,
    name            TEXT,
    deleted_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
"""



# ========================================================================
#   Schema
# ========================================================================

def init_walk_schema(conn: sqlite3.Connection) -> None:
    """
    Creates the walk tables if they do not already exist

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """

    conn.executescript(WALK_SCHEMA)
    conn.commit()



# ========================================================================
#   Slugs
# ========================================================================

def unique_walk_slug(conn: sqlite3.Connection, name: str, walk_id: int | None = None) -> str:
    """
    Builds a slug for a walk, guaranteed not to collide with another walk's

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The walk name to slugify
        walk_id (int | None): The walk this slug is for, or None for a new one

    Returns:
        str: A slug no other walk holds
    """

    stem      = base_slug(name)
    candidate = stem
    suffix    = 1

    # Skip slugs the Walks page uses itself
    while candidate in RESERVED_SLUGS or conn.execute(
        "SELECT 1 FROM walks WHERE slug = ? AND id != ?", (candidate, walk_id or -1)
    ).fetchone():
        suffix += 1
        candidate = f"{stem}-{suffix}"

    return candidate


def reslug_walk(conn: sqlite3.Connection, walk_id: int, new_name: str) -> str:
    """
    Re-derives a walk's slug from a new name, keeping the old one as a redirect

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        new_name (str): The walk's new name

    Returns:
        str: The slug now on the walk
    """

    row = conn.execute("SELECT slug FROM walks WHERE id = ?", (walk_id,)).fetchone()
    old = row["slug"] if row else None
    new = unique_walk_slug(conn, new_name, walk_id)

    if new == old:
        return new

    conn.execute("DELETE FROM walk_slug_redirects WHERE old_slug = ?", (new,))
    if old:
        conn.execute(
            "INSERT OR REPLACE INTO walk_slug_redirects (old_slug, walk_id) VALUES (?, ?)",
            (old, walk_id),
        )
    conn.execute("UPDATE walks SET slug = ? WHERE id = ?", (new, walk_id))
    return new


def current_walk_slug(conn: sqlite3.Connection, slug: str) -> str | None:
    """
    Follows an old walk slug to the slug that walk uses now

    Args:
        conn (sqlite3.Connection): Open database connection
        slug (str): A slug from a URL

    Returns:
        str | None: The same slug when a walk holds it, the walk's current slug when it is an old one, otherwise None
    """

    if conn.execute("SELECT 1 FROM walks WHERE slug = ?", (slug,)).fetchone():
        return slug

    row = conn.execute(
        "SELECT w.slug FROM walk_slug_redirects r JOIN walks w ON w.id = r.walk_id"
        " WHERE r.old_slug = ?",
        (slug,),
    ).fetchone()
    return row["slug"] if row else None



# ========================================================================
#   Finding Walks
# ========================================================================

def get_walk(conn: sqlite3.Connection, slug: str) -> dict | None:
    """
    Looks up a walk by its slug

    Args:
        conn (sqlite3.Connection): Open database connection
        slug (str): The walk's keyword URL

    Returns:
        dict | None: The walk row, or None when no walk has that slug
    """

    row = conn.execute("SELECT * FROM walks WHERE slug = ?", (slug,)).fetchone()
    return dict(row) if row else None


def list_walks(conn: sqlite3.Connection) -> list:
    """
    Reads every walk, with its stop count and length

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Walk dicts (name, slug, description, stop_count, total_miles), by name
    """

    walks = []
    for row in conn.execute(
        "SELECT id, name, slug, description FROM walks ORDER BY name COLLATE NOCASE"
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



# ========================================================================
#   Creating and Removing Walks
# ========================================================================

def _check_name(conn: sqlite3.Connection, name: str | None, walk_id: int | None = None) -> tuple:
    """
    Cleans a walk name and checks no other walk already uses it

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str | None): The name as typed
        walk_id (int | None): The walk being renamed, or None for a new one

    Returns:
        tuple: (clean name, None) when it can be used, or (None, error message)
    """

    name = (name or "").strip()
    if not name:
        return None, "A walk needs a name"

    if conn.execute(
        "SELECT 1 FROM walks WHERE name = ? COLLATE NOCASE AND id != ?", (name, walk_id or -1)
    ).fetchone():
        return None, f"You already have a walk called {name!r}"

    return name, None


def create_walk(conn: sqlite3.Connection, name: str | None) -> dict:
    """
    Starts a new, empty walk

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str | None): The walk's name

    Returns:
        dict: {"slug": "..."} on success, or {"error": "..."}
    """

    from services.walk_sync import new_walk_uid

    name, error = _check_name(conn, name)
    if error:
        return {"error": error}

    slug = unique_walk_slug(conn, name)
    conn.execute(
        "INSERT INTO walks (uid, name, slug) VALUES (?, ?, ?)",
        (new_walk_uid(), name, slug),
    )
    conn.commit()
    return {"slug": slug}


def copy_walk(conn: sqlite3.Connection, walk_id: int, new_name: str | None) -> dict:
    """
    Saves a copy of a walk under a new name, with the same stops, order, and intro

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk being copied
        new_name (str | None): The copy's name

    Returns:
        dict: {"slug": "..."} on success, or {"error": "..."}
    """

    from services.walk_sync import new_walk_uid

    name, error = _check_name(conn, new_name)
    if error:
        return {"error": error}

    ensure_positions(conn, walk_id)
    original = conn.execute("SELECT description FROM walks WHERE id = ?", (walk_id,)).fetchone()

    slug    = unique_walk_slug(conn, name)
    copy_id = conn.execute(
        "INSERT INTO walks (uid, name, slug, description) VALUES (?, ?, ?, ?)",
        (new_walk_uid(), name, slug, original["description"] if original else None),
    ).lastrowid

    conn.execute(
        "INSERT INTO walk_stops (walk_id, place_id, position)"
        " SELECT ?, place_id, position FROM walk_stops WHERE walk_id = ?",
        (copy_id, walk_id),
    )
    conn.commit()
    return {"slug": slug}


def delete_walk(conn: sqlite3.Connection, walk_id: int, tombstone: bool = True) -> None:
    """
    Deletes a walk, leaving its places in the library

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        tombstone (bool): Whether to record the deletion for the sync. False when the sync itself is the one deleting.

    Returns:
        None
    """

    if tombstone:
        from services.walk_sync import record_walk_tombstone

        row = conn.execute(
            "SELECT uid, name FROM walks WHERE id = ?", (walk_id,)
        ).fetchone()
        if row and row["uid"]:
            record_walk_tombstone(conn, row["uid"], row["name"])

    conn.execute("DELETE FROM walk_stops WHERE walk_id = ?", (walk_id,))
    conn.execute("DELETE FROM walk_slug_redirects WHERE walk_id = ?", (walk_id,))
    conn.execute("DELETE FROM walks WHERE id = ?", (walk_id,))
    conn.commit()



# ========================================================================
#   Editing Timestamp
# ========================================================================

def _touch(conn: sqlite3.Connection, walk_id: int) -> None:
    """
    Marks a walk as edited just now, for the sync to compare

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id

    Returns:
        None
    """

    conn.execute(
        "UPDATE walks SET edited_at = datetime('now') WHERE id = ?", (walk_id,)
    )



# ========================================================================
#   Positions
# ========================================================================

def ensure_positions(conn: sqlite3.Connection, walk_id: int) -> None:
    """
    Backfills a position at the end for every stop missing one

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id

    Returns:
        None
    """

    rows = conn.execute(
        """
        SELECT p.id
          FROM places p JOIN walk_stops s ON s.place_id = p.id
         WHERE s.walk_id = ? AND s.position IS NULL
         ORDER BY p.name COLLATE NOCASE
        """,
        (walk_id,),
    ).fetchall()

    if not rows:
        return

    start = conn.execute(
        "SELECT COALESCE(MAX(position), -1) FROM walk_stops WHERE walk_id = ?", (walk_id,)
    ).fetchone()[0]

    for offset, row in enumerate(rows, start=1):
        conn.execute(
            "UPDATE walk_stops SET position = ? WHERE walk_id = ? AND place_id = ?",
            (start + offset, walk_id, row["id"]),
        )

    conn.commit()


def add_stop(conn: sqlite3.Connection, walk_id: int, place_id: int) -> int:
    """
    Puts a place at the end of a walk, or leaves it where it is if already a stop

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        place_id (int): The place to add

    Returns:
        int: The stop's position
    """

    existing = conn.execute(
        "SELECT position FROM walk_stops WHERE walk_id = ? AND place_id = ?", (walk_id, place_id)
    ).fetchone()
    if existing and existing["position"] is not None:
        return existing["position"]

    next_position = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 FROM walk_stops WHERE walk_id = ?", (walk_id,)
    ).fetchone()[0]

    conn.execute(
        "INSERT OR REPLACE INTO walk_stops (walk_id, place_id, position) VALUES (?, ?, ?)",
        (walk_id, place_id, next_position),
    )
    _touch(conn, walk_id)
    conn.commit()
    return next_position



# ========================================================================
#   Reading a Walk's Stops
# ========================================================================

def ordered_stops(conn: sqlite3.Connection, walk_id: int) -> list:
    """
    Reads a walk's stops in their current order, each with the facts a map needs

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id

    Returns:
        list: Stop dicts (id, name, lat, lng, address, note, rating, position, distance_from_last), in position order
    """

    ensure_positions(conn, walk_id)

    rows = [
        dict(row) for row in conn.execute(
            """
            SELECT p.id, p.name, p.lat, p.lng, p.address, p.note, p.rating,
                   s.position
              FROM places p JOIN walk_stops s ON s.place_id = p.id
             WHERE s.walk_id = ?
             ORDER BY s.position, p.name COLLATE NOCASE
            """,
            (walk_id,),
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
#   Editing a Walk
# ========================================================================

def reorder_stops(conn: sqlite3.Connection, walk_id: int, place_id_order: list) -> None:
    """
    Renumbers a walk's stops to match a new order

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        place_id_order (list): Every stop's place id, in its new order

    Returns:
        None
    """

    for position, place_id in enumerate(place_id_order):
        conn.execute(
            "UPDATE walk_stops SET position = ? WHERE walk_id = ? AND place_id = ?",
            (position, walk_id, int(place_id)),
        )

    _touch(conn, walk_id)
    conn.commit()


def remove_stop(conn: sqlite3.Connection, walk_id: int, place_id: int) -> None:
    """
    Drops one stop from a walk, without touching the place itself

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        place_id (int): The stop to drop

    Returns:
        None
    """

    conn.execute(
        "DELETE FROM walk_stops WHERE walk_id = ? AND place_id = ?", (walk_id, place_id)
    )
    _touch(conn, walk_id)
    conn.commit()


def set_description(conn: sqlite3.Connection, walk_id: int, description: str | None) -> None:
    """
    Saves a walk's intro paragraph

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        description (str | None): The new text, or None to clear it

    Returns:
        None
    """

    conn.execute(
        "UPDATE walks SET description = ? WHERE id = ?",
        ((description or "").strip() or None, walk_id),
    )
    _touch(conn, walk_id)
    conn.commit()


def rename_walk(conn: sqlite3.Connection, walk_id: int, new_name: str | None) -> dict:
    """
    Renames a walk and moves its URL to match, leaving the old URL as a redirect

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The walk row id
        new_name (str | None): The name to use from now on

    Returns:
        dict: {"now": "...", "slug": "..."} on success, or {"error": "..."}
    """

    name, error = _check_name(conn, new_name, walk_id)
    if error:
        return {"error": error}

    conn.execute("UPDATE walks SET name = ? WHERE id = ?", (name, walk_id))
    slug = reslug_walk(conn, walk_id, name)
    _touch(conn, walk_id)
    conn.commit()
    return {"now": name, "slug": slug}



# ========================================================================
#   Adding a Stop From a Search
# ========================================================================

def library_place_for_save(conn: sqlite3.Connection, save_id: int) -> int | None:
    """
    Finds the library place a logged search pick points to, if the library has it

    Args:
        conn (sqlite3.Connection): Open database connection
        save_id (int): The quick_saves row id

    Returns:
        int | None: The place row id, or None when the place is new to the library
    """

    from services.importers import parse_maps_url

    row = conn.execute(
        "SELECT maps_url, json_extract(preview_json, '$.place_id') AS preview_id"
        "  FROM quick_saves WHERE id = ?",
        (save_id,),
    ).fetchone()
    if not row:
        return None

    google_id = row["preview_id"] or parse_maps_url(row["maps_url"])["place_id"]
    if not google_id:
        return None

    place = conn.execute("SELECT id FROM places WHERE place_id = ?", (google_id,)).fetchone()
    return place["id"] if place else None


def stop_place_for_save(
    conn:    sqlite3.Connection,
    save_id: int,
    list_id: int | None,
    note:    str | None = None,
    api_key: str | None = None,
) -> dict:
    """
    Resolves a logged search pick to a library place, filing a new place under a list

    Args:
        conn (sqlite3.Connection): Open database connection
        save_id (int): The quick_saves row id
        list_id (int | None): The list a place new to the library is filed under
        note (str | None): A note for a place new to the library
        api_key (str | None): Google Maps API key, for filling in a new place's details

    Returns:
        dict: {"status": "ok", "place_id": int}, or {"status": "error", "detail": "..."}
    """

    from services import quick_saves

    pending = conn.execute(
        "SELECT 1 FROM quick_saves WHERE id = ? AND status = 'pending'", (save_id,)
    ).fetchone()
    if not pending:
        return {"status": "error", "detail": "That pick is gone or already added"}

    existing = library_place_for_save(conn, save_id)
    if existing:
        conn.execute(
            "UPDATE quick_saves SET status = 'added', added_place_id = ?,"
            "                       added_at = datetime('now') WHERE id = ?",
            (existing, save_id),
        )
        conn.commit()
        return {"status": "ok", "place_id": existing}

    if not list_id:
        return {"status": "error", "detail": "Choose a list to file this new place under"}

    return quick_saves.add(conn, save_id, [list_id], note=note, api_key=api_key)