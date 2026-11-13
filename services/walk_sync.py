# ========================================================================
#   About This File
# ========================================================================

"""
Moves walks between environments the way services/tombstones.py and
services/library_sync.py already move places: a uid that means the
same walk everywhere, an edited_at the sync compares to pick the
newer copy, and a tombstone so a deletion sticks instead of coming
back from an environment that has not heard about it yet.

A stop travels by its place's Google identity (place_id, or cid when
the place has none), never by a local row id, since row ids never
line up between databases. A stop whose place has not arrived here
yet is simply skipped; it resolves on a later sync once that place
does.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import hashlib
import secrets
import sqlite3

# Local
from services import walks



# ========================================================================
#   Global Variables
# ========================================================================

UID_BYTES = 8



# ========================================================================
#   Cross-Environment Identity
# ========================================================================

def new_walk_uid() -> str:
    """
    Makes a walk's id across environments

    Args:
        None

    Returns:
        str: 16 lowercase hex characters
    """

    return secrets.token_hex(UID_BYTES)


def backfill_walk_uids(conn: sqlite3.Connection) -> int:
    """
    Gives a uid to any walk saved before the column existed

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many rows were filled
    """

    rows = conn.execute(
        "SELECT id, name FROM walks WHERE uid IS NULL OR uid = ''"
    ).fetchall()

    # A name hash bridges two pre-existing walks
    for row in rows:
        digest = hashlib.sha256(row["name"].strip().casefold().encode()).hexdigest()
        conn.execute("UPDATE walks SET uid = ? WHERE id = ?", (digest[:16], row["id"]))

    if rows:
        conn.commit()
    return len(rows)


def backfill_walk_edited_at(conn: sqlite3.Connection) -> int:
    """
    Gives an edited_at to any walk saved before the column existed

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many rows were filled
    """

    cursor = conn.execute(
        "UPDATE walks SET edited_at ="
        " COALESCE(edited_at, created_at, datetime('now'))"
        " WHERE edited_at IS NULL"
    )
    conn.commit()
    return cursor.rowcount



# ========================================================================
#   Deletion Tombstones
# ========================================================================

def record_walk_tombstone(
    conn:       sqlite3.Connection,
    uid:        str,
    name:       str | None = None,
    deleted_at: str | None = None,
) -> None:
    """
    Notes that a walk has been removed for good

    Args:
        conn (sqlite3.Connection): Open database connection
        uid (str): The walk's cross-environment id
        name (str | None): What it was called, for the log
        deleted_at (str | None): When, for a tombstone arriving from another environment; None stamps now

    Returns:
        None
    """

    conn.execute(
        "INSERT INTO deleted_walks (uid, name, deleted_at)"
        " VALUES (?, ?, COALESCE(?, datetime('now')))"
        " ON CONFLICT (uid) DO UPDATE SET"
        "   name = excluded.name, deleted_at = excluded.deleted_at"
        "   WHERE excluded.deleted_at > deleted_walks.deleted_at",
        (uid, name, deleted_at),
    )


def forget_walk_tombstone(conn: sqlite3.Connection, uid: str) -> None:
    """
    Drops a walk tombstone, because it is deliberately back

    Args:
        conn (sqlite3.Connection): Open database connection
        uid (str): The walk's cross-environment id

    Returns:
        None
    """

    conn.execute("DELETE FROM deleted_walks WHERE uid = ?", (uid,))


def walk_tombstone(conn: sqlite3.Connection, uid: str) -> dict | None:
    """
    Reads one walk's tombstone, if it has one

    Args:
        conn (sqlite3.Connection): Open database connection
        uid (str): The walk's cross-environment id

    Returns:
        dict | None: Its deleted_at, or None when there is no tombstone
    """

    row = conn.execute(
        "SELECT deleted_at FROM deleted_walks WHERE uid = ?", (uid,)
    ).fetchone()
    return dict(row) if row else None


def all_walk_tombstones(conn: sqlite3.Connection) -> list:
    """
    Every walk deletion this environment knows about

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of uid, name, deleted_at
    """

    return [dict(row) for row in conn.execute(
        "SELECT uid, name, deleted_at FROM deleted_walks ORDER BY deleted_at"
    )]



# ========================================================================
#   Exporting
# ========================================================================

def walks_for_export(conn: sqlite3.Connection) -> list:
    """
    Builds every walk as a bundle can carry it, stops keyed by Google identity

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of uid, name, description, edited_at, and stops
    """

    exported = []
    for row in conn.execute(
        "SELECT id, uid, name, description, edited_at FROM walks"
        " WHERE uid IS NOT NULL"
    ).fetchall():
        walks.ensure_positions(conn, row["id"])
        stops = conn.execute(
            """
            SELECT p.place_id, p.cid, p.name, p.lat, p.lng
              FROM walk_stops s JOIN places p ON p.id = s.place_id
             WHERE s.walk_id = ?
             ORDER BY s.position
            """,
            (row["id"],),
        ).fetchall()
        exported.append({
            "uid": row["uid"], "name": row["name"],
            "description": row["description"], "edited_at": row["edited_at"],
            "stops": [dict(stop) for stop in stops],
        })
    return exported



# ========================================================================
#   Merging an Incoming Walk
# ========================================================================

def _unique_walk_name(conn: sqlite3.Connection, name: str, walk_id: int | None) -> str:
    """
    Finds a free walk name, numbering past a collision with a different walk

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The name an incoming walk would like
        walk_id (int | None): The walk it belongs to, if it already exists here

    Returns:
        str: name itself, or name with a numbered suffix
    """

    candidate = name
    suffix    = 1

    while conn.execute(
        "SELECT 1 FROM walks WHERE name = ? COLLATE NOCASE AND id != ?",
        (candidate, walk_id or -1),
    ).fetchone():
        suffix += 1
        candidate = f"{name} ({suffix})"

    return candidate


def _stop_place_row_id(conn: sqlite3.Connection, stop: dict) -> int | None:
    """
    Resolves one exported stop to a place already in this library

    Args:
        conn (sqlite3.Connection): Open database connection
        stop (dict): place_id, cid, and name as exported

    Returns:
        int | None: The local place row id, or None when it has not arrived here yet
    """

    from services.importers import find_existing_place

    record = {"place_id": stop.get("place_id"), "cid": stop.get("cid"),
             "name": stop.get("name") or "Untitled place"}
    return find_existing_place(conn, record)


def _add_newly_resolvable_stops(conn: sqlite3.Connection, walk_id: int, stops: list) -> int:
    """
    Appends any incoming stop whose place has just arrived, without disturbing the rest

    Args:
        conn (sqlite3.Connection): Open database connection
        walk_id (int): The local walk this would have belonged to all along
        stops (list): The incoming stop list, as exported

    Returns:
        int: How many were still unresolved
    """

    have = {row[0] for row in conn.execute(
        "SELECT place_id FROM walk_stops WHERE walk_id = ?", (walk_id,)
    )}
    next_position = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 FROM walk_stops WHERE walk_id = ?", (walk_id,)
    ).fetchone()[0]

    skipped_stops = 0
    for stop in stops:
        place_row_id = _stop_place_row_id(conn, stop)
        if place_row_id is None:
            skipped_stops += 1
            continue
        if place_row_id in have:
            continue
        conn.execute(
            "INSERT OR REPLACE INTO walk_stops (walk_id, place_id, position)"
            " VALUES (?, ?, ?)",
            (walk_id, place_row_id, next_position),
        )
        have.add(place_row_id)
        next_position += 1

    conn.commit()
    return skipped_stops


def merge_incoming_walk(conn: sqlite3.Connection, incoming: dict) -> dict:
    """
    Merges one incoming walk, the more recently edited copy winning outright

    Args:
        conn (sqlite3.Connection): Open database connection
        incoming (dict): uid, name, description, edited_at, and stops, as exported

    Returns:
        dict: {"status": "new" | "updated" | "outranked" | "blocked" | "skipped", "skipped_stops": int}
    """

    uid       = incoming.get("uid")
    edited_at = incoming.get("edited_at")
    if not uid or not edited_at:
        return {"status": "skipped", "skipped_stops": 0}

    stone = walk_tombstone(conn, uid)
    if stone and stone["deleted_at"] >= edited_at:
        return {"status": "blocked", "skipped_stops": 0}
    if stone:
        forget_walk_tombstone(conn, uid)

    existing = conn.execute(
        "SELECT id, edited_at FROM walks WHERE uid = ?", (uid,)
    ).fetchone()
    if existing and existing["edited_at"] >= edited_at:
        # A stop that failed before gets another try
        skipped_stops = _add_newly_resolvable_stops(
            conn, existing["id"], incoming.get("stops") or []
        )
        return {"status": "outranked", "skipped_stops": skipped_stops}

    name = _unique_walk_name(conn, incoming.get("name") or "Untitled walk",
                             existing["id"] if existing else None)

    if existing:
        walk_id = existing["id"]
        conn.execute(
            "UPDATE walks SET name = ?, description = ?, edited_at = ? WHERE id = ?",
            (name, incoming.get("description"), edited_at, walk_id),
        )
        walks.reslug_walk(conn, walk_id, name)
        status = "updated"
    else:
        slug    = walks.unique_walk_slug(conn, name)
        walk_id = conn.execute(
            "INSERT INTO walks (uid, name, slug, description, edited_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (uid, name, slug, incoming.get("description"), edited_at),
        ).lastrowid
        status = "new"

    conn.execute("DELETE FROM walk_stops WHERE walk_id = ?", (walk_id,))
    skipped_stops = 0
    for position, stop in enumerate(incoming.get("stops") or []):
        place_row_id = _stop_place_row_id(conn, stop)
        if place_row_id is None:
            skipped_stops += 1
            continue
        conn.execute(
            "INSERT OR REPLACE INTO walk_stops (walk_id, place_id, position)"
            " VALUES (?, ?, ?)",
            (walk_id, place_row_id, position),
        )

    conn.commit()
    return {"status": status, "skipped_stops": skipped_stops}



# ========================================================================
#   Applying Incoming Tombstones
# ========================================================================

def apply_walk_tombstones(conn: sqlite3.Connection, incoming: list) -> dict:
    """
    Takes on another environment's walk deletions and acts on them

    Args:
        conn (sqlite3.Connection): Open database connection
        incoming (list): Walk tombstone dicts from another environment

    Returns:
        dict: {"filed", "removed", "outranked"} counts, the same vocabulary tombstones.apply uses
    """

    counts = {"filed": 0, "removed": 0, "outranked": 0}

    for stone in incoming or []:
        uid        = stone.get("uid")
        deleted_at = stone.get("deleted_at")
        if not uid or not deleted_at:
            continue

        row = conn.execute(
            "SELECT id, edited_at FROM walks WHERE uid = ?", (uid,)
        ).fetchone()

        if row and row["edited_at"] > deleted_at:
            forget_walk_tombstone(conn, uid)
            counts["outranked"] += 1
            continue

        if walk_tombstone(conn, uid) is None:
            counts["filed"] += 1
        record_walk_tombstone(conn, uid, stone.get("name"), deleted_at)

        if row:
            walks.delete_walk(conn, row["id"], tombstone=False)
            counts["removed"] += 1

    conn.commit()
    return counts