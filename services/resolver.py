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
import logging
import re
import sqlite3
import time
from collections.abc import Callable

# Third party
import requests



# ========================================================================
#   Global Variables
# ========================================================================

logger = logging.getLogger(__name__)

# Coordinates hidden in a saved name
DMS_RE = re.compile(
    r"(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([NS])"
    r"[\s,]+(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([EW])",
    re.I,
)

# Searching Google Places by text
ENDPOINT                     = "https://places.googleapis.com/v1/places:searchText"

ENTERPRISE_ATMOSPHERE_FIELDS = (
    "editorialSummary,rating,userRatingCount,regularOpeningHours,websiteUri,"
    "nationalPhoneNumber,accessibilityOptions,servesCoffee,servesBeer,"
    "servesWine,servesCocktails,goodForChildren,priceLevel,generativeSummary,"
    "reviewSummary,restroom,outdoorSeating,delivery,takeout,dineIn,"
    "reservable,allowsDogs,parkingOptions,paymentOptions,"
    "primaryTypeDisplayName"
)

FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,places.location,"
    "places.businessStatus,"
    + ",".join(f"places.{f}" for f in ENTERPRISE_ATMOSPHERE_FIELDS.split(","))
)

# Fetching Google's full Place Details
DETAILS_ENDPOINT   = "https://places.googleapis.com/v1/places"

DETAILS_FIELD_MASK = ("displayName,formattedAddress,businessStatus,"
                      + ENTERPRISE_ATMOSPHERE_FIELDS)

# Biasing a search toward New York
NYC_CENTER         = {"latitude": 40.7580, "longitude": -73.9855}
NYC_RADIUS_M       = 50000

# Matching thresholds
MIN_CONFIDENCE     = 0.6
LOCAL_MAX_MILES    = 150

# Matching a name against a street address
ADDRESS_RE         = re.compile(
    r"^\s*\d+[a-z]?[\s,-]", re.I
)
STREET_WORDS         = {"st", "street", "ave", "avenue", "rd", "road", "blvd", "dr",
                        "drive", "ln", "lane", "ct", "court", "pl", "place", "way",
                        "cres", "crescent", "ter", "terrace", "pkwy", "hwy", "cir"}

# Google's price-level labels
PRICE_LEVEL_TO_COUNT = {
    "PRICE_LEVEL_FREE":           0,
    "PRICE_LEVEL_INEXPENSIVE":    1,
    "PRICE_LEVEL_MODERATE":       2,
    "PRICE_LEVEL_EXPENSIVE":      3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}

# Upgrading a bare-geocode shell to a real listing
LISTING_SUBSTANCE_FIELDS = (
    "rating", "primary_type_label", "opening_hours", "website_url",
    "phone", "description", "generative_summary",
)
RICHER_MATCH_MAX_MILES = 2.0
RICHER_MATCH_MIN_SCORE = 0.85
RICHER_NEARBY_RADIUS_M = 1500

NEARBY_ENDPOINT        = "https://places.googleapis.com/v1/places:searchNearby"

# The fields a full Place Details fetch populates
PLACE_DETAIL_FIELDS    = (
    "address", "primary_type_label", "description", "rating", "rating_count", "opening_hours",
    "website_url", "phone", "wheelchair_accessible", "serves_coffee",
    "serves_alcohol", "good_for_children", "price_level",
    "generative_summary", "review_summary", "restroom", "outdoor_seating",
    "delivery", "takeout", "dine_in", "reservable", "allows_dogs",
    "parking_options", "payment_options",
)

# The fields a Google-details refresh clears first
ENTITY_FIELDS = (
    "resolved_name", "original_name", "primary_type_label", "rating",
    "rating_count", "opening_hours", "website_url", "phone",
    "generative_summary", "review_summary", "price_level",
    "business_status", "details_fetched_at",
)



# ========================================================================
#   Coordinate Names
# ========================================================================

def parse_coordinate_name(name: str) -> tuple | None:
    """
    Reads a place name that is itself a coordinate

    Args:
        name (str): The saved place name

    Returns:
        tuple | None: (lat, lng), or None when the name is not a coordinate
    """

    match = DMS_RE.search(name or "")

    if not match:
        return None

    def to_decimal(deg: str, minute: str, second: str, hemisphere: str) -> float:
        """
        Converts degrees, minutes, and seconds to a signed decimal degree

        Args:
            deg (str): Whole degrees
            minute (str): Whole minutes
            second (str): Seconds, possibly fractional
            hemisphere (str): N, S, E, or W, where S and W make the value negative

        Returns:
            float: The signed decimal degrees
        """

        value = int(deg) + int(minute) / 60 + float(second) / 3600
        return -value if hemisphere.upper() in ("S", "W") else value

    return (
        to_decimal(match.group(1), match.group(2), match.group(3), match.group(4)),
        to_decimal(match.group(5), match.group(6), match.group(7), match.group(8)),
    )



