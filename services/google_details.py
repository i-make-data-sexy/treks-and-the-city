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

# Amenities shown only when Google (or, for restroom, Google or Haiku)
# confirms them true. A "no" on outdoor seating or delivery is not
# interesting enough to earn a badge -- these are a "what you get" row,
# not a complete feature matrix.
POSITIVE_ONLY_AMENITIES = (
    ("outdoor_seating", "Outdoor seating"),
    ("delivery", "Delivery"),
    ("takeout", "Takeout"),
    ("dine_in", "Dine-in"),
    ("reservable", "Reservable"),
    ("allows_dogs", "Dogs allowed"),
    ("wheelchair_accessible", "Wheelchair accessible entrance"),
)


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
            rating_display, price_display, hours, website_url,
            website_label, phone, amenities (list of {label, value,
            is_guess})
    """
    is_ai_description = place.get("description_source") == "ai_inferred"
    description = (place.get("description") or "").strip() or None

    rating = place.get("rating")
    rating_count = place.get("rating_count")
    rating_display = None
    if rating is not None:
        rating_display = f"{rating:.1f} stars"
        if rating_count:
            noun = "rating" if rating_count == 1 else "ratings"
            rating_display += f" ({rating_count} {noun})"

    price_level = place.get("price_level")
    price_display = PRICE_LEVEL_DISPLAY.get(price_level)

    hours = None
    if place.get("opening_hours"):
        try:
            hours = json.loads(place["opening_hours"])
        except (TypeError, ValueError):
            hours = None

    website_url = place.get("website_url")
    website_label = None
    if website_url:
        website_label = website_url.split("://", 1)[-1].rstrip("/")
        if len(website_label) > 46:
            website_label = website_label[:43] + "..."

    amenities = []

    # Restroom is shown either way, confirmed present or confirmed absent,
    # since knowing there is not one is exactly as useful as knowing there
    # is -- this whole feature started from wanting that answer.
    if place.get("restroom") is not None:
        amenities.append({
            "label": "Restroom" if place["restroom"] else "No restroom",
            "value": bool(place["restroom"]),
            "is_guess": place.get("restroom_source") == "ai_inferred",
        })

    for column, label in POSITIVE_ONLY_AMENITIES:
        if place.get(column):
            amenities.append({"label": label, "value": True, "is_guess": False})

    return {
        "about": None if is_ai_description else description,
        "ai_guess": description if is_ai_description else None,
        "generative_summary": (place.get("generative_summary") or "").strip() or None,
        "review_summary": (place.get("review_summary") or "").strip() or None,
        "rating_display": rating_display,
        "price_display": price_display,
        "hours": hours,
        "website_url": website_url,
        "website_label": website_label,
        "phone": place.get("phone"),
        "amenities": amenities,
    }
