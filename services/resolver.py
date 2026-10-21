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

import logging
import re
import sqlite3
import time

logger = logging.getLogger(__name__)

DMS_RE = re.compile(
    r"(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([NS])"
    r"[\s,]+(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([EW])",
    re.I,
)


def parse_coordinate_name(name):
    """
    Reads a place name that is itself a coordinate

    Args:
        name (str): The saved place name

    Returns:
        tuple: (lat, lng), or None when the name is not a coordinate
    """
    match = DMS_RE.search(name or "")

    if not match:
        return None

    def to_decimal(deg, minute, second, hemisphere):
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

ENDPOINT = "https://places.googleapis.com/v1/places:searchText"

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

DETAILS_FIELD_MASK = ("displayName,formattedAddress,businessStatus,"
                      + ENTERPRISE_ATMOSPHERE_FIELDS)

NYC_CENTER = {"latitude": 40.7580, "longitude": -73.9855}
NYC_RADIUS_M = 50000

MIN_CONFIDENCE = 0.6

LOCAL_MAX_MILES = 150


def normalize(name):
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


ADDRESS_RE = re.compile(
    r"^\s*\d+[a-z]?[\s,-]", re.I
)
STREET_WORDS = {"st", "street", "ave", "avenue", "rd", "road", "blvd", "dr",
                "drive", "ln", "lane", "ct", "court", "pl", "place", "way",
                "cres", "crescent", "ter", "terrace", "pkwy", "hwy", "cir"}


def looks_like_address(name):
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


def last_street_word(name):
    """
    Returns the street type at the end of an address, if there is one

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


def score_match(saved_name, returned_name, returned_address=None):
    """
    Judges how well a search result matches what we asked for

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

    street = returned_address.split(",")[0]
    by_address = text_overlap(saved_name, street)

    if looks_like_address(saved_name):
        score = max(by_address, by_name * 0.5)

        saved_type = last_street_word(saved_name)
        street_type = last_street_word(street)

        if saved_type and street_type and saved_type != street_type:
            score *= 0.4

        return score

    return max(by_name, by_address)


PRICE_LEVEL_TO_COUNT = {
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}


def _bool_or_none(value):
    """
    Passes a boolean through as 1/0 for SQLite

    The result is None when Google never reported the field at all. A field
    Google omits is not the same as Google reporting false, and
    that distinction has to survive the trip into an INTEGER column.

    Args:
        value: Whatever the JSON payload had at that key, or None if absent

    Returns:
        int: 1 or 0, or None when the field was not in the response
    """
    return None if value is None else (1 if value else 0)


