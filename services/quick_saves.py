"""
The Quick Add queue: log a Google Maps link the moment you save
something, without stopping to resolve and file it right then. Add and
Discard, further down, are what clears a row back out again.

Distinct from capture() in blueprints/main/routes.py, which writes a
place immediately from a phone's share sheet -- this is for the times
you're just pasting a link by hand and want to decide the list, or add
several at once, later rather than mid-save.
"""

from services import importers


def log_save(conn, maps_url, list_hint=None, note=None, resolved_name=None):
    """
    Records one pasted Google Maps link as pending.

    Cheap and offline on purpose -- this only runs parse_maps_url()'s
    plain regex parse for a name hint, never the network call a short
    link needs to expand. That happens once, at Add time, for whichever
    rows actually get added rather than discarded.

    Args:
        conn (sqlite3.Connection): Open database connection
        maps_url (str): The pasted Google Maps URL
        list_hint (str): The list name typed alongside it, if any
        note (str): An optional note
        resolved_name (str): The place's name, when the caller already
            knows it (e.g. the chatbot's "Send to Quick Add", which is
            queuing a result it already has a name for) -- skips the
            URL-parsing guess entirely rather than round-tripping a name
            back out of the very link that was just built from it

    Returns:
        int: The new quick_saves row id
    """
    name = (resolved_name or "").strip() or importers.parse_maps_url(maps_url)["name"]

    cursor = conn.execute(
        "INSERT INTO quick_saves (maps_url, list_hint, note, resolved_name) "
        "VALUES (?, ?, ?, ?)",
        (maps_url.strip(), (list_hint or "").strip() or None,
         (note or "").strip() or None, name),
    )
    conn.commit()

    return cursor.lastrowid


def log_already_added(conn, maps_url, place_id, resolved_name, list_hint=None, note=None):
    """
    Queues a reminder for a place that's already in the app's library but
    still needs the one manual step nothing here can do for you: actually
    saving it on Google Maps.

    A row from here still carries status 'pending' -- it belongs in the
    same "Waiting" list as an ordinary paste, it just doesn't need the
    Add flow (this place already has a list and a place row). The
    template tells the two apart by added_place_id being set, and shows
    "Open in Google Maps" + "Mark saved on Maps" instead of the picker.
    Dismissing it reuses discard() unchanged -- it only ever deletes the
    row, and that's exactly right here whether "done" means "I added it"
    or "I saved it on Maps."

    Args:
        conn (sqlite3.Connection): Open database connection
        maps_url (str): A Google Maps link for the place
        place_id (int): The places.id this reminder is already linked to
        resolved_name (str): The place's name, already known -- never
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
    Counts saves still waiting, for the header badge.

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
    Returns every save still waiting to be added, newest first.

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
# at piers and inlets by a block or so -- close enough for a hint drawn
# from a map pin's own coordinates. Roosevelt Island reads as outside:
# it is legally Manhattan borough but its own island in the East River,
# and following the shoreline is the more useful answer here.
MANHATTAN_OUTLINE = [
    (40.7010, -74.0195),  # the Battery, south tip
    (40.7195, -74.0155),  # Tribeca
    (40.7350, -74.0110),  # West Village
    (40.7550, -74.0085),  # Hudson Yards
    (40.7720, -73.9940),  # Riverside at W 72nd
    (40.7900, -73.9840),  # W 96th
    (40.8110, -73.9660),  # W 125th
    (40.8350, -73.9530),  # W 155th
    (40.8550, -73.9440),  # W 181st
    (40.8720, -73.9290),  # Inwood, northwest
    (40.8785, -73.9210),  # north tip at Spuyten Duyvil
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


def _inside_outline(lat, lng, outline):
    """
    Whether a coordinate falls inside a polygon, by ray casting.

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
        # ray running due west from the point.
        if (lat_a > lat) != (lat_b > lat):
            crossing = lng_a + (lat - lat_a) * (lng_b - lng_a) / (lat_b - lat_a)
            if lng < crossing:
                inside = not inside

        previous = current

    return inside


def pending_location(maps_url):
    """
    The free coordinate a not-yet-added Quick Add link carries, if any.

    A "Waiting" row has no place row yet, and looking one up through
    Google costs a real API call -- exactly what this queue is built to
    avoid spending on a link you might still discard (see log_save's own
    docstring). This only ever follows a short link's redirect (a plain
    web request, not a paid lookup) and reads whatever coordinates the
    link -- resolved or not -- happens to carry in its own text.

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
    A small, free stand-in for a real street address on the Quick Add
    screen -- just enough to tell Manhattan from everywhere else by a
    coordinate, without ever paying for a Google lookup on a place that
    might not even get added. Tested against the island's own outline
    (MANHATTAN_OUTLINE above), so a Queens or Bronx pin a block across
    the river answers correctly rather than landing in a wide box.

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
        "in_manhattan": _inside_outline(lat, lng, MANHATTAN_OUTLINE),
    }


def discard(conn, save_id):
    """
    Drops a pending save without adding it -- a mis-paste, or a place
    you decided against.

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


def add(conn, save_id, list_ids, note=None):
    """
    Resolves a pending save and writes it into the library.

    Follows a short share link first if the pasted URL needs it (see
    resolver.resolve_maps_url), then runs the resolved link through the
    exact same build_record/upsert_list/write_records pipeline every
    other place in this app goes through -- a Takeout import, a captured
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
        note (str): A note to attach -- the one typed at Add time wins
            over the one typed at capture, when both exist

    Returns:
        dict: {"status": "ok", "place_id": int} or
            {"status": "error", "detail": "..."}
    """
    from services import resolver

    row = conn.execute(
        "SELECT * FROM quick_saves WHERE id = ? AND status = 'pending'", (save_id,)
    ).fetchone()

    if not row:
        return {"status": "error", "detail": "That save is gone or already added"}

    parsed, resolved_url = resolver.resolve_maps_url(row["maps_url"])

    if parsed["place_id"] is None and parsed["cid"] is None and parsed["lat"] is None:
        return {
            "status": "error",
            "detail": "Could not find a place, a coordinate, or an id in that link",
        }

    final_note = (note or row["note"] or "").strip() or ""

    record = importers.build_record(
        name=parsed["name"] or row["resolved_name"] or "Untitled place",
        note=final_note,
        maps_url=resolved_url,
        lat=parsed["lat"],
        lng=parsed["lng"],
    )

    # write_records() both writes the place and files it on one list, so
    # the first list goes through it and any others are linked after --
    # rather than writing the same record once per list, which would run
    # its update-and-reindex pass again for every extra list named.
    if isinstance(list_ids, int):
        list_ids = [list_ids]
    list_ids = list(dict.fromkeys(list_ids))

    if not list_ids:
        return {"status": "error", "detail": "Name a list first"}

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

    return {"status": "ok", "place_id": place_id}
