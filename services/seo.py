# ========================================================================
#   About This File
# ========================================================================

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



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import sqlite3

# Third party
from flask import Flask, request, url_for



# ========================================================================
#   Global Variables
# ========================================================================

_PRICE_LEVEL_WORDS  = {0: "free", 1: "budget-friendly", 2: "mid-range",
                        3: "upscale", 4: "high-end"}

DEFAULT_DESCRIPTION = (
    "Search and filter your saved Google Maps places by price, vibe, and "
    "type. Treks and the City finds the museums, restaurants, and hidden "
    "spots a plain Google Maps search can't answer."
)

HOME_TITLE = "Treks and the City - The hottest spots to visit in NYC"



# ========================================================================
#   Place Descriptions
# ========================================================================

def short_address(value: str | None) -> str | None:
    """
    Drops the trailing country from a display address

    Args:
        value (str | None): A formatted address, or None

    Returns:
        str | None: The address without its trailing ", USA" / ", United States", or the value untouched when empty
    """

    if not value:
        return value
    return re.sub(r",\s*(?:USA|United States)\s*$", "", value.strip())


def _clip(text: str, limit: int = 157) -> str:
    """
    Trims text to a search-snippet-friendly length at a clean word boundary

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


def place_meta_description(place: dict, details: dict) -> str:
    """
    Builds a one-line, ~155 character description for a place's listing page

    Args:
        place (dict): A place row, as returned by search.place_by_slug
        details (dict): That same place run through google_details.display_fields, passed in rather than recomputed, since every caller already has one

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

    name       = place.get("name") or "This place"
    type_label = (details.get("type_label") or "").strip()
    address    = short_address(place.get("address")) if place.get("address") else None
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



# ========================================================================
#   Structured Data
# ========================================================================

def place_structured_data(place: dict, details: dict, canonical_url: str) -> dict:
    """
    Builds the schema.org JSON-LD block for a place's listing page

    Args:
        place (dict): A place row, as returned by search.place_by_slug
        details (dict): That place run through google_details.display_fields
        canonical_url (str): The listing page's own absolute URL

    Returns:
        dict: A JSON-LD document, ready for |tojson in the template
    """

    data = {
        "@context": "https://schema.org",
        "@type":    "Place",
        "name":     place.get("name"),
        "url":      canonical_url,
    }

    description = place_meta_description(place, details)
    if description:
        data["description"] = description

    if place.get("address"):
        data["address"] = {
            "@type":         "PostalAddress",
            "streetAddress": short_address(place["address"]),
        }

    if place.get("trusted") and place.get("lat") is not None:
        data["geo"] = {
            "@type":     "GeoCoordinates",
            "latitude":  place["lat"],
            "longitude": place["lng"],
        }

    if details.get("phone"):
        data["telephone"] = details["phone"]

    if details.get("website_url"):
        data["sameAs"] = details["website_url"]

    if place.get("rating") is not None and place.get("rating_count"):
        data["aggregateRating"] = {
            "@type":       "AggregateRating",
            "ratingValue": place["rating"],
            "reviewCount": place["rating_count"],
        }

    return data


def website_structured_data(home_url: str) -> dict:
    """
    Builds the schema.org WebSite + SearchAction block for the home

    Args:
        home_url (str): The home screen's own absolute URL, no query

    Returns:
        dict: A JSON-LD document, ready for |tojson in the template
    """

    return {
        "@context":        "https://schema.org",
        "@type":           "WebSite",
        "name":            "Treks and the City",
        "url":             home_url,
        "potentialAction": {
            "@type":       "SearchAction",
            "target":      f"{home_url}?q={{search_term_string}}",
            "query-input": "required name=search_term_string",
        },
    }



# ========================================================================
#   Search Page
# ========================================================================

def _join_names(names: list) -> str:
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


