# ========================================================================
#   About This File
# ========================================================================

"""
Implements the Quick Add queue: paste a Google Maps link and see the real
place, its name, rating, review count, and address, right away, then pick a
list, jot a note, and tick a tag or two, all on the one screen. Add and
Discard, further down, are what clears a row back out again once you've
filed it.

Distinct from capture() in blueprints/main/routes.py, which writes a
place immediately from a phone's share sheet. This is for the times
you're just pasting a link by hand and want to decide the list, or add
several at once.

The real name, rating, review count, and address are pulled the moment
a link lands (see fetch_preview()), cached on the row so the page never
re-spends the lookup on every reload. It is still a two-request round
trip under the hood (paste, then Add to my library) but reads as one
continuous screen: paste, see the place, fill in the list and tags
right there, done.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import sqlite3

# Third party
import requests

# Local
from services import importers, notes



# ========================================================================
#   Global Variables
# ========================================================================

MANHATTAN_OUTLINE = [
    (40.7010, -74.0195),  # The Battery, south tip
    (40.7195, -74.0155),  # Tribeca
    (40.7350, -74.0110),  # West Village
    (40.7550, -74.0085),  # Hudson Yards
    (40.7720, -73.9940),  # Riverside at W 72nd
    (40.7900, -73.9840),  # W 96th
    (40.8110, -73.9660),  # W 125th
    (40.8350, -73.9530),  # W 155th
    (40.8550, -73.9440),  # W 181st
    (40.8720, -73.9290),  # Inwood, northwest
    (40.8785, -73.9210),  # North tip at Spuyten Duyvil
    (40.8700, -73.9110),  # Inwood, east side
    (40.8480, -73.9250),  # Highbridge
    (40.8250, -73.9330),  # Harlem River at 145th
    (40.8010, -73.9310),  # E 125th
    (40.7880, -73.9370),  # E 106th
    (40.7760, -73.9430),  # E 96th
    (40.7610, -73.9580),  # E 59th
    (40.7460, -73.9690),  # E 34th
    (40.7340, -73.9720),  # E 14th
    (40.7130, -73.9730),  # Corlears Hook
    (40.7060, -73.9960),  # South Street
]

ROOSEVELT_ISLAND = [
    (40.7486, -73.9596),  # Southern tip, Four Freedoms Park
    (40.7530, -73.9580),
    (40.7580, -73.9548),  # West shore, facing Midtown
    (40.7640, -73.9504),
    (40.7692, -73.9462),
    (40.7722, -73.9420),  # Northern tip, Lighthouse Park
    (40.7706, -73.9402),
    (40.7658, -73.9446),  # East shore, facing Queens
    (40.7598, -73.9494),
    (40.7538, -73.9536),
    (40.7492, -73.9568),
]

RANDALLS_AND_WARDS = [
    (40.7845, -73.9330),  # Wards Island, southwest
    (40.7900, -73.9350),
    (40.7960, -73.9310),  # Randalls Island, west
    (40.8000, -73.9250),  # North, along the Bronx Kill
    (40.8005, -73.9165),
    (40.7950, -73.9120),  # East, facing Queens across Hell Gate
    (40.7900, -73.9155),
    (40.7860, -73.9230),
    (40.7830, -73.9290),
]

GOVERNORS_ISLAND = [
    (40.6870, -74.0195),
    (40.6900, -74.0200),
    (40.6938, -74.0165),
    (40.6930, -74.0120),
    (40.6885, -74.0130),
    (40.6865, -74.0165),
]

LIBERTY_ISLAND = [
    (40.6875, -74.0465),
    (40.6905, -74.0460),
    (40.6908, -74.0425),
    (40.6878, -74.0428),
]

ELLIS_ISLAND = [
    (40.6975, -74.0420),
    (40.7010, -74.0415),
    (40.7012, -74.0370),
    (40.6978, -74.0375),
]

MARBLE_HILL = [
    (40.8735, -73.9130),
    (40.8775, -73.9145),
    (40.8805, -73.9095),
    (40.8790, -73.9045),
    (40.8748, -73.9060),
]

MANHATTAN_PARTS = (
    MANHATTAN_OUTLINE, ROOSEVELT_ISLAND, RANDALLS_AND_WARDS,
    GOVERNORS_ISLAND, LIBERTY_ISLAND, ELLIS_ISLAND, MARBLE_HILL,
)



# ========================================================================
#   List Hints
# ========================================================================

def pack_list_hints(hints: str | list) -> str | None:
    """
    Normalizes one or several typed list names into a single column

    Args:
        hints (str | list): One name, several names, or None

    Returns:
        str | None: The names joined by newlines, or None when there are none
    """

    if hints is None:
        hints = []
    elif isinstance(hints, str):
        hints = hints.split("\n")

    cleaned = []
    seen    = set()
    for hint in hints:
        name = (hint or "").strip()
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            cleaned.append(name)

    return "\n".join(cleaned) or None


def unpack_list_hints(packed: str | None) -> list:
    """
    Reads pack_list_hints() back into a plain list of names

    Args:
        packed (str | None): The stored list_hint value, or None

    Returns:
        list: The names, in the order they were typed
    """

    return [n.strip() for n in (packed or "").split("\n") if n.strip()]



# ========================================================================
#   Saving to the Queue
# ========================================================================

def log_save(
    conn:          sqlite3.Connection,
    maps_url:      str,
    list_hint:     str | list  = None,
    note:          str | None  = None,
    resolved_name: str | None  = None,
    preview:       dict | None = None,
) -> int:
    """
    Records one pasted Google Maps link as pending

    Args:
        conn (sqlite3.Connection): Open database connection
        maps_url (str): The pasted Google Maps URL
        list_hint (str | list): The list name (or names) typed alongside it, if any, several stored one per line, newline-separated since a list name comes from a single-line input and can never contain one itself
        note (str | None): An optional note
        resolved_name (str | None): The place's name, when the caller already knows it (e.g. the chatbot's "Send to Quick Add"), which skips guessing a name from the link; ignored when `preview` carries its own name
        preview (dict | None): fetch_preview()'s result, when the caller has already run it (the ordinary paste-a-link route always has; log_already_added() below never does), cached as-is so the Waiting screen can show the real name, rating, review count, and address without a second lookup on every reload

    Returns:
        int: The new quick_saves row id
    """

    preview_name = ((preview or {}).get("name") or "").strip()
    name         = (preview_name or (resolved_name or "").strip()
                   or importers.parse_maps_url(maps_url)["name"])

    cursor = conn.execute(
        "INSERT INTO quick_saves (maps_url, list_hint, note, resolved_name,"
        "                         preview_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (maps_url.strip(), pack_list_hints(list_hint),
         (note or "").strip() or None, name,
         json.dumps(preview) if preview else None),
    )
    conn.commit()

    return cursor.lastrowid


def log_already_added(
    conn:          sqlite3.Connection,
    maps_url:      str,
    place_id:      int,
    resolved_name: str,
    list_hint:     str | None = None,
    note:          str | None = None,
) -> int:
    """
    Queues a reminder for a place already in the library that still needs saving on Google Maps

    Args:
        conn (sqlite3.Connection): Open database connection
        maps_url (str): A Google Maps link for the place
        place_id (int): The places.id this reminder is already linked to
        resolved_name (str): The place's name, already known, so never worth a guess here
        list_hint (str | None): The list it was filed under, for display only
        note (str | None): The note carried over from the add, if any

    Returns:
        int: The new quick_saves row id
    """

    cursor = conn.execute(
        "INSERT INTO quick_saves (maps_url, list_hint, note, resolved_name, added_place_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (maps_url.strip(), (list_hint or "").strip() or None,
         (note or "").strip() or None, (resolved_name or "").strip() or None, place_id),
    )
    conn.commit()

    return cursor.lastrowid



# ========================================================================
#   Previews
# ========================================================================

def fetch_preview(maps_url: str, api_key: str, session: requests.Session | None = None) -> dict:
    """
    Looks up a pasted link's real name, rating, review count, and business facts at paste time

    Args:
        maps_url (str): The pasted Google Maps URL
        api_key (str): Google Maps API key, or falsy to stop after the free step
        session (requests.Session | None): Reused connection, or None to make one

    Returns:
        dict: {"status", "name", "place_id", "lat", "lng", "rating", "rating_count", "address", "primary_type_label", "phone", "price_level", "opening_hours", ...every other resolver.parse_place_fields() key}, where status is one of "ok", "no_link" (nothing in the pasted text at all), "no_key", "not_found", "rate_limited", or "error"
    """

    from services import google_places, place_maintenance

    parsed, resolved_url = place_maintenance.resolve_maps_url(maps_url)

    preview = {
        "status":       "no_link",
        "name":         parsed["name"],
        "place_id":     parsed["place_id"],
        "lat":          parsed["lat"],
        "lng":          parsed["lng"],
        "resolved_url": resolved_url,
    }

    if (parsed["place_id"] is None and parsed["cid"] is None
            and parsed["lat"] is None and not parsed["name"]):
        return preview

    if not api_key:
        preview["status"] = "no_key"
        return preview

    if session is None:
        import requests

        session = requests.Session()

    result   = None
    final_id = parsed["place_id"]

    if parsed["place_id"]:
        result, final_id = google_places.fetch_richest_details(
            session, api_key, parsed["place_id"],
            name=parsed["name"], lat=parsed["lat"], lng=parsed["lng"],
        )

    if (not result or result.get("status") != "ok") and parsed["name"]:
        result   = google_places.lookup(session, api_key, parsed["name"])
        final_id = (result or {}).get("place_id") or final_id

    if not result:
        preview["status"] = "not_found"
        return preview

    if result.get("status") != "ok":
        preview["status"] = result.get("status") or "error"
        return preview

    preview.update(result)
    preview["status"]   = "ok"
    preview["place_id"] = final_id
    preview["name"]     = result.get("name") or parsed["name"]
    preview["lat"]      = result.get("lat") if result.get("lat") is not None else parsed["lat"]
    preview["lng"]      = result.get("lng") if result.get("lng") is not None else parsed["lng"]

    return preview


def parse_preview(row: dict) -> dict | None:
    """
    Reads a quick_saves row's cached preview_json back into a place-like dict

    Args:
        row (dict): A quick_saves row

    Returns:
        dict | None: fetch_preview()'s own shape, with details_fetched_at stamped so |google_details reads it the way it would an already-enriched place, or None when nothing was ever cached (an older row, or a lookup that never ran) or the cached lookup did not come back "ok"
    """

    raw = row.get("preview_json")
    if not raw:
        return None

    try:
        preview = json.loads(raw)
    except (TypeError, ValueError):
        return None

    if preview.get("status") != "ok":
        return None

    preview["details_fetched_at"] = "preview"

    return preview


def preview_from_place(place_row: dict) -> dict | None:
    """
    Hands a real places row back as-is for the still-needs-saving-on-Google-Maps cards

    Args:
        place_row (dict): A places row

    Returns:
        dict | None: place_row itself, or None when Google has never actually answered for this place (no details_fetched_at means rating/address/etc. are still blank, and there is nothing worth rendering)
    """

    return place_row if place_row.get("details_fetched_at") else None



# ========================================================================
#   The Pending Queue
# ========================================================================

def pending_count(conn: sqlite3.Connection) -> int:
    """
    Counts saves still waiting, for the header badge

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many are pending
    """

    return conn.execute(
        "SELECT COUNT(*) FROM quick_saves WHERE status = 'pending'"
    ).fetchone()[0]


def pending_saves(conn: sqlite3.Connection) -> list:
    """
    Returns every save still waiting to be added, newest first

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: quick_saves rows
    """

    rows = conn.execute(
        "SELECT * FROM quick_saves WHERE status = 'pending' ORDER BY created_at DESC"
    ).fetchall()
    return [dict(row) for row in rows]



# ========================================================================
#   Location Hints
# ========================================================================

def _inside_outline(lat: float, lng: float, outline: list) -> bool:
    """
    Reports whether a coordinate falls inside a polygon, by ray casting

    Args:
        lat (float): Latitude of the point
        lng (float): Longitude of the point
        outline (list): (lat, lng) tuples, in order around the shape

    Returns:
        bool: True when the point is inside
    """

    inside   = False
    previous = len(outline) - 1

    for current in range(len(outline)):
        lat_a, lng_a = outline[current]
        lat_b, lng_b = outline[previous]

        if (lat_a > lat) != (lat_b > lat):
            crossing = lng_a + (lat - lat_a) * (lng_b - lng_a) / (lat_b - lat_a)
            if lng < crossing:
                inside = not inside

        previous = current

    return inside


def pending_location(maps_url: str) -> tuple | None:
    """
    Finds the free coordinate a not-yet-added Quick Add link carries, if any

    Args:
        maps_url (str): The pasted Google Maps link

    Returns:
        tuple | None: (lat, lng), either of which may be None when nothing could be found for free
    """

    from services import place_maintenance

    parsed, _ = place_maintenance.resolve_maps_url(maps_url)
    return parsed["lat"], parsed["lng"]


def location_hint(lat: float | None, lng: float | None) -> dict | None:
    """
    Builds a small, free stand-in for a street address on the Quick Add screen

    Args:
        lat (float | None): Latitude, or None when nothing is known yet
        lng (float | None): Longitude, or None when nothing is known yet

    Returns:
        dict | None: {"lat", "lng", "in_manhattan"}, or None when there is no coordinate to show anything from
    """

    if lat is None or lng is None:
        return None

    return {
        "lat": lat, "lng": lng,
        "in_manhattan": any(
            _inside_outline(lat, lng, part) for part in MANHATTAN_PARTS
        ),
    }



# ========================================================================
#   Enriching a Saved Place
# ========================================================================

def enrich_added_place(
    conn:     sqlite3.Connection,
    place_id: int,
    maps_url: str,
    api_key:  str | None              = None,
    session:  requests.Session | None = None,
) -> dict:
    """
    Fills in everything Google knows about a place the moment it is added

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id, freshly written
        maps_url (str): The resolved Google Maps link for the place
        api_key (str | None): Google Maps API key, or None to stop after the free step, since a clone with no key configured still gets its pin, just none of Google's own facts
        session (requests.Session | None): Reused connection, or None to make one

    Returns:
        dict: {"pinned": bool, "details": str, "duplicate_of": str|None} where details is one of "saved", "not_found", "no_key", "no_match", or an error status, and duplicate_of names the place already holding this Google id, when there is one
    """

    from services import google_places, place_maintenance, place_review, resolver

    row = conn.execute(
        "SELECT name, place_id, lat, lng FROM places WHERE id = ?", (place_id,)
    ).fetchone()

    if not row:
        return {"pinned": False, "details": "no_match", "duplicate_of": None}

    # A pin from the link, or one already there
    pinned = place_maintenance.adopt_pin_from_maps_url(conn, place_id, maps_url)
    if not pinned and row["lat"] is not None:
        place_review.accept(conn, place_id)
        pinned = True

    if not api_key:
        return {"pinned": pinned, "details": "no_key", "duplicate_of": None}

    if session is None:
        import requests

        session = requests.Session()

    google_id = row["place_id"]
    result    = None
    final_id  = google_id

    if google_id:
        result, final_id = google_places.fetch_richest_details(
            session, api_key, google_id,
            name=row["name"], lat=row["lat"], lng=row["lng"],
        )
        if (not result or result.get("status") != "ok") and row["name"]:
            result   = google_places.lookup(session, api_key, row["name"])
            final_id = google_id
    elif row["name"]:
        result = google_places.lookup(session, api_key, row["name"])

    if not result:
        return {"pinned": pinned, "details": "no_match", "duplicate_of": None}

    if result.get("status") != "ok":
        return {"pinned": pinned, "details": result.get("status") or "error",
                "duplicate_of": None}

    resolver.save_place_details(conn, place_id, result)

    if result.get("name"):
        conn.execute(
            "UPDATE places SET resolved_name = COALESCE(resolved_name, ?)"
            " WHERE id = ?",
            (result["name"], place_id),
        )

    duplicate_of = None

    if google_id and final_id and final_id != google_id:
        clash = conn.execute(
            "SELECT name FROM places WHERE place_id = ? AND id != ?",
            (final_id, place_id),
        ).fetchone()
        if clash:
            duplicate_of = clash["name"]
        else:
            conn.execute(
                "UPDATE places SET place_id = ? WHERE id = ?",
                (final_id, place_id),
            )

    if not google_id and result.get("place_id"):
        clash = conn.execute(
            "SELECT name FROM places WHERE place_id = ? AND id != ?",
            (result["place_id"], place_id),
        ).fetchone()

        if clash:
            duplicate_of = clash["name"]
        else:
            conn.execute(
                "UPDATE places SET place_id = COALESCE(place_id, ?) WHERE id = ?",
                (result["place_id"], place_id),
            )

    if not pinned and result.get("lat") is not None:
        conn.execute(
            "UPDATE places SET lat = COALESCE(lat, ?), lng = COALESCE(lng, ?)"
            " WHERE id = ?",
            (result["lat"], result["lng"], place_id),
        )
        pinned = True

    conn.commit()

    if pinned:
        place_review.accept(conn, place_id)

    return {"pinned": pinned, "details": "saved", "duplicate_of": duplicate_of}



# ========================================================================
#   Resolving the Queue
# ========================================================================

def discard(conn: sqlite3.Connection, save_id: int) -> None:
    """
    Drops a pending save without adding it, whether a mis-paste or a place you decided against

    Args:
        conn (sqlite3.Connection): Open database connection
        save_id (int): The quick_saves row id

    Returns:
        None
    """

    conn.execute(
        "DELETE FROM quick_saves WHERE id = ? AND status = 'pending'", (save_id,)
    )
    conn.commit()


def existing_match(conn: sqlite3.Connection, row: dict) -> dict | None:
    """
    Finds the library place a pending save's link points at, if you already have it

    Args:
        conn (sqlite3.Connection): Open database connection
        row (dict): A pending quick_saves row

    Returns:
        dict | None: {"id", "slug", "name", "note", "list_names"} for the place already saved, or None when the link looks new
    """

    from services import place_maintenance

    parsed, resolved_url = place_maintenance.resolve_maps_url(row["maps_url"])
    cached               = parse_preview(dict(row))

    record = importers.build_record(
        name     = parsed["name"] or row.get("resolved_name") or "Untitled place",
        maps_url = resolved_url,
        lat      = parsed["lat"] if parsed["lat"] is not None else (cached or {}).get("lat"),
        lng      = parsed["lng"] if parsed["lng"] is not None else (cached or {}).get("lng"),
    )

    place_id = importers.find_existing_place(conn, record)
    if not place_id:
        return None

    place = conn.execute(
        "SELECT id, slug, name, note FROM places WHERE id = ?", (place_id,)
    ).fetchone()
    if not place:
        return None

    list_names = [r["name"] for r in conn.execute(
        "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        " WHERE pl.place_id = ? AND l.archived = 0 ORDER BY l.name COLLATE NOCASE",
        (place_id,),
    )]

    return dict(place, list_names=list_names)


def add(
    conn:      sqlite3.Connection,
    save_id:   int,
    list_ids:  list,
    note:      str | None = None,
    api_key:   str | None = None,
    edited_id: int | None = None,
) -> dict:
    """
    Resolves a pending save and writes it into the library

    Args:
        conn (sqlite3.Connection): Open database connection
        save_id (int): The quick_saves row id
        list_ids (list): The lists to file the place under, in the order they were named, same as one imported from two Google lists (a sledding hill is both "NYC Sledding" and "NYC for Kids"); a bare int is accepted as a list of one
        note (str | None): A note to attach, the one typed at Add time winning over the one typed at capture, when both exist. When the place turns out to be one you already had, this joins the note already there rather than replacing or dropping it (see services/notes.py)
        api_key (str | None): Google Maps API key, passed to enrich_added_place() so a place arrives with its address, rating, hours, and pin already filled in; None still adds the place, just without Google's own facts
        edited_id (int | None): The place the card showed as already saved, whose current note it offered for editing; when it matches, the submitted note replaces the old one as written

    Returns:
        dict: {"status": "ok", "place_id": int, "already_had_it": str|None, "note_merged": bool} where already_had_it names the place when the link turned out to match one the library already held, note_merged says whether a note typed just now was actually joined to one already there, or {"status": "error", "detail": "..."}
    """

    from services import place_maintenance

    row = conn.execute(
        "SELECT * FROM quick_saves WHERE id = ? AND status = 'pending'", (save_id,)
    ).fetchone()

    if not row:
        return {"status": "error", "detail": "That save is gone or already added"}

    parsed, resolved_url = place_maintenance.resolve_maps_url(row["maps_url"])

    # Fall back to the cached preview's pin
    cached     = parse_preview(dict(row))
    cached_lat = cached.get("lat") if cached else None
    cached_lng = cached.get("lng") if cached else None

    resolved_name = parsed["name"] or row["resolved_name"]
    if (parsed["place_id"] is None and parsed["cid"] is None
            and parsed["lat"] is None and cached_lat is None and not resolved_name):
        return {
            "status": "error",
            "detail": "Could not find a place, a coordinate, or an id in that link",
        }

    final_note = (note or row["note"] or "").strip() or ""

    record = importers.build_record(
        name     = resolved_name or "Untitled place",
        note     = final_note,
        maps_url = resolved_url,
        lat      = parsed["lat"] if parsed["lat"] is not None else cached_lat,
        lng      = parsed["lng"] if parsed["lng"] is not None else cached_lng,
    )

    if isinstance(list_ids, int):
        list_ids = [list_ids]
    list_ids = list(dict.fromkeys(list_ids))

    if not list_ids:
        return {"status": "error", "detail": "Name a list first"}

    already_had_it = importers.find_existing_place(conn, record)

    prior_note = None
    if already_had_it:
        prior = conn.execute(
            "SELECT note FROM places WHERE id = ?", (already_had_it,)
        ).fetchone()
        prior_note = prior["note"] if prior else None

    importers.write_records(conn, [record], list_ids[0])
    place_id = importers.find_existing_place(conn, record)

    if not place_id:
        return {"status": "error", "detail": "Could not save this place"}

    for extra_list_id in list_ids[1:]:
        conn.execute(
            "INSERT OR IGNORE INTO place_lists (place_id, list_id) VALUES (?, ?)",
            (place_id, extra_list_id),
        )

    conn.execute(
        "UPDATE quick_saves SET status = 'added', added_place_id = ?,"
        "                       added_at = datetime('now') WHERE id = ?",
        (place_id, save_id),
    )
    conn.commit()

    if already_had_it:
        note_merged = False
        if edited_id == place_id:
            notes.save(conn, place_id, note or "")
        else:
            # Joins the note instead of dropping it
            merged_text, note_merged = notes.merge(prior_note, final_note)
            if note_merged:
                notes.save(conn, place_id, merged_text)

        refreshed = place_maintenance.refresh_from_maps_url(
            conn, place_id, resolved_url, api_key=api_key
        )
        name = conn.execute(
            "SELECT name FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        return {
            "status": "ok", "place_id": place_id, "enriched": refreshed,
            "already_had_it": name["name"] if name else None,
            "note_merged":    note_merged,
        }

    enriched = enrich_added_place(conn, place_id, resolved_url, api_key=api_key)

    return {"status": "ok", "place_id": place_id, "enriched": enriched,
            "already_had_it": None, "note_merged": False}