"""
Deletions, recorded so they can travel between environments.

The library sync is a union: it gives every environment what the others
have and never takes anything away. That is the right default for
something running unattended, but on its own it means a deletion never
sticks -- remove a place in production and the next sync hands it back
from staging, because nothing distinguishes "deleted here" from "never
arrived here".

A tombstone is that distinction, written down. resolver.delete_place
leaves one behind, the sync carries them alongside the places, and each
environment applies the ones it has not seen.

Two rules keep this from deleting the wrong thing:

  * Only a place carrying a Google place id can be tombstoned. It is the
    only identity that means the same thing in every library; the
    alternative is matching by name, and six branches of one shop share
    a name. A deletion that cannot be carried safely is reported rather
    than guessed at.

  * A place saved again AFTER it was deleted wins. Re-saving is a
    deliberate act and a later one, so the tombstone is dropped rather
    than the place. Without this, re-adding somewhere a deletion had not
    yet reached would leave the two fighting on every sync.
"""


def record(conn, place_id, name=None):
    """
    Notes that a place has been removed for good.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None for a place that
            never had one -- in which case nothing is recorded, since
            there is no safe way to name it in another library
        name (str): What it was called, for the sync's own log

    Returns:
        bool: Whether a tombstone was actually written
    """
    if not place_id:
        return False

    conn.execute(
        "INSERT INTO deleted_places (place_id, name) VALUES (?, ?)"
        " ON CONFLICT(place_id) DO UPDATE SET"
        "   name = COALESCE(excluded.name, name),"
        "   deleted_at = datetime('now')",
        (place_id, name),
    )
    return True


def forget(conn, place_id):
    """
    Drops a tombstone, because the place is deliberately back.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id

    Returns:
        None
    """
    conn.execute("DELETE FROM deleted_places WHERE place_id = ?", (place_id,))


def all_tombstones(conn):
    """
    Every deletion this library knows about.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of place_id, name and deleted_at
    """
    return [dict(row) for row in conn.execute(
        "SELECT place_id, name, deleted_at FROM deleted_places ORDER BY deleted_at"
    )]


def is_deleted(conn, place_id):
    """
    Whether a place id has been tombstoned here.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id

    Returns:
        bool: True when a tombstone exists for it
    """
    if not place_id:
        return False

    return conn.execute(
        "SELECT 1 FROM deleted_places WHERE place_id = ?", (place_id,)
    ).fetchone() is not None


def reconcile(conn):
    """
    Drops any tombstone the library itself has since overruled.

    A place saved again here, after it was deleted here, means the
    deletion is over -- however that re-save happened, whether through
    Chat, an import, or a sync. Without this the stale tombstone keeps
    being exported, and keeps telling every other library to delete
    something this one deliberately has.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many tombstones were dropped
    """
    stale = conn.execute(
        "SELECT d.place_id FROM deleted_places d"
        "  JOIN places p ON p.place_id = d.place_id"
        " WHERE p.created_at > d.deleted_at"
    ).fetchall()

    for row in stale:
        forget(conn, row["place_id"])

    if stale:
        conn.commit()
    return len(stale)


def blocks(conn, place):
    """
    Whether a tombstone should stop this place being written.

    The mirror of the rule in apply(): there, a place already here is
    kept when it was saved after the incoming deletion. Here, a place
    ARRIVING is kept when it was saved after the deletion this library
    already holds -- which is how a re-save in one environment reaches
    the others rather than being blocked at every door by the tombstone
    it has already overruled at home.

    Args:
        conn (sqlite3.Connection): Open database connection
        place (dict): An incoming place from a bundle

    Returns:
        bool: True when the tombstone stands and the place stays out
    """
    place_id = place.get("place_id")
    if not place_id:
        return False

    row = conn.execute(
        "SELECT deleted_at FROM deleted_places WHERE place_id = ?", (place_id,)
    ).fetchone()
    if not row:
        return False

    # Saved again after the deletion, so the deletion is over here too.
    if (place.get("created_at") or "") > row["deleted_at"]:
        forget(conn, place_id)
        return False

    return True


def apply(conn, incoming):
    """
    Takes on another library's deletions and acts on them.

    A tombstone is filed here too, not just acted on, so it keeps
    travelling -- otherwise the deletion would have to reach every
    environment from its origin directly, and would be undone by the
    first environment that had not heard about it.

    Args:
        conn (sqlite3.Connection): Open database connection
        incoming (list): Tombstone dicts from another library

    Returns:
        dict: {"filed", "removed", "outranked"} counts -- how many
            tombstones were new here, how many places they removed, and
            how many were dropped because the place had been saved again
            since
    """
    from services import resolver

    counts = {"filed": 0, "removed": 0, "outranked": 0}

    for stone in incoming or []:
        place_id = stone.get("place_id")
        deleted_at = stone.get("deleted_at")
        if not place_id or not deleted_at:
            continue

        row = conn.execute(
            "SELECT id, name, created_at FROM places WHERE place_id = ?", (place_id,)
        ).fetchone()

        # Saved again after it was deleted, which is the later and more
        # deliberate act -- so the place stays and the tombstone goes,
        # here and everywhere it later travels.
        if row and (row["created_at"] or "") > deleted_at:
            forget(conn, place_id)
            counts["outranked"] += 1
            continue

        if not is_deleted(conn, place_id):
            conn.execute(
                "INSERT INTO deleted_places (place_id, name, deleted_at)"
                " VALUES (?, ?, ?) ON CONFLICT(place_id) DO NOTHING",
                (place_id, stone.get("name"), deleted_at),
            )
            counts["filed"] += 1

        if row:
            resolver.delete_place(conn, row["id"], tombstone=False)
            counts["removed"] += 1

    conn.commit()
    return counts
