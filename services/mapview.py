"""
The filtered map view, and place-level include or exclude.

List-level inclusion answers "is this list about outings at all". This
answers the finer question of whether a particular place belongs, which is
far easier to judge by seeing it on a map than by reading its name. A place
in Phoenix sitting on a New York list is obvious as a pin and invisible as
a row of text.
"""

import math
import re

# Earth's mean radius in miles, for the haversine distance "Near me" uses
EARTH_RADIUS_MI = 3958.8

# [lat, lng, zoom] the map opens on when there are zero places to fit
# bounds to and no Update camera to reopen on either, which is the ordinary
# "your filters matched nothing" case (see render_map()'s map_view). A
# map with nothing to frame itself against still needs somewhere to
# point; this is a wide-enough view of the five boroughs (plus a sliver
# of NJ and Long Island) that panning to real results from here is
# never more than a scroll away, the same shape as EXCLUSIONS' own
# "Outside NYC" boundary.
DEFAULT_MAP_VIEW = [40.7128, -73.9700, 10]


# The Exclude side of the Location section. All four read coordinates or
# a geocoded address rather than tags, so they work on places you have
# not tagged yet, which is most of them. Order here is the order they
# render in (see map.html).
EXCLUSIONS = [
    {
        "slug": "outside-manhattan",
        "name": "Outside Manhattan",
        "kind": "geo",
        "tip": "Drops anything not on Manhattan island, decided from its "
               "coordinates rather than its tags. Places with no confirmed "
               "location are kept, since we cannot tell.",
    },
    {
        "slug": "outside-nyc",
        "name": "Outside NYC",
        "kind": "geo",
        "tip": "Drops anything outside the five boroughs, decided from its "
               "coordinates. Places with no confirmed location are kept.",
    },
    {
        "slug": "outside-ny",
        "name": "Outside NY",
        "kind": "geo",
        "tip": "Drops anything outside New York State entirely. Places "
               "with no confirmed location are kept.",
    },
    {
        "slug": "all-of-ny",
        "name": "All NY listings",
        "kind": "geo",
        "tip": "Drops all listings in NY.",
    },
]


# The Include side of the Location section, with the same four boundaries as
# EXCLUSIONS, phrased as what to keep rather than what to drop. Checking
# more than one is an OR, same as ticking several lists: "Manhattan only"
# plus "NJ only" shows Manhattan AND New Jersey, not their intersection
# (which could only ever be empty).
LOCATIONS = [
    {
        "slug": "manhattan",
        "name": "Manhattan only",
        "tip": "Keeps only places on Manhattan island, decided from "
               "coordinates rather than tags. Places with no confirmed "
               "location are kept, since we cannot tell.",
    },
    {
        "slug": "nyc",
        "name": "All of NYC",
        "tip": "Keeps only places within the five boroughs. Places with "
               "no confirmed location are kept.",
    },
    {
        "slug": "ny",
        "name": "All NY listings",
        "tip": "Keeps only places within New York State -- broader than "
               "the five boroughs, Long Island and Upstate included. "
               "Places with no confirmed location are kept.",
    },
    {
        "slug": "nj",
        "name": "NJ only",
        "tip": "Keeps only places in New Jersey. Places with no confirmed "
               "location are kept.",
    },
]


# Google hands back a formatted address with the state and the locality in
# it, which settles the question far better than geography can. Hoboken and
# Brooklyn sit at almost the same longitude with a river between them, so a
# bounding box calls Hoboken New York. The address never does.
#
# This list says yes, never no. It cannot say no because it cannot be
# finished: Google addresses Manhattan, Brooklyn, the Bronx and Staten
# Island by their borough, but Queens by neighbourhood, and Queens has
# something like a hundred of them. Woodhaven, Richmond Hill, Maspeth,
# Little Neck and Oakland Gardens were all being read as outside the
# city. So a name here is a shortcut to True, and anything else in New
# York State falls through to the outline (see in_nyc()).
NYC_LOCALITIES = ["new york", "brooklyn", "bronx", "queens", "staten island",
                  "astoria", "flushing", "long island city", "jamaica",
                  "ridgewood", "sunnyside", "woodside", "forest hills",
                  "jackson heights", "elmhurst", "corona", "rego park",
                  "far rockaway", "rockaway"]


def state_from_address(address):
    """
    Pulls the two letter state out of a formatted address

    Args:
        address (str): A Google formatted address

    Returns:
        str: The state code in lowercase, or None
    """
    import re

    match = re.search(r",\s*([A-Z]{2})\s+\d{5}", address or "")
    return match.group(1).lower() if match else None


