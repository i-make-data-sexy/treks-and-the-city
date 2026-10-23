# ========================================================================
#   About This File
# ========================================================================

"""
Checks that the Google Maps key is set up correctly, before anything
depends on it.

Makes one Places API (New) text search and maps whatever comes back to the
thing you would actually do about it. Google's own errors are accurate but
phrased for someone who already knows the console, so this translates them.

Usage:
    python3 scripts/check_api_key.py
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.config import get_config

ENDPOINT   = "https://places.googleapis.com/v1/places:searchText"

FIELD_MASK = "places.id,places.displayName,places.formattedAddress,places.location"



# ========================================================================
#   Checking the Key
# ========================================================================

def diagnose(status: int, payload: dict) -> str:
    """
    Turns a Google error response into the action that fixes it

    Args:
        status (int): HTTP status code
        payload (dict): Parsed JSON body, empty when the body was not JSON

    Returns:
        str: What to do about it, in plain terms
    """

    error   = payload.get("error", {}) or {}
    message = (error.get("message") or "").lower()
    reason  = ""

    for detail in error.get("details", []) or []:
        reason = (detail.get("reason") or reason)

    if status == 200:
        return None

    if "has not been used in project" in message or "is disabled" in message:
        return ("The Places API (New) is not switched on for this project.\n"
                "     In the console, open APIs and services, then Library,\n"
                "     search for \"Places API (New)\", and press Enable.")

    if "api key not valid" in message or reason == "API_KEY_INVALID":
        return ("The key itself is not valid. Check you pasted the whole\n"
                "     thing, with no quotes and no trailing spaces.")

    if reason == "API_KEY_SERVICE_BLOCKED" or "blocked" in message:
        return ("The key is restricted away from this API.\n"
                "     Open the key, and under API restrictions make sure\n"
                "     Places API (New) is in the allowed list.")

    if reason == "API_KEY_HTTP_REFERRER_BLOCKED":
        return ("The key is restricted to websites, which cannot work from\n"
                "     a script. Change its application restriction to None\n"
                "     or to an IP address.")

    if "billing" in message:
        return ("Billing is not enabled on the project. Google requires a\n"
                "     billing account even for free tier usage.")

    if status == 429:
        return "Quota exceeded. Raise the cap or wait for it to reset."

    return f"Unrecognized response. Google said: {error.get('message') or payload}"


def main() -> int:
    """
    Runs the check and prints what to do next

    Args:
        None

    Returns:
        int: Process exit code, 0 when the key works
    """

    try:
        import requests
    except ImportError:
        print("The requests package is missing. Install it with:")
        print("  venv/bin/python3 -m pip install requests")
        return 1

    key = get_config().GOOGLE_MAPS_API_KEY

    if not key:
        print("No key found.\n")
        print("  Put it in .env as:")
        print("    GOOGLE_MAPS_API_KEY=your-key-here\n")
        print("  Note the equals sign. A colon will not work, and the name")
        print("  has to end in _KEY.")
        return 1

    print(f"Key found, {len(key)} characters. Not printing any of it.\n")
    print("Making one test search for a place with a known answer.\n")

    try:
        response = requests.post(
            ENDPOINT,
            headers = {
                "Content-Type":     "application/json",
                "X-Goog-Api-Key":   key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json    = {"textQuery": "Mmuseumm New York"},
            timeout = 20,
        )
    except Exception as error:
        print(f"Could not reach Google at all: {error}")
        return 1

    try:
        payload = response.json()
    except ValueError:
        payload = {}

    problem = diagnose(response.status_code, payload)

    if problem:
        print(f"  Not working yet (HTTP {response.status_code}).\n")
        print(f"  -> {problem}")
        return 1

    places = payload.get("places", []) or []

    if not places:
        print("  The key works, but that search returned nothing, which is odd.")
        return 0

    first    = places[0]
    location = first.get("location", {}) or {}

    print("  Working.\n")
    print(f"  Found:   {first.get('displayName', {}).get('text')}")
    print(f"  Address: {first.get('formattedAddress')}")
    print(f"  Coords:  {location.get('latitude')}, {location.get('longitude')}")
    print(f"  Place id: {first.get('id')}\n")
    print("  This is exactly what the resolver needs. Your saved lists have")
    print("  no coordinates, and calls like this are what fill them in.")

    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())