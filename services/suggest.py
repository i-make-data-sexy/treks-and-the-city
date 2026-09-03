"""
Proposes tags for a place from data you already have.

Nothing here is ever applied automatically. Suggestions render as outlined
chips on the tagging screen and become real only when you click one, so a
wrong guess costs you nothing and a right one saves a decision.

Three signals feed it. The list a place sits on is the strongest, since you
already sorted it by hand. The wording of the name and your own note is
next. Coordinates give the geography tags for free.
"""

import re

# Words that point at a tag. Matched against the place name, your note, and
# the names of the lists it sits on.
KEYWORD_TAGS = {
    "caffeine":        ["coffee", "cafe", "café", "espresso", "latte", "roaster",
                        "cappuccino", "tea house"],
    "alcohol":         ["bar", "cocktail", "wine", "beer", "brewery", "distillery",
                        "speakeasy", "pub", "whiskey", "natural wine"],
    "art":             ["museum", "gallery", "art", "exhibit", "mural", "sculpture",
                        "installation"],
    "nature":          ["park", "garden", "trail", "beach", "forest", "botanical",
                        "greenway", "arboretum", "wildlife"],
    # "court" and "field" are left out bare -- "South Court Tower" and
    # "Field of Light" (an art installation) both carry the standalone
    # word with nothing to do with exercise, and a street address can
    # carry "Field Rd" the same way. The sport-specific phrases below
    # give the same signal without the collision.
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
    "secondhand":      ["thrift", "secondhand", "second-hand", "consignment", "used"],
    "vintage":         ["vintage", "antique", "retro", "midcentury", "mid-century",
                        "speakeasy"],
    "marketplace":     ["market", "bazaar", "flea", "night market"],
    "historical":      ["historic", "heritage", "colonial", "century", "landmark"],
    "landmark":        ["landmark", "monument", "memorial", "iconic", "statue"],
    "near water":      ["waterfront", "river", "harbor", "hudson", "east river",
                        "bay", "pier", "seaport", "waterside", "ferry", "lake"],
    "city view":       ["skyline", "rooftop", "observation deck", "cityscape",
                        "observatory"],
    "thrill":          ["roller", "thrill", "zip line", "coaster", "haunted",
                        "escape room", "climbing"],
    # "child" alone only matches "child"/"childs" -- matches_keyword's
    # plural handling appends an optional "e?s", which does not cover the
    # irregular plural "children", so it is listed here in its own right.
    "kid friendly":    ["kid", "child", "children", "family friendly",
                        "playground", "toddler"],
    # The $$$$ price tag -- the keyword group's key doubles as the tag
    # slug (via the replace(" ", "-") below), which is why these two
    # price groups are keyed by slug rather than by their $ display name
    "price-4":         ["michelin", "tasting menu", "upscale", "fine dining",
                        "prix fixe", "jacket required"],
    "fast food":       ["burger", "fries", "taco", "slice", "hot dog", "deli",
                        "sandwich shop", "counter service"],
    "tech":            ["tech", "robot", "virtual reality", "science",
                        "interactive", "arcade", "maker", "vr"],
    "treat":           ["ice cream", "dessert", "bakery", "candy", "donut",
                        "doughnut", "pastry", "chocolate", "gelato"],
    "viral":           ["tiktok", "reel", "viral", "went viral", "instagram famous"],
    "ephemeral":       ["pop-up", "popup", "pop up", "closing", "limited run",
                        "temporary", "through january", "last chance"],
    "seasonal":        ["holiday", "christmas", "halloween", "thanksgiving",
                        "easter", "hanukkah", "lunar new year", "pumpkin",
                        "seasonal", "summer only", "winter only", "in season",
                        "spring", "summer", "autumn", "fall foliage"],
    "has restrooms":   ["restroom", "bathroom", "toilet"],
    "price-1":         ["cheap", "budget", "under $", "affordable", "inexpensive"],

    # Saved list CSVs carry no coordinates, so a list name is the only free
    # geography signal there is until place ids get resolved
    "nyc":             ["nyc", "new york"],
    "nj":              ["nj", "new jersey"],
    "manhattan":       ["manhattan"],
}

