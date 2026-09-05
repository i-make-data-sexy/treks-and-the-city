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

Three rules keep this from deleting the wrong thing:

  * The Google place id is the first choice of identity, since it is the
    one thing that means the same thing in every library.

  * A place with no place id -- including anything Reject has un-mapped
    (see resolver.reject, which clears place_id on purpose) -- falls
    back to the legacy cid its original Google Maps URL carried (see
    importers.parse_maps_url). That is still one specific place, just
    recorded a different way, so it is just as safe to key a tombstone
    on. 2026-09-05: this fallback did not exist, so a place that had
    lost its place id (or never had one) could be deleted here and
    still come back on the next sync from anywhere else that still held
    a copy -- exactly the "deleted it, and it keeps coming back"
    complaint that turned out to be a real gap, not user error.

  * A place with NEITHER identifier still cannot be tombstoned at all.
    The alternative is matching by name, and six branches of one shop
    share a name -- a deletion that cannot be carried safely is reported
    rather than guessed at.

  * A place saved again AFTER it was deleted wins. Re-saving is a
    deliberate act and a later one, so the tombstone is dropped rather
    than the place. Without this, re-adding somewhere a deletion had not
    yet reached would leave the two fighting on every sync.
"""


def record(conn, place_id, cid=None, name=None):
    """
    Notes that a place has been removed for good.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None
        cid (str): The legacy Google cid, checked only when place_id is
            None -- a place carrying neither cannot be tombstoned, since
            there is no safe way to name it in another library
        name (str): What it was called, for the sync's own log

    Returns:
        bool: Whether a tombstone was actually written
    """
    if place_id:
        conn.execute(
            "INSERT INTO deleted_places (place_id, name) VALUES (?, ?)"
            " ON CONFLICT(place_id) DO UPDATE SET"
            "   name = COALESCE(excluded.name, name),"
            "   deleted_at = datetime('now')",
            (place_id, name),
        )
        return True

    if cid:
        # No unique constraint on cid to upsert against (see the schema
        # comment on deleted_places -- it would have to exist before the
        # ALTER TABLE that adds this column to an older database ever
        # runs), so this is a plain check-then-write instead.
        existing = conn.execute(
            "SELECT 1 FROM deleted_places WHERE cid = ?", (cid,)
        ).fetchone()

        if existing:
            conn.execute(
                "UPDATE deleted_places SET"
                "   name = COALESCE(?, name), deleted_at = datetime('now')"
                " WHERE cid = ?",
                (name, cid),
            )
        else:
            conn.execute(
                "INSERT INTO deleted_places (place_id, cid, name)"
                " VALUES (NULL, ?, ?)",
                (cid, name),
            )
        return True

    return False


def forget(conn, place_id=None, cid=None):
    """
    Drops a tombstone, because the place is deliberately back.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, when that is how this
            tombstone is keyed
        cid (str): The legacy cid, when place_id is None

    Returns:
        None
    """
    if place_id:
        conn.execute("DELETE FROM deleted_places WHERE place_id = ?", (place_id,))
    elif cid:
        conn.execute("DELETE FROM deleted_places WHERE cid = ?", (cid,))


def all_tombstones(conn):
    """
    Every deletion this library knows about.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of place_id, cid, name and deleted_at
    """
    return [dict(row) for row in conn.execute(
        "SELECT place_id, cid, name, deleted_at"
        "  FROM deleted_places ORDER BY deleted_at"
    )]


def is_deleted(conn, place_id, cid=None):
    """
    Whether a place has been tombstoned here.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None
        cid (str): The legacy cid, checked only when place_id is None

    Returns:
        bool: True when a tombstone exists for it
    """
    if place_id:
        return conn.execute(
            "SELECT 1 FROM deleted_places WHERE place_id = ?", (place_id,)
        ).fetchone() is not None

    if cid:
        return conn.execute(
            "SELECT 1 FROM deleted_places WHERE cid = ?", (cid,)
        ).fetchone() is not None

    return False


def reconcile(conn):
    """
    Drops any tombstone the library itself has since overruled.

    A place saved again here, after it was deleted here, means the
    deletion is over -- however that re-save happened, whether through
    Chat, an import, or a sync. Without this the stale tombstone keeps
    being exported, and keeps telling every other library to delete
    something this one deliberately has.

    Checks both identities a tombstone can be keyed on -- see the
    module docstring on why cid is a fallback for a place_id-keyed
    tombstone, matching by place_id when the tombstone has one, by cid
    (only among the place_id-less tombstones) otherwise.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many tombstones were dropped
    """
    stale = conn.execute(
        "SELECT d.place_id AS place_id, NULL AS cid FROM deleted_places d"
        "  JOIN places p ON p.place_id = d.place_id"
        " WHERE d.place_id IS NOT NULL AND p.created_at > d.deleted_at"
        " UNION ALL "
        "SELECT NULL AS place_id, d.cid AS cid FROM deleted_places d"
        "  JOIN places p ON p.cid = d.cid"
        " WHERE d.place_id IS NULL AND d.cid IS NOT NULL"
        "   AND p.created_at > d.deleted_at"
    ).fetchall()

    for row in stale:
        forget(conn, row["place_id"], row["cid"])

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
    cid = place.get("cid")

    if place_id:
        row = conn.execute(
            "SELECT deleted_at FROM deleted_places WHERE place_id = ?", (place_id,)
        ).fetchone()
    elif cid:
        row = conn.execute(
            "SELECT deleted_at FROM deleted_places WHERE cid = ?", (cid,)
        ).fetchone()
    else:
        return False

    if not row:
        return False

    # Saved again after the deletion, so the deletion is over here too.
    if (place.get("created_at") or "") > row["deleted_at"]:
        forget(conn, place_id, cid)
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
        cid = stone.get("cid")
        deleted_at = stone.get("deleted_at")
        if (not place_id and not cid) or not deleted_at:
            continue

        if place_id:
            row = conn.execute(
                "SELECT id, name, created_at FROM places WHERE place_id = ?",
                (place_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id, name, created_at FROM places WHERE cid = ?", (cid,)
            ).fetchone()

        # Saved again after it was deleted, which is the later and more
        # deliberate act -- so the place stays and the tombstone goes,
        # here and everywhere it later travels.
        if row and (row["created_at"] or "") > deleted_at:
            forget(conn, place_id, cid)
            counts["outranked"] += 1
            continue

        if not is_deleted(conn, place_id, cid):
            if place_id:
                conn.execute(
                    "INSERT INTO deleted_places (place_id, name, deleted_at)"
                    " VALUES (?, ?, ?) ON CONFLICT(place_id) DO NOTHING",
                    (place_id, stone.get("name"), deleted_at),
                )
            else:
                conn.execute(
                    "INSERT INTO deleted_places (place_id, cid, name, deleted_at)"
                    " VALUES (NULL, ?, ?, ?)",
                    (cid, stone.get("name"), deleted_at),
                )
            counts["filed"] += 1

        if row:
            resolver.delete_place(conn, row["id"], tombstone=False)
            counts["removed"] += 1

    conn.commit()
    return counts
