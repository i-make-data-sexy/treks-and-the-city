# ========================================================================
#   About This File
# ========================================================================

"""
Quick Add's search by name. Looks a typed place name up on Google,
marks the matches already in the library or already waiting, and logs
each picked match as a pending save through the same path a pasted
Google Maps link takes.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import logging
import re
import sqlite3

# Third party
import requests

# Local
from services import google_places, importers, quick_saves



# ========================================================================
#   Global Variables
# ========================================================================

logger = logging.getLogger(__name__)

# Search limits
MIN_QUERY_CHARS = 2
MAX_QUERY_CHARS = 120
MAX_RESULTS     = 20
MAX_PICKS       = 20

# A Google place id
PLACE_ID_RE     = re.compile(r"^[A-Za-z0-9_-]{10,300}$")

# Google's closed-business labels
CLOSED_LABELS   = {
    "CLOSED_PERMANENTLY": "Permanently closed",
    "CLOSED_TEMPORARILY": "Temporarily closed",
}



# ========================================================================
#   Matching the Library
# ========================================================================

def _library_matches(conn: sqlite3.Connection, place_ids: list) -> dict:
    """
    Finds which Google place ids are already places in the library

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): Google place ids to check

    Returns:
        dict: Google place id to {"slug", "name"} for each one already in the library
    """

    if not place_ids:
        return {}

    marks = ",".join("?" for _ in place_ids)
    rows  = conn.execute(
        f"SELECT place_id, slug, name FROM places WHERE place_id IN ({marks})",
        place_ids,
    ).fetchall()

    return {row["place_id"]: {"slug": row["slug"], "name": row["name"]} for row in rows}


def _waiting_place_ids(conn: sqlite3.Connection) -> set:
    """
    Collects the Google place ids of every save still waiting in Quick Add

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        set: Google place ids, read from each save's preview or its link
    """

    rows = conn.execute(
        "SELECT maps_url, json_extract(preview_json, '$.place_id') AS preview_id"
        " FROM quick_saves WHERE status = 'pending' AND added_place_id IS NULL"
    ).fetchall()

    waiting = set()
    for row in rows:
        place_id = row["preview_id"] or importers.parse_maps_url(row["maps_url"])["place_id"]
        if place_id:
            waiting.add(place_id)

    return waiting



# ========================================================================
#   Searching by Name
# ========================================================================

def search_places(
    conn:    sqlite3.Connection,
    query:   str,
    api_key: str | None,
    session: requests.Session | None = None,
) -> dict:
    """
    Searches Google for a typed place name and returns every match to pick from

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The typed place name, e.g. "Joe's Pizza"
        api_key (str | None): Google Maps API key, or None
        session (requests.Session | None): Reused connection, or None to make one

    Returns:
        dict: {"status": "ok", "candidates": [...]}, each candidate carrying place_id, name, address, type_label, rating, rating_count, closed, in_library, and waiting, or a status of "too_short", "too_long", "no_key", "rate_limited", or "error"
    """

    query = (query or "").strip()

    if len(query) < MIN_QUERY_CHARS:
        return {"status": "too_short"}

    if len(query) > MAX_QUERY_CHARS:
        return {"status": "too_long"}

    if not api_key:
        return {"status": "no_key"}

    result = google_places.text_search_candidates(
        session or requests.Session(), api_key, query,
        limit=MAX_RESULTS, field_mask=google_places.PICKER_FIELD_MASK,
    )

    if result.get("status") != "ok":
        if result.get("status") != "rate_limited":
            logger.warning("Quick Add search failed for %r: %s", query, result.get("detail"))
        return {"status": result.get("status") or "error"}

    found   = [c for c in result["candidates"] if c.get("place_id")]
    library = _library_matches(conn, [c["place_id"] for c in found])
    waiting = _waiting_place_ids(conn)

    candidates = []
    for candidate in found:
        candidates.append({
            "place_id":     candidate["place_id"],
            "name":         candidate.get("name") or "Unnamed place",
            "address":      candidate.get("address"),
            "type_label":   candidate.get("primary_type_label"),
            "rating":       candidate.get("rating"),
            "rating_count": candidate.get("rating_count"),
            "closed":       CLOSED_LABELS.get(candidate.get("business_status")),
            "in_library":   library.get(candidate["place_id"]),
            "waiting":      candidate["place_id"] in waiting,
        })

    return {"status": "ok", "candidates": candidates}



# ========================================================================
#   Logging Picked Places
# ========================================================================

def clean_picks(raw_picks: list) -> list:
    """
    Keeps the valid, distinct Google place ids from a posted form, in order

    Args:
        raw_picks (list): The posted pick values

    Returns:
        list: Up to MAX_PICKS place ids
    """

    picks = []
    for raw in raw_picks:
        place_id = (raw or "").strip()
        if PLACE_ID_RE.match(place_id) and place_id not in picks:
            picks.append(place_id)

    return picks[:MAX_PICKS]


def log_picks(
    conn:      sqlite3.Connection,
    place_ids: list,
    list_hint: str | list,
    note:      str | None,
    api_key:   str | None,
    session:   requests.Session | None = None,
) -> dict:
    """
    Logs each picked place as a pending Quick Add save with its own Google Maps link

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): Google place ids from clean_picks()
        list_hint (str | list): The list name (or names) typed alongside, if any
        note (str | None): The shared note, reel link included
        api_key (str | None): Google Maps API key, or None
        session (requests.Session | None): Reused connection, or None to make one

    Returns:
        dict: {"save_ids": [...], "failed": int}, the new save ids in pick order and how many picks Google could not look up
    """

    session  = session or requests.Session()
    save_ids = []
    failed   = 0

    for place_id in place_ids:
        preview = quick_saves.fetch_preview(
            importers.google_maps_search_url("", place_id), api_key, session,
        )

        if preview.get("status") != "ok":
            logger.warning("Quick Add pick %s not logged: %s", place_id, preview.get("status"))
            failed += 1
            continue

        maps_url = importers.google_maps_search_url(
            preview.get("name") or "", preview.get("place_id") or place_id,
        )
        preview["resolved_url"] = maps_url

        save_ids.append(quick_saves.log_save(
            conn, maps_url, list_hint=list_hint, note=note, preview=preview,
        ))

    return {"save_ids": save_ids, "failed": failed}