# ========================================================================
#   About This File
# ========================================================================

"""
Routes for the main app surface.

Covers the search screen, the list browser, the import screen, and the
small JSON endpoints the front end calls. Blueprint stays thin, with the
real work living in the services package.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from pathlib      import Path
from urllib.parse import urlparse

# Third party
from flask import (Blueprint, abort, current_app, jsonify, redirect,
                   render_template, request, Response, url_for)

# Local
from services                import importers, near_search, search, seo, tags
from services.auth           import admin_required, is_logged_in
from services.db             import get_db
from services.google_details import display_fields
from services.security       import csrf



# ========================================================================
#   Global Variables
# ========================================================================

main_bp = Blueprint("main", __name__)

# Error text per near-search failure reason
_NEAR_ERROR_MESSAGES = {
    "too_short":    "Type a bit more before searching.",
    "too_long":     "That's too long to search.",
    "no_key":       "Searching an address isn't set up yet.",
    "rate_limited": "Too many searches right now. Try again in a moment.",
    "not_found":    "Couldn't find that. Try a fuller address.",
    "error":        "Couldn't find that. Try a fuller address.",
}



# ========================================================================
#   URL Hygiene
# ========================================================================

def lowercase_slug_redirect() -> Response | None:
    """
    Redirects to the same URL with its slug params forced lowercase

    Args:
        None

    Returns:
        Response | None: The redirect, or None when the URL is already lowercase
    """

    args    = request.args.to_dict(flat=False)
    changed = False

    for key in ("list", "tag", "source"):
        if key in args:
            lowered = [v.lower() for v in args[key]]
            if lowered != args[key]:
                args[key] = lowered
                changed   = True

    if changed:
        return redirect(url_for(request.endpoint, **args))

    return None


def slug_params(key: str) -> list:
    """
    Reads a repeatable slug query parameter, lowercased and de-blanked

    Args:
        key (str): The parameter name, e.g. "list"

    Returns:
        list: The cleaned values, possibly empty
    """

    return [v.lower() for v in request.args.getlist(key) if v.strip()]



# ========================================================================
#   Place Detail Helpers
# ========================================================================

def _is_search_path(path: str) -> bool:
    """
    Reports whether a path is one of the card-listing or search routes

    Args:
        path (str): The path portion of a URL

    Returns:
        bool: Whether the path is a search / card-listing route
    """

    if path == url_for("main.index"):
        return True
    return path.startswith("/list/") or path.startswith("/tag/")


def _place_detail_back_link() -> dict:
    """
    Builds where the small "back" link under a listing page's H1 points

    Args:
        None

    Returns:
        dict: {"url": str, "label": str} for the template
    """

    ref       = request.referrer or ""
    parsed    = urlparse(ref)
    same_site = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
    if ref and same_site and _is_search_path(parsed.path):
        return {"url": ref, "label": "search results"}
    return {"url": url_for("main.index"), "label": "home"}



# ========================================================================
#   Routes
# ========================================================================

@main_bp.route("/")
def index() -> str:
    """
    Renders the home screen, which is the filtered map

    Args:
        None

    Returns:
        str: Rendered HTML for the map screen
    """

    from blueprints.main.map_routes import render_map

    return render_map()


@main_bp.route("/near/")
def resolve_near() -> Response:
    """
    Resolves a typed address or listing name, then re-centers the map there

    Args:
        None

    Returns:
        Response: Redirect to the home screen, carrying every other current filter plus the resolved near point (or the original search and an error, when nothing resolved)
    """

    args   = request.args.to_dict(flat=False)
    near_q = (request.args.get("near_q") or "").strip()

    for key in ("near_q", "near", "near_label", "near_error", "viewport", "view"):
        args.pop(key, None)

    if not near_q:
        return redirect(url_for("main.index", **args))

    result = near_search.resolve_near_query(
        get_db(), near_q, current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    if result.get("status") == "ok":
        args["near"]       = f"{result['lat']:.6f},{result['lng']:.6f}"
        args["near_label"] = result["label"]
    else:
        args["near_q"]     = near_q
        args["near_error"] = _NEAR_ERROR_MESSAGES.get(
            result.get("status"), _NEAR_ERROR_MESSAGES["error"]
        )

    return redirect(url_for("main.index", **args))


@main_bp.route("/list/<list_path>/")
@main_bp.route("/tag/<tag_path>/")
@main_bp.route("/list/<list_path>/tag/<tag_path>/")
def legacy_filter_paths(list_path: str | None = None, tag_path: str | None = None) -> Response:
    """
    Redirects the retired path-segment filter URLs to their query form

    Args:
        list_path (str | None): Comma-joined list slugs, or None
        tag_path (str | None): Comma-joined tag slugs, or None

    Returns:
        Response: Redirect to the query-parameter form
    """

    args = request.args.to_dict(flat=False)

    if list_path:
        args["list"] = [v.lower() for v in list_path.split(",") if v]
    if tag_path:
        args["tag"] = [v.lower() for v in tag_path.split(",") if v]

    return redirect(url_for("main.index", **args), 301)


@main_bp.route("/listing/<slug>/")
def place_detail(slug: str) -> str:
    """
    Renders a single place's own permanent page, reached by its keyword slug

    Args:
        slug (str): The place's keyword slug

    Returns:
        str: Rendered HTML, or a real 404 when the slug is stale. See app.py's register_error_pages for why this is a true 404 rather than a redirect to search
    """

    conn  = get_db()
    place = search.place_by_slug(conn, slug)

    if not place:
        abort(404)

    details   = display_fields(place)
    canonical = url_for("main.place_detail", slug=slug, _external=True,
                         _scheme="http" if current_app.debug else "https")

    return render_template(
        "main/place.html", place=place, back=_place_detail_back_link(),
        seo_description = seo.place_meta_description(place, details),
        place_json_ld   = seo.place_structured_data(place, details, canonical),
    )


@main_bp.route("/place/<slug>/")
def legacy_place_path(slug: str) -> Response:
    """
    Redirects the retired /place/ permalinks to their /listing/ form

    Args:
        slug (str): The place's keyword slug

    Returns:
        Response: Permanent redirect to the /listing/ URL
    """

    return redirect(url_for("main.place_detail", slug=slug), 301)


@main_bp.route("/import/", methods=["GET", "POST"])
@admin_required
def import_screen() -> str:
    """
    Shows the import screen and runs an import when the form is posted

    Args:
        None

    Returns:
        str: Rendered HTML for the import screen
    """

    conn       = get_db()
    import_dir = Path(current_app.config["IMPORT_DIR"])
    import_dir.mkdir(parents=True, exist_ok=True)

    results = None
    if request.method == "POST":
        results = importers.import_directory(conn, import_dir)

    patterns = ("*.csv", "*.json", "*.geojson", "*.kml", "*.kmz")
    waiting  = sorted(p.name for pattern in patterns for p in import_dir.glob(pattern))

    return render_template(
        "main/import.html",
        import_dir = str(import_dir),
        waiting    = waiting,
        results    = results,
        lists      = search.all_lists(conn),
        stats      = search.library_stats(conn),
    )


@main_bp.route("/places/<int:place_id>/visit/", methods=["POST"])
@admin_required
def log_visit(place_id: int) -> Response:
    """
    Records a visit to a place, which feeds the passport and the never-visited filter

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

    tags.apply_tag(conn, place_id, "visited")

    return redirect(request.referrer or url_for("main.index"))


