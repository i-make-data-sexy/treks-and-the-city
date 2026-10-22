# ========================================================================
#   About This File
# ========================================================================

"""
Finds saved places that have closed, and lets you clear them out.

New York churn is brutal, and a list built over years quietly fills with
places that no longer exist. Finding that out from the app beats finding
out from a locked door.

Google reports a status per place, so this asks about places already
resolved to a place id. That is a Place Details lookup rather than a
search, which is the cheaper call and the right one when you already know
which place you mean.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import time



# ========================================================================
#   Global Variables
# ========================================================================

DETAILS_URL     = "https://places.googleapis.com/v1/places/"
FIELD_MASK      = "id,displayName,businessStatus"

CLOSED_STATUSES = ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY")

LABELS          = {
    "CLOSED_PERMANENTLY": "Permanently closed",
    "CLOSED_TEMPORARILY": "Temporarily closed",
}



# ========================================================================
#   Checking Status
# ========================================================================

def fetch_status(session, key, place_id, timeout=15):
    """
    Asks Google for one place's current status

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        place_id (str): The Google place id
        timeout (int): Seconds to wait

    Returns:
        dict: Keys status and name, or an error key
    """

    try:
        response = session.get(
            DETAILS_URL + place_id,
            headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK},
            timeout = timeout,
        )
    except Exception as error:
        return {"error": str(error)}

    if response.status_code == 404:
        return {"status": "CLOSED_PERMANENTLY", "gone": True}

    if response.status_code != 200:
        return {"error": f"HTTP {response.status_code}"}

    try:
        payload = response.json()
    except ValueError:
        return {"error": "Response was not JSON"}

    return {
        "status": payload.get("businessStatus") or "OPERATIONAL",
        "name":   (payload.get("displayName", {}) or {}).get("text"),
    }


def pending_checks(conn, limit=None, stale_days=90):
    """
    Returns places worth asking about

    Args:
        conn (sqlite3.Connection): Open database connection
        limit (int): Maximum rows, or None
        stale_days (int): Re-check anything older than this

    Returns:
        list: Place rows needing a status check
    """

    sql = f"""
        SELECT p.id, p.name, p.place_id
          FROM places p
         WHERE p.place_id IS NOT NULL
           AND p.excluded = 0
           AND (p.status_checked_at IS NULL
                OR p.status_checked_at < datetime('now', '-{int(stale_days)} days'))
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.name COLLATE NOCASE
    """
    params = []

    if limit:
        sql += " LIMIT ?"
        params.append(limit)

    return [dict(row) for row in conn.execute(sql, params)]


def check_all(conn, key, limit=None, pause=0.05, on_progress=None):
    """
    Checks the status of every place that has a place id

    Args:
        conn (sqlite3.Connection): Open database connection
        key (str): Google Maps API key
        limit (int): Maximum places to check in this run
        pause (float): Seconds between calls
        on_progress (callable): Called with each per-place outcome

    Returns:
        dict: Counts by outcome
    """

    import requests

    from services.google_details import sync_place_search_text

    todo  = pending_checks(conn, limit)
    stats = {"checked": 0, "open": 0, "closed_permanently": 0,
             "closed_temporarily": 0, "errors": 0, "total": len(todo)}

    if not todo:
        return stats

    session      = requests.Session()
    since_commit = 0

    for row in todo:
        result = fetch_status(session, key, row["place_id"])
        stats["checked"] += 1

        if result.get("error"):
            stats["errors"] += 1
            if on_progress:
                on_progress(row, result)
            time.sleep(pause)
            continue

        status = result["status"]
        conn.execute(
            "UPDATE places SET business_status = ?,"
            "                  status_checked_at = datetime('now') WHERE id = ?",
            (status, row["id"]),
        )

        sync_place_search_text(conn, row["id"])

        if status == "CLOSED_PERMANENTLY":
            stats["closed_permanently"] += 1
        elif status == "CLOSED_TEMPORARILY":
            stats["closed_temporarily"] += 1
        else:
            stats["open"] += 1

        since_commit += 1
        if since_commit >= 25:
            conn.commit()
            since_commit = 0

        if on_progress:
            on_progress(row, result)

        time.sleep(pause)

    conn.commit()
    return stats



# ========================================================================
#   Closed Places
# ========================================================================

def closed_places(conn):
    """
    Returns the places currently reported as closed

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place dicts, permanently closed first
    """

    rows = conn.execute(
        """
        SELECT p.*,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 0) AS list_names
          FROM places p
         WHERE p.business_status IN ('CLOSED_PERMANENTLY', 'CLOSED_TEMPORARILY')
           AND p.excluded = 0
         ORDER BY p.business_status, p.name COLLATE NOCASE
        """
    ).fetchall()

    out = []
    for row in rows:
        place                 = dict(row)
        place["status_label"] = LABELS.get(place["business_status"], "Closed")
        place["lists"]        = [n for n in (place["list_names"] or "").split(" | ") if n]
        out.append(place)

    return out


def closed_count(conn):
    """
    Counts closed places still in scope, for the alert banner

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many closed places you have not dealt with
    """

    return conn.execute(
        """
        SELECT COUNT(*) FROM places p
         WHERE p.business_status IN ('CLOSED_PERMANENTLY', 'CLOSED_TEMPORARILY')
           AND p.excluded = 0
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
        """
    ).fetchone()[0]