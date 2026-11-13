# ========================================================================
#   About This File
# ========================================================================

"""
Deletions, recorded so they can travel between environments.

The library sync is a union: it gives every environment what the others
have and never takes anything away. That is the right default for
something running unattended, but on its own it means a deletion never
sticks. Remove a place in production and the next sync hands it back
from staging, because nothing distinguishes "deleted here" from "never
arrived here".

A tombstone is that distinction, written down. resolver.delete_place
leaves one behind, the sync carries them alongside the places, and each
environment applies the ones it has not seen.

The rules that keep this from deleting the wrong thing, or from letting
the right deletion slip through:

  * A tombstone carries EVERY identity the place had, the Google
    place id AND the legacy cid, with the cid decoded out of the place
    id when the row never stored it (the two are one identity spelled
    two ways, see importers.cid_from_place_id). Keeping only one key
    would let a place deleted while it carried a place id sail past
    its own tombstone whenever another library's copy carried only
    the cid, or the reverse, and return on the next sync.

  * Matching is by EITHER identifier, on both sides: a tombstone blocks
    or removes a place when any key it holds matches any key the place
    holds, never "place id first, cid only as a fallback".

  * A place with no stored identifier still gets one where possible.
    delete_place parses the row's own Google Maps link for an identity
    before giving up (a desktop link's hex ftid pair IS the identity,
    see importers.place_id_from_ftid).

  * A place with genuinely no Google identity anywhere (a hand-placed
    custom pin, like a named sledding spot inside a park) is keyed by
    its NAME AND COORDINATES together. Name alone would be reckless
    (six branches of one shop share a name, and deleting the wrong one
    is worse than failing to propagate a deletion), but a name AT a
    spot is one specific place. Without this, deleting a custom pin
    writes no record at all, and the pin resurrects from whichever
    library still holds a copy on every sync.

  * A place saved again AFTER it was deleted wins. Re-saving is a
    deliberate act and a later one, so the tombstone is dropped rather
    than the place. Without this, re-adding somewhere a deletion had
    not yet reached would leave the two fighting on every sync.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

LOCATION_MATCH_MAX_MILES = 0.1



# ========================================================================
#   Matching Identities
# ========================================================================

def _same_spot(
    stone_name: str,
    stone_lat:  float,
    stone_lng:  float,
    name:       str,
    lat:        float,
    lng:        float,
) -> bool:
    """
    Decides whether a name-and-location pair is the place a location-keyed tombstone names

    Args:
        stone_name (str): The tombstone's name
        stone_lat (float): The tombstone's latitude
        stone_lng (float): The tombstone's longitude
        name (str): The place's name
        lat (float): The place's latitude
        lng (float): The place's longitude

    Returns:
        bool: True when the names match and the pins are the same spot
    """

    from services.geo import miles_between

    if not stone_name or not name:
        return False
    if stone_name.strip().casefold() != name.strip().casefold():
        return False

    distance = miles_between(stone_lat, stone_lng, lat, lng)
    return distance is not None and distance <= LOCATION_MATCH_MAX_MILES


def _location_matches(conn: sqlite3.Connection, name: str, lat: float, lng: float) -> list:
    """
    Finds every name-and-location tombstone matching a custom pin

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The place's name
        lat (float): The place's latitude
        lng (float): The place's longitude

    Returns:
        list: Matching rows, each with rowid, name, lat, lng, deleted_at
    """

    if not name or lat is None or lng is None:
        return []

    return [
        row for row in conn.execute(
            "SELECT rowid, place_id, cid, name, lat, lng, deleted_at"
            "  FROM deleted_places"
            " WHERE place_id IS NULL AND cid IS NULL"
            "   AND name IS NOT NULL AND lat IS NOT NULL AND lng IS NOT NULL"
        )
        if _same_spot(row["name"], row["lat"], row["lng"], name, lat, lng)
    ]


def _identity_agrees(
    place_id_a: str | None,
    cid_a:      str | None,
    place_id_b: str | None,
    cid_b:      str | None,
) -> bool:
    """
    Decides whether two (place_id, cid) pairs name the same place

    Args:
        place_id_a (str | None): The first side's Google place id
        cid_a (str | None): The first side's legacy cid
        place_id_b (str | None): The second side's Google place id
        cid_b (str | None): The second side's legacy cid

    Returns:
        bool: True when they agree, by place id where either side has one, else by cid
    """

    from services.importers import cid_from_place_id

    # cid is checked via cid_from_place_id, not stored
    if place_id_a and place_id_b:
        return place_id_a == place_id_b

    if place_id_a:
        derived = cid_from_place_id(place_id_a)
        return bool(derived) and derived == cid_b
    if place_id_b:
        derived = cid_from_place_id(place_id_b)
        return bool(derived) and derived == cid_a

    return bool(cid_a) and bool(cid_b) and cid_a == cid_b


def _matches(conn: sqlite3.Connection, place_id: str | None, cid: str | None) -> list:
    """
    Every tombstone matching either identifier

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str | None): The Google place id, or None
        cid (str | None): The legacy cid, or None

    Returns:
        list: Matching rows, each with place_id, cid, name, deleted_at
    """

    if not place_id and not cid:
        return []

    candidates = conn.execute(
        "SELECT rowid, place_id, cid, name, deleted_at FROM deleted_places"
        " WHERE (? IS NOT NULL AND place_id = ?)"
        "    OR (? IS NOT NULL AND cid = ?)",
        (place_id, place_id, cid, cid),
    ).fetchall()

    return [
        row for row in candidates
        if _identity_agrees(place_id, cid, row["place_id"], row["cid"])
    ]


def _identity_of(place: dict) -> tuple:
    """
    Collects every identifier an incoming place carries, parsing its own Google

    Args:
        place (dict): An incoming place from a bundle or an import

    Returns:
        tuple: (place_id, cid), either or both possibly None
    """

    from services.importers import cid_from_place_id, parse_maps_url

    place_id = place.get("place_id")
    cid      = place.get("cid")

    if not place_id and not cid:
        for url in (place.get("maps_url_override"), place.get("maps_url")):
            parsed   = parse_maps_url(url)
            place_id = parsed["place_id"]
            cid      = parsed["cid"]
            if place_id or cid:
                break

    if place_id and not cid:
        cid = cid_from_place_id(place_id)

    return place_id, cid



# ========================================================================
#   Recording Tombstones
# ========================================================================

def record(
    conn:       sqlite3.Connection,
    place_id:   str | None,
    cid:        str | None   = None,
    name:       str | None   = None,
    deleted_at: str | None   = None,
    derive_cid: bool         = True,
    lat:        float | None = None,
    lng:        float | None = None,
) -> bool:
    """
    Notes that a place has been removed for good

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str | None): The Google place id, or None
        cid (str | None): The legacy cid, or None. It is decoded out of the place id when missing (and derive_cid allows), since the two are one identity spelled two ways
        name (str | None): What it was called, used as the log's label and as part of the identity itself for a custom pin
        deleted_at (str | None): When the deletion happened, for a tombstone arriving from another library; None stamps now
        derive_cid (bool): Whether a missing cid may be decoded from the place id. consolidate() turns this off when it has deliberately withheld a cid the surviving row still owns, so the derivation cannot sneak it back in and mark the survivor's own copies for deletion.
        lat (float | None): The pin, for a place with no Google identity
        lng (float | None): The pin, for a place with no Google identity

    Returns:
        bool: Whether a tombstone was actually written
    """

    from services.importers import cid_from_place_id

    if place_id and not cid and derive_cid:
        cid = cid_from_place_id(place_id)

    if not place_id and not cid:
        if not name or lat is None or lng is None:
            return False

        existing = _location_matches(conn, name, lat, lng)
        for row in existing:
            conn.execute("DELETE FROM deleted_places WHERE rowid = ?",
                         (row["rowid"],))

        conn.execute(
            "INSERT INTO deleted_places (place_id, cid, name, lat, lng,"
            "                            deleted_at)"
            " VALUES (NULL, NULL, ?, ?, ?, COALESCE(?, datetime('now')))",
            (name, lat, lng, deleted_at),
        )
        return True

    existing = _matches(conn, place_id, cid)

    for row in existing:
        place_id = place_id or row["place_id"]
        cid      = cid or row["cid"]
        name     = name or row["name"]
        conn.execute("DELETE FROM deleted_places WHERE rowid = ?",
                     (row["rowid"],))

    conn.execute(
        "INSERT INTO deleted_places (place_id, cid, name, deleted_at)"
        " VALUES (?, ?, ?, COALESCE(?, datetime('now')))",
        (place_id, cid, name, deleted_at),
    )
    return True


def forget(
    conn:     sqlite3.Connection,
    place_id: str | None   = None,
    cid:      str | None   = None,
    name:     str | None   = None,
    lat:      float | None = None,
    lng:      float | None = None,
) -> None:
    """
    Drops a tombstone, because the place is deliberately back

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str | None): The Google place id, or None
        cid (str | None): The legacy cid, or None
        name (str | None): The custom pin's name, when that is how the tombstone is keyed
        lat (float | None): The custom pin's latitude
        lng (float | None): The custom pin's longitude

    Returns:
        None
    """

    rows = (_matches(conn, place_id, cid)
            or _location_matches(conn, name, lat, lng))
    for row in rows:
        conn.execute("DELETE FROM deleted_places WHERE rowid = ?",
                     (row["rowid"],))


def all_tombstones(conn: sqlite3.Connection) -> list:
    """
    Every deletion this library knows about

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of place_id, cid, name, lat, lng and deleted_at
    """

    return [dict(row) for row in conn.execute(
        "SELECT place_id, cid, name, lat, lng, deleted_at"
        "  FROM deleted_places ORDER BY deleted_at"
    )]


def is_deleted(
    conn:     sqlite3.Connection,
    place_id: str | None,
    cid:      str | None   = None,
    name:     str | None   = None,
    lat:      float | None = None,
    lng:      float | None = None,
) -> bool:
    """
    Whether a place has been tombstoned here, by any identity it has

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (str | None): The Google place id, or None
        cid (str | None): The legacy cid, or None
        name (str | None): The custom pin's name, checked with lat/lng only when there is no Google identity to check
        lat (float | None): The custom pin's latitude
        lng (float | None): The custom pin's longitude

    Returns:
        bool: True when a tombstone exists for it
    """

    if place_id or cid:
        return bool(_matches(conn, place_id, cid))
    return bool(_location_matches(conn, name, lat, lng))



# ========================================================================
#   Reconciling
# ========================================================================

def reconcile(conn: sqlite3.Connection) -> int:
    """
    Drops any tombstone the library itself has since overruled

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many tombstones were dropped
    """

    broad = conn.execute(
        "SELECT DISTINCT d.place_id AS stone_place_id, d.cid AS stone_cid,"
        "       p.place_id AS place_place_id, p.cid AS place_cid"
        "  FROM deleted_places d JOIN places p"
        "    ON (d.place_id IS NOT NULL AND p.place_id = d.place_id)"
        "    OR (d.cid IS NOT NULL AND p.cid = d.cid)"
        " WHERE p.created_at > d.deleted_at"
    ).fetchall()
    stale = [
        row for row in broad
        if _identity_agrees(row["stone_place_id"], row["stone_cid"],
                            row["place_place_id"], row["place_cid"])
    ]

    for row in stale:
        forget(conn, row["stone_place_id"], row["stone_cid"])

    dropped = len(stale)
    stones  = conn.execute(
        "SELECT rowid, name, lat, lng, deleted_at FROM deleted_places"
        " WHERE place_id IS NULL AND cid IS NULL AND lat IS NOT NULL"
    ).fetchall()
    if stones:
        pins = conn.execute(
            "SELECT name, lat, lng, created_at FROM places"
            " WHERE place_id IS NULL AND cid IS NULL"
        ).fetchall()
        for stone in stones:
            for pin in pins:
                if ((pin["created_at"] or "") > stone["deleted_at"]
                        and _same_spot(stone["name"], stone["lat"],
                                       stone["lng"], pin["name"],
                                       pin["lat"], pin["lng"])):
                    conn.execute(
                        "DELETE FROM deleted_places WHERE rowid = ?",
                        (stone["rowid"],),
                    )
                    dropped += 1
                    break

    if dropped:
        conn.commit()
    return dropped


def heal(conn: sqlite3.Connection) -> int:
    """
    Brings older, single-key tombstones up to the both-keys rule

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



