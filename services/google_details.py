"""
Turns the raw Google Place Details columns into what the templates render.

Kept out of the templates on purpose. A place row carries a dozen loosely
related columns (three different kinds of description, a JSON blob of
hours, a JSON blob of amenities), and deciding what counts as "known",
what counts as "worth showing", and what has to be visually flagged as an
unconfirmed guess is logic, not markup. The template's job is just to
walk the lists this module hands back.
"""

import json

# Google's own $ notation, the same one shown next to a listing on Google
# Maps itself: 0 is free, 1 through 4 count the dollar signs.
PRICE_LEVEL_DISPLAY = {0: "Free", 1: "$", 2: "$$", 3: "$$$", 4: "$$$$"}

# Amenities shown only when Google confirms them true. A "no" on outdoor
# seating or delivery is not interesting enough to earn a chip -- this is
# a "what you get" row, not a complete feature matrix. Restroom is the one
# exception and is handled on its own below, since it is shown in every
# state (yes, no, or unknown) rather than only when true.
POSITIVE_ONLY_AMENITIES = (
    ("outdoor_seating", "Outdoor seating"),
    ("delivery", "Delivery"),
    ("takeout", "Takeout"),
    ("dine_in", "Dine-in"),
    ("reservable", "Reservable"),
    ("allows_dogs", "Dogs allowed"),
    ("wheelchair_accessible", "Wheelchair accessible entrance"),
)

# Google's weekday names, abbreviated for a compact chip row rather than a
# multi-line list.
DAY_ABBREVIATIONS = {
    "Monday": "Mon", "Tuesday": "Tue", "Wednesday": "Wed", "Thursday": "Thu",
    "Friday": "Fri", "Saturday": "Sat", "Sunday": "Sun",
}

# parking_options and payment_options are stored as whatever small JSON
# object Google returns, keyed by these fields. Read in this fixed order
# (a dict's own key order is not something to depend on) and only the
# fields Google confirms true earn a chip -- same "positive only" rule as
# the plain amenity columns above.
PARKING_LABELS = (
    ("freeParkingLot", "Free lot parking"),
    ("paidParkingLot", "Paid lot parking"),
    ("freeStreetParking", "Free street parking"),
    ("paidStreetParking", "Paid street parking"),
    ("freeGarageParking", "Free garage parking"),
    ("paidGarageParking", "Paid garage parking"),
    ("valetParking", "Valet parking"),
)

PAYMENT_LABELS = (
    ("acceptsCreditCards", "Accepts credit cards"),
    ("acceptsDebitCards", "Accepts debit cards"),
    ("acceptsNfc", "Accepts contactless"),
    ("acceptsCashOnly", "Cash only"),
)


def _json_chips(raw, labels):
    """
    Turns a stored JSON blob (parking_options, payment_options) into the
    chip labels for whichever fields Google confirmed true.

    Args:
        raw (str): The column's JSON text, or None
        labels (tuple): (json key, chip label) pairs, in display order

    Returns:
        list: Chip labels for the fields that are true
    """
    if not raw:
        return []

    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []

    return [label for key, label in labels if data.get(key)]


def _hours_chips(lines):
    """
    Turns Google's weekday description lines into short chip labels.

    Args:
        lines (list): Strings like "Monday: 7:00 AM - 5:00 PM"

    Returns:
        list: Short labels like "Mon 7:00 AM - 5:00 PM"
    """
    chips = []

    for line in lines or []:
        day, sep, rest = line.partition(": ")
        abbreviation = DAY_ABBREVIATIONS.get(day, day[:3])
        chips.append(f"{abbreviation} {rest}" if sep else line)

    return chips


def display_fields(place):
    """
    Builds every Google-detail block a place has data for.

    Every key is either None/empty (render nothing) or ready to drop
    straight into the template, so no template has to know the shape of
    a Google API response or which column an AI guess landed in.

    Args:
        place (dict): A place row carrying the Google detail columns

    Returns:
        dict: about, ai_guess, generative_summary, review_summary,
            rating_percent, rating_caption, price_display, hours_chips,
            website_url, website_label, phone, restroom_state,
            restroom_label, restroom_is_guess, amenities
    """
    is_ai_description = place.get("description_source") == "ai_inferred"
    description = (place.get("description") or "").strip() or None

    rating = place.get("rating")
    rating_count = place.get("rating_count")
    rating_percent = None
    rating_caption = None
    if rating is not None:
        rating_percent = max(0, min(100, round(rating / 5 * 100, 1)))
        rating_caption = f"{rating:.1f}"
        if rating_count:
            noun = "rating" if rating_count == 1 else "ratings"
            rating_caption += f" ({rating_count} {noun})"

    price_level = place.get("price_level")
    price_display = PRICE_LEVEL_DISPLAY.get(price_level)

    hours_chips = []
    if place.get("opening_hours"):
        try:
            hours_chips = _hours_chips(json.loads(place["opening_hours"]))
        except (TypeError, ValueError):
            hours_chips = []

    website_url = place.get("website_url")
    website_label = None
    if website_url:
        website_label = website_url.split("://", 1)[-1].rstrip("/")
        if len(website_label) > 40:
            website_label = website_label[:37] + "..."

    # Restroom gets its own always-shown fact -- unlike the other
    # amenities, "we don't know" is itself worth telling you, since a
    # place Google has no answer for is exactly the gap the Haiku
    # research step (once built) is meant to close. Shown only once this
    # place has actually been asked, so a place with no enrichment at all
    # yet does not show a lone "Restroom: Unknown" with nothing else
    # around it.
    restroom_state = None
    restroom_label = None
    restroom_is_guess = False
    if place.get("details_fetched_at"):
        restroom = place.get("restroom")
        restroom_is_guess = place.get("restroom_source") == "ai_inferred"
        if restroom is None:
            restroom_state, restroom_label = "unknown", "Unknown"
        elif restroom:
            restroom_state, restroom_label = "yes", "Yes"
        else:
            restroom_state, restroom_label = "no", "No"

    amenities = [
        label for column, label in POSITIVE_ONLY_AMENITIES if place.get(column)
    ]
    amenities += _json_chips(place.get("parking_options"), PARKING_LABELS)
    amenities += _json_chips(place.get("payment_options"), PAYMENT_LABELS)

    return {
        "about": None if is_ai_description else description,
        "ai_guess": description if is_ai_description else None,
        "generative_summary": (place.get("generative_summary") or "").strip() or None,
        "review_summary": (place.get("review_summary") or "").strip() or None,
        "rating_percent": rating_percent,
        "rating_caption": rating_caption,
        "price_display": price_display,
        "hours_chips": hours_chips,
        "website_url": website_url,
        "website_label": website_label,
        "phone": place.get("phone"),
        "restroom_state": restroom_state,
        "restroom_label": restroom_label,
        "restroom_is_guess": restroom_is_guess,
        "amenities": amenities,
    }