def parse_place_fields(payload):
    """
    Reads every Enterprise + Atmosphere field out of one Place resource

    Shared by lookup() and fetch_place_details(), since a text search
    result and a Place Details response carry the same Place resource
    shape. A field Google's response omits entirely comes back None here,
    never a guessed default, so the caller can tell "unknown" apart from
    "confirmed no".

    Args:
        payload (dict): One place object, from either endpoint

    Returns:
        dict: Every field this app tracks, keyed to match the places table
    """
    import json as json_module

    editorial = payload.get("editorialSummary") or {}
    generative = payload.get("generativeSummary") or {}
    generative_overview = generative.get("overview") or {}
    review_summary = payload.get("reviewSummary") or {}
    review_summary_text = review_summary.get("text") or {}
    hours = payload.get("regularOpeningHours") or {}
    accessibility = payload.get("accessibilityOptions") or {}
    parking = payload.get("parkingOptions")
    payment = payload.get("paymentOptions")

    beer = payload.get("servesBeer")
    wine = payload.get("servesWine")
    cocktails = payload.get("servesCocktails")
    alcohol_fields = [beer, wine, cocktails]

    if any(f is True for f in alcohol_fields):
        serves_alcohol = 1
    elif all(f is False for f in alcohol_fields):
        serves_alcohol = 0
    else:
        serves_alcohol = None

    raw_price_level = payload.get("priceLevel")

    return {
        "address": payload.get("formattedAddress"),
        "business_status": payload.get("businessStatus"),
        "primary_type_label": (payload.get("primaryTypeDisplayName") or {}).get("text"),
        "description": editorial.get("text"),
        "rating": payload.get("rating"),
        "rating_count": payload.get("userRatingCount"),
        "opening_hours": (json_module.dumps(hours["weekdayDescriptions"])
                          if hours.get("weekdayDescriptions") else None),
        "website_url": payload.get("websiteUri"),
        "phone": payload.get("nationalPhoneNumber"),
        "wheelchair_accessible": _bool_or_none(
            accessibility.get("wheelchairAccessibleEntrance")
        ),
        "serves_coffee": _bool_or_none(payload.get("servesCoffee")),
        "serves_alcohol": serves_alcohol,
        "good_for_children": _bool_or_none(payload.get("goodForChildren")),
        "price_level": PRICE_LEVEL_TO_COUNT.get(raw_price_level),
        "generative_summary": generative_overview.get("text"),
        "review_summary": review_summary_text.get("text"),
        "restroom": _bool_or_none(payload.get("restroom")),
        "outdoor_seating": _bool_or_none(payload.get("outdoorSeating")),
        "delivery": _bool_or_none(payload.get("delivery")),
        "takeout": _bool_or_none(payload.get("takeout")),
        "dine_in": _bool_or_none(payload.get("dineIn")),
        "reservable": _bool_or_none(payload.get("reservable")),
        "allows_dogs": _bool_or_none(payload.get("allowsDogs")),
        "parking_options": json_module.dumps(parking) if parking else None,
        "payment_options": json_module.dumps(payment) if payment else None,
    }


def lookup(session, key, name, bias_to_nyc=True, timeout=20):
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
        "lat": location.get("latitude"),
        "lng": location.get("longitude"),
        "business_status": best.get("businessStatus"),
        "candidates": len(places),
        **parse_place_fields(best),
    }


def text_search_candidates(session, key, query, bias_to_nyc=True, limit=10,
                           restriction=None):
    """
    Runs one text search and returns several candidates

    That is several candidates, not just the best one. lookup() above answers
    "find the exact place I already saved" and
    only ever trusts the first result. This answers a different question
    "find real places matching this description that I have not saved
    yet", for the chatbot's discovery mode, so it returns several
    parsed candidates for a person (or the model) to choose from.

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        query (str): What to search for, e.g. "birria tacos"
        bias_to_nyc (bool): Search around New York first
        limit (int): Maximum candidates to return
        restriction (dict): A Places locationRestriction body confining
            the search to a rectangle (see services/geo.py). A hard
            filter, unlike the bias above, so it wins when both are
            somehow given, since an instruction beats a preference.

    Returns:
        dict: {"status": "ok", "candidates": [...]} with each candidate
            carrying the same fields parse_place_fields() returns plus
            place_id/name/lat/lng, or a status describing why not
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
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json=body,
            timeout=20,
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
            "name": (place.get("displayName", {}) or {}).get("text"),
            "lat": location.get("latitude"),
            "lng": location.get("longitude"),
            **parse_place_fields(place),
        })

    return {"status": "ok", "candidates": candidates}


DETAILS_ENDPOINT = "https://places.googleapis.com/v1/places"


def fetch_place_details(session, key, google_place_id, timeout=20):
    """
    Fetches everything Google's Place Details knows for a resolved place

    That means the "About" summary, rating, hours, website, phone,
    accessibility, and every amenity flag in ENTERPRISE_ATMOSPHERE_FIELDS.

    A Place Details call by id rather than another text search, since the
    place is already matched and a fresh search risks landing on a
    different result than the one already trusted. Same Enterprise +
    Atmosphere SKU asking lookup() for editorialSummary already pays, so
    every field here rides along at no extra cost per call.

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        google_place_id (str): The place's Google place_id, already on file
        timeout (int): Seconds to wait

    Returns:
        dict: {"status": "ok", ...every field parse_place_fields returns},
            or a status describing why not
    """
    try:
        response = session.get(
            f"{DETAILS_ENDPOINT}/{google_place_id}",
            headers={
                "X-Goog-Api-Key": key,
                "X-Goog-FieldMask": DETAILS_FIELD_MASK,
            },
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
        payload = response.json()
    except ValueError:
        return {"status": "error", "detail": "Response was not JSON"}

    return {
        "status": "ok",
        "name": (payload.get("displayName") or {}).get("text"),
        **parse_place_fields(payload),
    }


LISTING_SUBSTANCE_FIELDS = (
    "rating", "primary_type_label", "opening_hours", "website_url",
    "phone", "description", "generative_summary",
)

RICHER_MATCH_MAX_MILES = 2.0

RICHER_MATCH_MIN_SCORE = 0.85

RICHER_NEARBY_RADIUS_M = 1500


def is_bare_geocode(result):
    """
    Decides whether a details answer carries no listing substance at all

    Args:
        result (dict): A fetch_place_details() or lookup() result

    Returns:
        bool: True when every substance field is empty
    """
    return not any(result.get(field) for field in LISTING_SUBSTANCE_FIELDS)


def _upgrade_candidate_ok(candidate, shell_id, name, lat, lng):
    """
    Decides whether a search result may replace a bare-geocode entity

    The guards that keep a wrong swap out: the candidate is a different
    entity with real substance, its name (or address) clears the
    deliberately-high RICHER_MATCH_MIN_SCORE bar, and it sits within
    RICHER_MATCH_MAX_MILES of the link's own pin, so a same-named place
    across the city (or a hotel trading on the name) can never
    hijack a listing.

    Args:
        candidate (dict): One search result carrying place_id, name,
            lat, lng, and the parse_place_fields() fields
        shell_id (str): The bare entity being replaced
        name (str): The name asked about
        lat (float): The link's own latitude
        lng (float): The link's own longitude

    Returns:
        float: The candidate's match score when every guard passes,
            None otherwise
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