# ========================================================================
#   Applying Incoming Tombstones
# ========================================================================

def blocks(conn: sqlite3.Connection, place: dict) -> bool:
    """
    Decides whether a tombstone should stop this place being written

    Args:
        conn (sqlite3.Connection): Open database connection
        place (dict): An incoming place from a bundle

    Returns:
        bool: True when the tombstone stands and the place stays out
    """

    place_id, cid = _identity_of(place)

    rows = _matches(conn, place_id, cid)
    if not rows and not place_id and not cid:
        rows = _location_matches(conn, place.get("name"),
                                 place.get("lat"), place.get("lng"))
    if not rows:
        return False

    # A later save overrules the deletion
    newest = max(row["deleted_at"] for row in rows)
    if (place.get("created_at") or "") > newest:
        forget(conn, place_id, cid, name=place.get("name"),
               lat=place.get("lat"), lng=place.get("lng"))
        return False

    return True


def apply(conn: sqlite3.Connection, incoming: list) -> dict:
    """
    Takes on another library's deletions and acts on them

    Args:
        conn (sqlite3.Connection): Open database connection
        incoming (list): Tombstone dicts from another library

    Returns:
        dict: {"filed", "removed", "outranked"} counts, meaning how many tombstones were new here, how many places they removed, and how many were dropped because the place had been saved again since
    """

    from services           import place_maintenance
    from services.importers import cid_from_place_id

    counts = {"filed": 0, "removed": 0, "outranked": 0}

    for stone in incoming or []:
        place_id   = stone.get("place_id")
        cid        = stone.get("cid") or (cid_from_place_id(place_id)
                                          if place_id else None)
        deleted_at = stone.get("deleted_at")
        if not deleted_at:
            continue

        if not place_id and not cid:
            name = stone.get("name")
            lat, lng = stone.get("lat"), stone.get("lng")
            if not name or lat is None or lng is None:
                continue

            pins = [
                r for r in conn.execute(
                    "SELECT id, name, lat, lng, created_at FROM places"
                    " WHERE place_id IS NULL AND cid IS NULL"
                ).fetchall()
                if _same_spot(name, lat, lng, r["name"], r["lat"], r["lng"])
            ]

            if pins and max(r["created_at"] or "" for r in pins) > deleted_at:
                forget(conn, name=name, lat=lat, lng=lng)
                counts["outranked"] += 1
                continue

            if not is_deleted(conn, None, None, name=name, lat=lat, lng=lng):
                counts["filed"] += 1
            record(conn, None, name=name, lat=lat, lng=lng,
                   deleted_at=deleted_at)

            for pin in pins:
                place_maintenance.delete_place(conn, pin["id"], tombstone=False)
                counts["removed"] += 1
            continue

        broad = conn.execute(
            "SELECT id, created_at, place_id, cid FROM places"
            " WHERE (? IS NOT NULL AND place_id = ?)"
            "    OR (? IS NOT NULL AND cid = ?)",
            (place_id, place_id, cid, cid),
        ).fetchall()
        rows = [
            row for row in broad
            if _identity_agrees(place_id, cid, row["place_id"], row["cid"])
        ]

        if not rows:
            candidates = conn.execute(
                "SELECT id, created_at, place_id, cid, maps_url,"
                "       maps_url_override FROM places"
                " WHERE place_id IS NULL OR cid IS NULL"
            ).fetchall()
            rows = []
            for candidate in candidates:
                row_pid, row_cid = _identity_of(dict(candidate))
                if _identity_agrees(place_id, cid, row_pid, row_cid):
                    rows.append(candidate)

        if rows and max(row["created_at"] or "" for row in rows) > deleted_at:
            forget(conn, place_id, cid)
            counts["outranked"] += 1
            continue

        if not is_deleted(conn, place_id, cid):
            counts["filed"] += 1
        record(conn, place_id, cid=cid, name=stone.get("name"),
               deleted_at=deleted_at)

        for row in rows:
            place_maintenance.delete_place(conn, row["id"], tombstone=False)
            counts["removed"] += 1

    conn.commit()
    return counts