@main_bp.route("/capture/", methods=["GET", "POST"])
@csrf.exempt
def capture() -> str | Response:
    """
    Receives a link shared into the app from a phone share sheet

    Args:
        None

    Returns:
        str | Response: Rendered confirmation screen, or a redirect to login
    """

    payload      = request.form if request.method == "POST" else request.args
    shared_url   = (payload.get("url") or "").strip()
    shared_text  = (payload.get("text") or "").strip()
    shared_title = (payload.get("title") or "").strip()

    # Android may put the link in text, not url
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
            name = shared_title or "Untitled capture",
            note = shared_text or shared_url,
        )

        # Media source, not a Google Maps link
        record["media_url"]  = shared_url
        record["media_kind"] = importers.classify_media_url(shared_url)

        list_id = importers.upsert_list(conn, "Inbox", "saved_list", "share sheet")
        importers.write_records(conn, [record], list_id)
        saved = record

    return render_template("main/capture.html", saved=saved,
                           shared_url=shared_url)


@main_bp.route("/sitemap.xml")
def sitemap() -> Response:
    """
    Lists every URL worth telling a search engine about

    Args:
        None

    Returns:
        Response: The sitemap, as application/xml
    """

    conn   = get_db()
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

    urls.insert(0, {
        "loc": url_for("main.index", _external=True, _scheme=scheme),
        "lastmod": None, "changefreq": "daily", "priority": "1.0",
    })

    xml = render_template("main/sitemap.xml", urls=urls)
    return current_app.response_class(xml, mimetype="application/xml")


@main_bp.route("/api/stats/")
def api_stats() -> Response:
    """
    Returns headline library counts as JSON

    Args:
        None

    Returns:
        Response: JSON stats payload
    """

    return jsonify(search.library_stats(get_db()))