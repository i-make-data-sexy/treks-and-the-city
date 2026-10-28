# ========================================================================
#   About This File
# ========================================================================

"""
Proposes tags for a place from data you already have.

Nothing here is ever applied automatically. Suggestions render as outlined
chips on the tagging screen and become real only when you click one, so a
wrong guess costs you nothing and a right one saves a decision.

Three signals feed it. The list a place sits on is the strongest, since you
already sorted it by hand. The wording of the name and your own note is
next. Coordinates give the geography tags for free.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

# Keywords that suggest each tag
KEYWORD_TAGS = {
    "caffeine":        ["coffee", "cafe", "café", "espresso", "latte", "roaster",
                        "cappuccino", "tea house"],
    "alcohol":         ["bar", "cocktail", "wine", "beer", "brewery", "distillery",
                        "speakeasy", "pub", "whiskey", "natural wine"],
    "art":             ["museum", "gallery", "art", "exhibit", "mural", "sculpture",
                        "installation"],
    "nature":          ["park", "garden", "trail", "beach", "forest", "botanical",
                        "greenway", "arboretum", "wildlife"],
    "exercise":        ["hike", "climb", "bike", "cycling", "run", "kayak", "swim",
                        "yoga", "paddle", "skate", "tennis", "basketball",
                        "soccer", "baseball", "volleyball", "pickleball",
                        "golf", "bowling", "gym", "fitness", "workout",
                        "trail", "track", "rink", "tennis court",
                        "basketball court", "sports court", "athletic field",
                        "ball field"],
    "learn":           ["museum", "library", "lecture", "workshop", "class", "tour",
                        "planetarium", "archive", "historical society"],
    "weird":           ["weird", "odd", "strange", "bizarre", "oddit", "curious",
                        "quirky", "eccentric", "unusual"],
    "free":            ["free", "no charge", "donation", "pay what you wish",
                        "suggested donation", "library"],
    "shop":            ["shop", "store", "boutique", "emporium", "bookstore",
                        "bookshop", "shopping", "merchandise"],
    "secondhand":    ["thrift", "secondhand", "second-hand", "consignment", "used"],
    "vintage":       ["vintage", "antique", "retro", "midcentury", "mid-century",
                      "speakeasy"],
    "marketplace":   ["market", "bazaar", "flea", "night market"],
    "historical":    ["historic", "heritage", "colonial", "century", "landmark"],
    "landmark":      ["landmark", "monument", "memorial", "iconic", "statue"],
    "near water":    ["waterfront", "river", "harbor", "hudson", "east river",
                      "bay", "pier", "seaport", "waterside", "ferry", "lake"],
    "city view":     ["skyline", "rooftop", "observation deck", "cityscape",
                      "observatory"],
    "thrill":        ["roller", "thrill", "zip line", "coaster", "haunted",
                      "escape room", "climbing"],
    "kid friendly":  ["kid", "child", "children", "family friendly",
                      "playground", "toddler"],
    "price-4":       ["michelin", "tasting menu", "upscale", "fine dining",
                      "prix fixe", "jacket required"],
    "fast food":     ["burger", "fries", "taco", "slice", "hot dog", "deli",
                      "sandwich shop", "counter service"],
    "tech":          ["tech", "robot", "virtual reality", "science",
                      "interactive", "arcade", "maker", "vr"],
    "treat":         ["ice cream", "dessert", "bakery", "candy", "donut",
                      "doughnut", "pastry", "chocolate", "gelato"],
    "viral":         ["tiktok", "reel", "viral", "went viral", "instagram famous"],
    "ephemeral":     ["pop-up", "popup", "pop up", "closing", "limited run",
                      "temporary", "through january", "last chance"],
    "seasonal":      ["holiday", "christmas", "halloween", "thanksgiving",
                      "easter", "hanukkah", "lunar new year", "pumpkin",
                      "seasonal", "summer only", "winter only", "in season",
                      "spring", "summer", "autumn", "fall foliage"],
    "has restrooms": ["restroom", "bathroom", "toilet"],
    "price-1":       ["cheap", "budget", "under $", "affordable", "inexpensive"],

    "nyc":           ["nyc", "new york"],
    "nj":            ["nj", "new jersey"],
    "manhattan":     ["manhattan"],
}

# Exceptions to the keyword matches
NOT_ACTUALLY_FREE  = ["morgan library", "library shop"]

COMBO_VENUE_WORDS  = ["museum", "bookstore", "bookshop", "gallery", "gift shop"]

# Google's price-level labels
PRICE_LEVEL_LABELS = {0: "free", 1: "$", 2: "$$", 3: "$$$", 4: "$$$$"}
PRICE_LEVEL_TAG    = {0: "free", 1: "price-1", 2: "price-2",
                      3: "price-3", 4: "price-4"}
COST_TAG_SLUGS     = ("free", "price-1", "price-2", "price-3", "price-4")

# Borough outlines, as lng, lat polygons
MANHATTAN_OUTLINE  = [
    (-74.021, 40.700), (-74.017, 40.729), (-74.011, 40.756),
    (-73.995, 40.780), (-73.972, 40.800), (-73.947, 40.830),
    (-73.928, 40.855), (-73.911, 40.874), (-73.906, 40.878),
    (-73.918, 40.879), (-73.934, 40.862), (-73.930, 40.836),
    (-73.934, 40.804), (-73.960, 40.780), (-73.971, 40.752),
    (-73.972, 40.732), (-73.998, 40.709), (-74.014, 40.701),
]

GOVERNORS_ISLAND_OUTLINE = [
    (-74.0265821, 40.6857417), (-74.0255044, 40.6842448),
    (-74.0230247, 40.6841812), (-74.0131836, 40.6881761),
    (-74.0122101, 40.6911294), (-74.0142199, 40.6928301),
    (-74.0196564, 40.6931678),
]

STATEN_ISLAND_BOX = (-74.27, 40.487, -74.049, 40.652)   # W, S, E, N



# ========================================================================
#   Google-Confirmed Tags
# ========================================================================

def _price_level_reason(level: int) -> str:
    """
    Builds the reason text for a Google-confirmed price level

    Args:
        level (int): 0 through 4, Google's own $ count

    Returns:
        str: The reason shown on the suggestion chip
    """

    if level == 0:
        return "Google reports this is free"
    return f"Google prices this at {PRICE_LEVEL_LABELS[level]}"


def google_tag_overrides(place: dict) -> tuple:
    """
    Reads Google's own structured signals for the tags it can speak to directly

    Args:
        place (dict): A place row carrying the Google detail columns

    Returns:
        tuple: (overrides, suppressed). overrides maps a tag slug to the Google-sourced reason to show on its chip; suppressed is every slug Google's data rules out, which gets no suggestion at all
    """

    overrides  = {}
    suppressed = set()

    def apply(slug: str, value: bool | None, reason: str) -> None:
        """
        Records one Google field as an override or a suppression, skipping fields Google never reported

        Args:
            slug (str): The tag slug the field speaks to
            value (bool | None): What Google reported, or None when it did not report
            reason (str): The reason shown on the chip when the value is true

        Returns:
            None
        """

        if value is None:
            return
        if value:
            overrides[slug] = reason
        else:
            suppressed.add(slug)

    apply("caffeine", place.get("serves_coffee"),
          "Google confirms this serves coffee")
    apply("alcohol", place.get("serves_alcohol"),
          "Google confirms this serves alcohol")
    apply("kid-friendly", place.get("good_for_children"),
          "Google confirms this is good for children")
    apply("has-restrooms", place.get("restroom"),
          "Google confirms this has a public restroom")
    apply("outdoor-seating", place.get("outdoor_seating"),
          "Google confirms this has outdoor seating")
    apply("delivery", place.get("delivery"),
          "Google confirms this offers delivery")
    apply("takeout", place.get("takeout"),
          "Google confirms this offers takeout")
    apply("dine-in", place.get("dine_in"),
          "Google confirms this offers dine-in")
    apply("reservations", place.get("reservable"),
          "Google confirms this takes reservations")
    apply("dog-friendly", place.get("allows_dogs"),
          "Google confirms this allows dogs")
    apply("wheelchair-accessible", place.get("wheelchair_accessible"),
          "Google confirms this has a wheelchair accessible entrance")

    level = place.get("price_level")
    if level is not None:
        confirmed_slug = PRICE_LEVEL_TAG.get(level)
        reason         = _price_level_reason(level)

        for slug in COST_TAG_SLUGS:
            if slug == confirmed_slug:
                overrides[slug] = reason
            else:
                suppressed.add(slug)

    return overrides, suppressed


def apply_google_confirmed_tags(conn: sqlite3.Connection, place_id: int, google_data: dict) -> list:
    """
    Applies every tag Google has directly confirmed

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place to tag
        google_data (dict): Any dict carrying the Google detail fields google_tag_overrides() reads. A fetch_place_details() result and a places-table row both work, since they share the same field names

    Returns:
        list: The tag slugs actually applied
    """

    from services import tags as tags_service

    overrides, _suppressed = google_tag_overrides(google_data)

    applied = []
    for slug in overrides:
        if tags_service.apply_tag(conn, place_id, slug, source="google"):
            applied.append(slug)

    return applied



# ========================================================================
#   Geography
# ========================================================================

def matches_keyword(text: str, word: str) -> bool:
    """
    Tests for a keyword on word boundaries rather than as a bare substring

    Args:
        text (str): The lowercased text to search
        word (str): The keyword to look for

    Returns:
        bool: True when the keyword appears as a whole word
    """

    word    = word.strip()
    pattern = r"\b" + re.escape(word)

    if word[-1].isalnum():
        pattern += r"(?:e?s)?\b"

    return re.search(pattern, text) is not None


def point_in_polygon(lng: float, lat: float, polygon: list) -> bool:
    """
    Ray casting test for whether a point falls inside a polygon

    Args:
        lng (float): Longitude of the point
        lat (float): Latitude of the point
        polygon (list): Sequence of (lng, lat) vertices

    Returns:
        bool: True when the point is inside
    """

    inside = False
    count  = len(polygon)

    for i in range(count):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % count]

        # Horizontal ray crosses this edge
        if (y1 > lat) != (y2 > lat):
            crossing_x = x1 + (lat - y1) / (y2 - y1) * (x2 - x1)
            if lng < crossing_x:
                inside = not inside

    return inside


def in_manhattan_shape(lng: float, lat: float) -> bool:
    """
    Tests a coordinate against Manhattan island and Governors Island

    Args:
        lng (float): Longitude of the point
        lat (float): Latitude of the point

    Returns:
        bool: True when the point falls inside either outline
    """

    return (point_in_polygon(lng, lat, MANHATTAN_OUTLINE)
            or point_in_polygon(lng, lat, GOVERNORS_ISLAND_OUTLINE))


def geography_tags(lat: float, lng: float) -> list:
    """
    Works out the location tags for a coordinate

    Args:
        lat (float): Latitude
        lng (float): Longitude

    Returns:
        list: Tag slugs, empty when the coordinate is missing or far away
    """

    if lat is None or lng is None:
        return []

    if in_manhattan_shape(lng, lat):
        return ["manhattan", "nyc"]

    west, south, east, north = STATEN_ISLAND_BOX
    if west <= lng <= east and south <= lat <= north:
        return ["outside-manhattan", "nyc"]

    # West of the Hudson reads as New Jersey
    if lng < -74.035 and lat >= 40.655:
        return ["nj"]

    # The rest of the five boroughs
    if -74.05 <= lng <= -73.70 and 40.49 <= lat <= 40.92:
        return ["outside-manhattan", "nyc"]

    return []


def location_tags_for(place: dict) -> list:
    """
    Works out the location tags for a place, address first

    Args:
        place (dict): A place row carrying address, lat, and lng

    Returns:
        list: Tag slugs, empty when nothing can be determined
    """

    from services.address_geography import (NYC_LOCALITIES, locality_from_address,
                                  state_from_address)

    address  = place.get("address") or ""
    state    = state_from_address(address)
    locality = locality_from_address(address)

    if locality and state == "ny":
        if locality == "new york":
            return ["manhattan", "nyc"]
        if any(locality.startswith(n) for n in NYC_LOCALITIES):
            return ["outside-manhattan", "nyc"]

    if state == "nj":
        return ["nj"]

    return geography_tags(place.get("lat"), place.get("lng"))



# ========================================================================
#   Putting It Together
# ========================================================================

def _is_coffee_shop_exception(tag_name: str, hit: str, text_blob: str) -> bool:
    """
    Checks whether "shop" is only matching because of "coffee shop"

    Args:
        tag_name (str): The tag being tested
        hit (str): The keyword that matched
        text_blob (str): The lowercased place text the keywords were matched against

    Returns:
        bool: True when the match should be ignored
    """

    if tag_name != "shop" or hit != "shop":
        return False

    has_caffeine    = any(matches_keyword(text_blob, w) for w in KEYWORD_TAGS["caffeine"])
    has_combo_venue = any(matches_keyword(text_blob, w) for w in COMBO_VENUE_WORDS)
    return has_caffeine and not has_combo_venue


def _keyword_tag_reasons(
    known:      dict,
    haystacks:  dict,
    place_name: str = "",
    locked:     set = frozenset(),
) -> dict:
    """
    Matches lowercased text against the tag vocabulary and KEYWORD_TAGS

    Args:
        known (dict): slug -> tag name, every tag in the vocabulary
        haystacks (dict): source label -> lowercased text to search
        place_name (str): The lowercased name alone, for the NOT_ACTUALLY_FREE "library" exception, which only reads the name and not the note or list
        locked (set): Slugs to skip outright. suggest_for_place() locks out whatever google_tag_overrides() already answered

    Returns:
        dict: slug -> the reason text for its suggestion chip
    """

    reasons = {}

    for slug, tag_name in known.items():
        if slug in locked:
            continue
        for source, text_blob in haystacks.items():
            if (text_blob and matches_keyword(text_blob, tag_name)
                    and not _is_coffee_shop_exception(tag_name, tag_name, text_blob)):
                reasons.setdefault(slug, f'"{tag_name}" in {source}')
                break

    for tag_name, words in KEYWORD_TAGS.items():
        if tag_name.replace(" ", "-") in locked:
            continue
        for source, text_blob in haystacks.items():
            if not text_blob:
                continue
            hit = next((w for w in words if matches_keyword(text_blob, w)), None)
            if hit:
                if (tag_name == "free" and hit == "library"
                        and any(ex in place_name for ex in NOT_ACTUALLY_FREE)):
                    continue

                if _is_coffee_shop_exception(tag_name, hit, text_blob):
                    continue

                slug = tag_name.replace(" ", "-")
                reasons.setdefault(slug, f'"{hit.strip()}" in {source}')
                break

    return reasons


def suggest_for_place(conn: sqlite3.Connection, place: dict) -> list:
    """
    Builds the suggested tag list for one place

    Args:
        conn (sqlite3.Connection): Open database connection
        place (dict): A place row, including lat, lng, note, and media_url

    Returns:
        list: Dicts with slug, name, and the reason the tag was suggested
    """

    list_names = " ".join(
        row["name"] for row in conn.execute(
            "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
            " WHERE pl.place_id = ?", (place["id"],)
        )
    )

    haystacks = {
        "your list name":      list_names.lower(),
        "the name":            (place.get("name") or "").lower(),
        "your note":           (place.get("note") or "").lower(),
        "the description":     (place.get("description") or "").lower(),
        "Google's AI summary": (place.get("generative_summary") or "").lower(),
    }

    known = {
        row["slug"]: row["name"] for row in conn.execute(
            "SELECT slug, name FROM tags"
        )
    }

    google_overrides, google_suppressed = google_tag_overrides(place)
    locked = set(google_overrides) | google_suppressed

    reasons = dict(google_overrides)
    reasons.update(_keyword_tag_reasons(
        known, haystacks, place_name=(place.get("name") or "").lower(), locked=locked,
    ))

    # Saved from a video counts as viral
    if place.get("media_url"):
        from services.media_labels import media_label
        reasons.setdefault(
            "viral", f"saved from {media_label(place.get('media_kind')) or 'a video'}"
        )

    for slug in location_tags_for(place):
        reasons.setdefault(slug, "from its location")

    # Drop tags already applied or out of vocabulary
    applied = {
        row["slug"] for row in conn.execute(
            "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
            " WHERE pt.place_id = ?", (place["id"],)
        )
    }

    return [
        {"slug": slug, "name": known[slug], "reason": reason}
        for slug, reason in reasons.items()
        if slug in known and slug not in applied
    ]


def suggest_from_text(
    conn:      sqlite3.Connection,
    name:      str | None = None,
    note:      str | None = None,
    list_hint: str | None = None,
) -> list:
    """
    Suggests tags like a lighter suggest_for_place() for text that has no place row yet

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str | None): The place's resolved (or guessed) name, if any
        note (str | None): The note typed alongside the save, if any
        list_hint (str | None): The list name typed alongside the save, if any

    Returns:
        list: Dicts with slug, name, and the reason the tag was suggested
    """

    haystacks = {
        "your list name": (list_hint or "").lower(),
        "the name":       (name or "").lower(),
        "your note":      (note or "").lower(),
    }

    known = {
        row["slug"]: row["name"] for row in conn.execute("SELECT slug, name FROM tags")
    }

    reasons = _keyword_tag_reasons(known, haystacks, place_name=(name or "").lower())

    return [
        {"slug": slug, "name": known[slug], "reason": reason}
        for slug, reason in reasons.items()
    ]


def suggest_for_list(conn: sqlite3.Connection, list_id: int) -> list:
    """
    Finds tags worth bulk applying to a whole list

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list row id

    Returns:
        list: Dicts with slug, name, and how many places back it up
    """

    places = [
        dict(row) for row in conn.execute(
            "SELECT p.* FROM places p JOIN place_lists pl ON pl.place_id = p.id"
            " WHERE pl.list_id = ?", (list_id,)
        )
    ]

    if not places:
        return []

    counts = {}
    for place in places:
        for suggestion in suggest_for_place(conn, place):
            entry = counts.setdefault(
                suggestion["slug"], {"slug": suggestion["slug"],
                                     "name": suggestion["name"], "count": 0}
            )
            entry["count"] += 1

    threshold = max(1, min(len(places), len(places) // 2 or 1))
    winners   = [c for c in counts.values() if c["count"] >= threshold]
    winners.sort(key=lambda c: -c["count"])

    for winner in winners:
        winner["of"] = len(places)

    return winners