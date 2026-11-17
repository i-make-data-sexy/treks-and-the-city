# ========================================================================
#   About This File
# ========================================================================

"""
Defines the three tools the chatbot can call, and what running each one does.

search_saved_places and search_new_places are genuine tools. Claude
decides when and how to call them, with the same structured arguments a
person would build by hand on the search screen. present_results is
different: it is forced as the model's last action so the response always
comes back in one shape the UI can render as cards, rather than free text
the client would have to parse for place names.

Tool inputs stay structured (place_type, price_max, tag_slugs, ...) rather
than a raw sentence, because Claude already did the natural-language
understanding by choosing those arguments, so there is no second parsing
pass here. The plain search box does no parsing at all: it is a keyword
search (see mapview.keyword_match_ids).
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Third party
import requests

# Local
from services import geo, search



# ========================================================================
#   Global Variables
# ========================================================================

PLACE_TYPES          = ["museum", "restaurant", "bar", "cafe", "park", "shop", "theater"]

SAVED_SEARCH_MAX     = 50
SAVED_SEARCH_DEFAULT = 25
NEW_SEARCH_MAX       = 20

# Near Me's own search radii, mirroring the map's
NEAR_ME_START_RADIUS_MI = 0.75
NEAR_ME_MAX_RADIUS_MI   = 12

SEARCH_SAVED_TOOL    = {
    "name":         "search_saved_places",
    "description":  (
        "Search the places already saved in this library. Use structured "
        "filters where the question maps to one (a type, a price cap, a "
        "vibe word, a dish, a tag); use `text` for anything else specific "
        "the person named, such as an ingredient or a feature that has no "
        "filter of its own. Ranked the way the app itself ranks them "
        "unless sort_by asks for something else."
    ),
    "input_schema": {
        "type":       "object",
        "properties": {
            "text": {
                "type":        "string",
                "description": (
                    "Free text to match against each place's name, note, "
                    "and dish index, e.g. 'hatch green chiles'. Leave out "
                    "anything already captured by a structured field below."
                ),
            },
            "place_type": {
                "type":        "string",
                "enum":        PLACE_TYPES,
                "description": "The kind of place, when the question names one.",
            },
            "price_max": {
                "type":        "number",
                "description": "A dollar cap, when the person named one (e.g. 'under $20' -> 20).",
            },
            "vibes": {
                "type":        "array",
                "items":       {"type": "string"},
                "description": "Short adjectives such as creative, cozy, hidden, weird.",
            },
            "dish": {
                "type":        "string",
                "description": "A specific food item, for restaurant questions only.",
            },
            "tag_slugs": {
                "type":        "array",
                "items":       {"type": "string"},
                "description": (
                    "Slugs from the tag vocabulary given in the system "
                    "prompt, when the question maps cleanly onto one or "
                    "more of them (e.g. 'kid-friendly' -> kid-friendly). "
                    "Every tag given must be present on a result."
                ),
            },
            "sort_by": {
                "type":        "string",
                "enum":        ["relevance", "rating", "price"],
                "description": (
                    "How to order results. 'relevance' is the app's own "
                    "default ranking; use 'rating' or 'price' only when "
                    "the person asked to sort or rank by one of those."
                ),
            },
            "limit": {
                "type":        "integer",
                "minimum":     1,
                "maximum":     SAVED_SEARCH_MAX,
                "description": (
                    f"How many results to return, up to {SAVED_SEARCH_MAX}. "
                    "Ask for as many as the question needs -- a question "
                    "about a whole category ('every bridge I've saved') "
                    "wants a high number, a specific one needs few."
                ),
            },
        },
    },
}

SEARCH_NEW_TOOL = {
    "name":         "search_new_places",
    "description":  (
        "Search Google Places for real places that may not be saved in "
        "this library yet -- use this when the saved search comes back "
        "thin or empty, or the question is clearly about discovering "
        "somewhere new rather than looking up something already saved. "
        "Only call this when discovery is allowed for this turn (see the "
        "system prompt). Returns up to 10 real candidates with an address "
        "and, where Google has it, a rating and price level."
    ),
    "input_schema": {
        "type":       "object",
        "properties": {
            "query": {
                "type":        "string",
                "description": (
                    "What to search for, phrased the way a person would "
                    "type it into Google Maps, e.g. 'birria tacos' or "
                    "'zip line'."
                ),
            },
            "limit": {
                "type":        "integer",
                "minimum":     1,
                "maximum":     NEW_SEARCH_MAX,
                "description": (
                    f"How many candidates to return, up to {NEW_SEARCH_MAX}, "
                    "which is everything one Google page holds. Ask for as "
                    "many as the question needs."
                ),
            },
        },
        "required":   ["query"],
    },
}

PRESENT_RESULTS_TOOL = {
    "name":         "present_results",
    "description":  (
        "Call this once, as the last thing you do, to hand back your "
        "answer. Always call it, even when you found nothing -- an empty "
        "results array with a summary explaining that is a valid answer."
    ),
    "input_schema": {
        "type":       "object",
        "properties": {
            "summary": {
                "type":        "string",
                "description": (
                    "A fallback only -- write your real answer as ordinary "
                    "text before this call so it streams to the person as "
                    "you write it, and match that text here. Only write a "
                    "fresh one here if this call had no text before it. "
                    "1-3 sentences either way; the results themselves "
                    "render as cards below this, so do not list them out "
                    "here -- refer to them generally."
                ),
            },
            "results": {
                "type":  "array",
                "items": {
                    "type":       "object",
                    "properties": {
                        "source":          {
                            "type":        "string",
                            "enum":        ["saved", "new"],
                            "description": (
                                "'saved' for a place from search_saved_places, "
                                "'new' for a place from search_new_places."
                            ),
                        },
                        "place_id":        {
                            "type":        "integer",
                            "description": "Required when source is 'saved': the id field from that result.",
                        },
                        "slug":            {
                            "type":        "string",
                            "description": "Required when source is 'saved': the slug field from that result, carried through unchanged -- it's what links to the place's own page.",
                        },
                        "google_place_id": {
                            "type":        "string",
                            "description": "Required when source is 'new': the place_id field from that result.",
                        },
                        "name":            {"type": "string"},
                        "address":         {
                            "type":        "string",
                            "description": "Carry this through unchanged from the matching search result whenever it had one -- do not drop it.",
                        },
                        "lat":             {
                            "type":        "number",
                            "description": "Required when source is 'new': carry this through unchanged from the search_new_places result, so the place can be saved without a second lookup.",
                        },
                        "lng":             {
                            "type":        "number",
                            "description": "Required when source is 'new': carry this through unchanged from the search_new_places result.",
                        },
                        "rating":          {"type": "number"},
                        "rating_count":    {
                            "type":        "integer",
                            "description": (
                                "Carry this through unchanged from the "
                                "matching search result whenever it had "
                                "one -- how many Google reviews back up "
                                "the rating."
                            ),
                        },
                        "price_level":     {"type": "integer"},
                        "why_matched":     {
                            "type":        "string",
                            "description": (
                                "One short phrase, e.g. 'on NYC Tacos, rated "
                                "4.6' or 'found near you, rated 4.3, $$'."
                            ),
                        },
                    },
                    "required":   ["source", "name", "why_matched"],
                },
            },
        },
        "required":   ["summary", "results"],
    },
    "eager_input_streaming": True,
}



# ========================================================================
#   Executors
# ========================================================================

def run_search_saved_places(
    conn:       sqlite3.Connection,
    tool_input: dict,
    location:   str | None = None,
) -> dict:
    """
    Runs search_saved_places against the local library

    Args:
        conn (sqlite3.Connection): Open database connection
        tool_input (dict): The tool call's parsed input
        location (str | None): The Location filter's value (see services/geo.py), or None for anywhere. Applied here rather than offered to the model as a tool argument, since it is the person's setting and not a judgement call, so the model does not get to widen it

    Returns:
        dict: {"results": [...]} of compact place dicts, never the raw search_places() rows, so the tool_result stays small
    """

    filters = {
        "text":       tool_input.get("text") or "",
        "place_type": tool_input.get("place_type"),
        "price_max":  tool_input.get("price_max"),
        "vibes":      tool_input.get("vibes") or [],
        "dish":       tool_input.get("dish"),
    }

    limit   = min(int(tool_input.get("limit") or SAVED_SEARCH_DEFAULT), SAVED_SEARCH_MAX)
    sort_by = tool_input.get("sort_by") or None

    near = geo.parse_near(location) if location else None

    if near:
        rows = _search_near_saved(conn, filters, tool_input.get("tag_slugs"), sort_by, near)
    else:
        rows = search.search_places(
            conn, filters=filters, tag_slugs=tool_input.get("tag_slugs"),
            sort_by=sort_by, limit=limit,
            box            = geo.box_for(location) if location else None,
            states         = geo.states_for(location) if location else None,
            exclude_states = geo.excluded_states_for(location) if location else None,
            cities         = geo.cities_for(location) if location else None,
        )

    return {"results": [_compact_saved_row(row) for row in rows[:limit]]}


def _search_near_saved(
    conn:        sqlite3.Connection,
    filters:     dict,
    tag_slugs:   list | None,
    sort_by:     str | None,
    near:        tuple,
    exclude_ids: list | None = None,
) -> list:
    """
    Runs search_places around a point, widening the radius until something turns up

    Args:
        conn (sqlite3.Connection): Open database connection
        filters (dict): The structured filters already built
        tag_slugs (list | None): Required tags, or None for any
        sort_by (str | None): An explicit sort, overridden by distance regardless -- see search.search_places
        near (tuple): (lat, lng) to search around
        exclude_ids (list | None): Place ids to leave out, or None -- "10 more" passes what an earlier answer already showed

    Returns:
        list: search_places() rows, nearest first. The internal search limit is kept generous (SAVED_SEARCH_MAX) rather than the caller's requested count, since search_places sorts by distance only after its own SQL has already picked a page of rows; a tight limit there could alphabetically drop a place that is genuinely nearby before distance ever gets a say. The caller still trims the final list to what it actually asked for
    """

    lat, lng = near
    radius   = NEAR_ME_START_RADIUS_MI

    while radius <= NEAR_ME_MAX_RADIUS_MI:
        rows = search.search_places(
            conn, filters=filters, tag_slugs=tag_slugs, sort_by=sort_by,
            limit=SAVED_SEARCH_MAX, origin=near, box=geo.near_box(lat, lng, radius),
            exclude_ids=exclude_ids,
        )
        if rows:
            return rows
        radius *= 2

    # Nothing within range -- hand back the closest
    return search.search_places(
        conn, filters=filters, tag_slugs=tag_slugs, sort_by=sort_by,
        limit=SAVED_SEARCH_MAX, origin=near, exclude_ids=exclude_ids,
    )


def run_search_more_saved(
    conn:              sqlite3.Connection,
    filters:           dict,
    tag_slugs:         list | None,
    location:          str | None,
    exclude_place_ids: list | None = None,
    limit:             int         = 10,
) -> dict:
    """
    Fetches the next nearest saved places beyond what an answer already showed

    Args:
        conn (sqlite3.Connection): Open database connection
        filters (dict): The same structured filters that answer's search used
        tag_slugs (list | None): The same required tags, or None
        location (str | None): The Location filter's value that answer used; must resolve to a real point, since "10 more" only exists on an answer where Near me was active
        exclude_place_ids (list | None): Place ids already shown, or None
        limit (int): How many more to return

    Returns:
        dict: {"results": [...]} in the shape chat.js already renders, or {"error": "..."} when location is not a resolved point
    """

    near = geo.parse_near(location) if location else None
    if not near:
        return {"error": "Near me must be active to load more by distance"}

    rows = _search_near_saved(
        conn, filters, tag_slugs, sort_by=None, near=near, exclude_ids=exclude_place_ids,
    )

    return {"results": [_compact_more_row(row) for row in rows[:limit]]}


def _compact_more_row(row: dict) -> dict:
    """
    Shapes one search_places() row the way chat.js already renders a card

    Args:
        row (dict): One row from search.search_places()

    Returns:
        dict: A compact result, with the coordinates and distance a model-facing result never carries
    """

    compact                   = _compact_saved_row(row)
    compact["source"]         = "saved"
    compact["lat"]            = row.get("lat")
    compact["lng"]            = row.get("lng")
    compact["distance_miles"] = row.get("distance_miles")
    compact["why_matched"]    = row.get("why") or ""
    return compact


def enrich_with_location(conn: sqlite3.Connection, results: list, location: str | None) -> list:
    """
    Fills in a presented answer's coordinates and distance from a point

    Args:
        conn (sqlite3.Connection): Open database connection
        results (list): The model's final present_results array
        location (str | None): The Location filter's value, or None

    Returns:
        list: The same results, each with lat/lng filled in for a saved place (the model is never asked to carry those through) and distance_miles added when the location resolves to a real point
    """

    near = geo.parse_near(location) if location else None

    for result in results:
        if result.get("source") == "saved" and result.get("place_id"):
            row = conn.execute(
                "SELECT lat, lng FROM places WHERE id = ?", (result["place_id"],)
            ).fetchone()
            if row:
                result["lat"] = row["lat"]
                result["lng"] = row["lng"]

        if near and result.get("lat") is not None and result.get("lng") is not None:
            result["distance_miles"] = search.haversine_miles(
                near[0], near[1], result["lat"], result["lng"],
            )

    return results


def _compact_saved_row(row: dict) -> dict:
    """
    Trims one search_places() row to what the model needs to reason about and cite

    Args:
        row (dict): One row from search.search_places()

    Returns:
        dict: A compact projection
    """

    return {
        "place_id":     row["id"],
        "slug":         row.get("slug"),
        "name":         row["name"],
        "address":      row.get("address"),
        "rating":       row.get("rating"),
        "rating_count": row.get("rating_count"),
        "price_amount": row.get("price_amount"),
        "price_level":  row.get("price_level"),
        "lists":        row.get("lists") or [],
        "tags":         row.get("tags") or [],
        "note":         (row.get("note") or "")[:200] or None,
        "unverified":   row.get("unverified", False),
    }


def run_search_new_places(
    session:    requests.Session,
    key:        str,
    tool_input: dict,
    location:   str | None = None,
) -> dict:
    """
    Runs search_new_places against Google Places API (New) Text Search

    Args:
        session (requests.Session): Reused connection for the turn
        key (str): Google Maps API key
        tool_input (dict): The tool call's parsed input
        location (str | None): The Location filter's value (see services/geo.py), or None for the default NYC bias. A real restriction on the Google call, not a bias, so "Manhattan only" cannot come back with Hoboken when Manhattan runs thin. For "Outside NY", which no restriction can express, the answers are filtered once they land

    Returns:
        dict: {"results": [...]} on success, or {"error": "..."} when the lookup failed, so Claude sees the error and can fall back to search_saved_places or say it could not find anything
    """

    from services import google_places

    query = (tool_input.get("query") or "").strip()
    if not query:
        return {"error": "A search query is required"}

    limit = min(int(tool_input.get("limit") or NEW_SEARCH_MAX), NEW_SEARCH_MAX)

    restriction = geo.google_restriction(location) if location else None

    result = google_places.text_search_candidates(
        session, key, query, limit=limit,
        bias_to_nyc = location is None,
        restriction = restriction,
    )

    if result["status"] != "ok":
        return {"error": result.get("detail") or result["status"]}

    candidates = [_compact_new_candidate(c) for c in result["candidates"]]

    if location:
        candidates = [
            c for c in candidates if geo.address_allowed(location, c.get("address"))
        ]

    return {"results": candidates}


def drop_already_saved(conn: sqlite3.Connection, result: dict) -> dict:
    """
    Removes candidates the library already holds from a discovery result

    Args:
        conn (sqlite3.Connection): Open connection to the main app database
        result (dict): What run_search_new_places() returned

    Returns:
        dict: The same shape, with saved candidates filtered out. An error result passes through untouched
    """

    candidates = result.get("results")
    if not candidates:
        return result

    google_ids = [c.get("google_place_id") for c in candidates if c.get("google_place_id")]
    if not google_ids:
        return result

    placeholders = ",".join("?" * len(google_ids))
    saved        = {
        row["place_id"] for row in conn.execute(
            f"SELECT place_id FROM places WHERE place_id IN ({placeholders})",
            google_ids,
        )
    }

    kept = [c for c in candidates if c.get("google_place_id") not in saved]

    trimmed            = dict(result)
    trimmed["results"] = kept
    if len(kept) < len(candidates):
        trimmed["already_saved_count"] = len(candidates) - len(kept)
    return trimmed


def _compact_new_candidate(candidate: dict) -> dict:
    """
    Trims one text_search_candidates() candidate to what the model needs

    Args:
        candidate (dict): One candidate from resolver.text_search_candidates()

    Returns:
        dict: A compact projection
    """

    return {
        "google_place_id": candidate.get("place_id"),
        "name":            candidate.get("name"),
        "address":         candidate.get("address"),
        "lat":             candidate.get("lat"),
        "lng":             candidate.get("lng"),
        "rating":          candidate.get("rating"),
        "rating_count":    candidate.get("rating_count"),
        "price_level":     candidate.get("price_level"),
        "description":     candidate.get("description"),
        "business_status": candidate.get("business_status"),
    }