# Places whose own name contains "library" but are not actually free: a
# paid museum and a retail shop, both riding on the library keyword above.
# Matched as a substring against the lowercased place name.
NOT_ACTUALLY_FREE = ["morgan library", "library shop"]

# "shop" matches inside the very common phrase "coffee shop", but a coffee
# shop is not a retail shop on its own. It earns the shop tag only when it
# doubles as one, riding inside a museum, bookstore, or similar place that
# already sells things.
COMBO_VENUE_WORDS = ["museum", "bookstore", "bookshop", "gallery", "gift shop"]

# Google's own $ notation for price level, the same one Google Maps shows
# next to a listing: 0 is free, 1 through 4 count the dollar signs up to
# $$$$. The Cost tags mirror the tiers one-to-one ($ through $$$$ replaced
# the old cheap/fancy pair, which had no home for a moderate $$ place), so
# a confirmed level maps straight onto its tag and rules out the other
# four.
PRICE_LEVEL_LABELS = {0: "free", 1: "$", 2: "$$", 3: "$$$", 4: "$$$$"}
PRICE_LEVEL_TAG = {0: "free", 1: "price-1", 2: "price-2",
                   3: "price-3", 4: "price-4"}
COST_TAG_SLUGS = ("free", "price-1", "price-2", "price-3", "price-4")


def _price_level_reason(level):
    """
    Builds the reason text for a Google-confirmed price level.

    Args:
        level (int): 0 through 4, Google's own $ count

    Returns:
        str: The reason shown on the suggestion chip
    """
    if level == 0:
        return "Google reports this is free"
    return f"Google prices this at {PRICE_LEVEL_LABELS[level]}"


def google_tag_overrides(place):
    """
    Reads Google's own structured signals for the tags it can speak to
    directly, so a confirmed answer replaces a keyword guess instead of
    competing with it.

    A field Google reports as true suggests its tag with a Google-sourced
    reason. A field Google reports as false rules the tag out entirely,
    even where the keyword guesser would have matched on the name or
    note -- a confirmed no overrides a maybe. A field Google never
    reported at all (None) is left alone here, so the keyword guesser
    still gets its normal turn on that tag.

    Args:
        place (dict): A place row carrying the Google detail columns

    Returns:
        tuple: (overrides, suppressed) -- overrides maps a tag slug to the
            Google-sourced reason to show on its chip; suppressed is every
            slug Google's data rules out, which gets no suggestion at all
    """
    overrides = {}
    suppressed = set()

    def apply(slug, value, reason):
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
        reason = _price_level_reason(level)

        # A confirmed price level speaks to every cost tag at once, not
        # just the one it points to -- knowing it's $$$ also confirms it
        # is not free, $, $$, or $$$$.
        for slug in COST_TAG_SLUGS:
            if slug == confirmed_slug:
                overrides[slug] = reason
            else:
                suppressed.add(slug)

    return overrides, suppressed


