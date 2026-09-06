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

The rules that keep this from deleting the wrong thing, or from letting
the right deletion slip through:

  * A tombstone carries EVERY identity the place had -- the Google
    place id AND the legacy cid, with the cid decoded out of the place
    id when the row never stored it (the two are one identity spelled
    two ways, see importers.cid_from_place_id). 2026-09-06: tombstones
    used to keep exactly one key, whichever the deleted row happened to
    hold, and matching checked the place id FIRST and the cid only when
    there was no place id. So a place deleted while it carried a place
    id sailed straight past its own tombstone whenever another
    library's copy carried only the cid (or the reverse), and came
    back on the next sync. That mismatch was the core of the
    "I deleted it and it returned AGAIN" complaint.

  * Matching is by EITHER identifier, on both sides: a tombstone blocks
    or removes a place when any key it holds matches any key the place
    holds, never "place id first, cid only as a fallback".

  * A place with no stored identifier still gets one where possible --
    delete_place parses the row's own Google Maps link for an identity
    before giving up (a desktop link's hex ftid pair IS the identity,
    see importers.place_id_from_ftid). A place with genuinely no
    identity anywhere still cannot be tombstoned: the alternative is
    matching by name, and six branches of one shop share a name, so a
    deletion that cannot be carried safely is reported rather than
    guessed at.

  * A place saved again AFTER it was deleted wins. Re-saving is a
    deliberate act and a later one, so the tombstone is dropped rather
    than the place. Without this, re-adding somewhere a deletion had
    not yet reached would leave the two fighting on every sync.
"""


def _matches(conn, place_id, cid):
    """
    Every tombstone matching either identifier.

    The either-key comparison at the heart of the module: a stone
    matches when any key it holds equals any key asked about. The
    parameter guards (? IS NOT NULL) keep a NULL from matching a NULL,
    since "no id" and "no id" are not the same place.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None
        cid (str): The legacy cid, or None

    Returns:
        list: Matching rows, each with place_id, cid, name, deleted_at
    """
    if not place_id and not cid:
        return []

    return conn.execute(
        "SELECT rowid, place_id, cid, name, deleted_at FROM deleted_places"
        " WHERE (? IS NOT NULL AND place_id = ?)"
        "    OR (? IS NOT NULL AND cid = ?)",
        (place_id, place_id, cid, cid),
    ).fetchall()


def record(conn, place_id, cid=None, name=None, deleted_at=None,
           derive_cid=True):
    """
    Notes that a place has been removed for good.

    Both identifiers land on the one tombstone row, and any older stone
    matching either of them is folded into it, so one deletion never
    splits into two half-keyed stones that each miss what the other
    would have caught.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None
        cid (str): The legacy cid, or None -- decoded out of the place
            id when missing (and derive_cid allows), since the two are
            one identity spelled two ways
        name (str): What it was called, for the sync's own log
        deleted_at (str): When the deletion happened, for a tombstone
            arriving from another library; None stamps now
        derive_cid (bool): Whether a missing cid may be decoded from
            the place id. consolidate() turns this off when it has
            deliberately withheld a cid the surviving row still owns,
            so the derivation cannot sneak it back in and mark the
            survivor's own copies for deletion.

    Returns:
        bool: Whether a tombstone was actually written
    """
    from services.importers import cid_from_place_id

    if place_id and not cid and derive_cid:
        cid = cid_from_place_id(place_id)

    if not place_id and not cid:
        return False

    existing = _matches(conn, place_id, cid)

    # Fold what the older stones knew into this one, then replace them
    # -- one identity, one stone, carrying every key it has ever had.
    for row in existing:
        place_id = place_id or row["place_id"]
        cid = cid or row["cid"]
        name = name or row["name"]
        conn.execute("DELETE FROM deleted_places WHERE rowid = ?",
                     (row["rowid"],))

    conn.execute(
        "INSERT INTO deleted_places (place_id, cid, name, deleted_at)"
        " VALUES (?, ?, ?, COALESCE(?, datetime('now')))",
        (place_id, cid, name, deleted_at),
    )
    return True


def forget(conn, place_id=None, cid=None):
    """
    Drops a tombstone, because the place is deliberately back.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None
        cid (str): The legacy cid, or None

    Returns:
        None
    """
    for row in _matches(conn, place_id, cid):
        conn.execute("DELETE FROM deleted_places WHERE rowid = ?",
                     (row["rowid"],))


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
    Whether a place has been tombstoned here, by either identifier.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str): The Google place id, or None
        cid (str): The legacy cid, or None

    Returns:
        bool: True when a tombstone exists for it
    """
    return bool(_matches(conn, place_id, cid))


def reconcile(conn):
    """
    Drops any tombstone the library itself has since overruled.

    A place saved again here, after it was deleted here, means the
    deletion is over -- however that re-save happened, whether through
    Chat, an import, or a sync. Without this the stale tombstone keeps
    being exported, and keeps telling every other library to delete
    something this one deliberately has.

    The join is by either identifier, the same either-key rule every
    other check in this module uses.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many tombstones were dropped
    """
    stale = conn.execute(
        "SELECT DISTINCT d.place_id AS place_id, d.cid AS cid"
        "  FROM deleted_places d JOIN places p"
        "    ON (d.place_id IS NOT NULL AND p.place_id = d.place_id)"
        "    OR (d.cid IS NOT NULL AND p.cid = d.cid)"
        " WHERE p.created_at > d.deleted_at"
    ).fetchall()

    for row in stale:
        forget(conn, row["place_id"], row["cid"])

    if stale:
        conn.commit()
    return len(stale)


