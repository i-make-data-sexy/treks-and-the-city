# ========================================================================
#   About This File
# ========================================================================

"""
Defines how the Chat screen's Location filter decides where to look.

Two mechanisms, because neither is enough alone.

A latitude/longitude box does the coarse work. It is the only shape the
Google Places API can be restricted to, and it is exact for the sub-city
options. Manhattan is a shape on a map, not a word in an address.

The state written in the address does the precise work, because a box
around a STATE is a bad lie: a rectangle covering New York also covers
Jersey City, Newark, half of Connecticut and a corner of Pennsylvania.
"All of NY" that returns Hoboken is wrong, and "Outside NY" that hides
Hoboken is wrong in the other direction. Google writes addresses in a
consistent shape ("2100 Palisade Ave, Union City, NJ 07087, USA") and
the saved library's addresses came from Google too, so reading the state
code out of one is reliable where a box is not.

So each option carries a box (where one is meaningful) AND a state rule,
and both halves of a search (Google's and the library's) answer to
the same definition of where.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import math
import re



# ========================================================================
#   Global Variables
# ========================================================================

MANHATTAN_BOX    = (40.6795, -74.0479, 40.8820, -73.9067)
NYC_BOX          = (40.4774, -74.2591, 40.9176, -73.7002)
NY_STATE_BOX     = (40.4774, -79.7624, 45.0159, -71.7774)

MANHATTAN_CITIES = ("New York",)

# Menu order, narrowest outward; Near me is last
LOCATION_OPTIONS = [
    {"value": "nyc", "label": "All of NYC", "box": NYC_BOX,
     "states": ("NY",), "phrase": "New York City"},
    {"value": "manhattan", "label": "Manhattan only", "box": MANHATTAN_BOX,
     "states": ("NY",), "cities": MANHATTAN_CITIES, "phrase": "Manhattan"},
    {"value": "ny", "label": "All of NY", "box": NY_STATE_BOX,
     "states": ("NY",), "phrase": "New York State"},
    {"value": "outside_ny", "label": "Outside NY", "box": None,
     "exclude_states": ("NY",), "phrase": "outside New York State"},
    {"value": "near", "label": "Near me", "box": None,
     "phrase": "near your current location"},
]

LOCATIONS          = {option["value"]: option for option in LOCATION_OPTIONS}

DEFAULT_LOCATION   = "nyc"

# Earth's radius, for a Near Me Google search box
EARTH_RADIUS_MI       = 3958.8
MILES_PER_LAT_DEGREE  = math.pi * EARTH_RADIUS_MI / 180
NEAR_GOOGLE_RADIUS_MI = 15

_STATE_WITH_ZIP    = re.compile(r",\s*([A-Z]{2})\s+\d{5}(?:-\d{4})?\b")
_STATE_AT_END      = re.compile(r",\s*([A-Z]{2})\s*(?:,\s*USA\.?)?\s*$")

# The city sits right before the state
_CITY_BEFORE_STATE = re.compile(
    r",\s*([^,]+?),\s*[A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?\s*(?:,\s*USA\.?)?\s*$"
)

# Midtown Manhattan, for distances from the city
NYC_CENTER = {"latitude": 40.7580, "longitude": -73.9855}



# ========================================================================
#   Location Lookups
# ========================================================================

def parse_near(raw: str | None) -> tuple | None:
    """
    Reads a "lat,lng" pair into floats

    Args:
        raw (str | None): A raw "lat,lng" value, or None

    Returns:
        tuple | None: (lat, lng) as floats, or None when raw is missing or does not parse to a real coordinate pair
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


def near_box(lat: float, lng: float, radius_miles: float) -> tuple:
    """
    Builds a box radius_miles out from a point in every direction

    Args:
        lat (float): Latitude of the center point
        lng (float): Longitude of the center point
        radius_miles (float): How far the box reaches, in every direction, from that center

    Returns:
        tuple: (south, west, north, east), clamped to real coordinate range in case a large enough radius would otherwise push past the poles or the antimeridian
    """

    lat_delta             = radius_miles / MILES_PER_LAT_DEGREE
    miles_per_lng_degree  = MILES_PER_LAT_DEGREE * math.cos(math.radians(lat))
    lng_delta             = radius_miles / max(miles_per_lng_degree, 0.0001)

    return (
        max(-90, lat - lat_delta), max(-180, lng - lng_delta),
        min(90, lat + lat_delta), min(180, lng + lng_delta),
    )


def normalize(value: str) -> str:
    """
    Coerces whatever arrived into one of the real location values

    Args:
        value (str): A location value from a request or a database row

    Returns:
        str: A key of LOCATIONS, a "lat,lng" pair for a resolved Near Me search, or DEFAULT_LOCATION. The bare menu value "near" (Near Me picked but not yet resolved to real coordinates) always falls back to DEFAULT_LOCATION rather than searching with no geographic restriction at all
    """

    if value == "near":
        return DEFAULT_LOCATION

    if parse_near(value) is not None:
        return value

    return value if value in LOCATIONS else DEFAULT_LOCATION