NEARBY_ENDPOINT = "https://places.googleapis.com/v1/places:searchNearby"


def search_nearby_candidates(session, key, lat, lng,
                             radius_m=RICHER_NEARBY_RADIUS_M, limit=20,
                             timeout=20):
    """
    Returns the prominent places around a point, regardless of type or name

    The retrieval behind the empty-shell upgrade's second attempt. A
    text search for a name Google reads as geographic ("Sunset Park")
    collapses to the geographic entity alone and returns nothing else,
    no matter the page size, but the real listing is standing right
    at the link's own pin, so asking "what is AT this spot" finds it
    where asking "what is CALLED this" cannot.

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        lat (float): Center latitude
        lng (float): Center longitude
        radius_m (int): Search radius in meters
        limit (int): Maximum places to return (Google caps at 20)
        timeout (int): Seconds to wait

    Returns:
        dict: {"status": "ok", "candidates": [...]} in the same shape
            text_search_candidates() returns, or a status describing
            why not
    """
    body = {
        "locationRestriction": {
            "circle": {"center": {"latitude": lat, "longitude": lng},
                       "radius": radius_m}
        },
        "maxResultCount": min(max(int(limit), 1), 20),
    }

    try:
        response = session.post(
            NEARBY_ENDPOINT,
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

    candidates = []
    for place in places:
        location = place.get("location", {}) or {}
        candidates.append({
            "place_id": place.get("id"),
            "name": (place.get("displayName", {}) or {}).get("text"),
            "lat": location.get("latitude"),
            "lng": location.get("longitude"),
            **parse_place_fields(place),
        })

    return {"status": "ok", "candidates": candidates}


def fetch_richest_details(session, key, google_place_id, name=None,
                          lat=None, lng=None, timeout=20):
    """
    Fetches an entity's details, upgrading an empty shell to the real listing

    The upgrade only happens when the entity turns out to be an empty
    shell. A Google Maps URL often names a bare geographic entity rather than
    the listing a person was actually looking at: "Sunset Park,
    Brooklyn, NY" is the neighborhood (no rating, no hours, nothing),
    while the park with its 4.6 stars is a separate entity standing at
    the same spot. Fetching the URL's entity faithfully and stopping
    there is how a listing ends up showing none of what Google Maps
    shows.

    So when the direct answer has no substance (see is_bare_geocode),
    the real listing is hunted in two attempts:

      1. A text search on the name, the way Google Maps resolves a
         search box entry.
      2. When that collapses back to the same geographic entity (which
         it does for a name Google reads as a place name, "Sunset
         Park" returns the neighborhood and nothing else), the
         prominent places standing AT the link's own pin, name-matched
         here (see search_nearby_candidates).

    Either way a candidate only ever replaces the shell under
    _upgrade_candidate_ok's guards: real substance of its own, a name
    match clearing the deliberately-high RICHER_MATCH_MIN_SCORE bar,
    and standing within RICHER_MATCH_MAX_MILES of the link's own pin.

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        google_place_id (str): The entity the link names
        name (str): The place name, for the upgrade search; None skips
            any upgrade
        lat (float): The link's own latitude, anchoring the search and
            the distance guard; None (with lng) skips any upgrade
        lng (float): The link's own longitude
        timeout (int): Seconds to wait per call

    Returns:
        tuple: (result, google_place_id), the details answer and the
            id it describes, which is the upgraded listing's id when an
            upgrade happened and the original otherwise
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


PLACE_DETAIL_FIELDS = (
    "address", "primary_type_label", "description", "rating", "rating_count", "opening_hours",
    "website_url", "phone", "wheelchair_accessible", "serves_coffee",
    "serves_alcohol", "good_for_children", "price_level",
    "generative_summary", "review_summary", "restroom", "outdoor_seating",
    "delivery", "takeout", "dine_in", "reservable", "allows_dogs",
    "parking_options", "payment_options",
)


def save_place_details(conn, place_id, result):
    """
    Writes a fetch_place_details() (or lookup()) result onto a place

    It also applies whatever the result directly confirms as a real tag.
    Every field in PLACE_DETAIL_FIELDS is COALESCEd, so a value already on
    file (from an earlier, narrower backfill, or typed in by hand) is
    never overwritten by a blank response. business_status is the one
    deliberate exception: it always takes Google's latest answer, since a
    place resolved months ago as OPERATIONAL and closed since then needs
    the newer answer to win, not the stale one COALESCE would keep.
    status_checked_at moves with it, same as a normal status check.
    details_fetched_at is stamped unconditionally, since it marks that the
    call was made, not what came back. A field Google genuinely does not
    know is a real answer, not a reason to ask again, so it is left null
    rather than retried forever.

    Anything Google itself confirms (outdoor
    seating, wheelchair access, and the rest of suggest.
    google_tag_overrides()) is never a suggestion, it is a fact, so it
    gets applied the moment it lands here rather than waiting to be
    shown as a chip on the tagging screen. This is the one place every
    caller of this function funnels through (the chatbot's immediate
    add, and resolver.backfill_place_details()'s bulk catch-up alike),
    so putting the auto-apply here rather than in each caller is what
    guarantees it can never be missed by a caller that forgot to ask
    for it, see scripts/backfill_google_confirmed_tags.py for the
    one-time catch-up on data saved before this existed here.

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


def backfill_place_details(conn, key, limit=None, pause=0.08, on_progress=None,
                           only_tagged=False):
    """
    Fetches Google's full Place Details for older resolved places

    These are places resolved before lookup() covered more than
    editorialSummary. The fetch is gated on details_fetched_at rather than on any
    one field being empty,
    since a field Google genuinely does not know about a place would
    otherwise be re-asked forever at the same Enterprise + Atmosphere
    price. Once this has run for a place, it is marked done regardless of
    how many of the new fields came back blank.

    Excludes places you have already removed (excluded = 1). A removed
    place isn't shown anywhere, so there is no reason to spend an
    Enterprise + Atmosphere call finding out its rating, and if it is
    ever restored, it is still missing details at that point and picks
    this up normally on the next run.

    Args:
        conn (sqlite3.Connection): Open database connection
        key (str): Google Maps API key
        limit (int): Maximum places to look up in this run
        pause (float): Seconds between calls, to stay a polite client
        on_progress (callable): Called with each per-place outcome
        only_tagged (bool): Restrict to places you have already tagged,
            rather than every resolved place in the library

    Returns:
        dict: Calls made, errors, and how many places populated each field
    """
    import requests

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


def save_ai_inference(conn, place_id, description=None, restroom=None):
    """
    Records a Haiku-researched answer, labeled so it never looks like a

    Google-confirmed fact.

    Only writes a field that is still genuinely empty. This never
    overwrites a real Google answer, or an earlier AI answer, with a new
    guess. description_source / restroom_source are what the tag page
    reads to render an AI answer with its own lower-confidence treatment.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id
        description (str): The researched description, or None to skip it
        restroom (bool): True/False if researched, or None to skip it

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


def miles_between(lat1, lng1, lat2, lng2):
    """
    Miles between two points

    Args:
        lat1 (float): First latitude
        lng1 (float): First longitude
        lat2 (float): Second latitude
        lng2 (float): Second longitude

    Returns:
        float: Distance in miles, or None when a coordinate is missing
    """
    import math

    if None in (lat1, lng1, lat2, lng2):
        return None

    d_lat, d_lng = math.radians(lat2 - lat1), math.radians(lng2 - lng1)

    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(d_lng / 2) ** 2)

    return 3958.8 * 2 * math.asin(math.sqrt(a))


def distance_from_nyc(lat, lng):
    """
    Miles between a point and midtown Manhattan

    Args:
        lat (float): Latitude
        lng (float): Longitude

    Returns:
        float: Distance in miles, or None when a coordinate is missing
    """
    return miles_between(NYC_CENTER["latitude"], NYC_CENTER["longitude"],
                         lat, lng)


def pending_places(conn, only_list_id=None, limit=None):
    """
    Returns the places still missing coordinates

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
    Writes a lookup back to the database

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id
        result (dict): Output of lookup
        confidence (float): Match score between 0 and 1

    Returns:
        int: The row already holding this place id, or None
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
        # Belt and braces. Keep the useful half rather than the whole row.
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


def resolve(conn, key, only_list_id=None, limit=None, pause=0.08,
            on_progress=None):
    """
    Resolves places to coordinates, one text search at a time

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
    Returns everything the resolver was not confident about

    Three cases end up here. A weak name match, which usually means a
    chain returned the wrong branch. A duplicate, where two saved rows
    resolved to one real place. And anything still unresolved after a run.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Lists keyed weak, duplicates, and unresolved
    """
    def rows(sql):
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
        row["tags"] = [t for t in (row.get("tag_names") or "").split(", ") if t]
        row["hidden_lists"] = [
            n for n in (row.get("hidden_list_names") or "").split(", ") if n
        ]

    for row in weak:
        saved = (row.get("name") or "").strip().casefold()
        returned = (row.get("resolved_name") or "").strip().casefold()
        row["name_matches"] = bool(saved) and saved == returned

    groups_by_primary = {}
    group_order = []

    for row in duplicates:
        key = row["duplicate_of"]

        if key not in groups_by_primary:
            groups_by_primary[key] = {
                "primary_id": key,
                "primary_name": row["other_name"],
                "primary_note": row["other_note"],
                "primary_resolved_name": row["other_resolved_name"],
                "address": row.get("address"),
                "rows": [],
            }
            group_order.append(key)

        groups_by_primary[key]["rows"].append(row)

    duplicate_groups = []

    for key in group_order:
        group = groups_by_primary[key]

        notes = []
        seen = set()

        primary_note = (group["primary_note"] or "").strip()
        if primary_note:
            notes.append(primary_note)
            seen.add(primary_note)

        for dup_row in group["rows"]:
            text = (dup_row.get("note") or "").strip()
            if text and text not in seen:
                notes.append(text)
                seen.add(text)

        group["notes"] = notes
        group["note_conflict"] = len(notes) > 1
        group["merge_default"] = "\n\n".join(notes)
        group["ids"] = ",".join(str(dup_row["id"]) for dup_row in group["rows"])

        names = []
        seen_names = set()

        def add_name(value):
            """
            Adds one name to the picker list unless it is blank or already present, ignoring case

            Args:
                value (str): A candidate name

            Returns:
                None
            """
            value = (value or "").strip()
            key = value.casefold()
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
        "weak": weak,
        "duplicates": duplicates,
        "duplicate_groups": duplicate_groups,
        "unresolved": unresolved,
    }


def accept(conn, place_id):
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


def rename_to_match(conn, place_id):
    """
    Adopts the name the lookup returned, keeping the one you saved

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


def reject(conn, place_id):
    """
    Throws away a wrong match, leaving the place unmapped rather than wrong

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


def mark_okay(conn, place_id, name=None, address=None):
    """
    Confirms an unresolved place is real and stops flagging it

    It also gives the place a real label. Nothing came back for the name, which
    usually means Google's search
    just could not match it, not that the place is gone. Once you have
    checked and it is a real, active listing, this clears it from
    review without pretending a lookup ever succeeded. It still has no
    coordinates, so it will not appear on the map, but an address you
    found and typed in here at least makes it findable by search.

    2026-09-07: a label is now REQUIRED, not optional. This used to
    leave whatever weak name the place was saved under untouched.
    Once a place with no Google identity, no pin, and no confirmed
    label left the review queue, the only way back to it was full-text
    search on the note, which is how a place literally named "Unlisted"
    stayed unlisted until it was found by accident and fixed by hand.
    Refusing to confirm without a label is what makes the review screen
    the one place this gets asked, instead of it becoming a standing
    "go find and rename the mystery places" chore later.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        name (str): The label to confirm it under. Required, see above
        address (str): The address you confirmed, or None to leave it as is

    Returns:
        dict: {"error": "..."} when there was nothing to confirm or no
            label was given; {"ok": True} once the place is confirmed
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


def resolve_maps_url(url, timeout=8):
    """
    Parses whatever identifiers a Google Maps link carries

    A short share link is expanded first when the URL itself carries
    nothing. Short share links (maps.app.goo.gl and friends) encode no identifiers
    in the URL text itself, since everything is on the other side of the
    redirect, so this follows one before falling back to
    parse_maps_url()'s plain regex parse.

    Args:
        url (str): A Google Maps URL, or None
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        dict: parse_maps_url()'s shape (place_id, cid, lat, lng, name),
            all None when the URL is empty or nothing could be resolved
        str: The final URL a short link expanded to, or the original URL
            unchanged when it was not a short link (or expansion failed)
    """
    from urllib.parse import urlparse

    from services.importers import parse_maps_url

    if not url:
        return parse_maps_url(None), url

    parsed = parse_maps_url(url)
    resolved_url = url

    if parsed["lat"] is None:
        host = (urlparse(url).netloc or "").lower()
        if host.endswith("goo.gl") or host == "g.co":
            try:
                import requests

                response = requests.get(url, allow_redirects=True,
                                        timeout=timeout)
                resolved_url = response.url
                parsed = parse_maps_url(resolved_url)
            except Exception:
                logger.warning("Could not expand short Maps link %s", url,
                                exc_info=True)

    return parsed, resolved_url


def adopt_pin_from_maps_url(conn, place_id, url, timeout=8):
    """
    Adopts a hand-pasted Google Maps link as this place's confirmed pin

    A link you pasted yourself IS the answer to where the place is, so
    any coordinates it carries become the place's coordinates, its
    Google place id is kept, and the match is marked accepted. That is
    what graduates a place off the no-pin list the moment a real link
    is attached, instead of it sitting there flagged pinless forever.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        url (str): The pasted Google Maps URL, or None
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


ENTITY_FIELDS = (
    "resolved_name", "original_name", "primary_type_label", "rating",
    "rating_count", "opening_hours", "website_url", "phone",
    "generative_summary", "review_summary", "price_level",
    "business_status", "details_fetched_at",
)


def refresh_google_details(conn, place_id, google_place_id, api_key,
                           session=None, result=None):
    """
    Points a listing at a Google entity and re-fetches everything about it

    That covers the rating, hours, type, amenities, the lot. The fetch happens
    FIRST, and nothing on the row changes unless it
    succeeds, so a flaky call can never strip a listing of the details it
    already had. On success the old entity's own fields are cleared (see
    ENTITY_FIELDS) before save_place_details() writes the new answers,
    because that writer COALESCEs and a stale rating or a stale
    details_fetched_at stamp would otherwise win over the fresh fetch.

    When another listing already holds the Google id, the details are
    still fetched and saved, and the id itself is just left where it is.
    This is the curated-sub-spot case, not a mistake: "Riverside Park
    hill" is a curated sledding spot inside Riverside Park, and the
    only link that exists for it names the park's Google listing, which
    the Riverside Park row rightly owns (the column is UNIQUE, and the
    dedupe in importers.find_existing_place should keep pointing new
    pastes of that link at the park). Refusing the whole refresh over
    that (the first version of this function did) meant a sub-spot
    could never show ANY Google details, which read as the app flat out
    refusing the update. Quick Add's enrich pass already behaved this
    way (save the details, leave the clashing id alone); this makes the
    update path match.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id
        google_place_id (str): The Google entity to fetch and adopt
        api_key (str): Google Maps API key
        session (requests.Session): Reused connection, or None to make one
        result (dict): An answer already fetched for this id (see
            fetch_richest_details), so the caller's call is not repeated;
            None fetches here

    Returns:
        dict: {"details": "saved", "shared_with": str|None} on success,
            where shared_with names the listing that owns the Google id
            when this one is riding along on it; or {"details": <status>}
            describing why not
    """
    if not api_key or not google_place_id:
        return {"details": "no_key" if not api_key else "no_id"}

    clash = conn.execute(
        "SELECT name FROM places WHERE place_id = ? AND id != ?",
        (google_place_id, place_id),
    ).fetchone()

    if result is None:
        if session is None:
            import requests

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


def refresh_from_maps_url(conn, place_id, url, api_key=None, session=None,
                          timeout=8):
    """
    Makes a listing match the Google Maps link just attached to it

    The link's coordinates become the pin, the link's entity becomes the
    Google identity, and that entity's details (rating, hours, type,
    amenities) are fetched fresh.

    This is the whole answer to "I pasted the right link and the listing
    still shows nothing from Google". Before this existed, saving a map
    link only adopted the pin (adopt_pin_from_maps_url). It never
    re-read WHICH Google entity the link named, so a listing filed under
    the wrong entity (Great Hill the rating-less geographic feature,
    rather than Great Hill the park) kept the wrong one forever, and its
    stamped details_fetched_at kept every backfill from asking again.

    A pasted link is an explicit "this listing IS this Google listing",
    so the identity and details always follow it, even when the stored
    id already matches, the re-fetch runs, picking up whatever Google
    has learned since the last ask.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id
        url (str): The pasted Google Maps URL
        api_key (str): Google Maps API key, or None to stop after the
            free pin adoption
        session (requests.Session): Reused connection, or None to make one
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        dict: {"pinned": bool, "details": str, "shared_with": str|None}
            with the same details vocabulary refresh_google_details uses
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
        import requests

        session = requests.Session()

    name = parsed["name"] or (row["name"] if row else None)
    lat = parsed["lat"] if parsed["lat"] is not None else (row["lat"] if row else None)
    lng = parsed["lng"] if parsed["lng"] is not None else (row["lng"] if row else None)

    result, final_id = fetch_richest_details(
        session, api_key, google_id, name=name, lat=lat, lng=lng
    )

    outcome.update(refresh_google_details(
        conn, place_id, final_id, api_key, session=session, result=result
    ))
    return outcome


def delete_place(conn, place_id, tombstone=True):
    """
    Removes a place from the library for good

    For the place that actually closed, or was never right to begin
    with, unmapping it is not enough since the row itself stays and
    keeps turning up in search. This takes the row, its lists, tags,
    visits, and saved dishes with it, and there is no undo.

    It also leaves a tombstone (services/tombstones.py), so the removal
    reaches the other environments on the next sync. Without one the
    sync is a union and only ever adds, and the place would come back
    from whichever library had not heard about the deletion. The cid is
    passed along too, since that is what lets a place with no Google
    place id (including anything Reject has un-mapped, which clears
    place_id on purpose) still be tombstoned rather than silently
    reappearing on the next sync.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tombstone (bool): Whether to record the deletion for the sync.
            False when the sync itself is the one deleting, since it is
            already carrying the tombstone that sent it here.

    Returns:
        None
    """
    if tombstone:
        from services import tombstones
        from services.importers import parse_maps_url

        row = conn.execute(
            "SELECT place_id, cid, name, lat, lng, maps_url,"
            "       maps_url_override FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        if row:
            google_id, cid = row["place_id"], row["cid"]
            if not google_id and not cid:
                for url in (row["maps_url_override"], row["maps_url"]):
                    parsed = parse_maps_url(url)
                    google_id = google_id or parsed["place_id"]
                    cid = cid or parsed["cid"]
                    if google_id or cid:
                        break

            tombstones.record(conn, google_id, cid=cid, name=row["name"],
                              lat=row["lat"], lng=row["lng"])

    conn.execute("DELETE FROM quick_saves WHERE added_place_id = ?", (place_id,))

    # Cascades take place_lists, place_tags, visits, and dishes with it
    conn.execute("DELETE FROM places WHERE id = ?", (place_id,))
    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))
    conn.commit()


def consolidate(conn, place_id, note=None, name=None):
    """
    Folds a flagged duplicate into the place it duplicates

    Every list and tag the duplicate carried moves onto the row it
    duplicates, so nothing you picked is lost, and a visit or a saved
    dish moves with it the same way. Whichever of maps_url, media_url,
    and media_kind the surviving row is missing gets filled in from the
    duplicate. The note is the one field that never gets guessed: pass
    the text to keep when both rows wrote one, since two different notes
    need a person to choose between them. With nothing passed, whichever
    row actually has a note wins, and if only one does, that one keeps
    it.

    The surviving row otherwise keeps whichever name it already had,
    which is only an accident of which row happened to claim the place
    id first. Pass name to pick a different one, yours or Google's,
    instead. The original you saved is kept the same way a plain rename
    keeps it, so switching to Google's name here is never a one-way
    trip.

    The duplicate row is then gone, so it stops sitting in results next
    to the entry it always was.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The duplicate row id, the one with duplicate_of set
        note (str): The note to keep, when you had to pick one. None
            leaves it to whichever row already had one.
        name (str): The name the surviving row should carry. None leaves
            it exactly as it already was.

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

    # A visit has no such collision to worry about, so it just moves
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
        current = conn.execute(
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

    from services import tombstones
    from services.importers import cid_from_place_id

    keeper = conn.execute(
        "SELECT place_id, cid FROM places WHERE id = ?", (primary_id,)
    ).fetchone()
    keeper_keys = {keeper["place_id"], keeper["cid"],
                   cid_from_place_id(keeper["place_id"]) if keeper["place_id"] else None}

    dead_id = dup["place_id"] if dup["place_id"] not in keeper_keys else None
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


def consolidate_many(conn, duplicate_ids, note=None, name=None):
    """
    Consolidates every duplicate of one place in a single submit

    A place saved three times produces three separate duplicate rows,
    all pointing at the same original, and clicking Consolidate should
    fold in all three rather than sending you back for a second and
    third click. Each id runs through consolidate() in turn; the id
    itself is what identifies the duplicate, so order does not matter.
    An explicit note or name is handed to every call so the one you
    picked lands on the surviving row no matter which duplicate happens
    to merge first.

    Args:
        conn (sqlite3.Connection): Open database connection
        duplicate_ids (list): The duplicate row ids to fold in
        note (str): The note to keep, or None to let each merge decide
            on its own
        name (str): The name the surviving row should carry, or None to
            leave it exactly as it already was

    Returns:
        list: The result dict from each consolidate() call, in order
    """
    return [
        consolidate(conn, dup_id, note=note, name=name)
        for dup_id in duplicate_ids
    ]


def review_count(conn):
    """
    Counts everything the review screen would show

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
