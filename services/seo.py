"""
Writes search-engine facing text: meta descriptions, structured data, and the
sitemap.

The map screen and a place's own listing page are the two surfaces a
search engine can actually reach without logging in (see
tagging_bp._PUBLIC_ENDPOINTS and main_bp's lack of any login gate), so
those are what this module writes for. Everything here builds off real
data already on the place or the request, never a templated line that
could read as the same boilerplate on every page, which is exactly what
a search snippet and a share-link preview are supposed to avoid.
"""

import re

# Google's own $ notation reads oddly in a sentence ("$$" is not a word),
# so the meta description spells the price band out instead
_PRICE_LEVEL_WORDS = {0: "free", 1: "budget-friendly", 2: "mid-range",
                       3: "upscale", 4: "high-end"}

# The line used whenever a page has no real, specific text of its own to
# draw from (a fresh place with no enrichment yet, or a filtered search
# with nothing distinctive to say). Matches the pitch in README.md, so the
# one generic description in the whole app still sounds like this app.
DEFAULT_DESCRIPTION = (
    "Search and filter your saved Google Maps places by price, vibe, and "
    "type. Treks and the City finds the museums, restaurants, and hidden "
    "spots a plain Google Maps search can't answer."
)

# The home screen's own <title> on a cold, unfiltered visit. See
# search_page_seo() below. Every other page's title keeps the "·"
# separator the rest of the app uses (e.g. "Log in · Treks and the
# City"); Annie's call to use a plain hyphen here instead (2026-09-17).
HOME_TITLE = "Treks and the City - The hottest spots to visit in NYC"


def short_address(value):
    """
    Drops the trailing country from a display address

    Every place here is stateside, so the ", USA" Google appends to each
    formatted address says nothing and just pads every card. Display-only
    on purpose: the stored address stays exactly as Google returned it,
    so nothing round-trips a truncated string back into the database.

    Moved here from app.py's own template filter so the meta-description
    builders below can reach it too, without either copy drifting from
    the other. The short_address filter in app.py now just points at this
    one.

    Args:
        value (str): A formatted address, or None

    Returns:
        str: The address without its trailing ", USA" /
            ", United States", or the value untouched when empty
    """
    if not value:
        return value
    return re.sub(r",\s*(?:USA|United States)\s*$", "", value.strip())


def _clip(text, limit=157):
    """
    Trims text to a search-snippet-friendly length at a clean word boundary

    The cut is always at a word boundary, never mid-word.

    157 rather than a round 160 leaves room for the ellipsis this adds
    when it actually has to cut something, so the visible result never
    runs past the 160 characters Google traditionally renders before
    truncating its own snippet.

    Args:
        text (str): The candidate description
        limit (int): Max characters before the ellipsis, if any

    Returns:
        str: The clipped text, or "" when given nothing
    """
    text = " ".join((text or "").split())
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",.;:-") + "…"


def place_meta_description(place, details):
    """
    Builds a one-line, ~155 character description for a place's listing page

    This is what a search result snippet and a link-sharing preview card
    both draw from.

    Prefers real prose over a templated line, in the order a reader
    would trust it: the enrichment pass's own short factual summary
    first (purpose-built for exactly this, see enrich.py), then
    Google's real About text, then Google's AI overview, then the
    review synthesis, then an AI-inferred guess, then your own note,
    whichever is the most specific text this place actually has on
    file. Only once none of those exist does it fall back to a
    templated line built from the type, price, and city, so a freshly
    imported place with no enrichment yet still gets something
    concrete rather than the generic site-wide description.

    Args:
        place (dict): A place row, as returned by search.place_by_slug
        details (dict): That same place run through
            google_details.display_fields, passed in rather than
            recomputed, since every caller already has one

    Returns:
        str: A clipped, single-line description
    """
    for text in (
        place.get("summary"),
        details.get("about"),
        details.get("generative_summary"),
        details.get("review_summary"),
        details.get("ai_guess"),
        place.get("note"),
    ):
        text = (text or "").strip()
        if text:
            return _clip(text)

    name = place.get("name") or "This place"
    type_label = (details.get("type_label") or "").strip()
    address = short_address(place.get("address")) if place.get("address") else None
    price_word = _PRICE_LEVEL_WORDS.get(place.get("price_level"))

    bits = []
    if type_label:
        bits.append(f"a {price_word} {type_label.lower()}" if price_word
                     else f"a {type_label.lower()}")
    if address:
        bits.append(f"at {address}")

    if bits:
        return _clip(f"{name} is {' '.join(bits)}, saved on Treks and the City.")

    return _clip(f"{name}, saved on Treks and the City -- search and filter "
                 f"your own saved places the way Google Maps can't.")