# ========================================================================
#   Matching Names
# ========================================================================

def normalize(name: str) -> str:
    """
    Reduces a place name to a comparable form

    Args:
        name (str): A place name from either side of the comparison

    Returns:
        str: Lowercased, punctuation stripped, spacing collapsed
    """

    text = (name or "").lower()
    text = re.sub(r"&", " and ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def looks_like_address(name: str) -> bool:
    """
    Says whether a saved name reads as a street address

    Args:
        name (str): The saved place name

    Returns:
        bool: True when it starts with a number and names a street
    """

    if not ADDRESS_RE.match(name or ""):
        return False

    return bool(set(normalize(name).split()) & STREET_WORDS)


def last_street_word(name: str) -> str | None:
    """
    Returns the street type at the end of an address, if there is one

    Args:
        name (str): An address or address fragment

    Returns:
        str | None: The trailing street word, or None
    """

    words = [w for w in normalize(name).split() if w in STREET_WORDS]
    return words[-1] if words else None


def text_overlap(a: str, b: str) -> float:
    """
    Scores how much of one string's wording survives in another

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


def score_match(saved_name: str, returned_name: str, returned_address: str | None = None) -> float:
    """
    Judges how well a search result matches what we asked for

    Args:
        saved_name (str): The name from your saved list
        returned_name (str): The name Google returned
        returned_address (str | None): The address Google returned, or None

    Returns:
        float: 1.0 for a confident match, down to 0.0 for none
    """

    by_name = text_overlap(saved_name, returned_name)

    if not returned_address:
        return by_name

    street     = returned_address.split(",")[0]
    by_address = text_overlap(saved_name, street)

    if looks_like_address(saved_name):
        score = max(by_address, by_name * 0.5)

        saved_type  = last_street_word(saved_name)
        street_type = last_street_word(street)

        if saved_type and street_type and saved_type != street_type:
            score *= 0.4

        return score

    return max(by_name, by_address)



# ========================================================================
#   Parsing Google's Payload
# ========================================================================

def _bool_or_none(value: bool | None) -> int | None:
    """
    Passes a boolean through as 1/0 for SQLite

    Args:
        value (bool | None): Whatever the JSON payload had at that key, or None if absent

    Returns:
        int | None: 1 or 0, or None when the field was not in the response
    """

    return None if value is None else (1 if value else 0)


def parse_place_fields(payload: dict) -> dict:
    """
    Reads every Enterprise + Atmosphere field out of one Place resource

    Args:
        payload (dict): One place object, from either endpoint

    Returns:
        dict: Every field this app tracks, keyed to match the places table
    """

    import json as json_module

    editorial           = payload.get("editorialSummary") or {}
    generative          = payload.get("generativeSummary") or {}
    generative_overview = generative.get("overview") or {}
    review_summary      = payload.get("reviewSummary") or {}
    review_summary_text = review_summary.get("text") or {}
    hours               = payload.get("regularOpeningHours") or {}
    accessibility       = payload.get("accessibilityOptions") or {}
    parking             = payload.get("parkingOptions")
    payment             = payload.get("paymentOptions")

    beer           = payload.get("servesBeer")
    wine           = payload.get("servesWine")
    cocktails      = payload.get("servesCocktails")
    alcohol_fields = [beer, wine, cocktails]

    if any(f is True for f in alcohol_fields):
        serves_alcohol = 1
    elif all(f is False for f in alcohol_fields):
        serves_alcohol = 0
    else:
        serves_alcohol = None

    raw_price_level = payload.get("priceLevel")

    return {
        "address":               payload.get("formattedAddress"),
        "business_status":       payload.get("businessStatus"),
        "primary_type_label":    (payload.get("primaryTypeDisplayName") or {}).get("text"),
        "description":           editorial.get("text"),
        "rating":                payload.get("rating"),
        "rating_count":          payload.get("userRatingCount"),
        "opening_hours":         (json_module.dumps(hours["weekdayDescriptions"])
                                  if hours.get("weekdayDescriptions") else None),
        "website_url":           payload.get("websiteUri"),
        "phone":                 payload.get("nationalPhoneNumber"),
        "wheelchair_accessible": _bool_or_none(
            accessibility.get("wheelchairAccessibleEntrance")
        ),
        "serves_coffee":         _bool_or_none(payload.get("servesCoffee")),
        "serves_alcohol":        serves_alcohol,
        "good_for_children":     _bool_or_none(payload.get("goodForChildren")),
        "price_level":           PRICE_LEVEL_TO_COUNT.get(raw_price_level),
        "generative_summary":    generative_overview.get("text"),
        "review_summary":        review_summary_text.get("text"),
        "restroom":              _bool_or_none(payload.get("restroom")),
        "outdoor_seating":       _bool_or_none(payload.get("outdoorSeating")),
        "delivery":              _bool_or_none(payload.get("delivery")),
        "takeout":               _bool_or_none(payload.get("takeout")),
        "dine_in":               _bool_or_none(payload.get("dineIn")),
        "reservable":            _bool_or_none(payload.get("reservable")),
        "allows_dogs":           _bool_or_none(payload.get("allowsDogs")),
        "parking_options":       json_module.dumps(parking) if parking else None,
        "payment_options":       json_module.dumps(payment) if payment else None,
    }



# ========================================================================
#   Text Search
# ========================================================================

def lookup(
    session:     requests.Session,
    key:         str,
    name:        str,
    bias_to_nyc: bool = True,
    timeout:     int  = 20,
) -> dict:
    """
    Runs one text search and returns the best candidate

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
            headers = {
                "Content-Type":     "application/json",
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json    = body,
            timeout = timeout,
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

    best     = places[0]
    location = best.get("location", {}) or {}

    return {
        "status":          "ok",
        "place_id":        best.get("id"),
        "name":            (best.get("displayName", {}) or {}).get("text"),
        "lat":             location.get("latitude"),
        "lng":             location.get("longitude"),
        "business_status": best.get("businessStatus"),
        "candidates":      len(places),
        **parse_place_fields(best),
    }


def text_search_candidates(
    session:     requests.Session,
    key:         str,
    query:       str,
    bias_to_nyc: bool        = True,
    limit:       int         = 10,
    restriction: dict | None = None,
) -> dict:
    """
    Runs one text search and returns several candidates

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        query (str): What to search for, e.g. "birria tacos"
        bias_to_nyc (bool): Search around New York first
        limit (int): Maximum candidates to return
        restriction (dict | None): A Places locationRestriction body confining the search to a rectangle (see services/geo.py); a hard filter that wins over the bias above when both are given, since an instruction beats a preference, or None

    Returns:
        dict: {"status": "ok", "candidates": [...]} with each candidate carrying the same fields parse_place_fields() returns plus place_id/name/lat/lng, or a status describing why not
    """

    body = {"textQuery": query, "pageSize": min(max(int(limit), 1), 20)}

    if restriction:
        body["locationRestriction"] = restriction
    elif bias_to_nyc:
        body["locationBias"] = {
            "circle": {"center": NYC_CENTER, "radius": NYC_RADIUS_M}
        }

    try:
        response = session.post(
            ENDPOINT,
            headers = {
                "Content-Type":     "application/json",
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json    = body,
            timeout = 20,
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

    candidates = []
    for place in places[:limit]:
        location = place.get("location", {}) or {}
        candidates.append({
            "place_id": place.get("id"),
            "name":     (place.get("displayName", {}) or {}).get("text"),
            "lat":      location.get("latitude"),
            "lng":      location.get("longitude"),
            **parse_place_fields(place),
        })

    return {"status": "ok", "candidates": candidates}



# ========================================================================
#   Place Details
# ========================================================================

def fetch_place_details(
    session:         requests.Session,
    key:             str,
    google_place_id: str,
    timeout:         int = 20,
) -> dict:
    """
    Fetches everything Google's Place Details knows for a resolved place

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        google_place_id (str): The place's Google place_id, already on file
        timeout (int): Seconds to wait

    Returns:
        dict: {"status": "ok", ...every field parse_place_fields returns}, or a status describing why not
    """

    try:
        response = session.get(
            f"{DETAILS_ENDPOINT}/{google_place_id}",
            headers = {
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": DETAILS_FIELD_MASK,
            },
            timeout = timeout,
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
        payload = response.json()
    except ValueError:
        return {"status": "error", "detail": "Response was not JSON"}

    return {
        "status": "ok",
        "name":   (payload.get("displayName") or {}).get("text"),
        **parse_place_fields(payload),
    }



# ========================================================================
#   Upgrading a Shell Listing
# ========================================================================

def is_bare_geocode(result: dict) -> bool:
    """
    Decides whether a details answer carries no listing substance at all

    Args:
        result (dict): A fetch_place_details() or lookup() result

    Returns:
        bool: True when every substance field is empty
    """

    return not any(result.get(field) for field in LISTING_SUBSTANCE_FIELDS)


def _upgrade_candidate_ok(
    candidate: dict,
    shell_id:  str,
    name:      str,
    lat:       float,
    lng:       float,
) -> float | None:
    """
    Decides whether a search result may replace a bare-geocode entity

    Args:
        candidate (dict): One search result carrying place_id, name, lat, lng, and the parse_place_fields() fields
        shell_id (str): The bare entity being replaced
        name (str): The name asked about
        lat (float): The link's own latitude
        lng (float): The link's own longitude

    Returns:
        float | None: The candidate's match score when every guard passes, None otherwise
    """

    if (not candidate or not candidate.get("place_id")
            or candidate["place_id"] == shell_id
            or is_bare_geocode(candidate)):
        return None

    score = score_match(name, candidate.get("name"), candidate.get("address"))
    if score < RICHER_MATCH_MIN_SCORE:
        return None

    distance = miles_between(lat, lng, candidate.get("lat"), candidate.get("lng"))
    if distance is None or distance > RICHER_MATCH_MAX_MILES:
        return None

    return score


def search_nearby_candidates(
    session:  requests.Session,
    key:      str,
    lat:      float,
    lng:      float,
    radius_m: int = RICHER_NEARBY_RADIUS_M,
    limit:    int = 20,
    timeout:  int = 20,
) -> dict:
    """
    Returns the prominent places around a point, regardless of type or name

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        lat (float): Center latitude
        lng (float): Center longitude
        radius_m (int): Search radius in meters
        limit (int): Maximum places to return (Google caps at 20)
        timeout (int): Seconds to wait

    Returns:
        dict: {"status": "ok", "candidates": [...]} in the same shape text_search_candidates() returns, or a status describing why not
    """

    body = {
        "locationRestriction": {
            "circle": {"center": {"latitude": lat, "longitude": lng},
                       "radius": radius_m}
        },
        "maxResultCount":      min(max(int(limit), 1), 20),
    }

    try:
        response = session.post(
            NEARBY_ENDPOINT,
            headers = {
                "Content-Type":     "application/json",
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json    = body,
            timeout = timeout,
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

    candidates = []
    for place in places:
        location = place.get("location", {}) or {}
        candidates.append({
            "place_id": place.get("id"),
            "name":     (place.get("displayName", {}) or {}).get("text"),
            "lat":      location.get("latitude"),
            "lng":      location.get("longitude"),
            **parse_place_fields(place),
        })

    return {"status": "ok", "candidates": candidates}


def fetch_richest_details(
    session:         requests.Session,
    key:             str,
    google_place_id: str,
    name:            str | None   = None,
    lat:             float | None = None,
    lng:             float | None = None,
    timeout:         int          = 20,
) -> tuple:
    """
    Fetches an entity's details, upgrading an empty shell to the real listing

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        google_place_id (str): The entity the link names
        name (str | None): The place name, for the upgrade search, None skips any upgrade
        lat (float | None): The link's own latitude, anchoring the search and the distance guard, None (with lng) skips any upgrade
        lng (float | None): The link's own longitude
        timeout (int): Seconds to wait per call

    Returns:
        tuple: (result, google_place_id), the details answer and the id it describes, which is the upgraded listing's id when an upgrade happened and the original otherwise
    """

    result = fetch_place_details(session, key, google_place_id, timeout)

    if not result or result.get("status") != "ok":
        return result, google_place_id

    if not name or lat is None or lng is None or not is_bare_geocode(result):
        return result, google_place_id

    # First attempt: the straight name search
    candidate = lookup(session, key, name, timeout=timeout)
    if (candidate and candidate.get("status") == "ok"
            and _upgrade_candidate_ok(candidate, google_place_id,
                                      name, lat, lng) is not None):
        return candidate, candidate["place_id"]

    nearby = search_nearby_candidates(session, key, lat, lng,
                                      timeout=timeout)
    best, best_score = None, None
    for option in (nearby.get("candidates") or []):
        score = _upgrade_candidate_ok(option, google_place_id, name, lat, lng)
        if score is not None and (best_score is None or score > best_score):
            best, best_score = option, score

    if best:
        return {**best, "status": "ok"}, best["place_id"]

    return result, google_place_id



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
        result = fetch_place_details(session, key, row["place_id"])
        stats["calls"] += 1

        if result["status"] == "rate_limited":
            time.sleep(2)
            result = fetch_place_details(session, key, row["place_id"])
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
#   Geo Math
# ========================================================================

def miles_between(lat1: float, lng1: float, lat2: float, lng2: float) -> float | None:
    """
    Miles between two points

    Args:
        lat1 (float): First latitude
        lng1 (float): First longitude
        lat2 (float): Second latitude
        lng2 (float): Second longitude

    Returns:
        float | None: Distance in miles, or None when a coordinate is missing
    """

    import math

    if None in (lat1, lng1, lat2, lng2):
        return None

    d_lat, d_lng = math.radians(lat2 - lat1), math.radians(lng2 - lng1)

    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(d_lng / 2) ** 2)

    return 3958.8 * 2 * math.asin(math.sqrt(a))


def distance_from_nyc(lat: float, lng: float) -> float | None:
    """
    Miles between a point and midtown Manhattan

    Args:
        lat (float): Latitude
        lng (float): Longitude

    Returns:
        float | None: Distance in miles, or None when a coordinate is missing
    """

    return miles_between(NYC_CENTER["latitude"], NYC_CENTER["longitude"],
                         lat, lng)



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
            # Back off once on rate limit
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



# ========================================================================
#   Review
# ========================================================================

def needs_review(conn: sqlite3.Connection) -> dict:
    """
    Returns everything the resolver was not confident about

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Lists keyed weak, duplicates, and unresolved
    """

    def rows(sql: str) -> list:
        """
        Runs a query and returns every row as a dict

        Args:
            sql (str): The SELECT to run

        Returns:
            list: One dict per row
        """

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
        SELECT p.*, o.name AS other_name, o.note AS other_note,
               o.resolved_name AS other_resolved_name,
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

    for row in weak + duplicates + unresolved:
        row["miles_from_nyc"] = distance_from_nyc(row.get("lat"), row.get("lng"))
        row["tags"]           = [t for t in (row.get("tag_names") or "").split(", ") if t]
        row["hidden_lists"]   = [
            n for n in (row.get("hidden_list_names") or "").split(", ") if n
        ]

    for row in weak:
        saved    = (row.get("name") or "").strip().casefold()
        returned = (row.get("resolved_name") or "").strip().casefold()
        row["name_matches"] = bool(saved) and saved == returned

    groups_by_primary = {}
    group_order       = []

    for row in duplicates:
        key = row["duplicate_of"]

        if key not in groups_by_primary:
            groups_by_primary[key] = {
                "primary_id":   key,
                "primary_name": row["other_name"],
                "primary_note": row["other_note"],
                "primary_resolved_name": row["other_resolved_name"],
                "address":      row.get("address"),
                "rows":         [],
            }
            group_order.append(key)

        groups_by_primary[key]["rows"].append(row)

    duplicate_groups = []

    for key in group_order:
        group = groups_by_primary[key]

        notes = []
        seen  = set()

        primary_note = (group["primary_note"] or "").strip()
        if primary_note:
            notes.append(primary_note)
            seen.add(primary_note)

        for dup_row in group["rows"]:
            text = (dup_row.get("note") or "").strip()
            if text and text not in seen:
                notes.append(text)
                seen.add(text)

        group["notes"]         = notes
        group["note_conflict"] = len(notes) > 1
        group["merge_default"] = "\n\n".join(notes)
        group["ids"]           = ",".join(str(dup_row["id"]) for dup_row in group["rows"])

        names      = []
        seen_names = set()

        def add_name(value: str) -> None:
            """
            Adds one name to the picker list unless it is blank or already present, ignoring case

            Args:
                value (str): A candidate name

            Returns:
                None
            """

            value = (value or "").strip()
            key   = value.casefold()
            if value and key not in seen_names:
                names.append(value)
                seen_names.add(key)

        add_name(group["primary_name"])
        add_name(group["primary_resolved_name"])
        for dup_row in group["rows"]:
            add_name(dup_row.get("name"))
            add_name(dup_row.get("resolved_name"))

        group["name_options"] = names
        duplicate_groups.append(group)

    return {
        "weak":             weak,
        "duplicates":       duplicates,
        "duplicate_groups": duplicate_groups,
        "unresolved":       unresolved,
    }


def accept(conn: sqlite3.Connection, place_id: int) -> None:
    """
    Marks a flagged match as correct, so it stops being flagged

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


def rename_to_match(conn: sqlite3.Connection, place_id: int) -> dict:
    """
    Adopts the name the lookup returned, keeping the one you saved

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

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)
    conn.commit()

    return {"was": original, "now": row["resolved_name"]}


def reject(conn: sqlite3.Connection, place_id: int) -> None:
    """
    Throws away a wrong match, leaving the place unmapped rather than wrong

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


def mark_okay(
    conn:     sqlite3.Connection,
    place_id: int,
    name:     str | None = None,
    address:  str | None = None,
) -> dict:
    """
    Confirms an unresolved place is real and stops flagging it

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        name (str | None): The label to confirm it under. Required, see above
        address (str | None): The address you confirmed, or None to leave it as is

    Returns:
        dict: {"error": "..."} when there was nothing to confirm or no label was given, {"ok": True} once the place is confirmed
    """

    clean_name = (name or "").strip()
    if not clean_name:
        return {"error": "Add a label before confirming"}

    row = conn.execute(
        "SELECT name, original_name, note FROM places WHERE id = ?",
        (place_id,),
    ).fetchone()
    if not row:
        return {"error": "No such place"}

    clean_address = address.strip() if address else None

    original = row["original_name"] or row["name"]

    conn.execute(
        """
        UPDATE places SET
            name          = ?,
            original_name = ?,
            review_status = 'accepted',
            address       = COALESCE(?, address),
            updated_at    = datetime('now')
         WHERE id = ?
        """,
        (clean_name, original, clean_address, place_id),
    )

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)
    conn.commit()
    return {"ok": True}


def review_count(conn: sqlite3.Connection) -> int:
    """
    Counts everything the review screen would show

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



# ========================================================================
#   Google Maps Links
# ========================================================================

def resolve_maps_url(url: str | None, timeout: int = 8) -> tuple:
    """
    Parses whatever identifiers a Google Maps link carries

    Args:
        url (str | None): A Google Maps URL, or None
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        tuple: (parsed, resolved_url), parse_maps_url()'s shape for the identifiers, all None when the URL is empty or nothing could be resolved, and the final URL a short link expanded to, unchanged when it was not a short link or expansion failed
    """

    from urllib.parse import urlparse

    from services.importers import parse_maps_url

    if not url:
        return parse_maps_url(None), url

    parsed       = parse_maps_url(url)
    resolved_url = url

    if parsed["lat"] is None:
        host = (urlparse(url).netloc or "").lower()
        if host.endswith("goo.gl") or host == "g.co":
            try:
                response     = requests.get(url, allow_redirects=True,
                                            timeout=timeout)
                resolved_url = response.url
                parsed       = parse_maps_url(resolved_url)
            except Exception:
                logger.warning("Could not expand short Maps link %s", url,
                                exc_info=True)

    return parsed, resolved_url


def adopt_pin_from_maps_url(
    conn:     sqlite3.Connection,
    place_id: int,
    url:      str | None,
    timeout:  int = 8,
) -> bool:
    """
    Adopts a hand-pasted Google Maps link as this place's confirmed pin

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        url (str | None): The pasted Google Maps URL, or None
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        bool: True when a pin was adopted
    """

    if not url:
        return False

    parsed, _ = resolve_maps_url(url, timeout)

    if parsed["lat"] is None or parsed["lng"] is None:
        return False

    google_id = parsed["place_id"]
    if google_id and conn.execute(
        "SELECT 1 FROM places WHERE place_id = ? AND id != ?",
        (google_id, place_id),
    ).fetchone():
        google_id = None

    conn.execute(
        """
        UPDATE places SET
            lat = ?,
            lng = ?,
            place_id = COALESCE(place_id, ?),
            review_status = 'accepted',
            updated_at = datetime('now')
         WHERE id = ?
        """,
        (parsed["lat"], parsed["lng"], google_id, place_id),
    )
    conn.commit()

    return True


def refresh_google_details(
    conn:            sqlite3.Connection,
    place_id:        int,
    google_place_id: str,
    api_key:         str,
    session:         requests.Session | None = None,
    result:          dict | None             = None,
) -> dict:
    """
    Points a listing at a Google entity and re-fetches everything about it

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id
        google_place_id (str): The Google entity to fetch and adopt
        api_key (str): Google Maps API key
        session (requests.Session | None): Reused connection, or None to make one
        result (dict | None): An answer already fetched for this id (see fetch_richest_details), so the caller's call is not repeated, None fetches here

    Returns:
        dict: {"details": "saved", "shared_with": str|None} on success, where shared_with names the listing that owns the Google id when this one is riding along on it, or {"details": <status>} describing why not
    """

    if not api_key or not google_place_id:
        return {"details": "no_key" if not api_key else "no_id"}

    clash = conn.execute(
        "SELECT name FROM places WHERE place_id = ? AND id != ?",
        (google_place_id, place_id),
    ).fetchone()

    if result is None:
        if session is None:
            session = requests.Session()

        result = fetch_place_details(session, api_key, google_place_id)

    if not result or result.get("status") != "ok":
        return {"details": (result or {}).get("status") or "error"}

    from services.importers import cid_from_place_id

    blanks = ", ".join("%s = NULL" % field for field in ENTITY_FIELDS)
    if clash:
        conn.execute(
            f"UPDATE places SET {blanks} WHERE id = ?", (place_id,)
        )
    else:
        conn.execute(
            f"UPDATE places SET place_id = ?, cid = COALESCE(cid, ?), {blanks}"
            "  WHERE id = ?",
            (google_place_id, cid_from_place_id(google_place_id), place_id),
        )

    save_place_details(conn, place_id, result)

    if result.get("name"):
        conn.execute(
            "UPDATE places SET resolved_name = ? WHERE id = ?",
            (result["name"], place_id),
        )
    conn.commit()

    return {"details": "saved",
            "shared_with": clash["name"] if clash else None}


def refresh_from_maps_url(
    conn:     sqlite3.Connection,
    place_id: int,
    url:      str,
    api_key:  str | None              = None,
    session:  requests.Session | None = None,
    timeout:  int                     = 8,
) -> dict:
    """
    Makes a listing match the Google Maps link just attached to it

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id
        url (str): The pasted Google Maps URL
        api_key (str | None): Google Maps API key, or None to stop after the free pin adoption
        session (requests.Session | None): Reused connection, or None to make one
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        dict: {"pinned": bool, "details": str, "shared_with": str|None} with the same details vocabulary refresh_google_details uses
    """

    pinned = adopt_pin_from_maps_url(conn, place_id, url, timeout)

    outcome = {"pinned": pinned, "details": "no_id", "shared_with": None}

    if not api_key:
        outcome["details"] = "no_key"
        return outcome

    parsed, _ = resolve_maps_url(url, timeout)
    google_id = parsed["place_id"]

    row = conn.execute(
        "SELECT place_id, name, lat, lng FROM places WHERE id = ?",
        (place_id,),
    ).fetchone()

    if not google_id:
        google_id = row["place_id"] if row else None

    if not google_id:
        return outcome

    if session is None:
        session = requests.Session()

    name = parsed["name"] or (row["name"] if row else None)
    lat  = parsed["lat"] if parsed["lat"] is not None else (row["lat"] if row else None)
    lng  = parsed["lng"] if parsed["lng"] is not None else (row["lng"] if row else None)

    result, final_id = fetch_richest_details(
        session, api_key, google_id, name=name, lat=lat, lng=lng
    )

    outcome.update(refresh_google_details(
        conn, place_id, final_id, api_key, session=session, result=result
    ))
    return outcome



# ========================================================================
#   Deleting and Merging
# ========================================================================

def delete_place(conn: sqlite3.Connection, place_id: int, tombstone: bool = True) -> None:
    """
    Removes a place from the library for good

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tombstone (bool): Whether to record the deletion for the sync. False when the sync itself is the one deleting, since it is already carrying the tombstone that sent it here.

    Returns:
        None
    """

    if tombstone:
        from services           import tombstones
        from services.importers import parse_maps_url

        row = conn.execute(
            "SELECT place_id, cid, name, lat, lng, maps_url,"
            "       maps_url_override FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        if row:
            google_id, cid = row["place_id"], row["cid"]
            if not google_id and not cid:
                for url in (row["maps_url_override"], row["maps_url"]):
                    parsed    = parse_maps_url(url)
                    google_id = google_id or parsed["place_id"]
                    cid       = cid or parsed["cid"]
                    if google_id or cid:
                        break

            tombstones.record(conn, google_id, cid=cid, name=row["name"],
                              lat=row["lat"], lng=row["lng"])

    conn.execute("DELETE FROM quick_saves WHERE added_place_id = ?", (place_id,))

    # Deleting the row cascades to related tables
    conn.execute("DELETE FROM places WHERE id = ?", (place_id,))
    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))
    conn.commit()


def consolidate(
    conn:     sqlite3.Connection,
    place_id: int,
    note:     str | None = None,
    name:     str | None = None,
) -> dict:
    """
    Folds a flagged duplicate into the place it duplicates

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The duplicate row id, the one with duplicate_of set
        note (str | None): The note to keep, when you had to pick one. None leaves it to whichever row already had one.
        name (str | None): The name the surviving row should carry. None leaves it exactly as it already was.

    Returns:
        dict: {"error": ...}, or {"kept": primary id, "removed": place_id}
    """

    dup = conn.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()

    if not dup or not dup["duplicate_of"]:
        return {"error": "Not a flagged duplicate"}

    primary_id = dup["duplicate_of"]

    conn.execute(
        "INSERT OR IGNORE INTO place_lists (place_id, list_id)"
        " SELECT ?, list_id FROM place_lists WHERE place_id = ?",
        (primary_id, place_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO place_tags (place_id, tag_id, source, created_at)"
        " SELECT ?, tag_id, source, created_at FROM place_tags WHERE place_id = ?",
        (primary_id, place_id),
    )

    # No uniqueness collision to avoid
    conn.execute(
        "UPDATE visits SET place_id = ? WHERE place_id = ?",
        (primary_id, place_id),
    )

    conn.execute(
        """
        UPDATE dishes SET mention_count = mention_count + (
            SELECT mention_count FROM dishes AS d
             WHERE d.place_id = ? AND d.dish = dishes.dish
        )
        WHERE place_id = ? AND dish IN (
            SELECT dish FROM dishes WHERE place_id = ?
        )
        """,
        (place_id, primary_id, place_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO dishes (place_id, dish, mention_count)"
        " SELECT ?, dish, mention_count FROM dishes WHERE place_id = ?",
        (primary_id, place_id),
    )

    if name and name.strip():
        new_name = name.strip()
        current  = conn.execute(
            "SELECT name, original_name FROM places WHERE id = ?", (primary_id,)
        ).fetchone()

        if current and current["name"] != new_name:
            original = current["original_name"] or current["name"]
            conn.execute(
                "UPDATE places SET name = ?, original_name = ?,"
                "                  updated_at = datetime('now') WHERE id = ?",
                (new_name, original, primary_id),
            )

    explicit_note = (note.strip() or None) if note is not None else None

    conn.execute(
        """
        UPDATE places SET
            note       = COALESCE(?, NULLIF(note, ''), NULLIF(?, '')),
            maps_url   = COALESCE(maps_url, ?),
            media_url  = COALESCE(media_url, ?),
            media_kind = COALESCE(media_kind, ?),
            updated_at = datetime('now')
         WHERE id = ?
        """,
        (explicit_note, dup["note"],
         dup["maps_url"], dup["media_url"], dup["media_kind"], primary_id),
    )

    from services           import tombstones
    from services.importers import cid_from_place_id

    keeper = conn.execute(
        "SELECT place_id, cid FROM places WHERE id = ?", (primary_id,)
    ).fetchone()
    keeper_keys = {keeper["place_id"], keeper["cid"],
                   cid_from_place_id(keeper["place_id"]) if keeper["place_id"] else None}

    dead_id  = dup["place_id"] if dup["place_id"] not in keeper_keys else None
    dead_cid = dup["cid"] if dup["cid"] not in keeper_keys else None
    if dead_id and not dead_cid:
        derived = cid_from_place_id(dead_id)
        if derived in keeper_keys:
            dead_id = None
        else:
            dead_cid = derived

    if dead_id or dead_cid:
        tombstones.record(conn, dead_id, cid=dead_cid, name=dup["name"],
                          derive_cid=False)

    conn.execute("DELETE FROM places WHERE id = ?", (place_id,))
    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, primary_id)

    conn.commit()
    return {"kept": primary_id, "removed": place_id}


def consolidate_many(
    conn:          sqlite3.Connection,
    duplicate_ids: list,
    note:          str | None = None,
    name:          str | None = None,
) -> list:
    """
    Consolidates every duplicate of one place in a single submit

    Args:
        conn (sqlite3.Connection): Open database connection
        duplicate_ids (list): The duplicate row ids to fold in
        note (str | None): The note to keep, or None to let each merge decide on its own
        name (str | None): The name the surviving row should carry, or None to leave it exactly as it already was

    Returns:
        list: The result dict from each consolidate() call, in order
    """

    return [
        consolidate(conn, dup_id, note=note, name=name)
        for dup_id in duplicate_ids
    ]