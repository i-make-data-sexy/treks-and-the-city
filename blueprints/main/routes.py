"""
Routes for the main app surface.

Covers the search screen, the list browser, the import screen, and the
small JSON endpoints the front end calls. Blueprint stays thin, with the
real work living in the services package.
"""

from pathlib import Path
from urllib.parse import urlparse

from flask import (Blueprint, abort, current_app, jsonify, redirect,
                   render_template, request, url_for)

from services import importers, search, seo, tags
from services.auth import admin_required, is_logged_in
from services.db import get_db
from services.google_details import display_fields
from services.security import csrf

main_bp = Blueprint("main", __name__, template_folder="templates")


# ========================================================================
#   URL hygiene
# ========================================================================

def lowercase_slug_redirect():
    """
    Redirects to the same URL with its slug params forced lowercase

    Filtered views are dynamic query-string URLs, and slugs are stored
    lowercase, so ?list=NYC-Sledding would silently match nothing. One
    canonical lowercase form means a hand-typed or pasted URL with the
    wrong case still lands on the right results.

    Args:
        None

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
    Reads a repeatable slug query parameter, lowercased and de-blanked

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
    Renders the home screen, which is the filtered map

    The app used to open on a list of result cards with the map as a
    second screen you switched to. Judging whether a place is worth the
    trip is a question about where it is, so the map is the app now and
    the cards sit beneath it. This route is the home URL and the
    implementation lives with the rest of the map screen's code in
    tagging.py (see render_map() there). /map/ redirects here.

    Args:
        None

    Returns:
        str: Rendered HTML for the map screen
    """
    # Deferred, the same way tagging.py reaches back into this module, so
    # the two never import each other at module load
    from blueprints.main.tagging import render_map

    return render_map()


@main_bp.route("/list/<list_path>/")
@main_bp.route("/tag/<tag_path>/")
@main_bp.route("/list/<list_path>/tag/<tag_path>/")
def legacy_filter_paths(list_path=None, tag_path=None):
    """
    Redirects the retired path-segment filter URLs to their query form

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
    Reports whether a path is one of the card-listing or search routes

    The plain search screen is main.index ("/"), and its filtered forms
    live under /list/... and /tag/... (see index()'s extra routes). This
    is the same check tagging.py makes for its own back link, kept as a
    small local copy rather than a cross-blueprint import, since the two blueprints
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
    Builds where the small "back" link under a listing page's H1 points

    Returns you to the search you came from, filters and all, when that
    is the referrer, which is the common case, since most listing pages are
    reached by tapping a result. Otherwise it falls back to the home
    search screen, since a bookmarked or shared listing link has no real
    "back" of its own to offer.

    Args:
        None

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
    Renders a single place's own permanent page, reached by its keyword slug

    This is the real listing link, something you can bookmark or share
    that always points at exactly one place, unlike a search filtered down
    to one result by a query string. Lives at /listing/ to match the
    vocabulary the app already uses: lists hold listings.

    Args:
        slug (str): The place's keyword slug

    Returns:
        str: Rendered HTML, or a real 404 when the slug is stale.
            See app.py's register_error_pages for why this is a true
            404 rather than a redirect to search
    """
    conn = get_db()
    place = search.place_by_slug(conn, slug)

    if not place:
        abort(404)

    details = display_fields(place)
    canonical = url_for("main.place_detail", slug=slug, _external=True,
                         _scheme="http" if current_app.debug else "https")

    return render_template(
        "main/place.html", place=place, back=_place_detail_back_link(),
        seo_description=seo.place_meta_description(place, details),
        place_json_ld=seo.place_structured_data(place, details, canonical),
    )


@main_bp.route("/place/<slug>/")
def legacy_place_path(slug):
    """
    Redirects the retired /place/ permalinks to their /listing/ form

    These were permalinks, so anything bookmarked or shared under the
    old segment keeps working.

    Args:
        slug (str): The place's keyword slug

    Returns:
        Response: Permanent redirect to the /listing/ URL
    """
    return redirect(url_for("main.place_detail", slug=slug), 301)