def locality_from_address(address):
    """
    Pulls the city or borough out of a formatted address

    Args:
        address (str): A Google formatted address

    Returns:
        str: The locality in lowercase, or None
    """
    parts = [p.strip() for p in (address or "").split(",")]

    # Google's shape is street, locality, state ZIP, country, so the
    # locality is the part just before the one holding the state
    for index, part in enumerate(parts):
        if state_from_address(", " + part + " 10000") or (
            len(part.split()) == 2 and part.split()[0].isupper()
            and len(part.split()[0]) == 2
        ):
            return parts[index - 1].lower() if index else None

    return parts[-3].lower() if len(parts) >= 3 else None


def in_manhattan(place):
    """
    Says whether a place sits in the Borough of Manhattan

    Reads the address first, since Google formats Manhattan addresses as
    "New York, NY" and every other borough by its own name (Governors
    Island included, despite sitting apart from the island of Manhattan
    on the map). Falls back to the outline when there is no address,
    which also covers Governors Island as its own small shape, see
    in_manhattan_shape().

    Args:
        place (dict): A place row carrying an address, lat, and lng

    Returns:
        bool: True when inside, False when outside, None when unknown
    """
    from services.suggest import in_manhattan_shape

    address = place.get("address") or ""
    state = state_from_address(address)

    if state and state != "ny":
        return False

    locality = locality_from_address(address)
    if locality and state == "ny":
        return locality == "new york"

    if place.get("lat") is None or place.get("lng") is None:
        return None

    return in_manhattan_shape(place["lng"], place["lat"])


def in_nyc(place):
    """
    Says whether a place sits within the five boroughs

    Args:
        place (dict): A place row carrying an address, lat, and lng

    Returns:
        bool: True when inside, False when outside, None when unknown
    """
    from services.suggest import geography_tags

    address = place.get("address") or ""
    state = state_from_address(address)

    # Anything outside New York State is not in New York City, which is
    # what a longitude test kept getting wrong about Hoboken. This is
    # also what keeps the outline out of the New Jersey question
    # entirely, since Hoboken never reaches the fall-through below.
    if state and state != "ny":
        return False

    # A known name settles it; an unknown one only means the list has
    # not heard of that neighbourhood, which is not the same as the
    # place being outside the city. Returning False here read Forest
    # Park, in Woodhaven, as outside New York City. Anything in New York
    # State the list does not recognize goes to the outline, which
    # answers Yonkers and Nassau County correctly too.
    locality = locality_from_address(address)
    if locality and state == "ny" and any(
        locality.startswith(n) for n in NYC_LOCALITIES
    ):
        return True

    if place.get("lat") is None or place.get("lng") is None:
        return None

    return "nyc" in geography_tags(place["lat"], place["lng"])


def in_ny_state(place):
    """
    Says whether a place sits in New York State, which is broader than the five boroughs and takes in Long Island, Westchester, and Upstate

    Args:
        place (dict): A place row carrying an address, lat, and lng

    Returns:
        bool: True when inside, False when outside, None when unknown
    """
    state = state_from_address(place.get("address") or "")

    if state:
        return state == "ny"

    # No parseable state text to read. Being confirmed inside the five
    # boroughs by coordinates still confirms the broader state even
    # though a coordinate check alone can never rule the state out, so
    # that one case is worth falling back to before giving up.
    if in_nyc(place) is True:
        return True

    return None


def in_nj(place):
    """
    Says whether a place sits in New Jersey

    Args:
        place (dict): A place row carrying an address

    Returns:
        bool: True when inside, False when outside, None when unknown
    """
    state = state_from_address(place.get("address") or "")
    return state == "nj" if state else None