def apply_google_confirmed_tags(conn, place_id, google_data):
    """
    Applies every tag Google has directly confirmed, skipping the
    tagging screen's suggested-chip step entirely for these.

    Deliberately narrower than the tagging screen's own suggestions: only
    google_tag_overrides()'s high-confidence answers land here, never a
    keyword guess off the name or note -- those still wait for a real
    click, same as ever. The chatbot's add flow is the current caller,
    since that's the one place a place gets written with fresh Google
    detail data and no human in the loop to confirm a chip.

    Applied with source="google" rather than the "manual" default, so a
    place carrying only these can still be told apart from one that has
    actually had a keyword tag confirmed -- see tags.needs_tag_review's
    WHERE clause, which is exactly this distinction.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place to tag
        google_data (dict): Any dict carrying the Google detail fields
            google_tag_overrides() reads -- a fetch_place_details()
            result and a places-table row both work, since they share
            the same field names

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

# A coarse Manhattan outline, good enough to tell the island from the rest
# of the city. Points are (lng, lat), running down the west side and back
# up the east.
MANHATTAN_OUTLINE = [
    (-74.021, 40.700), (-74.017, 40.729), (-74.011, 40.756),
    (-73.995, 40.780), (-73.972, 40.800), (-73.947, 40.830),
    (-73.928, 40.855), (-73.911, 40.874), (-73.906, 40.878),
    (-73.918, 40.879), (-73.934, 40.862), (-73.930, 40.836),
    (-73.934, 40.804), (-73.960, 40.780), (-73.971, 40.752),
    (-73.972, 40.732), (-73.998, 40.709), (-74.014, 40.701),
]

# Governors Island sits in the harbor south of the outline above, so it
# falls outside MANHATTAN_OUTLINE on coordinates alone even though it is
# part of the Borough of Manhattan (New York County). It gets its own
# small outline instead of an extension to the main one, since stretching
# MANHATTAN_OUTLINE south would also reach across the narrow Buttermilk
# Channel into real Red Hook, Brooklyn. Traced from OpenStreetMap's
# boundary for the island, simplified to its 7 corner vertices.
GOVERNORS_ISLAND_OUTLINE = [
    (-74.0265821, 40.6857417), (-74.0255044, 40.6842448),
    (-74.0230247, 40.6841812), (-74.0131836, 40.6881761),
    (-74.0122101, 40.6911294), (-74.0142199, 40.6928301),
    (-74.0196564, 40.6931678),
]

# Staten Island sits west of the Hudson's mouth, so a bare "west of the
# river" test would wrongly call it New Jersey
STATEN_ISLAND_BOX = (-74.27, 40.487, -74.049, 40.652)   # W, S, E, N


def matches_keyword(text, word):
    """
    Tests for a keyword on word boundaries rather than as a bare substring.

    Substring matching quietly ruins this. "bar" sits inside "Barnes", and
    "pub" sits inside "Public Restrooms", so a naive search tags a
    bookstore as a place to drink.

    Args:
        text (str): The lowercased text to search
        word (str): The keyword to look for

    Returns:
        bool: True when the keyword appears as a whole word
    """
    word = word.strip()
    pattern = r"\b" + re.escape(word)

    # Only close the boundary when the keyword ends in a word character,
    # since a trailing \b after something like "under $" never matches.
    # An optional plural keeps "bars" and "restrooms" matching, while the
    # opening boundary still keeps "bar" out of "Barnes".
    if word[-1].isalnum():
        pattern += r"(?:e?s)?\b"

    return re.search(pattern, text) is not None


def point_in_polygon(lng, lat, polygon):
    """
    Ray casting test for whether a point falls inside a polygon.

    Args:
        lng (float): Longitude of the point
        lat (float): Latitude of the point
        polygon (list): Sequence of (lng, lat) vertices

    Returns:
        bool: True when the point is inside
    """
    inside = False
    count = len(polygon)

    for i in range(count):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % count]

        # Does a horizontal ray from the point cross this edge
        if (y1 > lat) != (y2 > lat):
            crossing_x = x1 + (lat - y1) / (y2 - y1) * (x2 - x1)
            if lng < crossing_x:
                inside = not inside

    return inside


def in_manhattan_shape(lng, lat):
    """
    Tests a coordinate against Manhattan island and Governors Island.

    Two separate outlines rather than one merged shape, since Governors
    Island does not touch the island of Manhattan on the map -- unioning
    them into a single polygon would draw a land bridge across the water
    between them that does not exist.

    Args:
        lng (float): Longitude of the point
        lat (float): Latitude of the point

    Returns:
        bool: True when the point falls inside either outline
    """
    return (point_in_polygon(lng, lat, MANHATTAN_OUTLINE)
            or point_in_polygon(lng, lat, GOVERNORS_ISLAND_OUTLINE))


def geography_tags(lat, lng):
    """
    Works out the location tags for a coordinate.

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

    # West of the Hudson and north of Staten Island reads as New Jersey
    if lng < -74.035 and lat >= 40.655:
        return ["nj"]

    # The rest of the five boroughs
    if -74.05 <= lng <= -73.70 and 40.49 <= lat <= 40.92:
        return ["outside-manhattan", "nyc"]

    return []


