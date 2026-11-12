# ========================================================================
#   About This File
# ========================================================================

"""
Resolves a typed address or listing name to a point. Checks the library
by name first, free, then falls back to a Google Places text search, so
the map can center on it and list what's saved nearby.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Third party
import requests

# Local
from services import google_places



# ========================================================================
#   Global Variables
# ========================================================================

# Search length limits
MIN_QUERY_CHARS = 2
MAX_QUERY_CHARS = 120



# ========================================================================
#   Matching the Library First
# ========================================================================

def _local_match(conn: sqlite3.Connection, query: str) -> dict | None:
    """
    Finds one saved, placeable listing whose name matches exactly

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The typed name, already trimmed

    Returns:
        dict | None: {"lat", "lng", "label"}, or None when there is no match or more than one (an ambiguous duplicate name falls through to Google rather than guessing)
    """

    rows = conn.execute(
        """
        SELECT name, lat, lng
          FROM places
         WHERE excluded = 0
           AND lat IS NOT NULL AND lng IS NOT NULL
           AND (review_status = 'accepted' OR COALESCE(match_score, 0) >= 0.6)
           AND LOWER(name) = LOWER(?)
        """,
        (query,),
    ).fetchall()

    if len(rows) != 1:
        return None

    row = rows[0]
    return {"lat": row["lat"], "lng": row["lng"], "label": row["name"]}



# ========================================================================
#   Resolving a Query
# ========================================================================

def resolve_near_query(
    conn:    sqlite3.Connection,
    query:   str,
    api_key: str | None,
    session: requests.Session | None = None,
) -> dict:
    """
    Turns a typed address or listing name into a point to search near

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): What was typed, e.g. "Quad Cinema"
        api_key (str | None): Google Maps API key, or None
        session (requests.Session | None): Reused connection, or None to make one

    Returns:
        dict: {"status": "ok", "lat", "lng", "label"} on success, or a status of "too_short", "too_long", "no_key", "rate_limited", "not_found", or "error"
    """

    query = (query or "").strip()

    if len(query) < MIN_QUERY_CHARS:
        return {"status": "too_short"}

    if len(query) > MAX_QUERY_CHARS:
        return {"status": "too_long"}

    local = _local_match(conn, query)
    if local:
        return {"status": "ok", **local}

    if not api_key:
        return {"status": "no_key"}

    result = google_places.text_search_candidates(
        session or requests.Session(), api_key, query,
        limit=1, field_mask=google_places.PICKER_FIELD_MASK,
    )

    if result.get("status") != "ok":
        return {"status": result.get("status") or "error"}

    candidates = [
        c for c in result.get("candidates", [])
        if c.get("lat") is not None and c.get("lng") is not None
    ]

    if not candidates:
        return {"status": "not_found"}

    best = candidates[0]
    return {
        "status": "ok",
        "lat":    best["lat"],
        "lng":    best["lng"],
        "label":  best.get("name") or query,
    }