def apply_locations(places, location_slugs):
    """
    Narrows to places matching ANY of the chosen locations

    This is the Include side of the Location section (see LOCATIONS), keeping
    only what is inside a boundary, the mirror image of apply_exclusions
    dropping what is outside one. Checking several is an OR, same as
    ticking several lists, so "Manhattan only" plus "NJ only" shows both,
    since their intersection could only ever be empty.
    A place whose location is unknown is always kept, matching how the
    price filter and every geographic exclusion both treat missing data,
    since not knowing is not the same as being out of range.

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
        "nyc": in_nyc,
        "ny": in_ny_state,
        "nj": in_nj,
    }
    active = [checks[slug] for slug in wanted if slug in checks]

    if not active:
        return places

    return [
        place for place in places
        if any(check(place) is not False for check in active)
    ]


def apply_exclusions(places, exclude_slugs):
    """
    Drops places matching any chosen exclusion

    Two kinds of exclusion share this one list. The built-in geographic
    ones ride as bare slugs ("outside-nyc"), and any list or tag
    can also be excluded, namespaced as "list.<slug>" or "tag.<slug>" so
    a list or tag can never collide with a built-in slug of the same
    name (excluding by the "seasonal" tag, for instance, rides as
    "tag.seasonal" through the generic path below, not as a bare
    "seasonal" special case).
    A dot rather than a colon because a slug is [a-z0-9-] by
    construction (see slugs.base_slug), so a dot can never appear inside
    one, and unlike a colon a browser does not percent-encode it out of a
    submitted form, so ?exclude=list.nyc-restaurants stays readable.
    A place whose location is unknown is never dropped by a geographic
    exclusion, since "we have not established where this is" is not the
    same as "this is somewhere else".

    Args:
        places (list): Output of the place query
        exclude_slugs (list): Slugs of the exclusions to apply

    Returns:
        list: The places that survived
    """
    if not exclude_slugs:
        return places

    wanted = set(exclude_slugs)
    lists_out = {s.split(".", 1)[1] for s in wanted if s.startswith("list.")}
    tags_out = {s.split(".", 1)[1] for s in wanted if s.startswith("tag.")}
    kept = []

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
#   Near me
# ========================================================================

def parse_near(raw):
    """
    Reads the "near" query param into a (lat, lng) pair

    The value is one comma-joined string ("40.712800,-74.006000") rather
    than two separate params, so turning it off from the chip well (see
    the Live filter chips section of app.js) is removing one hidden
    input instead of keeping a pair in sync.

    Args:
        raw (str): The raw "near" query value, or None

    Returns:
        tuple: (lat, lng) as floats, or None when raw is missing or does not parse to a real coordinate pair
    """
    if not raw or "," not in raw:
        return None

    lat_str, _, lng_str = raw.partition(",")

    try:
        lat, lng = float(lat_str), float(lng_str)
    except ValueError:
        return None

    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None

    return lat, lng


def parse_viewport(raw):
    """
    Reads the "viewport" query param into a (south, west, north, east) box

    One comma-joined string built client-side from the map's own current
    bounds when Update is tapped (see the "Search this area" section of
    app.js), the same shape parse_near() reads "near" in. It is four numbers
    rather than four separate params, so turning it off from the chip
    well is removing one hidden input rather than four.

    Args:
        raw (str): The raw "viewport" query value, or None

    Returns:
        tuple: (south, west, north, east) as floats, or None when raw is missing or does not parse to four real coordinates with the box the right way up (south at or below north)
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


def parse_map_view(raw):
    """
    Reads the "view" query param into a (lat, lng, zoom) exact camera

    A viewport is a box, not a camera. It survives being recomputed from a
    fresh fitBounds() because it only decides which places match, not
    where the map settles afterward. That settling is what this parses.
    Update also stows the map's own getCenter()/getZoom() at the moment
    it is tapped, so the next page load can put the camera back exactly
    where the person left it with map.setView() instead of re-deriving a
    view from viewport with fitBounds(), which pads the box out and so,
    however slightly, never reproduces the same zoom you actually had
    (see the map-init section of app.js for where this gets used).
    Comma-joined like near and viewport, for the same
    one-hidden-input-to-remove reason.

    Args:
        raw (str): The raw "view" query value, or None

    Returns:
        tuple: (lat, lng, zoom) with lat and lng as floats and zoom as an int, or None when raw is missing or does not parse to a real camera. Zoom is bounded loosely (0 to 24) just to catch garbage, since Leaflet clamps to whatever the tile layer can serve on its own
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


def _distance_miles(lat1, lng1, lat2, lng2):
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


def sort_by_distance(places, lat, lng):
    """
    Orders places by distance from a point, nearest first

    Every place gets a distance_mi field, rounded to one decimal, so the
    card can show it. A place with no confirmed location can't be
    measured, so it keeps distance_mi as None and sorts to the end, the
    same "not knowing isn't the same as being out of range"
    treatment the rest of this module gives an unplaced pin, rather
    than dropping it from the list.

    Args:
        places (list): Output of the place query
        lat (float): Latitude that near is measured from
        lng (float): Longitude that near is measured from

    Returns:
        list: The same places, sorted nearest first
    """
    for place in places:
        if place.get("lat") is None or place.get("lng") is None:
            place["distance_mi"] = None
        else:
            place["distance_mi"] = round(
                _distance_miles(lat, lng, place["lat"], place["lng"]), 1
            )

    return sorted(
        places,
        key=lambda p: p["distance_mi"] if p["distance_mi"] is not None
             else float("inf")
    )


def nearest_matches(places, lat, lng):
    """
    Narrows to every placeable match near a point, closest first

    "Near me" is a filter here, not just a sort. Unlike
    sort_by_distance(), a place with no confirmed location is
    dropped rather than parked at the end, since there is no closest to rank
    it against and the point of this view is a confident list of
    what is actually nearby.
    Uncapped on purpose, since viewport_matches() and near_me_matches()
    both call this, and neither wants its own result capped by
    this function underneath it. Whichever of the two render_map()
    actually calls owns its own idea of how much to show.

    Args:
        places (list): Output of the place query, already filtered
        lat (float): Latitude that near is measured from
        lng (float): Longitude that near is measured from

    Returns:
        dict: Holds "places" (every match, nearest first, each carrying distance_mi) and "total" (how many placeable places matched)
    """
    placeable = [
        place for place in places
        if place.get("lat") is not None and place.get("lng") is not None
    ]
    ranked = sort_by_distance(placeable, lat, lng)

    return {"places": ranked, "total": len(ranked)}


def within_bounds(places, south, west, north, east):
    """
    Keeps only places whose coordinates fall inside a map viewport

    A place with no confirmed location can't be judged in or out of a
    box, so it is dropped, the same call nearest_matches() makes for near me.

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


