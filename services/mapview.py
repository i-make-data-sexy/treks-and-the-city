# ========================================================================
#   About This File
# ========================================================================

"""
The filtered map view, and place-level include or exclude.

List-level inclusion answers "is this list about outings at all". This
answers the finer question of whether a particular place belongs, which is
far easier to judge by seeing it on a map than by reading its name. A place
in Phoenix sitting on a New York list is obvious as a pin and invisible as
a row of text.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import math
import re
import sqlite3

# Local
from services.geo import parse_near



# ========================================================================
#   Global Variables
# ========================================================================

# Earth's mean radius in miles
EARTH_RADIUS_MI  = 3958.8

DEFAULT_MAP_VIEW = [40.7128, -73.9700, 10]

EXCLUSIONS       = [
    {
        "slug": "outside-manhattan",
        "name": "Outside Manhattan",
        "kind": "geo",
        "tip":  "Drops anything not on Manhattan island, decided from its "
                "coordinates rather than its tags. Places with no confirmed "
                "location are kept, since we cannot tell.",
    },
    {
        "slug": "outside-nyc",
        "name": "Outside NYC",
        "kind": "geo",
        "tip":  "Drops anything outside the five boroughs, decided from its "
                "coordinates. Places with no confirmed location are kept.",
    },
    {
        "slug": "outside-ny",
        "name": "Outside NY",
        "kind": "geo",
        "tip":  "Drops anything outside New York State entirely. Places "
                "with no confirmed location are kept.",
    },
    {
        "slug": "all-of-ny",
        "name": "All NY listings",
        "kind": "geo",
        "tip":  "Drops all listings in NY.",
    },
]

LOCATIONS = [
    {
        "slug": "manhattan",
        "name": "Manhattan only",
        "tip":  "Keeps only places on Manhattan island, decided from "
                "coordinates rather than tags. Places with no confirmed "
                "location are kept, since we cannot tell.",
    },
    {
        "slug": "nyc",
        "name": "All of NYC",
        "tip":  "Keeps only places within the five boroughs. Places with "
                "no confirmed location are kept.",
    },
    {
        "slug": "ny",
        "name": "All NY listings",
        "tip":  "Keeps only places within New York State -- broader than "
                "the five boroughs, Long Island and Upstate included. "
                "Places with no confirmed location are kept.",
    },
    {
        "slug": "nj",
        "name": "NJ only",
        "tip":  "Keeps only places in New Jersey. Places with no confirmed "
                "location are kept.",
    },
]

NYC_LOCALITIES          = ["new york", "brooklyn", "bronx", "queens", "staten island",
                           "astoria", "flushing", "long island city", "jamaica",
                           "ridgewood", "sunnyside", "woodside", "forest hills",
                           "jackson heights", "elmhurst", "corona", "rego park",
                           "far rockaway", "rockaway"]

MILES_PER_LAT_DEGREE    = math.pi * EARTH_RADIUS_MI / 180

NEAR_ME_START_RADIUS_MI = 0.75
NEAR_ME_MAX_RADIUS_MI   = 12

NEAR_ME_FALLBACK_COUNT  = 10

SORT_BY_SQL             = {
    "name":   "p.name COLLATE NOCASE",
    "date":   "p.created_at",
    "rating": "p.rating",
}
SORT_DIR_SQL   = {"asc": "ASC", "desc": "DESC"}

CARD_PAGE_SIZE = 10

LITERAL_FIELDS = ("name", "original_name", "address", "note", "description",
                  "review_summary", "generative_summary")

PREVIEW_FIELDS = ("note", "description", "review_summary", "generative_summary")



# ========================================================================
#   Geography From an Address
# ========================================================================

def state_from_address(address: str) -> str | None:
    """
    Pulls the two letter state out of a formatted address

    Args:
        address (str): A Google formatted address

    Returns:
        str | None: The state code in lowercase, or None
    """

    import re

    match = re.search(r",\s*([A-Z]{2})\s+\d{5}", address or "")
    return match.group(1).lower() if match else None


def locality_from_address(address: str) -> str | None:
    """
    Pulls the city or borough out of a formatted address

    Args:
        address (str): A Google formatted address

    Returns:
        str | None: The locality in lowercase, or None
    """

    parts = [p.strip() for p in (address or "").split(",")]

    for index, part in enumerate(parts):
        if state_from_address(", " + part + " 10000") or (
            len(part.split()) == 2 and part.split()[0].isupper()
            and len(part.split()[0]) == 2
        ):
            return parts[index - 1].lower() if index else None

    return parts[-3].lower() if len(parts) >= 3 else None


def in_manhattan(place: dict) -> bool | None:
    """
    Says whether a place sits in the Borough of Manhattan

    Args:
        place (dict): A place row carrying an address, lat, and lng

    Returns:
        bool | None: True when inside, False when outside, None when unknown
    """

    from services.suggest import in_manhattan_shape

    address = place.get("address") or ""
    state   = state_from_address(address)

    if state and state != "ny":
        return False

    locality = locality_from_address(address)
    if locality and state == "ny":
        return locality == "new york"

    if place.get("lat") is None or place.get("lng") is None:
        return None

    return in_manhattan_shape(place["lng"], place["lat"])


def in_nyc(place: dict) -> bool | None:
    """
    Says whether a place sits within the five boroughs

    Args:
        place (dict): A place row carrying an address, lat, and lng

    Returns:
        bool | None: True when inside, False when outside, None when unknown
    """

    from services.suggest import geography_tags

    address = place.get("address") or ""
    state   = state_from_address(address)

    if state and state != "ny":
        return False

    locality = locality_from_address(address)
    if locality and state == "ny" and any(
        locality.startswith(n) for n in NYC_LOCALITIES
    ):
        return True

    if place.get("lat") is None or place.get("lng") is None:
        return None

    return "nyc" in geography_tags(place["lat"], place["lng"])


def in_ny_state(place: dict) -> bool | None:
    """
    Says whether a place sits in New York State, which is broader than the five boroughs and takes in Long Island, Westchester, and Upstate

    Args:
        place (dict): A place row carrying an address, lat, and lng

    Returns:
        bool | None: True when inside, False when outside, None when unknown
    """

    state = state_from_address(place.get("address") or "")

    if state:
        return state == "ny"

    if in_nyc(place) is True:
        return True

    return None


def in_nj(place: dict) -> bool | None:
    """
    Says whether a place sits in New Jersey

    Args:
        place (dict): A place row carrying an address

    Returns:
        bool | None: True when inside, False when outside, None when unknown
    """

    state = state_from_address(place.get("address") or "")
    return state == "nj" if state else None



# ========================================================================
#   Locations and Exclusions
# ========================================================================

def apply_locations(places: list, location_slugs: list) -> list:
    """
    Narrows to places matching ANY of the chosen locations

    Args:
        places (list): Output of the place query
        location_slugs (list): Slugs from LOCATIONS to require, or empty for no location narrowing

    Returns:
        list: The places that survived
    """

    if not location_slugs:
        return places

    wanted = set(location_slugs)
    checks = {
        "manhattan": in_manhattan,
        "nyc":       in_nyc,
        "ny":        in_ny_state,
        "nj":        in_nj,
    }
    active = [checks[slug] for slug in wanted if slug in checks]

    if not active:
        return places

    return [
        place for place in places
        if any(check(place) is not False for check in active)
    ]


def apply_exclusions(places: list, exclude_slugs: list) -> list:
    """
    Drops places matching any chosen exclusion

    Args:
        places (list): Output of the place query
        exclude_slugs (list): Slugs of the exclusions to apply

    Returns:
        list: The places that survived
    """

    if not exclude_slugs:
        return places

    wanted    = set(exclude_slugs)
    lists_out = {s.split(".", 1)[1] for s in wanted if s.startswith("list.")}
    tags_out  = {s.split(".", 1)[1] for s in wanted if s.startswith("tag.")}
    kept      = []

    for place in places:
        if "outside-manhattan" in wanted and in_manhattan(place) is False:
            continue

        if "outside-nyc" in wanted and in_nyc(place) is False:
            continue

        if "outside-ny" in wanted and in_ny_state(place) is False:
            continue

        if "all-of-ny" in wanted and in_ny_state(place) is True:
            continue

        if lists_out and lists_out & {
            ref["slug"] for ref in place.get("list_refs") or []
        }:
            continue

        if tags_out and tags_out & {
            ref["slug"] for ref in place.get("tag_refs") or []
        }:
            continue

        kept.append(place)

    return kept



# ========================================================================
#   Near Me and the Viewport
# ========================================================================

def parse_viewport(raw: str | None) -> tuple | None:
    """
    Reads the "viewport" query param into a (south, west, north, east) box

    Args:
        raw (str | None): The raw "viewport" query value, or None

    Returns:
        tuple | None: (south, west, north, east) as floats, or None when raw is missing or does not parse to four real coordinates with the box the right way up (south at or below north)
    """

    if not raw:
        return None

    parts = raw.split(",")
    if len(parts) != 4:
        return None

    try:
        south, west, north, east = (float(part) for part in parts)
    except ValueError:
        return None

    if not (-90 <= south <= 90 and -90 <= north <= 90
            and -180 <= west <= 180 and -180 <= east <= 180):
        return None

    if south > north:
        return None

    return south, west, north, east


def parse_map_view(raw: str | None) -> tuple | None:
    """
    Reads the "view" query param into a (lat, lng, zoom) exact camera

    Args:
        raw (str | None): The raw "view" query value, or None

    Returns:
        tuple | None: (lat, lng, zoom) with lat and lng as floats and zoom as an int, or None when raw is missing or does not parse to a real camera. Zoom is bounded loosely (0 to 24) just to catch garbage, since Leaflet clamps to whatever the tile layer can serve on its own
    """

    if not raw:
        return None

    parts = raw.split(",")
    if len(parts) != 3:
        return None

    try:
        lat, lng, zoom = float(parts[0]), float(parts[1]), float(parts[2])
    except ValueError:
        return None

    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None

    if not (0 <= zoom <= 24):
        return None

    return lat, lng, int(round(zoom))


def _distance_miles(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """
    Computes the great-circle distance between two coordinates, in miles

    Args:
        lat1 (float): Latitude of the first point
        lng1 (float): Longitude of the first point
        lat2 (float): Latitude of the second point
        lng2 (float): Longitude of the second point

    Returns:
        float: The distance in miles
    """

    lat1_r, lng1_r, lat2_r, lng2_r = (
        math.radians(v) for v in (lat1, lng1, lat2, lng2)
    )
    d_lat = lat2_r - lat1_r
    d_lng = lng2_r - lng1_r

    a = (math.sin(d_lat / 2) ** 2
         + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(d_lng / 2) ** 2)

    return EARTH_RADIUS_MI * 2 * math.asin(math.sqrt(a))


def _annotate_distance(places: list, lat: float, lng: float) -> None:
    """
    Sets distance_mi on every place, in place, without reordering them

    Args:
        places (list): Output of the place query
        lat (float): Latitude that distance is measured from
        lng (float): Longitude that distance is measured from

    Returns:
        None
    """

    for place in places:
        if place.get("lat") is None or place.get("lng") is None:
            place["distance_mi"] = None
        else:
            place["distance_mi"] = round(
                _distance_miles(lat, lng, place["lat"], place["lng"]), 1
            )


def sort_by_distance(places: list, lat: float, lng: float) -> list:
    """
    Orders places by distance from a point, nearest first

    Args:
        places (list): Output of the place query
        lat (float): Latitude that near is measured from
        lng (float): Longitude that near is measured from

    Returns:
        list: The same places, sorted nearest first
    """

    _annotate_distance(places, lat, lng)

    return sorted(
        places,
        key=lambda p: p["distance_mi"] if p["distance_mi"] is not None
             else float("inf")
    )


def nearest_matches(places: list, lat: float, lng: float, keep_order: bool = False) -> dict:
    """
    Narrows to every placeable match near a point, closest first

    Args:
        places (list): Output of the place query, already filtered
        lat (float): Latitude that near is measured from
        lng (float): Longitude that near is measured from
        keep_order (bool): Keep the places' incoming order (an explicit sort_by) instead of ranking by distance

    Returns:
        dict: Holds "places" (every match, nearest first unless keep_order, each carrying distance_mi) and "total" (how many placeable places matched)
    """

    placeable = [
        place for place in places
        if place.get("lat") is not None and place.get("lng") is not None
    ]

    if keep_order:
        _annotate_distance(placeable, lat, lng)
        ranked = placeable
    else:
        ranked = sort_by_distance(placeable, lat, lng)

    return {"places": ranked, "total": len(ranked)}


def within_bounds(places: list, south: float, west: float, north: float, east: float) -> list:
    """
    Keeps only places whose coordinates fall inside a map viewport

    Args:
        places (list): Output of the place query
        south (float): Southern edge of the viewport
        west (float): Western edge of the viewport
        north (float): Northern edge of the viewport
        east (float): Eastern edge of the viewport, all read off the map when Update is tapped (see parse_viewport())

    Returns:
        list: The places sitting inside the box
    """

    return [
        place for place in places
        if place.get("lat") is not None and place.get("lng") is not None
        and south <= place["lat"] <= north and west <= place["lng"] <= east
    ]


def viewport_matches(places: list, bounds: tuple, keep_order: bool = False) -> dict:
    """
    Narrows to every place inside a box, the ones closest to its own center first

    Args:
        places (list): Output of the place query, already filtered
        bounds (tuple): (south, west, north, east)
        keep_order (bool): Keep the places' incoming order (an explicit sort_by) instead of ranking by distance to the box's center

    Returns:
        dict: Same shape as nearest_matches(), with "places" (nearest the box's center first unless keep_order, each carrying distance_mi) and "total"
    """

    south, west, north, east = bounds
    inside     = within_bounds(places, south, west, north, east)
    center_lat = (south + north) / 2
    center_lng = (west + east) / 2

    return nearest_matches(inside, center_lat, center_lng, keep_order=keep_order)


def _radius_box(lat: float, lng: float, radius_mi: float) -> tuple:
    """
    Builds a (south, west, north, east) box radius_mi out from a point in every direction

    Args:
        lat (float): Latitude of the center point
        lng (float): Longitude of the center point
        radius_mi (float): How far out the box should reach, in every direction, from that center

    Returns:
        tuple: (south, west, north, east), clamped to real coordinate range in case a large enough radius would otherwise push past the poles or the antimeridian
    """

    lat_delta = radius_mi / MILES_PER_LAT_DEGREE
    miles_per_lng_degree = MILES_PER_LAT_DEGREE * math.cos(math.radians(lat))
    lng_delta = radius_mi / max(miles_per_lng_degree, 0.0001)

    return (
        max(-90, lat - lat_delta), max(-180, lng - lng_delta),
        min(90, lat + lat_delta), min(180, lng + lng_delta),
    )


def near_me_matches(places: list, lat: float, lng: float, keep_order: bool = False) -> dict:
    """
    Narrows to what is actually near a point, not just the closest handful of it

    Args:
        places (list): Output of the place query, already filtered
        lat (float): Latitude that near is measured from
        lng (float): Longitude that near is measured from
        keep_order (bool): Keep the places' incoming order (an explicit sort_by) instead of ranking by distance. The last-resort fallback below always ranks by distance regardless, since "the closest handful" is the whole point of it

    Returns:
        dict: Same shape as nearest_matches(), with "places" (nearest first unless keep_order, each carrying distance_mi) and "total"
    """

    radius = NEAR_ME_START_RADIUS_MI

    while radius <= NEAR_ME_MAX_RADIUS_MI:
        result = viewport_matches(places, _radius_box(lat, lng, radius), keep_order=keep_order)
        if result["total"]:
            return result
        radius *= 2

    fallback           = nearest_matches(places, lat, lng)
    fallback["places"] = fallback["places"][:NEAR_ME_FALLBACK_COUNT]
    fallback["total"]  = len(fallback["places"])

    return fallback



# ========================================================================
#   Querying Places
# ========================================================================

def _place_order_clause(sort_by: str, sort_dir: str) -> str:
    """
    Builds the ORDER BY clause filtered_places() runs with

    Args:
        sort_by (str): "name", "date", "rating", or anything else/None
        sort_dir (str): "asc", "desc", or anything else/None

    Returns:
        str: A SQL ORDER BY clause
    """

    column    = SORT_BY_SQL.get(sort_by)
    direction = SORT_DIR_SQL.get(sort_dir)

    if not column or not direction:
        return "p.excluded, p.name COLLATE NOCASE"

    if sort_by == "date":
        return f"p.excluded, {column} {direction}, p.id {direction}"

    if sort_by == "rating":
        return (
            f"p.excluded, (CASE WHEN {column} IS NULL THEN 1 ELSE 0 END), "
            f"{column} {direction}, p.name COLLATE NOCASE"
        )

    return f"p.excluded, {column} {direction}"


def filtered_places(
    conn:                sqlite3.Connection,
    list_slugs:          list | None = None,
    tag_slugs:           list | None = None,
    query:               str | None  = None,
    show_excluded:       bool        = True,
    has_media:           bool        = False,
    unvisited_only:      bool        = False,
    visited_only:        bool        = False,
    min_lists:           int         = 1,
    price_level_min:     int | None  = None,
    price_level_max:     int | None  = None,
    include_free:        bool        = False,
    source_kinds:        list | None = None,
    only_ids:            list | None = None,
    missing_google_info: bool        = False,
    sort_by:             str | None  = None,
    sort_dir:            str | None  = None,
    limit:               int         = 5000,
) -> list:
    """
    Returns places for the map, with everything a card needs

    Args:
        conn (sqlite3.Connection): Open database connection
        list_slugs (list | None): Restrict to these lists, or None for all included
        tag_slugs (list | None): Require all of these tags, or None
        query (str | None): Substring to match on name or note, or None
        show_excluded (bool): Include places you have already dropped
        has_media (bool): Only places saved with a reel or video link
        unvisited_only (bool): Only places with neither a logged visit nor the manual "visited" tag
        visited_only (bool): Only places with a logged visit, the manual "visited" tag, or both, which reads two signals instead of one (see the visited_check clause below). Ticking both this and unvisited_only is a contradiction, not a special case, and just returns nothing, same as any other pair of filters that can't both be true
        min_lists (int): Only places on at least this many lists
        price_level_min (int | None): Google $ tier lower bound, or None
        price_level_max (int | None): Google $ tier upper bound, or None
        include_free (bool): Also let confirmed-free places through
        source_kinds (list | None): Only places saved from any of these platforms (e.g., instagram, youtube), or None for no source filter
        only_ids (list | None): Restrict to these place ids, or None for no restriction. This is how the natural-language search reaches the map, since search.search_places answers "what did that sentence mean" with a set of ids and everything else here is the ordinary filtering applied on top of them. An empty list is a real answer (nothing matched) and is honoured as such
        missing_google_info (bool): Only places Google Place Details has never been fetched for (details_fetched_at IS NULL), meaning no rating, hours, phone, website, or amenity facts yet, whether or not a place_id has been matched. The same gate resolver.backfill_place_details() uses, so this filter shows exactly what a backfill run would still pick up
        sort_by (str | None): "name", "date" (by created_at, the closest thing to a save date this data actually has, since there is no saved_at from Takeout to lean on; see services/db.py), or "rating" (Google's rating, unrated places sorted last in either direction). None, or any other value, falls back to the plain A-to-Z default, same as leaving sort_dir unset does
        sort_dir (str | None): "asc" or "desc". Only takes effect paired with a recognized sort_by; a sort_by with no matching sort_dir falls back to the plain A-to-Z default too, same as render_map() already only ever sends the two together. Near me and Update (see render_map()) still narrow to what is nearby, but only override this order with distance when no explicit sort_by is set -- an explicit sort stays in force within the narrowed set
        limit (int): Safety cap on rows, set well past the library size so it is never reached in practice

    Returns:
        list: Place dicts ready to render as cards and pins
    """

    # A place stays visible while any list is included
    clauses = [
        "EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "         WHERE pl.place_id = p.id AND l.archived = 0)"
    ]
    params = []

    if not show_excluded:
        clauses.append("p.excluded = 0")

    if list_slugs:
        marks = ",".join("?" for _ in list_slugs)
        clauses.append(
            "p.id IN (SELECT pl.place_id FROM place_lists pl"
            f"          JOIN lists l ON l.id = pl.list_id WHERE l.slug IN ({marks}))"
        )
        params.extend(list_slugs)

    for slug in (tag_slugs or []):
        clauses.append(
            "p.id IN (SELECT pt.place_id FROM place_tags pt"
            "          JOIN tags t ON t.id = pt.tag_id WHERE t.slug = ?)"
        )
        params.append(slug)

    if only_ids is not None:
        if not only_ids:
            return []

        marks = ",".join("?" for _ in only_ids)
        clauses.append(f"p.id IN ({marks})")
        params.extend(only_ids)
    elif query:
        clauses.append("(p.name LIKE ? OR p.note LIKE ?)")
        params.extend([f"%{query}%", f"%{query}%"])

    if has_media:
        clauses.append("p.media_url IS NOT NULL")

    if missing_google_info:
        clauses.append("p.details_fetched_at IS NULL")

    visited_check = (
        "(EXISTS (SELECT 1 FROM visits v WHERE v.place_id = p.id)"
        " OR EXISTS (SELECT 1 FROM place_tags pt"
        "             JOIN tags t ON t.id = pt.tag_id"
        "             WHERE pt.place_id = p.id AND t.slug = ?))"
    )

    if unvisited_only:
        clauses.append(f"NOT {visited_check}")
        params.append("visited")

    if visited_only:
        clauses.append(visited_check)
        params.append("visited")

    if min_lists > 1:
        clauses.append(
            "(SELECT COUNT(*) FROM place_lists pl2 WHERE pl2.place_id = p.id) >= ?"
        )
        params.append(min_lists)

    if price_level_min is not None or price_level_max is not None or include_free:
        lo = price_level_min if price_level_min is not None else 1
        hi = price_level_max if price_level_max is not None else 4
        free_clause = "p.price_level = 0 OR " if include_free else ""
        clauses.append(
            f"(p.price_level IS NULL OR {free_clause}"
            "(p.price_level BETWEEN ? AND ?))"
        )
        params.extend([lo, hi])

    order_clause = _place_order_clause(sort_by, sort_dir)

    sql = f"""
        SELECT p.*,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names,
               (SELECT GROUP_CONCAT(t.name, ', ')
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names,
               (SELECT GROUP_CONCAT(l.slug || char(31) || l.name, char(30))
                  FROM place_lists pl5 JOIN lists l ON l.id = pl5.list_id
                 WHERE pl5.place_id = p.id AND l.archived = 0) AS list_pairs,
               (SELECT GROUP_CONCAT(t.slug || char(31) || t.name, char(30))
                  FROM place_tags pt2 JOIN tags t ON t.id = pt2.tag_id
                 WHERE pt2.place_id = p.id ORDER BY t.sort_order) AS tag_pairs
          FROM places p
         WHERE {' AND '.join(clauses)}
         ORDER BY {order_clause}
         LIMIT ?
    """
    params.append(limit)

    rows = [dict(row) for row in conn.execute(sql, params)]

    if source_kinds:
        from services.search import matches_source

        wanted = {k.lower() for k in source_kinds}
        rows   = [r for r in rows if matches_source(r, wanted)]

    from services.search import split_ref_pairs

    for row in rows:
        row["lists"]        = [n for n in (row["list_names"] or "").split(" | ") if n]
        row["hidden_lists"] = [
            n for n in (row["hidden_list_names"] or "").split(" | ") if n
        ]
        row["tags"]      = [t for t in (row["tag_names"] or "").split(", ") if t]
        row["list_refs"] = split_ref_pairs(row.get("list_pairs"))
        row["tag_refs"]  = split_ref_pairs(row.get("tag_pairs"))

        row["trusted"] = (
            row["lat"] is not None
            and (row["review_status"] == "accepted"
                 or (row["match_score"] or 0) >= 0.6)
        )

    return rows


def no_pin_count(conn: sqlite3.Connection) -> int:
    """
    Counts places still waiting on a confirmed location

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many in-scope places still need your attention
    """

    return sum(
        1 for place in filtered_places(conn)
        if not place["trusted"] and place["review_status"] != "accepted"
    )


def set_excluded(conn: sqlite3.Connection, place_ids: list, excluded: bool) -> int:
    """
    Includes or excludes a set of places

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): Place row ids to change
        excluded (bool): True to drop them, False to bring them back

    Returns:
        int: How many rows changed
    """

    if not place_ids:
        return 0

    marks  = ",".join("?" for _ in place_ids)
    cursor = conn.execute(
        f"UPDATE places SET excluded = ?, updated_at = datetime('now')"
        f" WHERE id IN ({marks})",
        (1 if excluded else 0, *place_ids),
    )
    conn.commit()
    return cursor.rowcount


def map_stats(conn: sqlite3.Connection, places: list) -> dict:
    """
    Summarizes a filtered set for the header

    Args:
        conn (sqlite3.Connection): Open database connection
        places (list): Output of filtered_places

    Returns:
        dict: Counts of what is shown, drawn, excluded, and unmapped
    """

    return {
        "total":    len(places),
        "drawn":    sum(1 for p in places if p["trusted"] and not p["excluded"]),
        "excluded": sum(1 for p in places if p["excluded"]),
        "unmapped": sum(1 for p in places if not p["trusted"]),
    }


def paginate_places(places: list, page: int = 1) -> dict:
    """
    Narrows to one page of CARD_PAGE_SIZE places for the card gallery

    Args:
        places (list): The full filtered (and possibly near or viewport narrowed) set, in whatever order the map already shows it
        page (int): The 1-indexed page to return, where out-of-range values clamp into [1, total_pages]

    Returns:
        dict: Holds "places" (this page's places), "page" (the page actually returned, after clamping), "total_pages" (how many pages exist, at least 1), and "total" (how many places were paginated over)
    """

    total       = len(places)
    total_pages = max(1, math.ceil(total / CARD_PAGE_SIZE))
    page        = min(max(page, 1), total_pages)
    start       = (page - 1) * CARD_PAGE_SIZE

    return {
        "places":      places[start:start + CARD_PAGE_SIZE],
        "page":        page,
        "total_pages": total_pages,
        "total":       total,
    }


def removed_count(conn: sqlite3.Connection) -> int:
    """
    Counts places you removed, regardless of the current filters

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many in-scope places you have removed
    """

    return conn.execute(
        """
        SELECT COUNT(*) FROM places p
         WHERE p.excluded = 1
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
        """
    ).fetchone()[0]



# ========================================================================
#   Keyword Search
# ========================================================================

def _search_corpus(conn: sqlite3.Connection) -> list:
    """
    Reads every place's searchable text, one list of fields per place

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: (place id, list of text fields) pairs, empty fields dropped
    """

    columns = ", ".join(f"p.{field}" for field in LITERAL_FIELDS)
    rows    = conn.execute(
        f"""
        SELECT p.id, {columns},
               (SELECT f.google_text FROM places_fts f WHERE f.rowid = p.id)
                   AS google_text,
               (SELECT e.summary FROM enrichment e WHERE e.place_id = p.id)
                   AS enrichment_summary,
               (SELECT GROUP_CONCAT(d.dish, char(10))
                  FROM dishes d WHERE d.place_id = p.id) AS dish_text
          FROM places p
        """
    ).fetchall()

    extra = ("google_text", "enrichment_summary", "dish_text")

    return [
        (row["id"], [row[field] for field in LITERAL_FIELDS + extra if row[field]])
        for row in rows
    ]


def literal_matcher(
    query:      str,
    match_case: bool = False,
    whole_word: bool = False,
    regex:      bool = False,
) -> re.Pattern:
    """
    Compiles the pattern behind the search box's Aa, ab, and .* switches

    Args:
        query (str): The raw search box text
        match_case (bool): Match the case exactly
        whole_word (bool): Only match at word boundaries
        regex (bool): Read the query as a regular expression

    Returns:
        re.Pattern: The compiled pattern

    Raises:
        re.error: When regex is on and the query does not compile
    """

    pattern = query if regex else re.escape(query)

    if whole_word:
        pattern = r"\b(?:" + pattern + r")\b"

    return re.compile(pattern, 0 if match_case else re.IGNORECASE)


def literal_match_ids(
    conn:       sqlite3.Connection,
    query:      str,
    match_case: bool = False,
    whole_word: bool = False,
    regex:      bool = False,
) -> list | None:
    """
    Finds places whose text matches the query under the Aa, ab, or .* switch

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The raw search box text
        match_case (bool): Match the case exactly
        whole_word (bool): Only match at word boundaries
        regex (bool): Read the query as a regular expression

    Returns:
        list | None: Matching place ids, or None when the pattern is invalid, which the caller shows as an error rather than as no results
    """

    try:
        rx = literal_matcher(query, match_case, whole_word, regex)
    except re.error:
        return None

    return [
        place_id for place_id, fields in _search_corpus(conn)
        if any(rx.search(text) for text in fields)
    ]


def keyword_terms(query: str) -> list:
    """
    Splits the search box into the keywords a plain search looks for

    Args:
        query (str): The raw search box text

    Returns:
        list: Distinct keywords, longest first so a longer term wins over a word inside it when the highlighter walks them in order
    """

    seen  = set()
    terms = []

    for word in (query or "").split():
        if word.lower() in seen:
            continue

        seen.add(word.lower())
        terms.append(word)

    return sorted(terms, key=len, reverse=True)


def keyword_match_ids(conn: sqlite3.Connection, query: str) -> list:
    """
    Finds places containing every keyword in the query, anywhere in their text

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The raw search box text

    Returns:
        list: Matching place ids
    """

    terms = keyword_terms(query)

    if not terms:
        return []

    matches = []

    for place_id, fields in _search_corpus(conn):
        lowered = [text.lower() for text in fields]

        if all(any(_find_term_hit(term, text) != -1 for text in lowered)
               for term in terms):
            matches.append(place_id)

    return matches


def _find_term_hit(term: str, lowered_text: str) -> int:
    """
    Finds where a search term hits in already-lowercased text

    Args:
        term (str): One search term, from keyword_terms()
        lowered_text (str): Already-lowercased text to search

    Returns:
        int: The index to center an excerpt on, or -1 when no match
    """

    term = term.lower()
    hit  = lowered_text.find(term)
    if hit != -1:
        return hit

    if "-" in term:
        pieces = [p for p in term.split("-") if p]
        if pieces and all(p in lowered_text for p in pieces):
            return lowered_text.find(pieces[0])

    return -1


def match_preview(
    place:   dict,
    terms:   list,
    width:   int               = 260,
    matcher: re.Pattern | None = None,
) -> str:
    """
    Builds an excerpt of a place's text around the first search term that hits

    Args:
        place (dict): A place row
        terms (list): Search terms, from keyword_terms()
        width (int): Roughly how many characters of context to keep
        matcher (re.Pattern | None): The compiled pattern a literal or regex search ran under, which takes precedence over terms. Without it a regex search would find no excerpt at all, since "^The" appears nowhere in anybody's note as those four characters

    Returns:
        str: The excerpt, elided at each end where it was cut, or an empty string when no field contains any of the terms
    """

    if not terms and not matcher:
        return ""

    for field in PREVIEW_FIELDS:
        text = (place.get(field) or "").strip()

        if not text:
            continue

        hit = -1

        if matcher:
            found = matcher.search(text)
            hit   = found.start() if found else -1
        else:
            lowered = text.lower()

            for term in terms:
                hit = _find_term_hit(term, lowered)
                if hit != -1:
                    break

        if hit == -1:
            continue

        start = max(0, hit - width // 2)
        end   = min(len(text), start + width)

        if start:
            space = text.find(" ", start)
            start = space + 1 if 0 <= space < hit else start

        if end < len(text):
            space = text.rfind(" ", hit, end)
            end   = space if space > hit else end

        excerpt = text[start:end].strip()

        return ("\u2026" if start else "") + excerpt + ("\u2026" if end < len(text) else "")

    return _google_fact_preview(place, terms, matcher)


def _google_fact_preview(place: dict, terms: list, matcher: re.Pattern) -> str:
    """
    Names the short Google-sourced fact a search matched, when none of PREVIEW_FIELDS' prose contains the term

    Args:
        place (dict): A place row carrying the Google detail columns
        terms (list): Search terms, from keyword_terms()
        matcher (re.Pattern): A literal or regex search's own pattern, same as match_preview()'s own parameter

    Returns:
        str: The matching fact as-is, or an empty string when nothing here matches either (the search matched on the name alone, say)
    """

    from services.google_details import display_fields

    fields = display_fields(place)

    candidates = [fields.get("type_label"), fields.get("status_label"),
                  fields.get("website_label"), fields.get("phone"),
                  fields.get("payment")]
    candidates.extend(f"{h['day']} {h['time']}" for h in fields.get("hours") or [])
    candidates.extend(
        a["label"] for a in fields.get("amenities") or [] if a["state"] == "yes"
    )
    candidates.extend(fields.get("parking") or [])

    for text in candidates:
        if not text:
            continue

        if matcher:
            if matcher.search(text):
                return text
        elif any(_find_term_hit(term, text.lower()) != -1 for term in terms):
            return text

    return ""


def available_filters(
    conn:          sqlite3.Connection,
    exclude_slugs: list | None = None,
    query:         str | None  = None,
    only_ids:      list | None = None,
) -> dict:
    """
    Counts what each list and tag would still give you, after exclusions

    Args:
        conn (sqlite3.Connection): Open database connection
        exclude_slugs (list | None): Exclusions currently applied
        query (str | None): Text filter currently applied, or None
        only_ids (list | None): The parsed search's matching ids, or None, passed straight through so the counts in the menus describe the same set the map is showing

    Returns:
        dict: Keys lists, tags, and total, with lists and tags each mapping slug to a count
    """

    places    = filtered_places(conn, None, None, query, show_excluded=False,
                                only_ids=only_ids)
    survivors = apply_exclusions(places, exclude_slugs)
    ids       = [p["id"] for p in survivors]

    if not ids:
        return {"lists": {}, "tags": {}, "total": 0}

    marks = ",".join("?" for _ in ids)

    lists = {
        row["slug"]: row["n"] for row in conn.execute(
            f"""SELECT l.slug, COUNT(*) AS n
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id IN ({marks}) GROUP BY l.id""", ids
        )
    }

    tags = {
        row["slug"]: row["n"] for row in conn.execute(
            f"""SELECT t.slug, COUNT(*) AS n
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id IN ({marks}) GROUP BY t.id""", ids
        )
    }

    return {"lists": lists, "tags": tags, "total": len(ids)}