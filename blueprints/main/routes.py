"""
Routes for the main app surface.

Covers the search screen, the list browser, the import screen, and the
small JSON endpoints the front end calls. Blueprint stays thin, with the
real work living in the services package.
"""

from pathlib import Path
from urllib.parse import urlparse

from flask import (Blueprint, current_app, jsonify, redirect, render_template,
                   request, url_for)

from services import importers, search, tags
from services.db import get_db

main_bp = Blueprint("main", __name__, template_folder="templates")


# ========================================================================
#   URL hygiene
# ========================================================================

def lowercase_slug_redirect():
    """
    Redirects to the same URL with its slug params forced lowercase.

    Filtered views are dynamic query-string URLs, and slugs are stored
    lowercase, so ?list=NYC-Sledding would silently match nothing. One
    canonical lowercase form means a hand-typed or pasted URL with the
    wrong case still lands on the right results.

    Returns:
        Response: The redirect, or None when the URL is already lowercase
    """
    args = request.args.to_dict(flat=False)
    changed = False

    for key in ("list", "tag", "source"):
        if key in args:
            lowered = [v.lower() for v in args[key]]
            if lowered != args[key]:
                args[key] = lowered
                changed = True

    if changed:
        return redirect(url_for(request.endpoint, **args))

    return None


def slug_params(key):
    """
    Reads a repeatable slug query parameter, lowercased and de-blanked.

    Args:
        key (str): The parameter name, e.g. "list"

    Returns:
        list: The cleaned values, possibly empty
    """
    return [v.lower() for v in request.args.getlist(key) if v.strip()]


# ========================================================================
#   Screens
# ========================================================================

@main_bp.route("/")
def index():
    """
    Renders the search screen with the current filter state applied.

    Every filter, list and tag included, is a query parameter
    (?list=a&list=b&tag=c). Only a place's own listing page is a
    permalink; a filtered search is a dynamic URL you can rebuild.

    Returns:
        str: Rendered HTML for the search screen
    """
    canonical = lowercase_slug_redirect()
    if canonical:
        return canonical

    conn = get_db()

    query = (request.args.get("q") or "").strip()
    selected_lists = slug_params("list")
    selected_tags = slug_params("tag")
    selected_sources = slug_params("source")
    has_media = request.args.get("media") == "1"
    unvisited = request.args.get("unvisited") == "1"
    min_lists = 3 if request.args.get("hits") == "1" else 1
    near_me = request.args.get("near") == "1"

    origin = None
    if near_me:
        try:
            origin = (float(request.args.get("lat")), float(request.args.get("lng")))
        except (TypeError, ValueError):
            origin = (current_app.config["HOME_LAT"], current_app.config["HOME_LNG"])

    # Google's own $ tier slider, 1 ($) through 4 ($$$$). Not part of the
    # natural-language query parser -- it's a control on the page, not
    # something you'd type. An empty or out-of-range value leaves the
    # bound unset, which is what tells search_places() to leave that side
    # of the filter alone.
    def parsed_price_bound(name):
        raw = request.args.get(name)
        if raw and raw.isdigit() and 1 <= int(raw) <= 4:
            return int(raw)
        return None

    price_min = parsed_price_bound("price_min")
    price_max = parsed_price_bound("price_max")
    include_free = request.args.get("include_free") == "1"

    filters = search.parse_query(
        query,
        anthropic_key=current_app.config["ANTHROPIC_API_KEY"],
        model=current_app.config["ANTHROPIC_MODEL"],
    ) if query else {}

    # A copy, not filters itself. The template's own filters.price_max
    # check relies on filters being the plain {} parse_query() returns
    # when there's no query text -- adding keys straight onto that dict
    # makes it truthy even with no query, which let a stale "filters and
    # filters.price_max is not none" check reach a |int filter it was
    # never meant to see and 500 the whole page.
    search_filters = dict(filters)
    search_filters["price_level_min"] = price_min
    search_filters["price_level_max"] = price_max
    search_filters["include_free"] = include_free

    results = search.search_places(
        conn,
        filters=search_filters,
        list_slugs=selected_lists or None,
        has_media=has_media,
        unvisited_only=unvisited,
        min_lists=min_lists,
        origin=origin,
        tag_slugs=selected_tags or None,
        source_kinds=selected_sources or None,
    )

    return render_template(
        "main/index.html",
        query=query,
        filters=filters,
        results=results,
        lists=search.all_lists(conn),
        stats=search.library_stats(conn),
        selected_lists=selected_lists,
        selected_tags=selected_tags,
        selected_sources=selected_sources,
        tag_groups=tags.grouped_tags(conn),
        has_media=has_media,
        unvisited=unvisited,
        hits_only=min_lists > 1,
        near_me=near_me,
        price_min=price_min,
        price_max=price_max,
        include_free=include_free,
    )