def label_for(value: str) -> str:
    """
    Returns the menu label for a location value

    Args:
        value (str): A location value

    Returns:
        str: Its label
    """

    if parse_near(value) is not None:
        return LOCATIONS["near"]["label"]

    return LOCATIONS[normalize(value)]["label"]


def phrase_for(value: str) -> str:
    """
    Returns how to say a location value inside a sentence

    Args:
        value (str): A location value

    Returns:
        str: A phrase such as "Manhattan" or "outside New York State"
    """

    if parse_near(value) is not None:
        return LOCATIONS["near"]["phrase"]

    return LOCATIONS[normalize(value)]["phrase"]


def box_for(value: str) -> tuple | None:
    """
    Returns the box a location confines a search to

    Args:
        value (str): A location value

    Returns:
        tuple | None: (south, west, north, east), or None when the option doesn't confine anything geographically (Outside NY). A resolved Near Me value gets a box built fresh around its point rather than a stored one
    """

    coords = parse_near(value)
    if coords is not None:
        return near_box(coords[0], coords[1], NEAR_GOOGLE_RADIUS_MI)

    return LOCATIONS[normalize(value)]["box"]


def states_for(value: str) -> tuple | None:
    """
    Returns the state codes a location requires an address to carry

    Args:
        value (str): A location value

    Returns:
        tuple | None: State codes such as ("NY",), or None. A resolved Near Me value never carries one -- its box is already precise, so a state rule would only risk ruling out a real match near a state line
    """

    if parse_near(value) is not None:
        return None

    return LOCATIONS[normalize(value)].get("states")


def cities_for(value: str) -> tuple | None:
    """
    Returns the city names a location requires an address to carry

    Args:
        value (str): A location value

    Returns:
        tuple | None: City names such as ("New York",), or None. A resolved Near Me value never carries one, for the same reason as states_for
    """

    if parse_near(value) is not None:
        return None

    return LOCATIONS[normalize(value)].get("cities")


def excluded_states_for(value: str) -> tuple | None:
    """
    Returns the state codes a location rules an address out for

    Args:
        value (str): A location value

    Returns:
        tuple | None: State codes such as ("NY",), or None. A resolved Near Me value never carries one, for the same reason as states_for
    """

    if parse_near(value) is not None:
        return None

    return LOCATIONS[normalize(value)].get("exclude_states")



# ========================================================================
#   Reading an Address
# ========================================================================

def state_from_address(address: str | None) -> str | None:
    """
    Reads the US state code out of a written address

    Args:
        address (str | None): A formatted address, or None

    Returns:
        str | None: A two-letter state code, or None when there isn't one to read (a missing address, or somewhere outside the US)
    """

    if not address:
        return None

    match = _STATE_WITH_ZIP.search(address) or _STATE_AT_END.search(address)
    return match.group(1) if match else None


def city_from_address(address: str | None) -> str | None:
    """
    Reads the city out of a written address

    Args:
        address (str | None): A formatted address, or None

    Returns:
        str | None: The city component, or None when there isn't one to read
    """

    if not address:
        return None

    match = _CITY_BEFORE_STATE.search(address)
    return match.group(1).strip() if match else None


def address_allowed(value: str, address: str | None) -> bool:
    """
    Reports whether an address passes a location's state and city rules

    Args:
        value (str): A location value
        address (str | None): The place's formatted address, or None

    Returns:
        bool: True when this address is allowed under that location
    """

    state = state_from_address(address)
    if state is not None:
        required = states_for(value)
        if required and state not in required:
            return False

        excluded = excluded_states_for(value)
        if excluded and state in excluded:
            return False

    cities = cities_for(value)
    if cities:
        city = city_from_address(address)
        if city is not None and city not in cities:
            return False

    return True



# ========================================================================
#   Boxes and Restrictions
# ========================================================================

def contains(box: tuple, lat: float | None, lng: float | None) -> bool:
    """
    Reports whether a point sits inside a box

    Args:
        box (tuple): (south, west, north, east)
        lat (float | None): Latitude, or None
        lng (float | None): Longitude, or None

    Returns:
        bool: True when the point falls within the box
    """

    if box is None or lat is None or lng is None:
        return False

    south, west, north, east = box
    try:
        lat = float(lat)
        lng = float(lng)
    except (TypeError, ValueError):
        return False

    return south <= lat <= north and west <= lng <= east


def google_restriction(value: str) -> dict | None:
    """
    Builds the locationRestriction body a Places text search should carry

    Args:
        value (str): A location value

    Returns:
        dict | None: A locationRestriction rectangle, or None when the option restricts nothing
    """

    box = box_for(value)
    if box is None:
        return None

    south, west, north, east = box
    return {
        "rectangle": {
            "low":  {"latitude": south, "longitude": west},
            "high": {"latitude": north, "longitude": east},
        }
    }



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