# ========================================================================
#   About This File
# ========================================================================

"""
Walking directions across a walk's stops, from Google's Routes API:
turn-by-turn steps and the real street-following path, decoded for the
map. One call covers the whole walk (origin, every stop between, and
the last stop as the destination), cached briefly per walk so a
refresh, a crawler, or a quiet page doesn't call Google again and
again for the same route.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import time

# Third party
import requests



# ========================================================================
#   Global Variables
# ========================================================================

ENDPOINT   = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = (
    "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline,"
    "routes.legs.distanceMeters,routes.legs.duration,"
    "routes.legs.steps.navigationInstruction,routes.legs.steps.distanceMeters,"
    "routes.legs.steps.staticDuration,routes.legs.steps.polyline.encodedPolyline"
)

METERS_PER_MILE         = 1609.344

# Route cache window
ROUTE_CACHE_TTL_SECONDS = 600
_route_cache: dict       = {}

# Below this, an unnamed turn is indoor wayfinding
MIN_USEFUL_STEP_MILES = 0.05

# An indoor fixture, named with no street
INDOOR_LINE_RE = re.compile(r"\b(stairs?|escalators?|elevators?)\b", re.IGNORECASE)

# A named street, a destination, or a heading
NAMED_WAY_RE   = re.compile(r"\bonto\b|\btoward\b|\bdestination\b", re.IGNORECASE)



# ========================================================================
#   Reading Google's Reply
# ========================================================================

def _decode_polyline(encoded: str) -> list:
    """
    Decodes Google's encoded polyline into [lat, lng] pairs

    Args:
        encoded (str): The encodedPolyline string Google returns

    Returns:
        list: [[lat, lng], ...] points, in order
    """

    points = []
    index, lat, lng = 0, 0, 0

    while index < len(encoded):
        for is_lat in (True, False):
            shift, result = 0, 0
            while True:
                byte    = ord(encoded[index]) - 63
                index  += 1
                result |= (byte & 0x1f) << shift
                shift  += 5
                if byte < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else (result >> 1)
            if is_lat:
                lat += delta
            else:
                lng += delta
        points.append([lat / 1e5, lng / 1e5])

    return points


def _miles(meters: int | None) -> float | None:
    """
    Converts meters to miles

    Args:
        meters (int | None): A distance in meters, or None

    Returns:
        float | None: The same distance in miles, to one decimal, or None
    """

    return round(meters / METERS_PER_MILE, 1) if meters is not None else None


def _minutes(duration: str | None) -> int | None:
    """
    Reads Google's "1234s" duration string as whole minutes

    Args:
        duration (str | None): A duration like "1234s", or None

    Returns:
        int | None: Minutes, rounded to the nearest whole minute, or None
    """

    if not duration or not duration.endswith("s"):
        return None
    try:
        return round(float(duration[:-1]) / 60)
    except ValueError:
        return None


def _strip_indoor_lines(instruction: str) -> str:
    """
    Drops any line of a step that only names an indoor fixture

    Args:
        instruction (str): A step's instruction text, possibly multi-line

    Returns:
        str: The same instruction with lines like "Take the stairs" removed
    """

    kept = [line for line in instruction.split("\n") if not INDOOR_LINE_RE.search(line)]
    return "\n".join(kept).strip()


def _is_useful_step(instruction: str, distance_miles: float | None, is_edge: bool) -> bool:
    """
    Decides whether a step gives a walker something to actually follow

    A bare turn with no name and no real distance is almost always a blind indoor turn.

    Args:
        instruction (str): A step's instruction, after stripping indoor-only lines
        distance_miles (float | None): The step's own distance, or None
        is_edge (bool): True for the leg's first or last step

    Returns:
        bool: True when the step is worth showing
    """

    if not instruction:
        return False
    if is_edge or NAMED_WAY_RE.search(instruction):
        return True
    return bool(distance_miles) and distance_miles >= MIN_USEFUL_STEP_MILES


def _parse_steps(steps: list) -> list:
    """
    Reads one leg's turn-by-turn steps out of Google's reply

    Drops the blind indoor turns; the leg's first and last step always survive.

    Args:
        steps (list): The leg's "steps" array from Google's response

    Returns:
        list: Step dicts (instruction, distance_miles, duration_min, polyline), in order
    """

    raw = steps or []

    parsed = []
    for index, step in enumerate(raw):
        instruction = (step.get("navigationInstruction") or {}).get("instructions")
        if not instruction:
            continue

        instruction    = _strip_indoor_lines(instruction)
        distance_miles = _miles(step.get("distanceMeters"))
        is_edge        = index == 0 or index == len(raw) - 1

        if not _is_useful_step(instruction, distance_miles, is_edge):
            continue

        step_polyline = (step.get("polyline") or {}).get("encodedPolyline")
        parsed.append({
            "instruction":    instruction,
            "distance_miles": distance_miles,
            "duration_min":   _minutes(step.get("staticDuration")),
            "polyline":       _decode_polyline(step_polyline) if step_polyline else [],
        })
    return parsed



# ========================================================================
#   Computing a Walk's Route
# ========================================================================

def walking_route(key: str | None, stops: list, cache_key, timeout: int = 20) -> dict | None:
    """
    Computes one walking route across a walk's stops, with turn-by-turn steps

    Args:
        key (str | None): Google Maps API key
        stops (list): Stop dicts with lat/lng, in walk order (from walks.ordered_stops)
        cache_key: Anything hashable identifying this walk, for the short-lived cache
        timeout (int): Seconds to wait

    Returns:
        dict | None: {"distance_miles", "duration_min", "polyline": [[lat, lng], ...], "legs": [{"distance_miles", "duration_min", "polyline", "steps": [...]}]}, or None when there are fewer than two pinned stops, the key is missing, or the call failed
    """

    pinned = [s for s in stops if s.get("lat") is not None and s.get("lng") is not None]
    if not key or len(pinned) < 2:
        return None

    cached = _route_cache.get(cache_key)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    def _waypoint(stop: dict) -> dict:
        return {"location": {"latLng": {"latitude": stop["lat"], "longitude": stop["lng"]}}}

    # Keeps the route outside, not through a building
    body = {
        "origin":         _waypoint(pinned[0]),
        "destination":    _waypoint(pinned[-1]),
        "intermediates":  [_waypoint(stop) for stop in pinned[1:-1]],
        "travelMode":     "WALK",
        "units":          "IMPERIAL",
        "routeModifiers": {"avoidIndoor": True},
    }

    try:
        response = requests.post(
            ENDPOINT,
            headers = {
                "Content-Type":     "application/json",
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json    = body,
            timeout = timeout,
        )
    except Exception:
        return None

    if response.status_code != 200:
        return None

    try:
        routes = response.json().get("routes") or []
    except ValueError:
        return None

    if not routes:
        return None

    route = routes[0]
    legs  = []
    for leg in route.get("legs") or []:
        leg_polyline = (leg.get("polyline") or {}).get("encodedPolyline")
        legs.append({
            "distance_miles": _miles(leg.get("distanceMeters")),
            "duration_min":   _minutes(leg.get("duration")),
            "polyline":       _decode_polyline(leg_polyline) if leg_polyline else [],
            "steps":          _parse_steps(leg.get("steps")),
        })

    route_polyline = (route.get("polyline") or {}).get("encodedPolyline")

    result = {
        "distance_miles": _miles(route.get("distanceMeters")),
        "duration_min":   _minutes(route.get("duration")),
        "polyline":       _decode_polyline(route_polyline) if route_polyline else [],
        "legs":           legs,
    }

    _route_cache[cache_key] = (time.monotonic() + ROUTE_CACHE_TTL_SECONDS, result)
    return result



# ========================================================================
#   Lining Legs Up With Stops
# ========================================================================

def legs_by_stop(stops: list, route: dict | None) -> list:
    """
    Lines a route's legs up with the stop each one leaves from

    Args:
        stops (list): Stop dicts, in walk order (from walks.ordered_stops)
        route (dict | None): A walking_route() result, or None

    Returns:
        list: One entry per stop in stops, each the leg dict that leaves that stop and reaches the next pinned stop, or None when the stop has no lat/lng, is the last pinned stop, or route is None
    """

    legs = (route or {}).get("legs") or []
    if not legs:
        return [None] * len(stops)

    pinned_positions = [
        index for index, stop in enumerate(stops)
        if stop.get("lat") is not None and stop.get("lng") is not None
    ]

    lined_up  = [None] * len(stops)
    leg_index = 0
    for position in pinned_positions[:-1]:
        if leg_index >= len(legs):
            break
        lined_up[position] = legs[leg_index]
        leg_index         += 1

    return lined_up