def location_tags_for(place):
    """
    Works out the location tags for a place, address first.

    The coordinate outline is coarse (a straight line between a handful
    of points standing in for the actual coastline), and it nicks real
    Manhattan territory at the edges where the shoreline bulges out
    between those points, most visibly the East Village's reach toward
    the East River. Google's own address does not have that problem, so
    it wins whenever the place has one. Coordinates are the fallback,
    for a place saved with no address at all.

    Args:
        place (dict): A place row carrying address, lat, and lng

    Returns:
        list: Tag slugs, empty when nothing can be determined
    """
    from services.mapview import (NYC_LOCALITIES, locality_from_address,
                                  state_from_address)

    address = place.get("address") or ""
    state = state_from_address(address)
    locality = locality_from_address(address)

    if locality and state == "ny":
        if locality == "new york":
            return ["manhattan", "nyc"]
        if any(locality.startswith(n) for n in NYC_LOCALITIES):
            return ["outside-manhattan", "nyc"]

    if state == "nj":
        return ["nj"]

    # No address, or an address the checks above could not place (a
    # state well outside the NYC area, say) -- fall back to coordinates.
    return geography_tags(place.get("lat"), place.get("lng"))


# ========================================================================
#   Putting it together
# ========================================================================

def _is_coffee_shop_exception(tag_name, hit, text_blob):
    """
    True when "shop" is only matching because of "coffee shop".

    A coffee shop is not a retail shop, unless it also reads as a
    museum, bookstore, or similar combo venue that genuinely sells
    things alongside the coffee.
    """
    if tag_name != "shop" or hit != "shop":
        return False

    has_caffeine = any(matches_keyword(text_blob, w) for w in KEYWORD_TAGS["caffeine"])
    has_combo_venue = any(matches_keyword(text_blob, w) for w in COMBO_VENUE_WORDS)
    return has_caffeine and not has_combo_venue


def _keyword_tag_reasons(known, haystacks, place_name="", locked=frozenset()):
    """
    Matches a bag of lowercased text against the tag vocabulary and
    KEYWORD_TAGS, the keyword half of suggest_for_place() -- shared with
    suggest_from_text() below so a pending Quick Add save (no place row,
    no Google data, no coordinates yet) reads the exact same signal a
    saved place would, including the coffee-shop and library exceptions.

    Args:
        known (dict): slug -> tag name, every tag in the vocabulary
        haystacks (dict): source label -> lowercased text to search
        place_name (str): The lowercased name alone, for the
            NOT_ACTUALLY_FREE "library" exception, which only reads the
            name and not the note or list
        locked (set): Slugs to skip outright -- suggest_for_place() locks
            out whatever google_tag_overrides() already answered

    Returns:
        dict: slug -> the reason text for its suggestion chip
    """
    reasons = {}

    # A tag always matches its own name first. Missing this is why a list
    # called "NYC Exercise" never suggested exercise: the keyword table
    # listed hike and yoga but not the word itself. Reading the vocabulary
    # here also means any tag you add to taxonomy.json works immediately.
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
                # "library" is a reliable signal for free, except the two
                # named exceptions below: a paid museum and a retail shop
                # that both happen to carry "library" in their own name.
                if (tag_name == "free" and hit == "library"
                        and any(ex in place_name for ex in NOT_ACTUALLY_FREE)):
                    continue

                if _is_coffee_shop_exception(tag_name, hit, text_blob):
                    continue

                slug = tag_name.replace(" ", "-")
                reasons.setdefault(slug, f'"{hit.strip()}" in {source}')
                break

    return reasons


