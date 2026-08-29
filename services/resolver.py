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

import re
import sqlite3
import time

# Some saved places are named with raw coordinates rather than a place
# name, e.g. 40°44'21.8"N 74°00'30.0"W. Those parse locally, so they cost
# no API call and cannot be mismatched.
DMS_RE = re.compile(
    r"(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([NS])"
    r"[\s,]+(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([EW])",
    re.I,
)


def parse_coordinate_name(name):
    """
    Reads a place name that is itself a coordinate.

    Args:
        name (str): The saved place name

    Returns:
        tuple: (lat, lng), or None when the name is not a coordinate
    """
    match = DMS_RE.search(name or "")

    if not match:
        return None

    def to_decimal(deg, minute, second, hemisphere):
        value = int(deg) + int(minute) / 60 + float(second) / 3600
        return -value if hemisphere.upper() in ("S", "W") else value

    return (
        to_decimal(match.group(1), match.group(2), match.group(3), match.group(4)),
        to_decimal(match.group(5), match.group(6), match.group(7), match.group(8)),
    )

ENDPOINT = "https://places.googleapis.com/v1/places:searchText"

# The cheapest field set that still answers the question
FIELD_MASK = ("places.id,places.displayName,places.formattedAddress,"
              "places.location,places.businessStatus")

# Most of the library is in and around New York, so a lookup for a bare
# name like "Blue Bottle Coffee" needs somewhere to look first
NYC_CENTER = {"latitude": 40.7580, "longitude": -73.9855}
# The API caps a bias circle at 50km, and exceeding it fails the whole
# request with a 400 rather than being clamped
NYC_RADIUS_M = 50000

# Below this, the result is not saved at all. Chosen from real data: a
# genuine address match scores 0.9 or better, and the wrong ones scored
# 0.5 and under.
MIN_CONFIDENCE = 0.6

# A place on a New York list that resolves to Sacramento matched by name
# and nothing else. Name scoring cannot see that, so distance has to.
# Generous enough for the Hudson Valley and the Poconos.
LOCAL_MAX_MILES = 150