def search_page_seo(
    conn:         sqlite3.Connection,
    list_slugs:   list,
    tag_slugs:    list,
    result_count: int,
) -> tuple:
    """
    Builds the <title> and meta description for the home/search screen

    Args:
        conn (sqlite3.Connection): Open database connection
        list_slugs (list): Selected list slugs, already lowercased
        tag_slugs (list): Selected tag slugs, already lowercased
        result_count (int): How many places this combination matches, before any near-me/viewport/pagination narrowing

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

    title       = f"{subject} · Treks and the City"
    noun        = "place" if result_count == 1 else "places"
    description = _clip(
        f"{result_count} saved {noun} on {subject} -- search and filter "
        f"them by price, vibe, and type on Treks and the City."
    )
    return title, description



# ========================================================================
#   Sitemap
# ========================================================================

def sitemap_rows(conn: sqlite3.Connection) -> list:
    """
    Returns every URL worth telling a search engine about, with its sitemap data

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts with kind ("place" or "list"), slug, and lastmod (a "YYYY-MM-DD" string, or None)
    """

    rows = []

    for place in conn.execute(
        "SELECT slug, updated_at FROM places "
        " WHERE excluded = 0 AND slug IS NOT NULL AND slug != '' "
        " ORDER BY slug"
    ).fetchall():
        rows.append({
            "kind":    "place",
            "slug":    place["slug"],
            "lastmod": (place["updated_at"] or "")[:10] or None,
        })

    for lst in conn.execute(
        "SELECT slug, created_at FROM lists "
        " WHERE archived = 0 AND slug IS NOT NULL AND slug != '' "
        " ORDER BY slug"
    ).fetchall():
        rows.append({
            "kind":    "list",
            "slug":    lst["slug"],
            "lastmod": (lst["created_at"] or "")[:10] or None,
        })

    return rows



# ========================================================================
#   Flask Context Processor
# ========================================================================

def register_seo_helpers(app: Flask) -> None:
    """
    Gives templates the pieces a page needs to describe itself to a crawler

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def seo_helpers() -> dict:
        """
        Exposes canonical_url() and og_image_url() to the templates

        Args:
            None

        Returns:
            dict: The two callables, plus the site name and the fallback description every page can fall back to
        """

        def canonical_url(**query: object) -> str:
            """
            Builds the canonical absolute URL for the current request

            Args:
                **query: Query params to add, e.g. list=[...], tag=[...]. A falsy value (None, "", []) is dropped rather than rendered as an empty param.

            Returns:
                str: The absolute canonical URL
            """

            scheme = "http" if app.debug else "https"

            if not request.endpoint:
                return url_for("main.index", _external=True, _scheme=scheme)
            view_args   = dict(request.view_args or {})
            clean_query = {k: v for k, v in query.items() if v}
            return url_for(request.endpoint, _external=True, _scheme=scheme,
                            **view_args, **clean_query)

        def og_image_url() -> str:
            """
            Returns the image a link-sharing preview falls back to

            Args:
                None

            Returns:
                str: The absolute URL of the fallback image
            """

            scheme = "http" if app.debug else "https"
            return url_for("static", filename="img/social/treks-and-the-city-1200x630.png",
                            _external=True, _scheme=scheme)

        def website_json_ld() -> dict:
            """
            Builds the home screen's own WebSite + SearchAction JSON-LD block

            Args:
                None

            Returns:
                dict: A JSON-LD document, ready for |tojson
            """

            scheme   = "http" if app.debug else "https"
            home_url = url_for("main.index", _external=True, _scheme=scheme)
            return website_structured_data(home_url)

        return {
            "canonical_url":   canonical_url,
            "og_image_url":    og_image_url,
            "og_image_width":  1200,
            "og_image_height": 630,
            "og_image_type":   "image/png",
            "website_json_ld": website_json_ld,
            "site_name":       "Treks and the City",
            "default_meta_description": DEFAULT_DESCRIPTION,
        }