def suggest_for_place(conn, place):
    """
    Builds the suggested tag list for one place.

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
        "your list name": list_names.lower(),
        "the name": (place.get("name") or "").lower(),
        "your note": (place.get("note") or "").lower(),
        "the description": (place.get("description") or "").lower(),
        "Google's AI summary": (place.get("generative_summary") or "").lower(),
    }

    known = {
        row["slug"]: row["name"] for row in conn.execute(
            "SELECT slug, name FROM tags"
        )
    }

    # Google's own answer, where it has one, replaces the keyword guess
    # entirely for that tag rather than racing it. locked holds every slug
    # Google has spoken to either way -- suggested or ruled out -- so
    # _keyword_tag_reasons skips it outright instead of merely losing a
    # tiebreak.
    google_overrides, google_suppressed = google_tag_overrides(place)
    locked = set(google_overrides) | google_suppressed

    reasons = dict(google_overrides)
    reasons.update(_keyword_tag_reasons(
        known, haystacks, place_name=(place.get("name") or "").lower(), locked=locked,
    ))

    # A place you saved off a reel or a video is a viral one by definition
    if place.get("media_url"):
        from services.media_labels import media_label
        reasons.setdefault(
            "viral", f"saved from {media_label(place.get('media_kind')) or 'a video'}"
        )

    for slug in location_tags_for(place):
        reasons.setdefault(slug, "from its location")

    # Drop anything already on the place, and anything not in the vocabulary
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


def seasonal_candidates(conn):
    """
    Finds every place the suggester wants to tag seasonal, for the
    seasonal-review queue (blueprints/main/tagging.py's seasonal_review())
    and its own count to share, so the two can never disagree the way
    two hand-written queries did for review_count and the review screen.

    Every other suggestion was applied across the library in one pass
    (scripts/apply_suggested_tags.py). Seasonal was held back because
    its suggestions are not reliable enough to apply unseen: it reads a
    keyword out of a name or a note, and a Christmas market and a place
    that merely mentions summer come through it the same way. So this
    is the queue instead, and it never grows to include a place that
    already carries the tag, since suggest_for_place() only ever offers
    a tag a place does not already have.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts with id, name, slug, address, note, and the reason
            it was suggested, sorted by name
    """
    rows = conn.execute("SELECT * FROM places WHERE excluded = 0").fetchall()
    candidates = []

    for row in rows:
        place = dict(row)

        for item in suggest_for_place(conn, place) or []:
            if item["slug"] != "seasonal":
                continue

            candidates.append({
                "id": place["id"],
                "name": place["name"],
                "slug": place["slug"],
                "address": place["address"],
                "note": (place["note"] or "")[:240],
                "reason": item.get("reason") or "",
            })
            break

    candidates.sort(key=lambda c: c["name"].lower())
    return candidates


def suggest_from_text(conn, name=None, note=None, list_hint=None):
    """
    A lighter suggest_for_place() for text that has no place row yet --
    Quick Add's pending queue, where a save is only a pasted link, a
    resolved name guess, a note, and a list hint typed by hand.

    No place row means no google_tag_overrides() (there is no Google
    detail data until the place is actually resolved) and no
    location_tags_for() (a pending save carries no coordinates -- see
    the quick_saves schema), so this only ever runs the keyword half of
    suggest_for_place(). It also can't drop anything "already applied",
    since there's nothing to apply to yet.

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The place's resolved (or guessed) name, if any
        note (str): The note typed alongside the save, if any
        list_hint (str): The list name typed alongside the save, if any

    Returns:
        list: Dicts with slug, name, and the reason the tag was suggested
    """
    haystacks = {
        "your list name": (list_hint or "").lower(),
        "the name": (name or "").lower(),
        "your note": (note or "").lower(),
    }

    known = {
        row["slug"]: row["name"] for row in conn.execute("SELECT slug, name FROM tags")
    }

    reasons = _keyword_tag_reasons(known, haystacks, place_name=(name or "").lower())

    return [
        {"slug": slug, "name": known[slug], "reason": reason}
        for slug, reason in reasons.items()
    ]


def suggest_for_list(conn, list_id):
    """
    Finds tags worth bulk applying to a whole list.

    A tag is proposed when it would be suggested for most places on the
    list, which is the signal that it describes the list itself.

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

    # Half the list, but never more than the list actually holds, so a
    # one-place list can still surface its tag
    threshold = max(1, min(len(places), len(places) // 2 or 1))
    winners = [c for c in counts.values() if c["count"] >= threshold]
    winners.sort(key=lambda c: -c["count"])

    for winner in winners:
        winner["of"] = len(places)

    return winners
