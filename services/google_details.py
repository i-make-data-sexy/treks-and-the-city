"""
Turns the raw Google Place Details columns into what the templates render.

Kept out of the templates on purpose. A place row carries a dozen loosely
related columns (three different kinds of description, a JSON blob of
hours, a JSON blob of amenities), and deciding what counts as "known",
what counts as "worth showing", and what has to be visually flagged as an
unconfirmed guess is logic, not markup. The template's job is just to
walk the lists this module hands back.

Everything Google was asked for gets surfaced somewhere on the page.
This module does not pre-decide what's "worth showing" and quietly drop
the rest. A field Google reports true, false, or never answers at all are
three different, visible states (yes / no / unknown), not "shown" versus
"hidden".
"""

import json

# Google's own $ notation, the same one shown next to a listing on Google
# Maps itself: 0 is free, 1 through 4 count the dollar signs
PRICE_LEVEL_DISPLAY = {0: "Free", 1: "$", 2: "$$", 3: "$$$", 4: "$$$$"}

BUSINESS_STATUS_LABELS = {
    "OPERATIONAL": "Operational",
    "CLOSED_TEMPORARILY": "Temporarily closed",
    "CLOSED_PERMANENTLY": "Permanently closed",
}

# Every plain boolean fact Google can answer about a place, shown as its
# own yes/no/unknown chip rather than only appearing when true. serves_*
# and good_for_children double as the tag-suggestion overrides in
# suggest.py, but they are real facts in their own right and belong on
# the page even before (or regardless of) whatever tag they end up
# suggesting.
AMENITY_FIELDS = (
    ("serves_coffee", "Serves coffee"),
    ("serves_alcohol", "Serves alcohol"),
    ("good_for_children", "Good for children"),
    ("outdoor_seating", "Outdoor seating"),
    ("delivery", "Delivery"),
    ("takeout", "Takeout"),
    ("dine_in", "Dine-in"),
    ("reservable", "Reservable"),
    ("allows_dogs", "Dogs allowed"),
    ("wheelchair_accessible", "Wheelchair accessible entrance"),
)

# parking_options and payment_options are a small JSON object, not a
# plain column, and Google tends to only report the fields it actually
# has an opinion on rather than reliably sending an explicit false for
# every one it doesn't, so these stay "shown when true" rather than
# three-state, unlike AMENITY_FIELDS above. Read in this fixed order (a
# dict's own key order is not something to depend on).
PARKING_LABELS = (
    ("freeParkingLot", "Free lot parking"),
    ("paidParkingLot", "Paid lot parking"),
    ("freeStreetParking", "Free street parking"),
    ("paidStreetParking", "Paid street parking"),
    ("freeGarageParking", "Free garage parking"),
    ("paidGarageParking", "Paid garage parking"),
    ("valetParking", "Valet parking"),
)

def _payment_sentence(raw):
    """
    Collapses Google's payment flags into one plain sentence

    An example is "Accepts credit cards and contactless". Credit and debit
    are not worth distinguishing (per Annie), so either reads as "credit cards".

    Args:
        raw (str): The payment_options column's JSON text, or None

    Returns:
        str: The sentence, or None when Google reported nothing useful
    """
    if not raw:
        return None

    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None

    if data.get("acceptsCashOnly"):
        return "Cash only"

    kinds = []
    if data.get("acceptsCreditCards") or data.get("acceptsDebitCards"):
        kinds.append("credit cards")
    if data.get("acceptsNfc"):
        kinds.append("contactless")

    return "Accepts " + " and ".join(kinds) if kinds else None

# Google's weekday names, abbreviated for a compact chip row rather than a
# multi-line list
DAY_ABBREVIATIONS = {
    "Monday": "Mon", "Tuesday": "Tue", "Wednesday": "Wed", "Thursday": "Thu",
    "Friday": "Fri", "Saturday": "Sat", "Sunday": "Sun",
}


