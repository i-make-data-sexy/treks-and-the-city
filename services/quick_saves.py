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


# A rough box around Manhattan, for the free "is this even close" hint
# on the Quick Add screen (see location_hint() below). Not the island's
# real shape -- wide enough to cover all of it, which also means it
# catches a sliver of New Jersey, Brooklyn, Queens, and the Bronx near
# the edges. Fine for a glance, never shown as a precise fact -- the
# template labels it "roughly."
MANHATTAN_BOUNDS = {"lat_min": 40.68, "lat_max": 40.88, "lng_min": -74.02, "lng_max": -73.90}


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
    screen -- just enough to eyeball "is this near Manhattan" from a
    coordinate, without ever paying for a Google lookup on a place that
    might not even get added.

    Args:
        lat (float): Latitude, or None when nothing is known yet
        lng (float): Longitude, or None when nothing is known yet

    Returns:
        dict: {"lat", "lng", "roughly_manhattan"}, or None when there
            is no coordinate to show anything from
    """
    if lat is None or lng is None:
        return None

    in_box = (
        MANHATTAN_BOUNDS["lat_min"] <= lat <= MANHATTAN_BOUNDS["lat_max"]
        and MANHATTAN_BOUNDS["lng_min"] <= lng <= MANHATTAN_BOUNDS["lng_max"]
    )
    return {"lat": lat, "lng": lng, "roughly_manhattan": in_box}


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


def add(conn, save_id, list_id, note=None):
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
        list_id (int): The list to file the place under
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

    importers.write_records(conn, [record], list_id)
    place_id = importers.find_existing_place(conn, record)

    if not place_id:
        return {"status": "error", "detail": "Could not save this place"}

    conn.execute(
        "UPDATE quick_saves SET status = 'added', added_place_id = ?,"
        "                       added_at = datetime('now') WHERE id = ?",
        (place_id, save_id),
    )
    conn.commit()

    return {"status": "ok", "place_id": place_id}