def viewport_matches(places, bounds):
    """
    Narrows to every place inside a box, the ones closest to its own center first

    This is the shared engine behind Update, which reads the box straight off
    the map's own current pan and zoom (see the "Search this area" section
    of app.js), and near_me_matches(), which builds a box of its
    own around a point instead of reading one off the map. No cap here,
    since zooming the map (or, for near me, how far its search radius
    reaches) is the control.

    Args:
        places (list): Output of the place query, already filtered
        bounds (tuple): (south, west, north, east)

    Returns:
        dict: Same shape as nearest_matches(), with "places" (nearest the box's center first, each carrying distance_mi) and "total"
    """
    south, west, north, east = bounds
    inside = within_bounds(places, south, west, north, east)
    center_lat = (south + north) / 2
    center_lng = (west + east) / 2

    return nearest_matches(inside, center_lat, center_lng)


# Degrees of latitude are a fixed distance apart everywhere on Earth,
# unlike degrees of longitude (see _radius_box() below, which needs
# that difference to build a genuinely square box). Derived from
# EARTH_RADIUS_MI via the plain arc-length formula (radius x radians),
# rather than hand-typing the commonly-quoted "~69 miles" and letting
# it drift out of sync with the constant the rest of this module
# already measures distance with.
MILES_PER_LAT_DEGREE = math.pi * EARTH_RADIUS_MI / 180

# near_me_matches() below starts a search this wide around the device
# (a "what's around the corner" distance, not "what's in the
# borough"), doubling out from there (0.75, 1.5, 3, 6,
# 12) until something turns up or this ceiling is hit. Past 12 miles
# "near me" has stopped meaning anything close to what the phrase
# promises, so the search gives up on a box entirely rather than
# doubling forever, and falls back to NEAR_ME_FALLBACK_COUNT below.
NEAR_ME_START_RADIUS_MI = 0.75
NEAR_ME_MAX_RADIUS_MI = 12

# The last resort when literally nothing sits within
# NEAR_ME_MAX_RADIUS_MI miles. Rather than hand back a genuinely
# empty near me, fall back to the closest few regardless of distance,
# however far that turns out to be. Deliberately small for the same
# reason a hard cap used to apply to every near-me search: this is the
# one path left where the result can't be bounded by a real box, so
# the map's own fit-to-markers zoom (see the map-init section of
# app.js) is the only thing keeping the view sane.
NEAR_ME_FALLBACK_COUNT = 10


def _radius_box(lat, lng, radius_mi):
    """
    Builds a (south, west, north, east) box radius_mi out from a point in every direction

    The shape matches what parse_viewport() reads off a real map, so
    near_me_matches() can hand it straight to viewport_matches() rather
    than needing its own narrowing logic.
    A degree of longitude covers less ground the closer you are to a
    pole (it shrinks toward a single point at 90 degrees, where every
    line of longitude meets), so converting radius_mi to a longitude
    delta has to account for latitude. A degree of latitude is the
    same distance everywhere, so that conversion does not.

    Args:
        lat (float): Latitude of the center point
        lng (float): Longitude of the center point
        radius_mi (float): How far out the box should reach, in every direction, from that center

    Returns:
        tuple: (south, west, north, east), clamped to real coordinate range in case a large enough radius would otherwise push past the poles or the antimeridian
    """
    lat_delta = radius_mi / MILES_PER_LAT_DEGREE
    miles_per_lng_degree = MILES_PER_LAT_DEGREE * math.cos(math.radians(lat))
    # Guards the division for a center pinned exactly at a pole. That is not
    # a real place in this app's data, but it is cheap insurance against a
    # ZeroDivisionError over a value that's already an edge case
    lng_delta = radius_mi / max(miles_per_lng_degree, 0.0001)

    return (
        max(-90, lat - lat_delta), max(-180, lng - lng_delta),
        min(90, lat + lat_delta), min(180, lng + lng_delta),
    )