def place_structured_data(place, details, canonical_url):
    """
    Builds the schema.org JSON-LD block for a place's listing page

    Typed as the generic Place rather than LocalBusiness on purpose, since
    plenty of what this app saves (a park, a sledding hill, a viewpoint)
    is not a business at all, and Google's own structured-data
    guidelines treat LocalBusiness markup on a non-business as misuse.
    Place carries everything below just as well without asserting
    something that is not true. Every field is left out entirely rather
    than sent empty when the place does not actually have it, because
    Google penalizes fabricated structured data harder than sparse structured
    data.

    Args:
        place (dict): A place row, as returned by search.place_by_slug
        details (dict): That place run through
            google_details.display_fields
        canonical_url (str): The listing page's own absolute URL

    Returns:
        dict: A JSON-LD document, ready for |tojson in the template
    """
    data = {
        "@context": "https://schema.org",
        "@type": "Place",
        "name": place.get("name"),
        "url": canonical_url,
    }

    description = place_meta_description(place, details)
    if description:
        data["description"] = description

    if place.get("address"):
        data["address"] = {
            "@type": "PostalAddress",
            "streetAddress": short_address(place["address"]),
        }

    # Only a trusted pin, the same bar the listing page's own little
    # map uses (see place.trusted in search.place_by_slug), since a
    # coordinate the lookup only guessed at is worse than no geo claim
    if place.get("trusted") and place.get("lat") is not None:
        data["geo"] = {
            "@type": "GeoCoordinates",
            "latitude": place["lat"],
            "longitude": place["lng"],
        }

    if details.get("phone"):
        data["telephone"] = details["phone"]

    if details.get("website_url"):
        data["sameAs"] = details["website_url"]

    if place.get("rating") is not None and place.get("rating_count"):
        data["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": place["rating"],
            "reviewCount": place["rating_count"],
        }

    return data


def website_structured_data(home_url):
    """
    Builds the schema.org WebSite + SearchAction block for the home

    screen.

    This is the block that makes a search engine understand the search
    box is a real, working way to query the site. The ?q= on the home
    route genuinely is the search, not a hopeful guess at the URL shape
    (see main.index / render_map's own query parsing).

    Args:
        home_url (str): The home screen's own absolute URL, no query

    Returns:
        dict: A JSON-LD document, ready for |tojson in the template
    """
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "Treks and the City",
        "url": home_url,
        "potentialAction": {
            "@type": "SearchAction",
            "target": f"{home_url}?q={{search_term_string}}",
            "query-input": "required name=search_term_string",
        },
    }


def _join_names(names):
    """
    Joins a list of display names into one readable phrase

    Args:
        names (list): Display-name strings, already in the order to show

    Returns:
        str: "A", "A and B", or "A, B, and C"
    """
    names = [n for n in names if n]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def search_page_seo(conn, list_slugs, tag_slugs, result_count):
    """
    Builds the <title> and meta description for the home/search screen

    This covers the screen whether it is filtered or not.

    Only list and tag chips drive this. A free-text query (?q=) is
    left out on purpose, the same way it is left out of the canonical
    URL (see canonical_url() in app.py): the query box is a search
    field with effectively infinite input, and indexing a distinct page
    per phrase typed into it is exactly the "internal search results"
    pattern Google's own guidance asks sites not to promote. A list or
    tag chip is a bounded, curated facet instead, since there are only
    ever as many of them as you have lists and tags, so those are worth a
    title and description of their own.

    Args:
        conn (sqlite3.Connection): Open database connection
        list_slugs (list): Selected list slugs, already lowercased
        tag_slugs (list): Selected tag slugs, already lowercased
        result_count (int): How many places this combination matches,
            before any near-me/viewport/pagination narrowing

    Returns:
        tuple: (title, description)
    """
    facets = []

    if list_slugs:
        rows = conn.execute(
            "SELECT name FROM lists WHERE slug IN ({}) AND archived = 0 "
            "ORDER BY name COLLATE NOCASE".format(
                ",".join("?" * len(list_slugs))
            ),
            list_slugs,
        ).fetchall()
        facets.append(_join_names([r["name"] for r in rows]))

    if tag_slugs:
        rows = conn.execute(
            "SELECT name FROM tags WHERE slug IN ({}) "
            "ORDER BY name COLLATE NOCASE".format(
                ",".join("?" * len(tag_slugs))
            ),
            tag_slugs,
        ).fetchall()
        facets.append(_join_names([r["name"] for r in rows]))

    subject = _join_names([f for f in facets if f])

    if not subject:
        return HOME_TITLE, DEFAULT_DESCRIPTION

    title = f"{subject} · Treks and the City"
    noun = "place" if result_count == 1 else "places"
    description = _clip(
        f"{result_count} saved {noun} on {subject} -- search and filter "
        f"them by price, vibe, and type on Treks and the City."
    )
    return title, description


def sitemap_rows(conn):
    """
    Returns every URL worth telling a search engine about, with its sitemap data

    Each row carries the data an XML sitemap entry needs.

    Two kinds of row. Every place still on the map gets its own
    permalink, the one truly unique, evergreen page this app has.
    Every list you are still paying attention to (not archived, see
    lists.archived) gets its own filtered view too, since a curated
    list ("NYC Sledding", "Weird Museums") is real, distinct content in
    its own right, not just a UI toggle (see search_page_seo above for
    why a free-text query does not get the same treatment).

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts with kind ("place" or "list"), slug, and lastmod
            (a "YYYY-MM-DD" string, or None)
    """
    rows = []

    for place in conn.execute(
        "SELECT slug, updated_at FROM places "
        " WHERE excluded = 0 AND slug IS NOT NULL AND slug != '' "
        " ORDER BY slug"
    ).fetchall():
        rows.append({
            "kind": "place",
            "slug": place["slug"],
            "lastmod": (place["updated_at"] or "")[:10] or None,
        })

    for lst in conn.execute(
        "SELECT slug, created_at FROM lists "
        " WHERE archived = 0 AND slug IS NOT NULL AND slug != '' "
        " ORDER BY slug"
    ).fetchall():
        rows.append({
            "kind": "list",
            "slug": lst["slug"],
            "lastmod": (lst["created_at"] or "")[:10] or None,
        })

    return rows