def heal(conn):
    """
    Brings older, single-key tombstones up to the both-keys rule.

    Tombstones written before 2026-09-06 hold exactly one identifier.
    This decodes the missing cid out of each decodable place id and, via
    record()'s own folding, merges any pair of stones that turn out to
    be two spellings of one deletion. Run before every export (next to
    reconcile()), so every library repairs its own record the first
    time it syncs after the fix ships. Idempotent: a stone already
    carrying both keys is left alone.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many tombstones were filled in or merged
    """
    from services.importers import cid_from_place_id

    healed = 0
    stones = conn.execute(
        "SELECT place_id, name, deleted_at FROM deleted_places"
        " WHERE place_id IS NOT NULL AND cid IS NULL"
    ).fetchall()

    for stone in stones:
        if cid_from_place_id(stone["place_id"]) is None:
            continue
        record(conn, stone["place_id"], name=stone["name"],
               deleted_at=stone["deleted_at"])
        healed += 1

    if healed:
        conn.commit()
    return healed


def _identity_of(place):
    """
    Every identifier an incoming place carries, parsing its own Google
    Maps link when the columns are blank.

    The link fallback is what lets a place that was saved before ids
    were stored still be matched against a tombstone -- the URL's hex
    ftid pair carries the same identity the columns would have (see
    importers.parse_maps_url).

    Args:
        place (dict): An incoming place from a bundle or an import

    Returns:
        tuple: (place_id, cid), either or both possibly None
    """
    from services.importers import cid_from_place_id, parse_maps_url

    place_id = place.get("place_id")
    cid = place.get("cid")

    if not place_id and not cid:
        for url in (place.get("maps_url_override"), place.get("maps_url")):
            parsed = parse_maps_url(url)
            place_id = parsed["place_id"]
            cid = parsed["cid"]
            if place_id or cid:
                break

    # A place holding only the place id still answers to the cid inside
    # it, and a cid-keyed tombstone has to be able to say so.
    if place_id and not cid:
        cid = cid_from_place_id(place_id)

    return place_id, cid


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
    place_id, cid = _identity_of(place)

    rows = _matches(conn, place_id, cid)
    if not rows:
        return False

    # Saved again after the deletion, so the deletion is over here too.
    newest = max(row["deleted_at"] for row in rows)
    if (place.get("created_at") or "") > newest:
        forget(conn, place_id, cid)
        return False

    return True


def apply(conn, incoming):
    """
    Takes on another library's deletions and acts on them.

    A tombstone is filed here too, not just acted on, so it keeps
    travelling -- otherwise the deletion would have to reach every
    environment from its origin directly, and would be undone by the
    first environment that had not heard about it. One already filed
    still absorbs any key the incoming copy carries that the local one
    lacks, so every library's record of one deletion converges on the
    same full set of identifiers.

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
    from services.importers import cid_from_place_id

    counts = {"filed": 0, "removed": 0, "outranked": 0}

    for stone in incoming or []:
        place_id = stone.get("place_id")
        cid = stone.get("cid") or (cid_from_place_id(place_id)
                                   if place_id else None)
        deleted_at = stone.get("deleted_at")
        if (not place_id and not cid) or not deleted_at:
            continue

        # Every local copy matching either key -- a place can sit here
        # twice, once under each spelling of the identity, and the
        # deletion covers them all.
        rows = conn.execute(
            "SELECT id, created_at FROM places"
            " WHERE (? IS NOT NULL AND place_id = ?)"
            "    OR (? IS NOT NULL AND cid = ?)",
            (place_id, place_id, cid, cid),
        ).fetchall()

        # A tombstone can still name a copy whose identity is hiding --
        # inside a decodable place id when only the cid travelled, or
        # inside the row's own Maps link when the row stored no ids at
        # all. SQL cannot decode either, so the comparison runs here,
        # over only the rows whose stored keys could not have matched
        # above, and only when nothing did.
        if not rows:
            candidates = conn.execute(
                "SELECT id, created_at, place_id, cid, maps_url,"
                "       maps_url_override FROM places"
                " WHERE place_id IS NULL OR cid IS NULL"
            ).fetchall()
            rows = []
            for candidate in candidates:
                row_pid, row_cid = _identity_of(dict(candidate))
                if ((place_id and row_pid == place_id)
                        or (cid and row_cid == cid)):
                    rows.append(candidate)

        # Saved again after it was deleted, which is the later and more
        # deliberate act -- so the place stays and the tombstone goes,
        # here and everywhere it later travels.
        if rows and max(row["created_at"] or "" for row in rows) > deleted_at:
            forget(conn, place_id, cid)
            counts["outranked"] += 1
            continue

        # record() both files a new stone and folds any key this copy
        # carries into one already here, so every library's record of
        # one deletion converges on the same full set of identifiers
        # instead of two half-keyed stones circling each other as
        # "unheard" forever.
        if not is_deleted(conn, place_id, cid):
            counts["filed"] += 1
        record(conn, place_id, cid=cid, name=stone.get("name"),
               deleted_at=deleted_at)

        for row in rows:
            resolver.delete_place(conn, row["id"], tombstone=False)
            counts["removed"] += 1

    conn.commit()
    return counts
