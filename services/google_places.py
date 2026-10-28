# ========================================================================
#   About This File
# ========================================================================

"""
Every call to Google Places API (New): text search, Place Details, and
nearby search, plus reading the fields out of Google's replies. Also
finds the richer listing behind a bare map pin.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
import requests

# Local
from services import geo, place_matching



# ========================================================================
#   Global Variables
# ========================================================================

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

# Only what the Quick Add place picker shows
PICKER_FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,places.location,"
    "places.businessStatus,places.primaryTypeDisplayName,places.rating,"
    "places.userRatingCount"
)

# Fetching Google's full Place Details
DETAILS_ENDPOINT   = "https://places.googleapis.com/v1/places"

DETAILS_FIELD_MASK = ("displayName,formattedAddress,businessStatus,location,"
                      + ENTERPRISE_ATMOSPHERE_FIELDS)

# Biasing a search toward New York
NYC_RADIUS_M       = 50000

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
            "circle": {"center": geo.NYC_CENTER, "radius": NYC_RADIUS_M}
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
    field_mask:  str         = FIELD_MASK,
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
        field_mask (str): Which fields Google returns, FIELD_MASK by default

    Returns:
        dict: {"status": "ok", "candidates": [...]} with each candidate carrying the same fields parse_place_fields() returns plus place_id/name/lat/lng, or a status describing why not
    """

    body = {"textQuery": query, "pageSize": min(max(int(limit), 1), 20)}

    if restriction:
        body["locationRestriction"] = restriction
    elif bias_to_nyc:
        body["locationBias"] = {
            "circle": {"center": geo.NYC_CENTER, "radius": NYC_RADIUS_M}
        }

    try:
        response = session.post(
            ENDPOINT,
            headers = {
                "Content-Type":     "application/json",
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": field_mask,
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
        dict: {"status": "ok", "lat", "lng", ...every field parse_place_fields returns}, or a status describing why not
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

    location = payload.get("location", {}) or {}

    return {
        "status": "ok",
        "name":   (payload.get("displayName") or {}).get("text"),
        "lat":    location.get("latitude"),
        "lng":    location.get("longitude"),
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

    score = place_matching.score_match(name, candidate.get("name"), candidate.get("address"))
    if score < RICHER_MATCH_MIN_SCORE:
        return None

    distance = geo.miles_between(lat, lng, candidate.get("lat"), candidate.get("lng"))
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