def _json_chips(raw, labels):
    """
    Turns a stored JSON blob into chip labels for whichever fields Google confirmed true

    Used for the parking_options and payment_options columns.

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


def _hours_lines(lines):
    """
    Turns Google's weekday description lines into an abbreviated day plus its time range

    The template can then line the times up in a fixed-width day column
    instead of running the day name and hours together.

    Args:
        lines (list): Strings like "Monday: 7:00 AM - 5:00 PM"

    Returns:
        list: Dicts with day ("Mon") and time ("7:00 AM - 5:00 PM")
    """
    out = []

    for line in lines or []:
        day, sep, rest = line.partition(": ")
        abbreviation = DAY_ABBREVIATIONS.get(day, day[:3])
        out.append({"day": abbreviation, "time": rest if sep else line})

    return out


def _state(value):
    """
    Turns a stored 1/0/None into the yes/no/unknown state a chip renders

    Args:
        value (int): The column's value, as INTEGER 1/0 or None

    Returns:
        str: "yes", "no", or "unknown"
    """
    if value is None:
        return "unknown"
    return "yes" if value else "no"


def rating_summary(rating, rating_count):
    """
    Turns a raw Google rating into the star-fill percent and caption

    Shared by the full details block below and the map screen's cards,
    which want the stars without paying for hours, amenities, and the
    rest of display_fields() on every card. The count comma-groups past
    999, matching how the listing-count plaque formats numbers.

    Args:
        rating (float): Google's 0-5 rating, or None when unrated
        rating_count (int): How many ratings back it, or None

    Returns:
        tuple: (rating_percent, rating_caption), both None when there
            is no rating. Percent is the star fill (0-100), and caption
            reads like "4.5 (2,113 ratings)"
    """
    if rating is None:
        return None, None

    rating_percent = max(0, min(100, round(rating / 5 * 100, 1)))
    rating_caption = f"{rating:.1f}"
    if rating_count:
        noun = "rating" if rating_count == 1 else "ratings"
        rating_caption += f" ({rating_count:,} {noun})"
    return rating_percent, rating_caption


def display_fields(place):
    """
    Builds every Google-detail block a place has data for

    Args:
        place (dict): A place row carrying the Google detail columns

    Returns:
        dict: about, ai_guess, generative_summary, review_summary,
            status_label, status_is_closed, rating_percent,
            rating_caption, price_display, hours, website_url,
            website_label, phone, restroom_state, restroom_label,
            restroom_is_guess, amenities (list of {label, state} with an
            is_guess flag on the restroom row),
            parking (list of labels), payment (list of labels)
    """
    is_ai_description = place.get("description_source") == "ai_inferred"
    description = (place.get("description") or "").strip() or None

    # Only the closed states earn a Status row. Operational is the
    # expected default for nearly every place, so showing it added a
    # whole section that said nothing (per Annie, removed 2026-08-30).
    status_is_closed = (place.get("business_status") or "").startswith("CLOSED")
    status_label = (BUSINESS_STATUS_LABELS.get(place.get("business_status"))
                    if status_is_closed else None)

    rating_percent, rating_caption = rating_summary(
        place.get("rating"), place.get("rating_count")
    )

    # Price renders in every fetched place's details, like restroom. It shows a
    # violet $ tier when Google reported one and an honest Unknown when it
    # did not, never silently absent (which read as the feature missing
    # rather than the data missing)
    price_level = place.get("price_level")
    price_display = PRICE_LEVEL_DISPLAY.get(price_level)
    price_fetched = bool(place.get("details_fetched_at"))

    hours = []
    if place.get("opening_hours"):
        try:
            hours = _hours_lines(json.loads(place["opening_hours"]))
        except (TypeError, ValueError):
            hours = []

    website_url = place.get("website_url")
    website_label = None
    if website_url:
        website_label = website_url.split("://", 1)[-1].rstrip("/")
        if len(website_label) > 40:
            website_label = website_label[:37] + "..."

    # Restroom keeps its own always-shown heading. Unlike the rest of
    # AMENITY_FIELDS, this one is important enough on its own (per
    # Annie) to call out rather than fold into the general list, and it's
    # the one fact both the Haiku research step and Annie herself (via
    # tagging.edit_restroom) are allowed to answer when Google doesn't.
    # Gated on details_fetched_at OR a restroom answer already being on
    # file, so a place never asked about at all doesn't show a lone
    # "Unknown" with nothing around it, but a place you hand-confirmed
    # before Google was ever asked still gets to show it.
    restroom_state = None
    restroom_label = None
    restroom_is_guess = False
    if place.get("details_fetched_at") or place.get("restroom") is not None:
        restroom_state = _state(place.get("restroom"))
        restroom_label = {"yes": "Yes", "no": "No", "unknown": "Unknown"}[restroom_state]
        restroom_is_guess = place.get("restroom_source") == "ai_inferred"

    # Every other plain boolean, same gate as restroom. Only the answers
    # Google actually gave (yes or no) make the list. A run of ten
    # "Unknown" rows was noise that drowned the one real fact (per
    # Annie, unknowns filtered out 2026-08-30). Alphabetical by label,
    # a scannable list rather than a row of chips to hunt through.
    amenities = []
    if place.get("details_fetched_at"):
        for column, label in AMENITY_FIELDS:
            state = _state(place.get(column))
            if state != "unknown":
                amenities.append({"label": label, "state": state})

    # Restroom joins them rather than standing apart as its own chip in
    # the facts strip. It is one amenity among several, it reads as one
    # in the list, and it is reachable from the search box like anything
    # else (per Annie, 2026-08-30). It keeps its own gate, so a restroom
    # you confirmed by hand before Google was ever asked still shows,
    # and it carries is_guess so an AI answer can still say so.
    if restroom_state and restroom_state != "unknown":
        amenities.append({
            "label": "Restroom",
            "state": restroom_state,
            "is_guess": restroom_is_guess,
        })

    amenities.sort(key=lambda a: a["label"])

    parking = _json_chips(place.get("parking_options"), PARKING_LABELS)
    payment = _payment_sentence(place.get("payment_options"))

    return {
        "type_label": place.get("primary_type_label"),
        "about": None if is_ai_description else description,
        "ai_guess": description if is_ai_description else None,
        "generative_summary": (place.get("generative_summary") or "").strip() or None,
        "review_summary": (place.get("review_summary") or "").strip() or None,
        "status_label": status_label,
        "status_is_closed": status_is_closed,
        "rating_percent": rating_percent,
        "rating_caption": rating_caption,
        "price_display": price_display,
        "price_fetched": price_fetched,
        "hours": hours,
        "website_url": website_url,
        "website_label": website_label,
        "phone": place.get("phone"),
        "restroom_state": restroom_state,
        "restroom_label": restroom_label,
        "restroom_is_guess": restroom_is_guess,
        "amenities": amenities,
        "parking": parking,
        "payment": payment,
    }


# ========================================================================
#   Search index
# ========================================================================

def google_search_text(place):
    """
    Flattens every Google-sourced fact the detail page renders into one plain-text blob for the search index

    An AI's best guess counts too, since it's the description shown when
    Google gave nothing. See services/db.py's places_fts.google_text.

    Built on display_fields() rather than re-deriving the same JSON
    parsing and yes/no logic a second time, so the two can never drift:
    whatever a place's own detail page shows is exactly what becomes
    searchable here.

    Deliberately leaves out rating_caption and price_display. Those
    are numbers, not the kind of content someone remembers and searches
    for by word, and both already have their own real filters elsewhere
    (price_max, sort_by=rating). Amenities and parking only contribute
    the labels Google confirmed TRUE; a place explicitly marked "No
    delivery" turning up when you search "delivery" would be the
    opposite of what you're looking for.

    Args:
        place (dict): A place row carrying every Google detail column

    Returns:
        str: Space-joined searchable text, "" when there is nothing
            Google-sourced (or AI-inferred) to search on yet
    """
    fields = display_fields(place)

    parts = [
        fields.get("type_label"),
        fields.get("about"),
        fields.get("ai_guess"),
        fields.get("generative_summary"),
        fields.get("review_summary"),
        fields.get("status_label"),
        fields.get("website_label"),
        fields.get("phone"),
        fields.get("payment"),
    ]

    parts.extend(f"{h['day']} {h['time']}" for h in fields.get("hours") or [])

    parts.extend(
        a["label"] for a in fields.get("amenities") or [] if a["state"] == "yes"
    )

    parts.extend(fields.get("parking") or [])

    return " ".join(p for p in parts if p)


def sync_place_search_text(conn, place_id):
    """
    Rebuilds one place's row in places_fts from the current source data

    The canonical way to keep the search index in step with a place.
    Every write path that can change what a place shows (a fresh
    Google Place Details fetch, an AI-researched answer, a hand-confirmed
    restroom, a deleted AI guess, a detected closure, a rename, a merge)
    calls this afterward rather than hand-rolling its own
    DELETE/INSERT into places_fts. Several of those hand-rolled versions
    (found while wiring this up) reset the LLM enrichment summary to ''
    on every note edit or rename, quietly dropping it from search until
    the next full enrichment pass. That was a real, if narrow, symptom of the
    same root problem, which was that nothing was recomputing places_fts from the
    tables that actually own this data. This always does, so the
    summary and the Google-sourced text can no longer drift or get
    silently blanked by an unrelated edit.

    A missing place is a silent no-op, since some callers (a hard delete)
    run this right after there's nothing left to index.

    Does not commit, since callers already wrap this in their own
    transaction, same as every other places_fts write in this app.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        None
    """
    row = conn.execute(
        """
        SELECT p.*, e.summary AS enrichment_summary
          FROM places p
          LEFT JOIN enrichment e ON e.place_id = p.id
         WHERE p.id = ?
        """,
        (place_id,),
    ).fetchone()

    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))

    if row is None:
        return

    place = dict(row)
    conn.execute(
        "INSERT INTO places_fts (rowid, name, note, summary, google_text)"
        " VALUES (?, ?, ?, ?, ?)",
        (place_id, place["name"], place.get("note") or "",
         place.get("enrichment_summary") or "", google_search_text(place)),
    )