def normalize(name):
    """
    Reduces a place name to a comparable form.

    Args:
        name (str): A place name from either side of the comparison

    Returns:
        str: Lowercased, punctuation stripped, spacing collapsed
    """
    text = (name or "").lower()
    text = re.sub(r"&", " and ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# Many saved places are bare street addresses rather than business names.
# Those legitimately resolve to a business, so "210 14th St" coming back
# as CVS is correct and must not be scored as a mismatch.
ADDRESS_RE = re.compile(
    r"^\s*\d+[a-z]?[\s,-]", re.I
)
STREET_WORDS = {"st", "street", "ave", "avenue", "rd", "road", "blvd", "dr",
                "drive", "ln", "lane", "ct", "court", "pl", "place", "way",
                "cres", "crescent", "ter", "terrace", "pkwy", "hwy", "cir"}


def looks_like_address(name):
    """
    Says whether a saved name reads as a street address.

    Args:
        name (str): The saved place name

    Returns:
        bool: True when it starts with a number and names a street
    """
    if not ADDRESS_RE.match(name or ""):
        return False

    return bool(set(normalize(name).split()) & STREET_WORDS)


def last_street_word(name):
    """
    Returns the street type at the end of an address, if there is one.

    Only the last one counts. "St John's Cres" opens with St meaning
    Saint and ends with Cres meaning Crescent, and reading the first one
    as the street type makes it look like a match for St John's Ave.

    Args:
        name (str): An address or address fragment

    Returns:
        str: The trailing street word, or None
    """
    words = [w for w in normalize(name).split() if w in STREET_WORDS]
    return words[-1] if words else None


def text_overlap(a, b):
    """
    Scores how much of one string's wording survives in another.

    Args:
        a (str): The string we asked for
        b (str): The string that came back

    Returns:
        float: 1.0 for identical, down to 0.0 for nothing in common
    """
    a, b = normalize(a), normalize(b)

    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.9

    a_words, b_words = set(a.split()), set(b.split())
    return len(a_words & b_words) / max(len(a_words), 1)


def score_match(saved_name, returned_name, returned_address=None):
    """
    Judges how well a search result matches what we asked for.

    Scores against the returned address as well as the returned name, and
    keeps whichever is better. A saved name of "210 14th St" scores zero
    against "CVS" but matches its address exactly, which is the right
    answer. A saved name of "401 W Harrison St" matches neither "222
    Westchester Ave" nor its address, which is also the right answer.

    Args:
        saved_name (str): The name from your saved list
        returned_name (str): The name Google returned
        returned_address (str): The address Google returned

    Returns:
        float: 1.0 for a confident match, down to 0.0 for none
    """
    by_name = text_overlap(saved_name, returned_name)

    if not returned_address:
        return by_name

    # Compare only the street portion, since the saved name never carries
    # the city, state, and country the API appends
    street = returned_address.split(",")[0]
    by_address = text_overlap(saved_name, street)

    # An address-shaped name should be judged on the address, since the
    # business name it resolves to will never match by wording
    if looks_like_address(saved_name):
        score = max(by_address, by_name * 0.5)

        # A different street type is a different street, however much the
        # rest of the wording agrees. Only the LAST street word counts,
        # since "St John's Cres" opens with St meaning Saint, not Street.
        saved_type = last_street_word(saved_name)
        street_type = last_street_word(street)

        if saved_type and street_type and saved_type != street_type:
            score *= 0.4

        return score

    return max(by_name, by_address)


def lookup(session, key, name, bias_to_nyc=True, timeout=20):
    """
    Runs one text search and returns the best candidate.

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        name (str): The place name to search for
        bias_to_nyc (bool): Search around New York first
        timeout (int): Seconds to wait

    Returns:
        dict: The first result plus a status, or a status describing why not
    """
    body = {"textQuery": name}

    if bias_to_nyc:
        body["locationBias"] = {
            "circle": {"center": NYC_CENTER, "radius": NYC_RADIUS_M}
        }

    try:
        response = session.post(
            ENDPOINT,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json=body,
            timeout=timeout,
        )
    except Exception as error:
        return {"status": "error", "detail": str(error)}

    if response.status_code == 429:
        return {"status": "rate_limited"}

    if response.status_code != 200:
        detail = ""
        try:
            detail = response.json().get("error", {}).get("message", "")
        except ValueError:
            pass
        return {"status": "error", "detail": f"HTTP {response.status_code} {detail}"}

    try:
        places = response.json().get("places", []) or []
    except ValueError:
        return {"status": "error", "detail": "Response was not JSON"}

    if not places:
        return {"status": "not_found"}

    best = places[0]
    location = best.get("location", {}) or {}

    return {
        "status": "ok",
        "place_id": best.get("id"),
        "name": (best.get("displayName", {}) or {}).get("text"),
        "address": best.get("formattedAddress"),
        "lat": location.get("latitude"),
        "lng": location.get("longitude"),
        "business_status": best.get("businessStatus"),
        "candidates": len(places),
    }


def distance_from_nyc(lat, lng):
    """
    Miles between a point and midtown Manhattan.

    Args:
        lat (float): Latitude
        lng (float): Longitude

    Returns:
        float: Distance in miles, or None when a coordinate is missing
    """
    import math

    if lat is None or lng is None:
        return None

    lat1, lng1 = NYC_CENTER["latitude"], NYC_CENTER["longitude"]
    d_lat, d_lng = math.radians(lat - lat1), math.radians(lng - lng1)

    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat))
         * math.sin(d_lng / 2) ** 2)

    return 3958.8 * 2 * math.asin(math.sqrt(a))