def near_me_matches(places, lat, lng):
    """
    Narrows to what is actually near a point, not just the closest handful of it

    A fixed "closest 10" used to stand in for this. It read wrong two
    ways at once. As a headcount rather than a distance, it could mean
    a couple of blocks in a dense area or twenty-some miles somewhere
    sparse and call both "near", and a genuine 11th match sitting just
    past the cutoff, close enough to land inside the exact same map
    frame as the ten that did make it, would vanish for no reason a
    person looking at the map could see. This asks a geographic
    question instead, namely what is within NEAR_ME_START_RADIUS_MI of you,
    built into a box the same shape Update already reads off the map
    and handed to viewport_matches(). Near me and Update end up
    driven by the same "narrow to a box, uncapped, let the box's
    own size be the control" engine, seeded from a point instead of
    read off a live pan and zoom. A starting radius with nothing in it
    doubles outward (see NEAR_ME_MAX_RADIUS_MI) rather than coming back
    empty just because the first, smaller guess missed everything nearby.

    Args:
        places (list): Output of the place query, already filtered
        lat (float): Latitude that near is measured from
        lng (float): Longitude that near is measured from

    Returns:
        dict: Same shape as nearest_matches(), with "places" (nearest first, each carrying distance_mi) and "total"
    """
    radius = NEAR_ME_START_RADIUS_MI

    while radius <= NEAR_ME_MAX_RADIUS_MI:
        result = viewport_matches(places, _radius_box(lat, lng, radius))
        if result["total"]:
            return result
        radius *= 2

    fallback = nearest_matches(places, lat, lng)
    fallback["places"] = fallback["places"][:NEAR_ME_FALLBACK_COUNT]
    fallback["total"] = len(fallback["places"])

    return fallback


# The options menu's Sort toggle only ever sends one of these three
# sort_by values paired with one of these two sort_dir values (see
# render_map(), which validates against these same sets before calling
# filtered_places() at all), so interpolating them straight into the
# ORDER BY clause below is safe -- neither dict's values ever come from
# the raw, unvalidated query string.
SORT_BY_SQL = {
    "count": "(SELECT COUNT(*) FROM place_lists plc WHERE plc.place_id = p.id)",
    "name": "p.name COLLATE NOCASE",
    "date": "p.created_at",
}
SORT_DIR_SQL = {"asc": "ASC", "desc": "DESC"}


def _place_order_clause(sort_by, sort_dir):
    """
    Builds the ORDER BY clause filtered_places() runs with

    Count, Alphabetical, and Date added are the three choices the
    options menu's Sort toggle offers (see map.html). Anything else,
    sort_by and sort_dir both missing included, falls back to the plain
    A-to-Z default the app has always opened on -- a sort_by with no
    recognized sort_dir is treated the same as neither being set at
    all, rather than guessing a direction.

    Count and Date added both need a tiebreaker of their own, since
    neither is unique by itself: several hundred places tie at zero
    lists, and the one big bulk import shares a single created_at
    second across hundreds of rows. Date's tiebreak runs the same
    direction as its primary key, so newest wins the tie the same way
    it wins the primary sort; count's tiebreak is always A-to-Z, since
    a secondary alphabetical reads better than a secondary
    count-of-lists tiebreak would.

    Args:
        sort_by (str): "count", "name", "date", or anything else/None
        sort_dir (str): "asc", "desc", or anything else/None

    Returns:
        str: A SQL ORDER BY clause
    """
    column = SORT_BY_SQL.get(sort_by)
    direction = SORT_DIR_SQL.get(sort_dir)

    if not column or not direction:
        return "p.excluded, p.name COLLATE NOCASE"

    if sort_by == "date":
        return f"p.excluded, {column} {direction}, p.id {direction}"

    if sort_by == "count":
        return f"p.excluded, {column} {direction}, p.name COLLATE NOCASE"

    return f"p.excluded, {column} {direction}"


