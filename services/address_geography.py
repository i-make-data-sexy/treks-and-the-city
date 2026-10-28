# ========================================================================
#   About This File
# ========================================================================

"""
Reads where a saved place is from its address: the state, the town, and
whether it sits in Manhattan, the five boroughs, New York State, or New
Jersey.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re



# ========================================================================
#   Global Variables
# ========================================================================

NYC_LOCALITIES = ["new york", "brooklyn", "bronx", "queens", "staten island",
                  "astoria", "flushing", "long island city", "jamaica",
                  "ridgewood", "sunnyside", "woodside", "forest hills",
                  "jackson heights", "elmhurst", "corona", "rego park",
                  "far rockaway", "rockaway"]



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