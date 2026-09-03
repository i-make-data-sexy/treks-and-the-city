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


def log_save(conn, maps_url, list_hint=None, note=None):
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

    Returns:
        int: The new quick_saves row id
    """
    parsed = importers.parse_maps_url(maps_url)

    cursor = conn.execute(
        "INSERT INTO quick_saves (maps_url, list_hint, note, resolved_name) "
        "VALUES (?, ?, ?, ?)",
        (maps_url.strip(), (list_hint or "").strip() or None,
         (note or "").strip() or None, parsed["name"]),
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
