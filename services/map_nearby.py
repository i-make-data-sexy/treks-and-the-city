# ========================================================================
#   About This File
# ========================================================================

"""
Near me and the map's viewport. Reads a map view or bounding box from
the URL, measures distance, and finds the places closest to a point or
inside the visible map.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import math



# ========================================================================
#   Global Variables
# ========================================================================

# Earth's mean radius in miles
EARTH_RADIUS_MI         = 3958.8
MILES_PER_LAT_DEGREE    = math.pi * EARTH_RADIUS_MI / 180

NEAR_ME_START_RADIUS_MI = 0.75
NEAR_ME_MAX_RADIUS_MI   = 12

NEAR_ME_FALLBACK_COUNT  = 10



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