@main_bp.route("/list/<list_path>/")
@main_bp.route("/tag/<tag_path>/")
@main_bp.route("/list/<list_path>/tag/<tag_path>/")
def legacy_filter_paths(list_path=None, tag_path=None):
    """
    Redirects the retired path-segment filter URLs to their query form.

    List and tag filters briefly lived as path segments
    (/list/nyc-sledding/tag/free/). Only listing pages are permalinks
    now, so any bookmarked path-form URL lands on the equivalent
    ?list=&tag= search instead of a 404.

    Args:
        list_path (str): Comma-joined list slugs, or None
        tag_path (str): Comma-joined tag slugs, or None

    Returns:
        Response: Redirect to the query-parameter form
    """
    args = request.args.to_dict(flat=False)

    if list_path:
        args["list"] = [v.lower() for v in list_path.split(",") if v]
    if tag_path:
        args["tag"] = [v.lower() for v in tag_path.split(",") if v]

    return redirect(url_for("main.index", **args), 301)


def _is_search_path(path):
    """
    True when a path is one of the card-listing / search routes.

    The plain search screen is main.index ("/"), and its filtered forms
    live under /list/... and /tag/... (see index()'s extra routes). Same
    check tagging.py makes for its own back link -- kept as a small local
    copy rather than a cross-blueprint import, since the two blueprints
    otherwise have no reason to know about each other.

    Args:
        path (str): The path portion of a URL

    Returns:
        bool: Whether the path is a search / card-listing route
    """
    if path == url_for("main.index"):
        return True
    return path.startswith("/list/") or path.startswith("/tag/")


def _place_detail_back_link():
    """
    Where the small "back" link under a listing page's H1 points.

    Returns you to the search you came from, filters and all, when that
    is the referrer -- the common case, since most listing pages are
    reached by tapping a result. Otherwise it falls back to the home
    search screen, since a bookmarked or shared listing link has no real
    "back" of its own to offer.

    Returns:
        dict: {"url": str, "label": str} for the template
    """
    ref = request.referrer or ""
    parsed = urlparse(ref)
    same_site = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
    if ref and same_site and _is_search_path(parsed.path):
        return {"url": ref, "label": "search results"}
    return {"url": url_for("main.index"), "label": "home"}


@main_bp.route("/listing/<slug>/")
def place_detail(slug):
    """
    A single place's own permanent page, reached by its keyword slug.

    This is the real listing link -- something you can bookmark or share
    that always points at exactly one place, unlike a search filtered down
    to one result by a query string. Lives at /listing/ to match the
    vocabulary the app already uses: lists hold listings.

    Args:
        slug (str): The place's keyword slug

    Returns:
        str: Rendered HTML, or a redirect to search when the slug is stale
    """
    conn = get_db()
    place = search.place_by_slug(conn, slug)

    if not place:
        return redirect(url_for("main.index"))

    return render_template(
        "main/place.html", place=place, back=_place_detail_back_link()
    )