def pending_places(conn, only_list_id=None, limit=None):
    """
    Returns the places still missing coordinates.

    Re-running is safe and picks up where the last run stopped, since a
    place with coordinates is never queried again.

    Args:
        conn (sqlite3.Connection): Open database connection
        only_list_id (int): Restrict to one list, or None for everything
        limit (int): Maximum rows, or None for all of them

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


def save_result(conn, place_id, result, confidence):
    """
    Writes a lookup back to the database.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id
        result (dict): Output of lookup
        confidence (float): Match score between 0 and 1

    Returns:
        int: The row already holding this place id, or None
    """
    # Two saved rows can resolve to the same Google place, which is a real
    # duplicate in the library. place_id is UNIQUE, so the second write
    # would fail. Record the coordinates either way and note the duplicate
    # rather than losing the row or crashing the run.
    # A doubtful match never claims the place id. That keeps it out of the
    # UNIQUE index, which is what turned wrong matches into a cascade of
    # false duplicates on the first run.
    confident = confidence >= MIN_CONFIDENCE

    owner = conn.execute(
        "SELECT id FROM places WHERE place_id = ? AND id != ?",
        (result["place_id"], place_id),
    ).fetchone() if confident else None

    duplicate_of = owner["id"] if owner else None
    new_place_id = result["place_id"] if (confident and not duplicate_of) else None

    try:
        conn.execute(
            """
            UPDATE places SET
                place_id      = COALESCE(place_id, ?),
                address       = COALESCE(address, ?),
                business_status = ?,
                status_checked_at = datetime('now'),
                lat           = ?,
                lng           = ?,
                resolved_name = ?,
                match_score   = ?,
                duplicate_of  = ?,
                updated_at    = datetime('now')
             WHERE id = ?
            """,
            (new_place_id, result["address"], result.get("business_status"),
             result["lat"], result["lng"], result["name"],
             round(confidence, 3), duplicate_of, place_id),
        )
    except sqlite3.IntegrityError:
        # Belt and braces. Keep the useful half rather than the whole row.
        conn.execute(
            """
            UPDATE places SET
                address = COALESCE(address, ?), lat = ?, lng = ?,
                resolved_name = ?, match_score = ?, updated_at = datetime('now')
             WHERE id = ?
            """,
            (result["address"], result["lat"], result["lng"],
             result["name"], round(confidence, 3), place_id),
        )

    return duplicate_of


def resolve(conn, key, only_list_id=None, limit=None, pause=0.08,
            on_progress=None):
    """
    Resolves places to coordinates, one text search at a time.

    Args:
        conn (sqlite3.Connection): Open database connection
        key (str): Google Maps API key
        only_list_id (int): Restrict to one list, or None for everything
        limit (int): Maximum places to resolve in this run
        pause (float): Seconds between calls, to stay a polite client
        on_progress (callable): Called with each per-place outcome

    Returns:
        dict: Counts by outcome, plus the number of calls made
    """
    import requests

    todo = pending_places(conn, only_list_id, limit)
    stats = {"resolved": 0, "needs_review": 0, "not_found": 0,
             "errors": 0, "duplicates": 0, "from_name": 0,
             "calls": 0, "total": len(todo)}

    if not todo:
        return stats

    session = requests.Session()
    since_commit = 0

    for row in todo:
        # A place named with raw coordinates needs no lookup and cannot be
        # mismatched, so handle it locally and skip the call entirely
        coords = parse_coordinate_name(row["name"])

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

        result = lookup(session, key, row["name"],
                        bias_to_nyc=bool(row.get("is_local")))
        stats["calls"] += 1

        if result["status"] == "rate_limited":
            # Back off once, then give up rather than hammering the quota
            time.sleep(2)
            result = lookup(session, key, row["name"],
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

        confidence = score_match(row["name"], result["name"],
                                 result.get("address"))

        # An exact name match a long way from where the list says it should
        # be is still the wrong place, so hold it for review
        if row.get("is_local") and result.get("lat") is not None:
            miles = distance_from_nyc(result["lat"], result["lng"])

            if miles is not None and miles > LOCAL_MAX_MILES:
                confidence = min(confidence, 0.4)

        duplicate_of = save_result(conn, row["id"], result, confidence)

        if duplicate_of:
            stats["duplicates"] += 1
        elif confidence >= 0.6:
            stats["resolved"] += 1
        else:
            # A weak name match usually means a chain gave the wrong branch
            stats["needs_review"] += 1

        since_commit += 1

        # Commit in batches so a crash costs a handful of lookups rather
        # than everything done since the run started
        if since_commit >= 25:
            conn.commit()
            since_commit = 0

        if on_progress:
            on_progress(row, result, confidence)

        time.sleep(pause)

    conn.commit()
    return stats


# ========================================================================
#   Review
# ========================================================================

def needs_review(conn):
    """
    Returns everything the resolver was not confident about.

    Three cases end up here. A weak name match, which usually means a
    chain returned the wrong branch. A duplicate, where two saved rows
    resolved to one real place. And anything still unresolved after a run.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Lists keyed weak, duplicates, and unresolved
    """
    def rows(sql):
        return [dict(row) for row in conn.execute(sql)]

    weak = rows("""
        SELECT p.*, (SELECT GROUP_CONCAT(l.name, ', ')
                       FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                      WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
                     (SELECT GROUP_CONCAT(l.name, ', ')
                        FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                       WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names,
                     (SELECT GROUP_CONCAT(t.name, ', ')
                        FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                       WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names
          FROM places p
         WHERE p.match_score IS NOT NULL AND p.match_score < 0.6
           AND p.review_status IS NULL
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.match_score, p.name COLLATE NOCASE
    """)

    duplicates = rows("""
        SELECT p.*, o.name AS other_name,
               (SELECT GROUP_CONCAT(l.name, ', ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
               (SELECT GROUP_CONCAT(l.name, ', ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names,
               (SELECT GROUP_CONCAT(t.name, ', ')
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names
          FROM places p JOIN places o ON o.id = p.duplicate_of
         WHERE p.review_status IS NULL
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.name COLLATE NOCASE
    """)

    unresolved = rows("""
        SELECT p.*, (SELECT GROUP_CONCAT(l.name, ', ')
                       FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                      WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
                     (SELECT GROUP_CONCAT(l.name, ', ')
                        FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                       WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names
          FROM places p
         WHERE p.lat IS NULL AND p.review_status IS NULL
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.name COLLATE NOCASE
         LIMIT 100
    """)

    # A match 2,500 miles from Manhattan is obviously wrong at a glance,
    # so put the number on the card rather than making you open it
    for row in weak + duplicates + unresolved:
        row["miles_from_nyc"] = distance_from_nyc(row.get("lat"), row.get("lng"))
        row["tags"] = [t for t in (row.get("tag_names") or "").split(", ") if t]
        row["hidden_lists"] = [
            n for n in (row.get("hidden_list_names") or "").split(", ") if n
        ]

    # A weak score has two different causes and they read very differently
    # on the card. A name mismatch is "you saved X, Google returned Y" and
    # the fix is picking a name. A distance override is "you saved X,
    # Google also returned X, but 233 miles away" and the fix is confirming
    # whether that's really the place, since the name told us nothing.
    for row in weak:
        saved = (row.get("name") or "").strip().casefold()
        returned = (row.get("resolved_name") or "").strip().casefold()
        row["name_matches"] = bool(saved) and saved == returned

    return {"weak": weak, "duplicates": duplicates, "unresolved": unresolved}


def accept(conn, place_id):
    """
    Marks a flagged match as correct, so it stops being flagged.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        None
    """
    conn.execute(
        "UPDATE places SET review_status = 'accepted', match_score = 1.0,"
        "                  updated_at = datetime('now') WHERE id = ?",
        (place_id,),
    )
    conn.commit()


def rename_to_match(conn, place_id):
    """
    Adopts the name the lookup returned, keeping the one you saved.

    Places get renamed in the real world, and a stale name makes a place
    hard to find later. The name you originally saved is preserved rather
    than overwritten, since that is often how you still think of it.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        dict: The old and new names, or an error
    """
    row = conn.execute(
        "SELECT name, resolved_name, original_name, note"
        "  FROM places WHERE id = ?", (place_id,)
    ).fetchone()

    if not row:
        return {"error": "No such place"}

    if not row["resolved_name"]:
        return {"error": "There is no returned name to adopt"}

    # Only record the original the first time, so renaming twice does not
    # lose what you actually saved
    original = row["original_name"] or row["name"]

    conn.execute(
        """
        UPDATE places SET
            name          = ?,
            original_name = ?,
            review_status = 'accepted',
            match_score   = 1.0,
            updated_at    = datetime('now')
         WHERE id = ?
        """,
        (row["resolved_name"], original, place_id),
    )

    # The search index carries the name, so it has to move too
    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))
    conn.execute(
        "INSERT INTO places_fts (rowid, name, note, summary) VALUES (?, ?, ?, '')",
        (place_id, row["resolved_name"], row["note"] or ""),
    )
    conn.commit()

    return {"was": original, "now": row["resolved_name"]}


def reject(conn, place_id):
    """
    Throws away a wrong match, leaving the place unmapped rather than
    wrong.

    A wrong pin is worse than a missing one, since it sends you to the
    wrong address. The saved name and note are untouched.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        None
    """
    conn.execute(
        """
        UPDATE places SET
            lat = NULL, lng = NULL, place_id = NULL, address = NULL,
            resolved_name = NULL, match_score = NULL, duplicate_of = NULL,
            review_status = 'rejected', updated_at = datetime('now')
         WHERE id = ?
        """,
        (place_id,),
    )
    conn.commit()


def review_count(conn):
    """
    Counts everything the review screen would show.

    The badge and the page must agree, so both read this. A badge that
    over-counts sends you looking for things that are not there, which is
    exactly what a separately written count query did.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: Total places awaiting review, across all three groups
    """
    in_scope = (
        "EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "         WHERE pl.place_id = p.id AND l.archived = 0)"
    )

    return conn.execute(
        f"""
        SELECT COUNT(*) FROM places p
         WHERE p.review_status IS NULL
           AND {in_scope}
           AND (p.match_score < 0.6
                OR p.duplicate_of IS NOT NULL
                OR p.lat IS NULL)
        """
    ).fetchone()[0]