@main_bp.route("/import/", methods=["GET", "POST"])
@admin_required
def import_screen():
    """
    Shows the import screen and runs an import when the form is posted

    The one route outside the tagging blueprint that the Manage menu
    links to, so it carries its own @admin_required rather than relying
    on tagging_bp's before_request gate. Admin-only, same as everything
    else under Manage. A chat-only session never reaches it.

    Args:
        None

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
@admin_required
def log_visit(place_id):
    """
    Records a visit to a place, which feeds the passport and the never-visited filter

    Writes data, so it's gated the same as every other edit in the app
    (the pencil, the trash icon, everything under Manage) even though
    this route lives on main_bp rather than the tagging blueprint, which
    gates its own routes wholesale via before_request. Without this, the
    map and search screens being public meant anyone with the URL could
    POST here directly, no login needed. Admin-only, so a chat-only
    session hitting this directly gets sent to Chat instead.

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

    # The logged visit and the manual "visited" tag are supposed to read
    # as the same signal (see mapview.visited_check), and applying the tag
    # here too is what makes a place logged through this button pick up
    # a "visited" chip in the facet row immediately, the same as a place
    # someone tagged visited by hand. Without this, the two signals only
    # agreed for filtering, never for what the page actually shows.
    tags.apply_tag(conn, place_id, "visited")

    return redirect(request.referrer or url_for("main.index"))


@main_bp.route("/capture/", methods=["GET", "POST"])
@csrf.exempt
def capture():
    """
    Receives a link shared into the app from a phone share sheet

    On Android the installed PWA registers as a share target, so a reel
    or video can be sent here directly. On iPhone there is no share
    target API, so an iOS Shortcut posts the same fields to this route.
    Either way the link lands in an Inbox list for you to name later.

    A signed-out visit, whether a stranger who finds this URL or a
    share arriving on a device that isn't signed in yet, is sent to
    login rather than saved. The three shared fields ride along on the
    next= URL's own query string (capture() reads them back off
    request.args on the GET that follows a successful login), so
    signing in finishes the very share that triggered it instead of
    losing it.

    Exempt from CSRF: the share sheet or the iOS Shortcut posts
    straight to this URL with only the three fields the manifest
    declares (static/manifest.webmanifest), so there is no form of this
    app's own to carry a hidden token on in the first place. The login
    gate above is what keeps this route from being an open write.

    Args:
        None

    Returns:
        str: Rendered confirmation screen, or a redirect to login
    """
    payload = request.form if request.method == "POST" else request.args
    shared_url = (payload.get("url") or "").strip()
    shared_text = (payload.get("text") or "").strip()
    shared_title = (payload.get("title") or "").strip()

    # Android often puts the link inside the text field rather than url
    if not shared_url and shared_text:
        found = importers.URL_RE.search(shared_text)
        if found:
            shared_url = found.group(0)

    if not is_logged_in():
        next_target = url_for(
            "main.capture", title=shared_title, text=shared_text, url=shared_url
        )
        return redirect(url_for("auth.login", next=next_target))

    conn = get_db()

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
#   Search engines
# ========================================================================

@main_bp.route("/sitemap.xml")
def sitemap():
    """
    Lists every URL worth telling a search engine about

    That is every place still on the map, plus a filtered view per list
    you're still paying attention to. See services.seo.sitemap_rows for
    exactly what counts and why.

    Served at its own path rather than the site root, matching how the
    other Annielytics tool apps under /tools/ already do this (see
    AI Timeline's and ML Model Picker's own sitemap.xml). A sitemap
    does not have to live at the domain root the way robots.txt does,
    only be discoverable, which a Sitemap: line in the domain's own
    root robots.txt handles.

    Args:
        None

    Returns:
        Response: The sitemap, as application/xml
    """
    conn = get_db()
    scheme = "http" if current_app.debug else "https"

    urls = []
    for row in seo.sitemap_rows(conn):
        if row["kind"] == "place":
            loc = url_for("main.place_detail", slug=row["slug"],
                          _external=True, _scheme=scheme)
            priority, changefreq = "0.6", "monthly"
        else:
            loc = url_for("main.index", list=row["slug"],
                          _external=True, _scheme=scheme)
            priority, changefreq = "0.8", "weekly"

        urls.append({"loc": loc, "lastmod": row["lastmod"],
                     "changefreq": changefreq, "priority": priority})

    # The home screen itself, highest priority, daily. The collection
    # underneath it changes as often as anything gets saved, tagged, or
    # removed
    urls.insert(0, {
        "loc": url_for("main.index", _external=True, _scheme=scheme),
        "lastmod": None, "changefreq": "daily", "priority": "1.0",
    })

    xml = render_template("main/sitemap.xml", urls=urls)
    return current_app.response_class(xml, mimetype="application/xml")


# ========================================================================
#   JSON endpoints
# ========================================================================

@main_bp.route("/api/stats/")
def api_stats():
    """
    Returns headline library counts as JSON

    Args:
        None

    Returns:
        Response: JSON stats payload
    """
    return jsonify(search.library_stats(get_db()))