@main_bp.route("/place/<slug>/")
def legacy_place_path(slug):
    """
    Redirects the retired /place/ permalinks to their /listing/ form.

    These were permalinks, so anything bookmarked or shared under the
    old segment keeps working.

    Args:
        slug (str): The place's keyword slug

    Returns:
        Response: Permanent redirect to the /listing/ URL
    """
    return redirect(url_for("main.place_detail", slug=slug), 301)


@main_bp.route("/import/", methods=["GET", "POST"])
def import_screen():
    """
    Shows the import screen and runs an import when the form is posted.

    Returns:
        str: Rendered HTML for the import screen
    """
    conn = get_db()
    import_dir = Path(current_app.config["IMPORT_DIR"])
    import_dir.mkdir(parents=True, exist_ok=True)

    results = None
    if request.method == "POST":
        results = importers.import_directory(conn, import_dir)

    patterns = ("*.csv", "*.json", "*.geojson", "*.kml", "*.kmz")
    waiting = sorted(p.name for pattern in patterns for p in import_dir.glob(pattern))

    return render_template(
        "main/import.html",
        import_dir=str(import_dir),
        waiting=waiting,
        results=results,
        lists=search.all_lists(conn),
        stats=search.library_stats(conn),
    )


# ========================================================================
#   Actions
# ========================================================================

@main_bp.route("/places/<int:place_id>/visit/", methods=["POST"])
def log_visit(place_id):
    """
    Records a visit to a place, which feeds the passport and the
    never-visited filter.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where the request came from
    """
    conn = get_db()
    conn.execute(
        "INSERT INTO visits (place_id, visited_on, note) "
        "VALUES (?, date('now'), ?)",
        (place_id, (request.form.get("note") or "").strip() or None),
    )
    conn.commit()

    return redirect(request.referrer or url_for("main.index"))


@main_bp.route("/capture/", methods=["GET", "POST"])
def capture():
    """
    Receives a link shared into the app from a phone share sheet.

    On Android the installed PWA registers as a share target, so a reel
    or video can be sent here directly. On iPhone there is no share
    target API, so an iOS Shortcut posts the same fields to this route.
    Either way the link lands in an Inbox list for you to name later.

    Returns:
        str: Rendered confirmation screen
    """
    conn = get_db()

    payload = request.form if request.method == "POST" else request.args
    shared_url = (payload.get("url") or "").strip()
    shared_text = (payload.get("text") or "").strip()
    shared_title = (payload.get("title") or "").strip()

    # Android often puts the link inside the text field rather than url
    if not shared_url and shared_text:
        found = importers.URL_RE.search(shared_text)
        if found:
            shared_url = found.group(0)

    saved = None
    if shared_url:
        record = importers.build_record(
            name=shared_title or "Untitled capture",
            note=shared_text or shared_url,
        )

        # The shared link is the media source, not a Google Maps link
        record["media_url"] = shared_url
        record["media_kind"] = importers.classify_media_url(shared_url)

        list_id = importers.upsert_list(conn, "Inbox", "saved_list", "share sheet")
        importers.write_records(conn, [record], list_id)
        saved = record

    return render_template("main/capture.html", saved=saved,
                           shared_url=shared_url)


# ========================================================================
#   JSON endpoints
# ========================================================================

@main_bp.route("/api/stats/")
def api_stats():
    """
    Returns headline library counts as JSON.

    Returns:
        Response: JSON stats payload
    """
    return jsonify(search.library_stats(get_db()))


@main_bp.route("/api/parse/")
def api_parse():
    """
    Exposes the query parser so you can see how a search was interpreted.

    Returns:
        Response: JSON filter payload
    """
    query = (request.args.get("q") or "").strip()
    return jsonify(
        search.parse_query(
            query,
            anthropic_key=current_app.config["ANTHROPIC_API_KEY"],
            model=current_app.config["ANTHROPIC_MODEL"],
        )
    )