def filtered_places(conn, list_slugs=None, tag_slugs=None, query=None,
                    show_excluded=True, has_media=False, unvisited_only=False,
                    visited_only=False, min_lists=1, price_level_min=None,
                    price_level_max=None, include_free=False,
                    source_kinds=None, only_ids=None, missing_google_info=False,
                    sort_by=None, sort_dir=None, limit=5000):
    """
    Returns places for the map, with everything a card needs

    Carries the same filter set as the card view's search, so the two
    screens are two renderings of one filtered collection rather than
    two different filters.

    Args:
        conn (sqlite3.Connection): Open database connection
        list_slugs (list): Restrict to these lists, or None for all included
        tag_slugs (list): Require all of these tags, or None
        query (str): Substring to match on name or note, or None
        show_excluded (bool): Include places you have already dropped
        has_media (bool): Only places saved with a reel or video link
        unvisited_only (bool): Only places with neither a logged visit nor the manual "visited" tag
        visited_only (bool): Only places with a logged visit, the manual "visited" tag, or both, which reads two signals instead of one (see the visited_check clause below). Ticking both this and unvisited_only is a contradiction, not a special case, and just returns nothing, same as any other pair of filters that can't both be true
        min_lists (int): Only places on at least this many lists
        price_level_min (int): Google $ tier lower bound, or None
        price_level_max (int): Google $ tier upper bound, or None
        include_free (bool): Also let confirmed-free places through
        source_kinds (list): Only places saved from any of these platforms (e.g., instagram, youtube), or None for no source filter
        only_ids (list): Restrict to these place ids, or None for no restriction. This is how the natural-language search reaches the map, since search.search_places answers "what did that sentence mean" with a set of ids and everything else here is the ordinary filtering applied on top of them. An empty list is a real answer (nothing matched) and is honoured as such
        missing_google_info (bool): Only places Google Place Details has never been fetched for (details_fetched_at IS NULL), meaning no rating, hours, phone, website, or amenity facts yet, whether or not a place_id has been matched. The same gate resolver.backfill_place_details() uses, so this filter shows exactly what a backfill run would still pick up
        sort_by (str): "count" (how many lists a place is saved to), "name", or "date" (by created_at, the closest thing to a save date this data actually has, since there is no saved_at from Takeout to lean on; see services/db.py). None, or any other value, falls back to the plain A-to-Z default, same as leaving sort_dir unset does
        sort_dir (str): "asc" or "desc". Only takes effect paired with a recognized sort_by; a sort_by with no matching sort_dir falls back to the plain A-to-Z default too, same as render_map() already only ever sends the two together. Near me and Update (see render_map()) still sort by distance on top of whichever order this resolves to, same as they already override the plain alphabetical default
        limit (int): Safety cap on rows, set well past the library size so it is never reached in practice

    Returns:
        list: Place dicts ready to render as cards and pins
    """
    clauses = [
        # A place stays visible while any list it sits on is still included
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

    # only_ids and query are alternatives, not a pair: the search box's
    # ids already carry the text match (every keyword, across every text
    # field), and re-applying a LIKE on the raw box on top of them would
    # demand the whole phrase appear in the name or note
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

    # A place counts as visited if EITHER signal says so: a logged visit
    # in the passport (the visits table), or the older "visited" tag
    # applied by hand before that table existed. Some places only carry
    # one of the two (an early one tagged visited during setup, a
    # newer one only ever logged through "Mark visited"), so this reads
    # both rather than picking a winner.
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

    # The same soft price filter as search.py: a place Google never
    # priced still shows rather than being excluded for a fact nobody
    # has established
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

    # Same Python-side source filter as search.py, and for the same
    # reason: it reads every link in the note, not just the first
    if source_kinds:
        from services.search import matches_source

        wanted = {k.lower() for k in source_kinds}
        rows = [r for r in rows if matches_source(r, wanted)]

    from services.search import split_ref_pairs

    for row in rows:
        row["lists"] = [n for n in (row["list_names"] or "").split(" | ") if n]
        row["hidden_lists"] = [
            n for n in (row["hidden_list_names"] or "").split(" | ") if n
        ]
        row["tags"] = [t for t in (row["tag_names"] or "").split(", ") if t]
        row["list_refs"] = split_ref_pairs(row.get("list_pairs"))
        row["tag_refs"] = split_ref_pairs(row.get("tag_pairs"))

        # Only a match we trust is worth drawing, since a wrong pin sends
        # you to a wrong address
        row["trusted"] = (
            row["lat"] is not None
            and (row["review_status"] == "accepted"
                 or (row["match_score"] or 0) >= 0.6)
        )

    return rows


def no_pin_count(conn):
    """
    Counts places still waiting on a confirmed location

    This is the same set the No Pin screen lists (see no_pin_view() in
    blueprints/main/tagging.py), minus its own self-heal pass there
    (adopting a pin from a hand-pasted maps_url_override). That pass is
    a write, and a badge or count has no business mutating the database
    just to answer how many rows there are, so it runs the moment you
    actually open the No Pin screen instead.
    A place review_status has marked accepted, by resolver.mark_okay
    on the Review screen or by hand-typing any address (cross streets
    included, see tagging.edit_address), counts as confirmed even
    with no pin to draw, the same carve-out no_pin_view() applies, so
    this badge never disagrees with what the screen itself shows.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many in-scope places still need your attention
    """
    return sum(
        1 for place in filtered_places(conn)
        if not place["trusted"] and place["review_status"] != "accepted"
    )


def set_excluded(conn, place_ids, excluded):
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

    marks = ",".join("?" for _ in place_ids)
    cursor = conn.execute(
        f"UPDATE places SET excluded = ?, updated_at = datetime('now')"
        f" WHERE id IN ({marks})",
        (1 if excluded else 0, *place_ids),
    )
    conn.commit()
    return cursor.rowcount


def map_stats(conn, places):
    """
    Summarizes a filtered set for the header

    Args:
        conn (sqlite3.Connection): Open database connection
        places (list): Output of filtered_places

    Returns:
        dict: Counts of what is shown, drawn, excluded, and unmapped
    """
    return {
        "total": len(places),
        "drawn": sum(1 for p in places if p["trusted"] and not p["excluded"]),
        "excluded": sum(1 for p in places if p["excluded"]),
        "unmapped": sum(1 for p in places if not p["trusted"]),
    }


# Cards per page in the gallery. The map itself is never paginated.
# Every pin that matches the current filters
# stays on the map no matter which page of cards is showing, since
# judging a place by its pin shouldn't depend on which page it happens
# to land on. Only the card list beneath the map narrows.
CARD_PAGE_SIZE = 10


def paginate_places(places, page=1):
    """
    Narrows to one page of CARD_PAGE_SIZE places for the card gallery

    Only the cards paginate. render_map() builds the map's own marker
    set from the full, unpaginated places list (see markers in
    blueprints/main/tagging.py), so every pin that matches the current
    filters, near or viewport narrowed or not, is always on the map,
    whichever page of cards happens to be showing alongside it.

    Args:
        places (list): The full filtered (and possibly near or viewport narrowed) set, in whatever order the map already shows it
        page (int): The 1-indexed page to return, where out-of-range values clamp into [1, total_pages]

    Returns:
        dict: Holds "places" (this page's places), "page" (the page actually returned, after clamping), "total_pages" (how many pages exist, at least 1), and "total" (how many places were paginated over)
    """
    total = len(places)
    total_pages = max(1, math.ceil(total / CARD_PAGE_SIZE))
    page = min(max(page, 1), total_pages)
    start = (page - 1) * CARD_PAGE_SIZE

    return {
        "places": places[start:start + CARD_PAGE_SIZE],
        "page": page,
        "total_pages": total_pages,
        "total": total,
    }


def removed_count(conn):
    """
    Counts places you removed, regardless of the current filters

    Taking this from the filtered list does not work, since the default
    view has already dropped them, so the count would always be zero and
    the way back to them would never appear.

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


# The text every search reads, plain or switched. Name and address so you
# can find a place by what it is called or where it is, every prose field
# so you can find it by something you wrote or something a review said,
# and the three side stores a search used to reach only through the
# full-text index: Google's amenity/hours/payment labels, the enrichment
# summary, and the dishes. Kept per field rather than joined into one
# blob, so a regex can never match across the seam between two fields.
LITERAL_FIELDS = ("name", "original_name", "address", "note", "description",
                  "review_summary", "generative_summary")


def _search_corpus(conn):
    """
    Reads every place's searchable text, one list of fields per place

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: (place id, list of text fields) pairs, empty fields dropped
    """
    columns = ", ".join(f"p.{field}" for field in LITERAL_FIELDS)
    rows = conn.execute(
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


def literal_matcher(query, match_case=False, whole_word=False, regex=False):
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
        # Grouped, so the boundaries apply to the whole pattern rather
        # than binding to whatever the last alternative happened to be
        pattern = r"\b(?:" + pattern + r")\b"

    return re.compile(pattern, 0 if match_case else re.IGNORECASE)

def literal_match_ids(conn, query, match_case=False, whole_word=False,
                      regex=False):
    """
    Finds places whose text matches the query under the Aa, ab, or .* switch

    With a switch on the whole box is one pattern ("bone marrow" is a
    phrase, ^Ma.*o$ is a regex), tested against each field on its own.

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The raw search box text
        match_case (bool): Match the case exactly
        whole_word (bool): Only match at word boundaries
        regex (bool): Read the query as a regular expression

    Returns:
        list: Matching place ids, or None when the pattern is invalid, which the caller shows as an error rather than as no results
    """
    try:
        rx = literal_matcher(query, match_case, whole_word, regex)
    except re.error:
        return None

    return [
        place_id for place_id, fields in _search_corpus(conn)
        if any(rx.search(text) for text in fields)
    ]


def keyword_terms(query):
    """
    Splits the search box into the keywords a plain search looks for

    No switches on means a plain keyword search: split on spaces, and
    nothing else. No word is dropped or reinterpreted, so what you typed
    is exactly what is searched for and exactly what gets highlighted.

    Args:
        query (str): The raw search box text

    Returns:
        list: Distinct keywords, longest first so a longer term wins over a word inside it when the highlighter walks them in order
    """
    seen = set()
    terms = []

    for word in (query or "").split():
        if word.lower() in seen:
            continue

        seen.add(word.lower())
        terms.append(word)

    return sorted(terms, key=len, reverse=True)


def keyword_match_ids(conn, query):
    """
    Finds places containing every keyword in the query, anywhere in their text

    Case-insensitive and partial, so "tech" finds tech, techno, and
    technical. Every keyword has to appear, though not necessarily in
    the same field, so "bone marrow" does not match a place that only
    mentions bone. Whole-word matching is the ab switch's job, never
    this one's.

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


# Where a match is worth showing from, best first. Your own note beats
# anything written about the place, and a real description beats a
# generated summary.
PREVIEW_FIELDS = ("note", "description", "review_summary", "generative_summary")


def _find_term_hit(term, lowered_text):
    """
    Finds where a search term hits in already-lowercased text

    A plain substring search first. When the term is hyphenated and
    that whole-phrase search finds nothing, falls back to requiring
    every hyphen-separated piece to appear somewhere in the text, and
    returns where the first piece hit. keyword_terms() splits only on
    spaces, so a real compound like "well-lit" stays one term, but a
    search for "cash-only" should still find a place whose payment label
    (see google_search_text()) only ever says "Cash only". Confirmed
    against a real case (2026-09-18), Cheong Fun Cart. keyword_match_ids()
    decides matches with this same function, so a place that matches
    always has an excerpt to show for it.

    Args:
        term (str): One search term, from keyword_terms()
        lowered_text (str): Already-lowercased text to search

    Returns:
        int: The index to center an excerpt on, or -1 when no match
    """
    term = term.lower()
    hit = lowered_text.find(term)
    if hit != -1:
        return hit

    if "-" in term:
        pieces = [p for p in term.split("-") if p]
        if pieces and all(p in lowered_text for p in pieces):
            return lowered_text.find(pieces[0])

    return -1


def match_preview(place, terms, width=260, matcher=None):
    """
    Builds an excerpt of a place's text around the first search term that hits

    The card gives a name, an address, and some chips, none of which says
    why a search for "mango" surfaced this place. This is that answer, a
    window of the actual sentence the term appeared in, which the card
    keeps folded away until asked for.

    Args:
        place (dict): A place row
        terms (list): Search terms, from keyword_terms()
        width (int): Roughly how many characters of context to keep
        matcher (re.Pattern): The compiled pattern a literal or regex search ran under, which takes precedence over terms. Without it a regex search would find no excerpt at all, since "^The" appears nowhere in anybody's note as those four characters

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
            hit = found.start() if found else -1
        else:
            lowered = text.lower()

            for term in terms:
                hit = _find_term_hit(term, lowered)
                if hit != -1:
                    break

        if hit == -1:
            continue

        # Centre the window on the hit, then pull each edge out to the
        # nearest space so the excerpt never starts mid-word
        start = max(0, hit - width // 2)
        end = min(len(text), start + width)

        if start:
            space = text.find(" ", start)
            start = space + 1 if 0 <= space < hit else start

        if end < len(text):
            space = text.rfind(" ", hit, end)
            end = space if space > hit else end

        excerpt = text[start:end].strip()

        return ("\u2026" if start else "") + excerpt + ("\u2026" if end < len(text) else "")

    return _google_fact_preview(place, terms, matcher)


def _google_fact_preview(place, terms, matcher):
    """
    Names the short Google-sourced fact a search matched, when none of PREVIEW_FIELDS' prose contains the term

    A search for "wheelchair" or "parking" matches through
    google_details.google_search_text()'s amenity, hours, parking, and
    payment labels (see services/db.py's places_fts.google_text), none
    of which live in a note or a paragraph, so match_preview()'s
    windowed-excerpt approach has nothing to center on. These facts are
    already short (a label, a day and time, a sentence), so they need no
    windowing. Showing the fact itself, e.g. "Wheelchair accessible
    entrance", is the answer to "why did this match".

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


def available_filters(conn, exclude_slugs=None, query=None, only_ids=None):
    """
    Counts what each list and tag would still give you, after exclusions

    Offering "NJ Restaurants" while Outside Manhattan is excluded is
    offering a filter that can only return nothing. These counts are taken
    over the set that survives the exclusions, so an option that has been
    emptied can be dropped from the menu rather than left as a trap.
    Include filters are deliberately not applied here. Lists are OR'd, so
    narrowing the menu by the current list selection would hide every
    other list the moment you picked one.

    Args:
        conn (sqlite3.Connection): Open database connection
        exclude_slugs (list): Exclusions currently applied
        query (str): Text filter currently applied, or None
        only_ids (list): The parsed search's matching ids, or None, passed straight through so the counts in the menus describe the same set the map is showing

    Returns:
        dict: Keys lists, tags, and total, with lists and tags each mapping slug to a count
    """
    places = filtered_places(conn, None, None, query, show_excluded=False,
                             only_ids=only_ids)
    survivors = apply_exclusions(places, exclude_slugs)
    ids = [p["id"] for p in survivors]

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
