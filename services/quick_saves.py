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

2026-09-08: this used to be a two-stage queue on purpose: log the link
for free, decide everything else later, and only ever spend a Google
lookup on a save that survives to Add time. In practice that meant a
freshly pasted link sat under an "Untitled" placeholder that told you to
open the link to see what it was (a short share link carries no name in
its own text) until you came
back, filled in a second form, and only THEN found out what you'd
actually saved. The fix is to pull the real name, rating, review count,
and address the moment the link lands (see fetch_preview()), cached on
the row so the page never re-spends the lookup on every reload. It is
still a two-request round trip under the hood (paste, then Add to my
library) but reads as one continuous screen: paste, see the place, fill
in the list and tags right there, done.
"""

import json

from services import importers


def pack_list_hints(hints):
    """
    Normalizes one or several typed list names into a single column

    A save can name more than one list at capture time (a sledding hill
    is both "NYC Sledding" and "NYC for Kids"), so quick_saves.list_hint
    holds them one per line. A newline is the safe separator: these come
    from single-line inputs, so a name can never contain one, where a
    comma genuinely could.

    Args:
        hints (str|list): One name, several names, or None

    Returns:
        str: The names joined by newlines, or None when there are none
    """
    if hints is None:
        hints = []
    elif isinstance(hints, str):
        hints = hints.split("\n")

    cleaned = []
    seen = set()
    for hint in hints:
        name = (hint or "").strip()
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            cleaned.append(name)

    return "\n".join(cleaned) or None


def unpack_list_hints(packed):
    """
    Reads pack_list_hints() back into a plain list of names

    Args:
        packed (str): The stored list_hint value, or None

    Returns:
        list: The names, in the order they were typed
    """
    return [n.strip() for n in (packed or "").split("\n") if n.strip()]


def log_save(conn, maps_url, list_hint=None, note=None, resolved_name=None,
            preview=None):
    """
    Records one pasted Google Maps link as pending

    Args:
        conn (sqlite3.Connection): Open database connection
        maps_url (str): The pasted Google Maps URL
        list_hint (str|list): The list name (or names) typed alongside
            it, if any. Several are stored one per line. A list name
            comes from a single-line input, so a newline is the one
            character it can never contain, which makes it a safer
            separator here than a comma.
        note (str): An optional note
        resolved_name (str): The place's name, when the caller already
            knows it (e.g. the chatbot's "Send to Quick Add", which is
            queuing a result it already has a name for), which skips
            guessing a name entirely rather than round-tripping one back
            out of the very link that was just built from it. Ignored
            when `preview` carries its own name (a real lookup beats
            anything the caller already had).
        preview (dict): fetch_preview()'s result, when the caller has
            already run it (the ordinary paste-a-link route always has;
            log_already_added() below never does). Cached as-is so the
            Waiting screen can show the real name, rating, review count,
            and address without spending a second lookup on every
            reload. None leaves the row with only a name guess, same as
            before fetch_preview() existed.

    Returns:
        int: The new quick_saves row id
    """
    preview_name = ((preview or {}).get("name") or "").strip()
    name = (preview_name or (resolved_name or "").strip()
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


def fetch_preview(maps_url, api_key, session=None):
    """
    Looks up a pasted link's real name, rating, review count, and business facts at paste time

    Runs the moment the link is pasted rather than deferred to Add time.

    Two steps, mirroring enrich_added_place()'s own shape:

      1. Free. resolve_maps_url() follows a short share link's redirect
         (a plain web request, not a paid lookup) and reads whatever a
         desktop /maps/place/ link's own text carries, often the real
         name already, for a link copied from the address bar.
      2. One real Places lookup, when a key is configured. A link
         carrying Google's own place id is asked about directly
         (fetch_richest_details, the same richness-upgrading call
         enrich_added_place trusts, so an empty-shell geocode still
         upgrades to the real listing here too); a link with only a
         name falls back to a text search.

    This is a preview, not a write, so nothing lands on a places row here
    (there isn't one yet). The authoritative save still runs through
    enrich_added_place() at Add time, which is what a place's own page
    ultimately shows; this only has to be good enough to look at before
    deciding to add it.

    Args:
        maps_url (str): The pasted Google Maps URL
        api_key (str): Google Maps API key, or falsy to stop after the
            free step
        session (requests.Session): Reused connection, or None to make one

    Returns:
        dict: {"status", "name", "place_id", "lat", "lng", "rating",
            "rating_count", "address", "primary_type_label", "phone",
            "price_level", "opening_hours", ...every other
            resolver.parse_place_fields() key}, where status is one of
            "ok", "no_link" (nothing in the pasted text at all),
            "no_key", "not_found", "rate_limited", or "error"
    """
    from services import resolver

    parsed, resolved_url = resolver.resolve_maps_url(maps_url)

    preview = {
        "status": "no_link",
        "name": parsed["name"],
        "place_id": parsed["place_id"],
        "lat": parsed["lat"],
        "lng": parsed["lng"],
        "resolved_url": resolved_url,
    }

    # A name alone is still enough to carry on: the text-search fallback
    # a few lines down (resolver.lookup) runs on parsed["name"] with no
    # need for a place id, cid, or coordinates. Requiring one of those
    # here used to stop that fallback from ever being tried, so a link
    # trimmed down to just /maps/place/Some+Name/ (common from a mobile
    # share sheet or a pasted chat message) came back "no_link" without
    # Google ever being asked, even though the name was right there.
    if (parsed["place_id"] is None and parsed["cid"] is None
            and parsed["lat"] is None and not parsed["name"]):
        return preview

    if not api_key:
        preview["status"] = "no_key"
        return preview

    if session is None:
        import requests

        session = requests.Session()

    result = None
    final_id = parsed["place_id"]

    if parsed["place_id"]:
        result, final_id = resolver.fetch_richest_details(
            session, api_key, parsed["place_id"],
            name=parsed["name"], lat=parsed["lat"], lng=parsed["lng"],
        )

    if (not result or result.get("status") != "ok") and parsed["name"]:
        result = resolver.lookup(session, api_key, parsed["name"])
        final_id = (result or {}).get("place_id") or final_id

    if not result:
        preview["status"] = "not_found"
        return preview

    if result.get("status") != "ok":
        preview["status"] = result.get("status") or "error"
        return preview

    # The result wins over the free parse for everything it actually
    # answered; fetch_place_details's own response (unlike lookup()'s)
    # carries no place id or location at all, so those two keep the
    # free parse's answer whenever the lookup left them blank. See
    # resolver.DETAILS_FIELD_MASK
    preview.update(result)
    preview["status"] = "ok"
    preview["place_id"] = final_id
    preview["name"] = result.get("name") or parsed["name"]
    preview["lat"] = result.get("lat") if result.get("lat") is not None else parsed["lat"]
    preview["lng"] = result.get("lng") if result.get("lng") is not None else parsed["lng"]

    return preview


def parse_preview(row):
    """
    Reads a quick_saves row's cached preview_json back into a place-like dict

    The dict is one the app's existing |google_details template filter already
    knows how to render (see services/google_details.display_fields),
    the same rating stars, type chip, price chip, hours, and phone/
    website block a real listing page shows, reused rather than
    reinvented for a place that doesn't have a places row yet.

    Args:
        row (dict): A quick_saves row

    Returns:
        dict: fetch_preview()'s own shape, with details_fetched_at
            stamped so |google_details reads it the way it would an
            already-enriched place, or None when nothing was ever
            cached (an older row from before this existed, or a lookup
            that never ran) or the cached lookup did not come back "ok"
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

    # A truthy stand-in for the real column. |google_details gates its
    # amenities list and its "priced vs. Google never said" distinction
    # on this, and Google WAS asked, right when this was pasted
    preview["details_fetched_at"] = "preview"

    return preview


def preview_from_place(place_row):
    """
    Hands a real places row back as-is for the still-needs-saving-on-Google-Maps cards

    These already have a real place (the
    chatbot's own Add flow wrote it, Google details and all), so there
    is nothing to look up and nothing to cache. A places row already
    carries every field |google_details reads, so parse_preview()'s
    reshaping has nothing to do here; this only decides whether there
    is anything worth showing at all.

    Args:
        place_row (dict): A places row

    Returns:
        dict: place_row itself, or None when Google has never actually
            answered for this place (no details_fetched_at means
            rating/address/etc. are still blank, and there is nothing
            worth rendering)
    """
    return place_row if place_row.get("details_fetched_at") else None


def log_already_added(conn, maps_url, place_id, resolved_name, list_hint=None, note=None):
    """
    Queues a reminder for a place already in the library that still needs saving on Google Maps

    Saving it on Google Maps is the one manual step nothing here can do.

    A row from here still carries status 'pending'. It belongs in the
    same "Waiting" list as an ordinary paste, it just doesn't need the
    Add flow (this place already has a list and a place row). The
    template tells the two apart by added_place_id being set, and shows
    "Open in Google Maps" + "Mark saved on Maps" instead of the picker.
    Dismissing it reuses discard() unchanged, since it only ever deletes the
    row, and that's exactly right here whether "done" means "I added it"
    or "I saved it on Maps."

    Args:
        conn (sqlite3.Connection): Open database connection
        maps_url (str): A Google Maps link for the place
        place_id (int): The places.id this reminder is already linked to
        resolved_name (str): The place's name, already known, so never
            worth a guess here
        list_hint (str): The list it was filed under, for display only
        note (str): The note carried over from the add, if any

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


def pending_count(conn):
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


def pending_saves(conn):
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


# Manhattan's own outline, for the free "is this Manhattan" hint on the
# Quick Add screen (see location_hint() below).
#
# This was a rectangle until it called Astoria Park "roughly Manhattan".
# No rectangle can describe this island: it runs diagonally, so a box
# wide enough to hold Inwood in the northwest and the Battery in the
# south also swallows Long Island City, Williamsburg, and the South
# Bronx. A simplified outline is only about twenty points and answers
# correctly instead.
#
# Points run clockwise from the Battery, up the Hudson shore and back
# down the Harlem and East River shore. Simplified, so it cuts corners
# at piers and inlets by a block or so, which is close enough for a hint drawn
# from a map pin's own coordinates. Roosevelt Island reads as outside:
# it is legally Manhattan borough but its own island in the East River,
# and following the shoreline is the more useful answer here.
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

# The rest of the borough. Manhattan is a county, not just the one
# island, and the pieces below are all legally part of it, so a save on
# any of them belongs in Manhattan rather than being read as whichever
# borough happens to be across the water.
#
# Roosevelt Island is the one that prompted this: it sits in the East
# River between Manhattan and Queens, so following the big island's
# shoreline alone put it "outside Manhattan". Wards Island has the same
# problem and is already in the library (the Wards Island Bridge). Each
# outline is deliberately tight, since the near shore of Queens or the
# Bronx is only a few hundred metres away and a generous box here would
# recreate the exact error the rectangle used to make.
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

# The one piece that is not an island. Marble Hill sits north of the
# Harlem River, physically attached to the Bronx since the ship canal
# was cut, but it stayed in Manhattan. Drawn tightly, because Bronx
# Kingsbridge begins immediately east and north of it.
MARBLE_HILL = [
    (40.8735, -73.9130),
    (40.8775, -73.9145),
    (40.8805, -73.9095),
    (40.8790, -73.9045),
    (40.8748, -73.9060),
]

# Every part of the borough, biggest first so the common answer is found
# on the first test
MANHATTAN_PARTS = (
    MANHATTAN_OUTLINE, ROOSEVELT_ISLAND, RANDALLS_AND_WARDS,
    GOVERNORS_ISLAND, LIBERTY_ISLAND, ELLIS_ISLAND, MARBLE_HILL,
)


def _inside_outline(lat, lng, outline):
    """
    Reports whether a coordinate falls inside a polygon, by ray casting

    Counts how often a ray running west from the point crosses an edge.
    An odd number of crossings means the point is inside. Small enough
    to carry here rather than take on a geometry dependency for one
    hint on one screen.

    Args:
        lat (float): Latitude of the point
        lng (float): Longitude of the point
        outline (list): (lat, lng) tuples, in order around the shape

    Returns:
        bool: True when the point is inside
    """
    inside = False
    previous = len(outline) - 1

    for current in range(len(outline)):
        lat_a, lng_a = outline[current]
        lat_b, lng_b = outline[previous]

        # Only edges that straddle this latitude can be crossed by a
        # ray running due west from the point
        if (lat_a > lat) != (lat_b > lat):
            crossing = lng_a + (lat - lat_a) * (lng_b - lng_a) / (lat_b - lat_a)
            if lng < crossing:
                inside = not inside

        previous = current

    return inside


def pending_location(maps_url):
    """
    Finds the free coordinate a not-yet-added Quick Add link carries, if any

    A "Waiting" row has no place row yet, and looking one up through
    Google costs a real API call, exactly what this queue is built to
    avoid spending on a link you might still discard (see log_save's own
    docstring). This only ever follows a short link's redirect (a plain
    web request, not a paid lookup) and reads whatever coordinates the
    link (resolved or not) happens to carry in its own text.

    Args:
        maps_url (str): The pasted Google Maps link

    Returns:
        tuple: (lat, lng), either of which may be None when nothing
            could be found for free
    """
    from services import resolver

    parsed, _ = resolver.resolve_maps_url(maps_url)
    return parsed["lat"], parsed["lng"]


def location_hint(lat, lng):
    """
    Builds a small, free stand-in for a street address on the Quick Add screen

    Just enough to tell Manhattan from everywhere else by a
    coordinate, without ever paying for a Google lookup on a place that
    might not even get added. Tested against the borough's own outlines
    (MANHATTAN_PARTS above), so a Queens or Bronx pin a block across the
    river answers correctly rather than landing in a wide box, and a
    save on Roosevelt or Wards Island answers Manhattan, which is the
    borough it is actually in.

    Args:
        lat (float): Latitude, or None when nothing is known yet
        lng (float): Longitude, or None when nothing is known yet

    Returns:
        dict: {"lat", "lng", "in_manhattan"}, or None when there is no
            coordinate to show anything from
    """
    if lat is None or lng is None:
        return None

    return {
        "lat": lat, "lng": lng,
        "in_manhattan": any(
            _inside_outline(lat, lng, part) for part in MANHATTAN_PARTS
        ),
    }


def enrich_added_place(conn, place_id, maps_url, api_key=None, session=None):
    """
    Fills in everything Google knows about a place the moment it is added

    Quick Add used to write the name, the link, and whatever coordinates
    the link's own text carried, then stop, leaving the address,
    rating, hours, type, and every amenity blank until some later
    backfill run caught up. Worse, the place was never marked as having
    a confirmed pin, so a listing added from a link you pasted yourself
    read "no confirmed location yet" and went into the No Pin queue for
    an approval pass on something that was never uncertain. The
    chatbot's own add flow already avoided both by fetching details and
    calling resolver.accept() on the spot, since adding a place should
    add its pin, not a follow-up chore; this is the same treatment for
    a pasted link.

    Two steps, and the first is free. Adopting the pin costs nothing,
    since a link you pasted IS the answer to where the place is, which is what
    adopt_pin_from_maps_url() exists for. Only the details fetch spends
    a call, and only for a place that has just been committed to the
    library rather than one still sitting in the queue, which is the
    spend log_save() and pending_location() are careful to avoid.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id, freshly written
        maps_url (str): The resolved Google Maps link for the place
        api_key (str): Google Maps API key, or None to stop after the
            free step, since a clone with no key configured still gets its
            pin, just none of Google's own facts
        session (requests.Session): Reused connection, or None to make one

    Returns:
        dict: {"pinned": bool, "details": str, "duplicate_of": str|None}
            where details is one of "saved", "not_found", "no_key",
            "no_match", or an error status, and duplicate_of names the
            place already holding this Google id, when there is one
    """
    from services import resolver

    # Free: the link's own coordinates become the confirmed pin
    pinned = resolver.adopt_pin_from_maps_url(conn, place_id, maps_url)

    if not api_key:
        return {"pinned": pinned, "details": "no_key", "duplicate_of": None}

    row = conn.execute(
        "SELECT name, place_id, lat, lng FROM places WHERE id = ?", (place_id,)
    ).fetchone()

    if not row:
        return {"pinned": pinned, "details": "no_match", "duplicate_of": None}

    if session is None:
        import requests

        session = requests.Session()

    google_id = row["place_id"]
    result = None
    final_id = google_id

    # A link carrying Google's own place id can be asked about directly.
    # That is now nearly every link: a desktop /maps/place/ URL's hex
    # ftid pair converts to the real place id at parse time (see
    # importers.place_id_from_ftid), so the entity the link NAMES is the
    # one asked about, rather than whatever a text search on the bare
    # name happened to return first (which is how "Great Hill" got filed
    # under a rating-less geographic feature instead of the park). When
    # that entity turns out to be an empty shell (a neighborhood or
    # address geocode, as "Sunset Park, Brooklyn, NY" is the rating-less
    # neighborhood, not the park), fetch_richest_details upgrades to the
    # real listing found beside it. The text search stays as the
    # fallback for a link with no identity at all, or the rare
    # constructed id Google will not answer for.
    if google_id:
        result, final_id = resolver.fetch_richest_details(
            session, api_key, google_id,
            name=row["name"], lat=row["lat"], lng=row["lng"],
        )
        if (not result or result.get("status") != "ok") and row["name"]:
            result = resolver.lookup(session, api_key, row["name"])
            final_id = google_id
    elif row["name"]:
        result = resolver.lookup(session, api_key, row["name"])

    if not result:
        return {"pinned": pinned, "details": "no_match", "duplicate_of": None}

    if result.get("status") != "ok":
        return {"pinned": pinned, "details": result.get("status") or "error",
                "duplicate_of": None}

    resolver.save_place_details(conn, place_id, result)

    # What Google calls the entity, for the "Google calls this" line,
    # filled only when blank, since a name already resolved through the
    # scored import pass is not something this shortcut should overrule.
    if result.get("name"):
        conn.execute(
            "UPDATE places SET resolved_name = COALESCE(resolved_name, ?)"
            " WHERE id = ?",
            (result["name"], place_id),
        )

    duplicate_of = None

    # The link's entity was an empty shell and the real listing was
    # found beside it (see fetch_richest_details), so this seconds-old
    # row's Google id follows the upgrade outright. The cid stays as it
    # is: it is what the pasted link itself carries, and the next paste
    # of that very same link dedupes by it, and replacing it would turn a
    # re-paste into a second copy. When the upgraded id already belongs
    # to another row, the id is left alone (the column is UNIQUE) and
    # the details still land below; the other row's name rides back so
    # the screen can flag the likely duplicate.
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

    # A text search answers with the place id and coordinates the link
    # never carried, so both are filled here (neither is in
    # PLACE_DETAIL_FIELDS, which only covers what a place already
    # matched needs topping up).
    #
    # When that id already belongs to another row, this place is one you
    # already have under a different name (Google answers "Astoria Park"
    # with the same id as a row saved as "Astoria Park - South Hill").
    # The id is left alone because the column is UNIQUE and writing it
    # would abort the whole save. The other row's name is handed back so
    # the screen can say so rather than leaving a quiet second copy.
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

    # Marked accepted for the same reason the chatbot's add flow does it:
    # this place came from a link you chose, not a name the resolver had
    # to guess a match for, so there is nothing for the review queue to
    # second-guess. Without this a place with real coordinates still
    # reads "no confirmed location yet" (see mapview's own `trusted`).
    if pinned:
        resolver.accept(conn, place_id)

    return {"pinned": pinned, "details": "saved", "duplicate_of": duplicate_of}


def discard(conn, save_id):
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


def add(conn, save_id, list_ids, note=None, api_key=None):
    """
    Resolves a pending save and writes it into the library

    Follows a short share link first if the pasted URL needs it (see
    resolver.resolve_maps_url), then runs the resolved link through the
    exact same build_record/upsert_list/write_records pipeline every
    other place in this app goes through. A Takeout import, a captured
    share-sheet link, or a chatbot add all write a place the same way,
    and this is no different. New-place enrichment (rating, hours,
    address details) is left for the ordinary backfill pass, the same
    as it is for those other paths, rather than spending a Places API
    call here.

    Args:
        conn (sqlite3.Connection): Open database connection
        save_id (int): The quick_saves row id
        list_ids (list): The lists to file the place under, in the order
            they were named. A place can sit on several at once (a
            sledding hill is both "NYC Sledding" and "NYC for Kids"),
            the same as one imported from two Google lists. A bare int
            is accepted as a list of one.
        note (str): A note to attach. The one typed at Add time wins
            over the one typed at capture, when both exist
        api_key (str): Google Maps API key, passed to
            enrich_added_place() so a place arrives with its address,
            rating, hours, and pin already filled in. None still adds
            the place, just without Google's own facts.

    Returns:
        dict: {"status": "ok", "place_id": int, "already_had_it": str|None}
            where already_had_it names the place when the link turned out
            to match one the library already held, or
            {"status": "error", "detail": "..."}
    """
    from services import resolver

    row = conn.execute(
        "SELECT * FROM quick_saves WHERE id = ? AND status = 'pending'", (save_id,)
    ).fetchone()

    if not row:
        return {"status": "error", "detail": "That save is gone or already added"}

    parsed, resolved_url = resolver.resolve_maps_url(row["maps_url"])

    # A name alone (parsed fresh here, or already cached on the row from
    # the paste-time preview) is enough to write the place. The
    # enrich_added_place() call below looks the name up directly when
    # there is no place id, the same fallback fetch_preview() already
    # leans on, so a link trimmed down to just /maps/place/Some+Name/
    # still resolves on the spot instead of being turned away here
    # before that lookup ever runs.
    resolved_name = parsed["name"] or row["resolved_name"]
    if (parsed["place_id"] is None and parsed["cid"] is None
            and parsed["lat"] is None and not resolved_name):
        return {
            "status": "error",
            "detail": "Could not find a place, a coordinate, or an id in that link",
        }

    final_note = (note or row["note"] or "").strip() or ""

    record = importers.build_record(
        name=resolved_name or "Untitled place",
        note=final_note,
        maps_url=resolved_url,
        lat=parsed["lat"],
        lng=parsed["lng"],
    )

    # write_records() both writes the place and files it on one list, so
    # the first list goes through it and any others are linked after,
    # rather than writing the same record once per list, which would run
    # its update-and-reindex pass again for every extra list named
    if isinstance(list_ids, int):
        list_ids = [list_ids]
    list_ids = list(dict.fromkeys(list_ids))

    if not list_ids:
        return {"status": "error", "detail": "Name a list first"}

    # Checked BEFORE the write, because write_records() creates the row
    # when there isn't one and the answer would be yes either way after.
    # A link can land on a place you already have without either of you
    # noticing. Pasting one for Forest Park matched the Forest Park
    # imported from Takeout months ago, by the cid both links carry.
    already_had_it = importers.find_existing_place(conn, record)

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

    # A place you already had still gets refreshed from the link.
    # Pasting a link for a listing you have IS how updating it looks
    # ("Sunset Park wasn't updating, so I deleted it and added it again"
    # is a person asking for exactly this), so the listing gets the
    # same treatment the Edit-map-link form gives it: the link's pin,
    # the link's entity (upgraded past an empty-shell neighborhood or
    # address geocode where one hides the real listing), and a fresh
    # details fetch. Skipping all of that was the old behavior, and it
    # meant the one thing a re-paste was trying to accomplish (getting
    # Google's info onto a listing that never got it) was the
    # one thing that did not happen. Your own name, note, lists, tags,
    # and visits on the listing are untouched, as ever.
    if already_had_it:
        refreshed = resolver.refresh_from_maps_url(
            conn, place_id, resolved_url, api_key=api_key
        )
        name = conn.execute(
            "SELECT name FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        return {
            "status": "ok", "place_id": place_id, "enriched": refreshed,
            "already_had_it": name["name"] if name else None,
        }

    # Everything Google knows, now rather than on some later backfill.
    # Deliberately after the quick_saves row is marked added and
    # committed above, so a slow or failing Google call can never cost
    # you the add itself. Worst case the place lands with its pin and
    # no details, which the ordinary backfill still catches up.
    enriched = enrich_added_place(conn, place_id, resolved_url, api_key=api_key)

    return {"status": "ok", "place_id": place_id, "enriched": enriched,
            "already_had_it": None}
