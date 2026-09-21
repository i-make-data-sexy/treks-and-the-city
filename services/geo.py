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

import re

# Each box is (south, west, north, east) in degrees.
#
# Manhattan runs from the Battery up to Marble Hill; NYC is the five
# boroughs, its western edge out at Staten Island. Both bleed across the
# Hudson into New Jersey, which is what the state rule below then trims.
# The New York box is coarse on purpose: it exists only to point Google
# at the right part of the country, with the state rule doing the actual
# filtering.
MANHATTAN_BOX = (40.6795, -74.0479, 40.8820, -73.9067)
NYC_BOX = (40.4774, -74.2591, 40.9176, -73.7002)
NY_STATE_BOX = (40.4774, -79.7624, 45.0159, -71.7774)

# Manhattan needs a third mechanism, because it is an island and a box is
# a box: the rectangle above also holds Brooklyn Bridge Park, Long Island
# City and Yankee Stadium, and the state rule cannot help, since they are all
# as much New York as Midtown is. Google writes a Manhattan address with
# "New York" as its city and never uses that for the other boroughs,
# which do say Brooklyn, Bronx, Queens (or a neighbourhood in it) and
# Staten Island. So for this one option the city decides.
MANHATTAN_CITIES = ("New York",)

# Order is the order they render in the menu, narrowest outward
LOCATION_OPTIONS = [
    {"value": "nyc", "label": "All of NYC", "box": NYC_BOX,
     "states": ("NY",), "phrase": "New York City"},
    {"value": "manhattan", "label": "Manhattan only", "box": MANHATTAN_BOX,
     "states": ("NY",), "cities": MANHATTAN_CITIES, "phrase": "Manhattan"},
    {"value": "ny", "label": "All of NY", "box": NY_STATE_BOX,
     "states": ("NY",), "phrase": "New York State"},
    {"value": "outside_ny", "label": "Outside NY", "box": None,
     "exclude_states": ("NY",), "phrase": "outside New York State"},
]

LOCATIONS = {option["value"]: option for option in LOCATION_OPTIONS}

DEFAULT_LOCATION = "nyc"


def normalize(value):
    """
    Coerces whatever arrived into one of the real location values

    Args:
        value (str): A location value from a request or a database row

    Returns:
        str: A key of LOCATIONS, defaulting to DEFAULT_LOCATION
    """
    return value if value in LOCATIONS else DEFAULT_LOCATION


def label_for(value):
    """
    Returns the menu label for a location value

    Args:
        value (str): A location value

    Returns:
        str: Its label
    """
    return LOCATIONS[normalize(value)]["label"]


def phrase_for(value):
    """
    Returns how to say a location value inside a sentence

    Args:
        value (str): A location value

    Returns:
        str: A phrase such as "Manhattan" or "outside New York State"
    """
    return LOCATIONS[normalize(value)]["phrase"]


def box_for(value):
    """
    Returns the box a location confines a search to

    Args:
        value (str): A location value

    Returns:
        tuple: (south, west, north, east), or None when the option
            doesn't confine anything geographically (Outside NY)
    """
    return LOCATIONS[normalize(value)]["box"]


def states_for(value):
    """
    Returns the state codes a location requires an address to carry

    Args:
        value (str): A location value

    Returns:
        tuple: State codes such as ("NY",), or None
    """
    return LOCATIONS[normalize(value)].get("states")


def cities_for(value):
    """
    Returns the city names a location requires an address to carry

    Only Manhattan uses this. See MANHATTAN_CITIES for why a box and a
    state between them still cannot tell it from Brooklyn.

    Args:
        value (str): A location value

    Returns:
        tuple: City names such as ("New York",), or None
    """
    return LOCATIONS[normalize(value)].get("cities")


def excluded_states_for(value):
    """
    Returns the state codes a location rules an address out for

    Args:
        value (str): A location value

    Returns:
        tuple: State codes such as ("NY",), or None
    """
    return LOCATIONS[normalize(value)].get("exclude_states")


# Google writes US addresses as "..., City, ST 12345, USA". The ZIP is
# what makes the first pattern safe: it distinguishes the state code
# from a road name that happens to look like one ("4789 NY-22, Amenia,
# NY 12501, USA" reads as NY once, not twice).
_STATE_WITH_ZIP = re.compile(r",\s*([A-Z]{2})\s+\d{5}(?:-\d{4})?\b")
_STATE_AT_END = re.compile(r",\s*([A-Z]{2})\s*(?:,\s*USA\.?)?\s*$")

# The component immediately before the state is the city
_CITY_BEFORE_STATE = re.compile(
    r",\s*([^,]+?),\s*[A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?\s*(?:,\s*USA\.?)?\s*$"
)


def state_from_address(address):
    """
    Reads the US state code out of a written address

    Args:
        address (str): A formatted address, or None

    Returns:
        str: A two-letter state code, or None when there isn't one to
            read (a missing address, or somewhere outside the US)
    """
    if not address:
        return None

    match = _STATE_WITH_ZIP.search(address) or _STATE_AT_END.search(address)
    return match.group(1) if match else None


def city_from_address(address):
    """
    Reads the city out of a written address

    Args:
        address (str): A formatted address, or None

    Returns:
        str: The city component, or None when there isn't one to read
    """
    if not address:
        return None

    match = _CITY_BEFORE_STATE.search(address)
    return match.group(1).strip() if match else None


def address_allowed(value, address):
    """
    Reports whether an address passes a location's state and city rules

    Anything the address does not say passes. It cannot be shown to
    break a rule, and dropping a place for a fact nobody has established
    is the wrong side to err on. The box has already done what it can.

    Args:
        value (str): A location value
        address (str): The place's formatted address, or None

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


def contains(box, lat, lng):
    """
    Reports whether a point sits inside a box

    A place with no coordinates cannot be placed, so it is not inside
    anything.

    Args:
        box (tuple): (south, west, north, east)
        lat (float): Latitude, or None
        lng (float): Longitude, or None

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


def google_restriction(value):
    """
    Builds the locationRestriction body a Places text search should carry

    A restriction rather than a bias: "Manhattan only" is an instruction,
    not a preference, and a bias would happily hand back Hoboken when
    Manhattan ran thin.

    Args:
        value (str): A location value

    Returns:
        dict: A locationRestriction rectangle, or None when the option
            restricts nothing
    """
    box = box_for(value)
    if box is None:
        return None

    south, west, north, east = box
    return {
        "rectangle": {
            "low": {"latitude": south, "longitude": west},
            "high": {"latitude": north, "longitude": east},
        }
    }
