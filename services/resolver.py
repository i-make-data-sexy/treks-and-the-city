# ========================================================================
#   About This File
# ========================================================================

"""
Fills in the coordinates your saved lists never carried.

Google's saved list export gives a name, your note, and a URL holding a
legacy cid. It does not give coordinates, and there is no public API that
turns a cid into a place id. So each place is looked up by name through
Places API (New) text search, which returns the place id, the address, and
the location in one call.

Every result is scored rather than trusted. A lookup for "Barnes & Noble"
can return any branch, so the returned name is compared against the saved
one and anything doubtful is stored as needs_review instead of being
silently accepted.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3
import time
from collections.abc import Callable

# Third party
import requests

# Local
from services import geo, google_places, place_matching



# ========================================================================
#   Global Variables
# ========================================================================

# Matching thresholds
MIN_CONFIDENCE  = 0.6
LOCAL_MAX_MILES = 150

# The fields a full Place Details fetch populates
PLACE_DETAIL_FIELDS = (
    "address", "primary_type_label", "description", "rating", "rating_count", "opening_hours",
    "website_url", "phone", "wheelchair_accessible", "serves_coffee",
    "serves_alcohol", "good_for_children", "price_level",
    "generative_summary", "review_summary", "restroom", "outdoor_seating",
    "delivery", "takeout", "dine_in", "reservable", "allows_dogs",
    "parking_options", "payment_options",
)



# ========================================================================
#   Saving Place Details
# ========================================================================

def save_place_details(conn: sqlite3.Connection, place_id: int, result: dict) -> None:
    """
    Writes a fetch_place_details() (or lookup()) result onto a place

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id
        result (dict): Output of fetch_place_details() or lookup()

    Returns:
        None
    """

    from services.suggest import apply_google_confirmed_tags

    assignments = ", ".join(
        f"{field} = COALESCE({field}, ?)" for field in PLACE_DETAIL_FIELDS
    )
    params = [result.get(field) for field in PLACE_DETAIL_FIELDS]

    conn.execute(
        f"""
        UPDATE places SET
            {assignments},
            business_status = COALESCE(?, business_status),
            status_checked_at = datetime('now'),
            details_fetched_at = COALESCE(details_fetched_at, datetime('now')),
            updated_at = datetime('now')
         WHERE id = ?
        """,
        (*params, result.get("business_status"), place_id),
    )

    apply_google_confirmed_tags(conn, place_id, result)

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)


def backfill_place_details(
    conn:        sqlite3.Connection,
    key:         str,
    limit:       int | None      = None,
    pause:       float           = 0.08,
    on_progress: Callable | None = None,
    only_tagged: bool            = False,
) -> dict:
    """
    Fetches Google's full Place Details for older resolved places

    Args:
        conn (sqlite3.Connection): Open database connection
        key (str): Google Maps API key
        limit (int | None): Maximum places to look up in this run, or None for every place due
        pause (float): Seconds between calls, to stay a polite client
        on_progress (Callable | None): Called with each per-place outcome, or None to skip it
        only_tagged (bool): Restrict to places you have already tagged, rather than every resolved place in the library

    Returns:
        dict: Calls made, errors, and how many places populated each field
    """

    sql = ("SELECT id, name, place_id FROM places"
          " WHERE place_id IS NOT NULL AND details_fetched_at IS NULL"
          "   AND excluded = 0")
    if only_tagged:
        sql += (" AND EXISTS (SELECT 1 FROM place_tags pt"
                "              WHERE pt.place_id = places.id)")
    if limit:
        sql += " LIMIT ?"
        todo = [dict(row) for row in conn.execute(sql, (limit,))]
    else:
        todo = [dict(row) for row in conn.execute(sql)]

    stats = {
        "errors": 0, "calls": 0, "total": len(todo),
        "field_counts": {field: 0 for field in PLACE_DETAIL_FIELDS},
    }

    if not todo:
        return stats

    session = requests.Session()

    for row in todo:
        result = google_places.fetch_place_details(session, key, row["place_id"])
        stats["calls"] += 1

        if result["status"] == "rate_limited":
            time.sleep(2)
            result = google_places.fetch_place_details(session, key, row["place_id"])
            stats["calls"] += 1

        if result["status"] != "ok":
            stats["errors"] += 1
            if on_progress:
                on_progress(row, result)
            time.sleep(pause)
            continue

        save_place_details(conn, row["id"], result)
        conn.commit()

        for field in PLACE_DETAIL_FIELDS:
            value = result.get(field)
            if value not in (None, ""):
                stats["field_counts"][field] += 1

        if on_progress:
            on_progress(row, result)

        time.sleep(pause)

    return stats


def save_ai_inference(
    conn:        sqlite3.Connection,
    place_id:    int,
    description: str | None  = None,
    restroom:    bool | None = None,
) -> None:
    """
    Records a Haiku-researched answer, labeled so it never looks like a

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id
        description (str | None): The researched description, or None to skip it
        restroom (bool | None): True/False if researched, or None to skip it

    Returns:
        None
    """

    if description:
        conn.execute(
            """
            UPDATE places SET
                description = COALESCE(NULLIF(description, ''), ?),
                description_source = COALESCE(description_source, 'ai_inferred'),
                updated_at = datetime('now')
             WHERE id = ?
            """,
            (description, place_id),
        )

    if restroom is not None:
        conn.execute(
            """
            UPDATE places SET
                restroom = COALESCE(restroom, ?),
                restroom_source = COALESCE(restroom_source, 'ai_inferred'),
                updated_at = datetime('now')
             WHERE id = ?
            """,
            (1 if restroom else 0, place_id),
        )

    if description or restroom is not None:
        from services.google_details import sync_place_search_text
        sync_place_search_text(conn, place_id)

    conn.commit()



# ========================================================================
#   Resolving Places
# ========================================================================

def pending_places(
    conn:         sqlite3.Connection,
    only_list_id: int | None = None,
    limit:        int | None = None,
) -> list:
    """
    Returns the places still missing coordinates

    Args:
        conn (sqlite3.Connection): Open database connection
        only_list_id (int | None): Restrict to one list, or None for everything
        limit (int | None): Maximum rows, or None for all of them

    Returns:
        list: Place rows needing a lookup
    """

    sql = """
        SELECT p.id, p.name,
               EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0) AS in_scope,
               -- Only bias the search toward New York when the place is
               -- actually on a New York or New Jersey list. Biasing a
               -- German attraction to a 50km circle around Manhattan is
               -- how "Aqua Fun" became a water park in East Rutherford.
               EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id
                          AND (l.name LIKE 'NYC%' OR l.name LIKE 'NJ%'
                               OR l.name LIKE '%New York%'
                               OR l.name IN ('Bayonne', 'Mt Arlington'))) AS is_local
          FROM places p
         WHERE p.lat IS NULL
    """
    params = []

    if only_list_id:
        sql += (" AND p.id IN (SELECT place_id FROM place_lists"
                "              WHERE list_id = ?)")
        params.append(only_list_id)

    sql += " ORDER BY in_scope DESC, p.name COLLATE NOCASE"

    if limit:
        sql += " LIMIT ?"
        params.append(limit)

    return [dict(row) for row in conn.execute(sql, params)]


def save_result(
    conn:       sqlite3.Connection,
    place_id:   int,
    result:     dict,
    confidence: float,
) -> int | None:
    """
    Writes a lookup back to the database

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id
        result (dict): Output of lookup
        confidence (float): Match score between 0 and 1

    Returns:
        int | None: The row already holding this place id, or None
    """

    confident = confidence >= MIN_CONFIDENCE

    owner = conn.execute(
        "SELECT id FROM places WHERE place_id = ? AND id != ?",
        (result["place_id"], place_id),
    ).fetchone() if confident else None

    duplicate_of = owner["id"] if owner else None
    new_place_id = result["place_id"] if (confident and not duplicate_of) else None

    detail_assignments = ", ".join(
        f"{field} = COALESCE({field}, ?)" for field in PLACE_DETAIL_FIELDS
    )
    detail_params = [result.get(field) for field in PLACE_DETAIL_FIELDS]

    try:
        conn.execute(
            f"""
            UPDATE places SET
                place_id      = COALESCE(place_id, ?),
                {detail_assignments},
                business_status = ?,
                status_checked_at = datetime('now'),
                lat           = ?,
                lng           = ?,
                resolved_name = ?,
                match_score   = ?,
                duplicate_of  = ?,
                details_fetched_at = COALESCE(details_fetched_at, datetime('now')),
                updated_at    = datetime('now')
             WHERE id = ?
            """,
            (new_place_id, *detail_params, result.get("business_status"),
             result["lat"], result["lng"], result["name"],
             round(confidence, 3), duplicate_of, place_id),
        )
    except sqlite3.IntegrityError:
        # On a place_id clash, skip that assignment
        conn.execute(
            f"""
            UPDATE places SET
                {detail_assignments},
                lat = ?, lng = ?,
                resolved_name = ?, match_score = ?,
                details_fetched_at = COALESCE(details_fetched_at, datetime('now')),
                updated_at = datetime('now')
             WHERE id = ?
            """,
            (*detail_params, result["lat"], result["lng"],
             result["name"], round(confidence, 3), place_id),
        )

    return duplicate_of


def resolve(
    conn:         sqlite3.Connection,
    key:          str,
    only_list_id: int | None      = None,
    limit:        int | None      = None,
    pause:        float           = 0.08,
    on_progress:  Callable | None = None,
) -> dict:
    """
    Resolves places to coordinates, one text search at a time

    Args:
        conn (sqlite3.Connection): Open database connection
        key (str): Google Maps API key
        only_list_id (int | None): Restrict to one list, or None for everything
        limit (int | None): Maximum places to resolve in this run, or None for all of them
        pause (float): Seconds between calls, to stay a polite client
        on_progress (Callable | None): Called with each per-place outcome, or None to skip it

    Returns:
        dict: Counts by outcome, plus the number of calls made
    """

    todo  = pending_places(conn, only_list_id, limit)
    stats = {"resolved": 0, "needs_review": 0, "not_found": 0,
             "errors": 0, "duplicates": 0, "from_name": 0,
             "calls": 0, "total": len(todo)}

    if not todo:
        return stats

    session      = requests.Session()
    since_commit = 0

    for row in todo:
        coords = place_matching.parse_coordinate_name(row["name"])

        if coords:
            conn.execute(
                "UPDATE places SET lat = ?, lng = ?, match_score = 1.0,"
                "                  updated_at = datetime('now')"
                " WHERE id = ?",
                (coords[0], coords[1], row["id"]),
            )
            stats["from_name"] += 1
            since_commit += 1

            if on_progress:
                on_progress(row, {"status": "from_name", "name": row["name"],
                                  "lat": coords[0], "lng": coords[1]}, 1.0)
            continue

        result = google_places.lookup(session, key, row["name"],
                        bias_to_nyc=bool(row.get("is_local")))
        stats["calls"] += 1

        if result["status"] == "rate_limited":
            # Back off once on rate limit
            time.sleep(2)
            result = google_places.lookup(session, key, row["name"],
                            bias_to_nyc=bool(row.get("is_local")))
            stats["calls"] += 1

        if result["status"] != "ok":
            key_name = ("not_found" if result["status"] == "not_found"
                        else "errors")
            stats[key_name] += 1

            if on_progress:
                on_progress(row, result, 0.0)

            time.sleep(pause)
            continue

        confidence = place_matching.score_match(row["name"], result["name"],
                                 result.get("address"))

        if row.get("is_local") and result.get("lat") is not None:
            miles = geo.distance_from_nyc(result["lat"], result["lng"])

            if miles is not None and miles > LOCAL_MAX_MILES:
                confidence = min(confidence, 0.4)

        duplicate_of = save_result(conn, row["id"], result, confidence)

        if duplicate_of:
            stats["duplicates"] += 1
        elif confidence >= 0.6:
            stats["resolved"] += 1
        else:
            # Weak match, flag for review
            stats["needs_review"] += 1

        since_commit += 1

        if since_commit >= 25:
            conn.commit()
            since_commit = 0

        if on_progress:
            on_progress(row, result, confidence)

        time.sleep(pause)

    conn.commit()
    return stats