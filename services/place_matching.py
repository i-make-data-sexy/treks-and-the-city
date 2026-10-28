# ========================================================================
#   About This File
# ========================================================================

"""
Decides whether a place Google returned is the place you saved. Scores
the returned name and street address against the saved name, and reads
coordinates written into a saved name.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re



# ========================================================================
#   Global Variables
# ========================================================================

# Coordinates hidden in a saved name
DMS_RE = re.compile(
    r"(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([NS])"
    r"[\s,]+(\d+)\s*°\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([EW])",
    re.I,
)

# Matching a name against a street address
ADDRESS_RE   = re.compile(
    r"^\s*\d+[a-z]?[\s,-]", re.I
)
STREET_WORDS = {"st", "street", "ave", "avenue", "rd", "road", "blvd", "dr",
                "drive", "ln", "lane", "ct", "court", "pl", "place", "way",
                "cres", "crescent", "ter", "terrace", "pkwy", "hwy", "cir"}



# ========================================================================
#   Coordinate Names
# ========================================================================

def parse_coordinate_name(name: str) -> tuple | None:
    """
    Reads a place name that is itself a coordinate

    Args:
        name (str): The saved place name

    Returns:
        tuple | None: (lat, lng), or None when the name is not a coordinate
    """

    match = DMS_RE.search(name or "")

    if not match:
        return None

    def to_decimal(deg: str, minute: str, second: str, hemisphere: str) -> float:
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



# ========================================================================
#   Matching Names
# ========================================================================

def normalize(name: str) -> str:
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


def looks_like_address(name: str) -> bool:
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


def last_street_word(name: str) -> str | None:
    """
    Returns the street type at the end of an address, if there is one

    Args:
        name (str): An address or address fragment

    Returns:
        str | None: The trailing street word, or None
    """

    words = [w for w in normalize(name).split() if w in STREET_WORDS]
    return words[-1] if words else None


def text_overlap(a: str, b: str) -> float:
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


def score_match(saved_name: str, returned_name: str, returned_address: str | None = None) -> float:
    """
    Judges how well a search result matches what we asked for

    Args:
        saved_name (str): The name from your saved list
        returned_name (str): The name Google returned
        returned_address (str | None): The address Google returned, or None

    Returns:
        float: 1.0 for a confident match, down to 0.0 for none
    """

    by_name = text_overlap(saved_name, returned_name)

    if not returned_address:
        return by_name

    street     = returned_address.split(",")[0]
    by_address = text_overlap(saved_name, street)

    if looks_like_address(saved_name):
        score = max(by_address, by_name * 0.5)

        saved_type  = last_street_word(saved_name)
        street_type = last_street_word(street)

        if saved_type and street_type and saved_type != street_type:
            score *= 0.4

        return score

    return max(by_name, by_address)