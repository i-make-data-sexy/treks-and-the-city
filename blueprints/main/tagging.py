# ========================================================================
#   About This File
# ========================================================================

"""
Routes for the tagging dashboard.

The tagging pass is bulk data entry, so these screens are built for speed.
Bulk apply handles whole lists in one action, suggestions turn most places
into a confirm rather than a decision, and toggles save over fetch so the
page never reloads mid-pass.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from urllib.parse import quote, urlparse

# Third party
from flask import (Blueprint, current_app, jsonify, redirect, render_template,
                   request, Response, url_for)

# Local
from services import (ai_lookup, closures, link_sweep, lists, mapview, membership,
                      notes, place_maintenance, place_review, resolver, search, seo,
                      suggest, tags)
from services.auth import is_logged_in, require_admin
from services.db   import get_db



# ========================================================================
#   Global Variables
# ========================================================================

tagging_bp         = Blueprint("tagging", __name__)

DEFAULT_LISTS      = []
DEFAULT_EXCLUSIONS = []

_PUBLIC_ENDPOINTS  = {
    "tagging.list_detail",
    "tagging.map_view",
    "tagging.legacy_map_filter_paths",
}



# ========================================================================
#   Access Control
# ========================================================================

@tagging_bp.before_request
def _require_login_for_management() -> Response:
    """
    Locks every management route on this blueprint behind the admin role

    Args:
        None

    Returns:
        Response: A redirect or JSON error response, otherwise None (Flask treats a before_request returning None as "carry on")
    """

    if request.endpoint in _PUBLIC_ENDPOINTS:
        return None

    return require_admin()



# ========================================================================
#   Back Link Helpers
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


def _tagging_back_link(slug: str) -> dict:
    """
    Builds where the small "back" link under the tagging screen's H1 points

    Args:
        slug (str): The slug of the place being tagged

    Returns:
        dict: {"url": str, "label": str} for the template
    """

    ref       = request.referrer or ""
    parsed    = urlparse(ref)
    same_site = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
    if ref and same_site and _is_search_path(parsed.path):
        return {"url": ref, "label": "search"}
    return {"url": url_for("main.place_detail", slug=slug), "label": "listing"}



# ========================================================================
#   A List's Places on a Map
# ========================================================================

def _old_list_detail(list_id: int) -> str | Response:
    """
    Shows one list on a map, with its places underneath

    Args:
        list_id (int): The list row id

    Returns:
        str | Response: Rendered HTML, or a redirect when the list is gone
    """

    conn = get_db()

    row = conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
    if not row:
        return redirect(url_for("tagging.list_picker"))

    places = [
        dict(entry) for entry in conn.execute(
            """
            SELECT p.*,
                   (SELECT GROUP_CONCAT(t.name, ', ')
                      FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                     WHERE pt.place_id = p.id
                     ORDER BY t.sort_order) AS tag_names
              FROM places p
              JOIN place_lists pl ON pl.place_id = p.id
             WHERE pl.list_id = ?
             ORDER BY p.name COLLATE NOCASE
            """,
            (list_id,),
        )
    ]

    def is_trusted(place: dict) -> bool:
        """
        Reports whether a place has a trustworthy pin for the map

        Args:
            place (dict): A place row with lat, review_status, and match_score

        Returns:
            bool: True when it has coordinates and is accepted or scores at least 0.6
        """

        return (place["lat"] is not None
                and (place["review_status"] == "accepted"
                     or (place["match_score"] or 0) >= 0.6))

    mapped   = [p for p in places if is_trusted(p)]
    unmapped = [p for p in places if not is_trusted(p)]

    # Build the map markers
    markers = [
        {
            "name":    p["name"],
            "lat":     p["lat"],
            "lng":     p["lng"],
            "note":    (p["note"] or "")[:180],
            "address": p["address"] or "",
            "tags":    p["tag_names"] or "",
            "media":   p["media_url"] or "",
            "maps":    p["maps_url"] or "",
            "score":   p["match_score"],
        }
        for p in mapped
    ]

    return render_template(
        "main/list_detail.html",
        list_row = dict(row),
        places   = places,
        mapped   = mapped,
        unmapped = unmapped,
        markers  = markers,
    )



# ========================================================================
#   Building the Map Screen
# ========================================================================

def render_map() -> str:
    """
    Builds the home screen, a filtered map with a card per place

    Args:
        None

    Returns:
        str: Rendered HTML for the map screen
    """

    from blueprints.main.routes import lowercase_slug_redirect, slug_params

    canonical = lowercase_slug_redirect()
    if canonical:
        return canonical

    conn = get_db()

    list_slugs     = slug_params("list")
    tag_slugs      = slug_params("tag")
    source_slugs   = slug_params("source")
    location_slugs = slug_params("location")

    near       = mapview.parse_near(request.args.get("near"))
    near_value = request.args.get("near") if near else ""

    viewport       = mapview.parse_viewport(request.args.get("viewport"))
    viewport_value = request.args.get("viewport") if viewport else ""

    map_view = mapview.parse_map_view(request.args.get("view"))

    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    query = (request.args.get("q") or "").strip() or None

    sort_by  = request.args.get("sort-by")
    sort_dir = request.args.get("sort-dir")

    if sort_by not in mapview.SORT_BY_SQL or sort_dir not in mapview.SORT_DIR_SQL:
        sort_by  = None
        sort_dir = None

    show_excluded = request.args.get("show_removed") == "1"

    exclude = [e for e in request.args.getlist("exclude") if e]

    all_lists = search.all_lists(conn)

    if not request.args:
        known      = {row["slug"] for row in all_lists}
        list_slugs = [slug for slug in DEFAULT_LISTS if slug in known]
        exclude    = list(DEFAULT_EXCLUSIONS)

    has_media    = request.args.get("media") == "1"
    include_free = request.args.get("include_free") == "1"

    signed_in = is_logged_in()
    unvisited = signed_in and request.args.get("unvisited") == "1"
    visited   = signed_in and request.args.get("visited") == "1"
    missing_google_info = signed_in and request.args.get("missing_info") == "1"

    def parsed_price_bound(name: str) -> int | None:
        """
        Reads a price-level query parameter and keeps it only when it is 1 to 4

        Args:
            name (str): The query parameter name to read

        Returns:
            int | None: The price level, or None when missing or out of range
        """

        raw = request.args.get(name)
        if raw and raw.isdigit() and 1 <= int(raw) <= 4:
            return int(raw)
        return None

    price_min = parsed_price_bound("price_min")
    price_max = parsed_price_bound("price_max")

    match_case = request.args.get("case") == "1"
    whole_word = request.args.get("word") == "1"
    use_regex  = request.args.get("re") == "1"
    literal    = match_case or whole_word or use_regex

    only_ids        = None
    bad_pattern     = False
    preview_matcher = None

    if query and literal:
        only_ids = mapview.literal_match_ids(
            conn, query, match_case=match_case,
            whole_word=whole_word, regex=use_regex,
        )

        if only_ids is not None:
            preview_matcher = mapview.literal_matcher(
                query, match_case, whole_word, use_regex
            )

        if only_ids is None:
            bad_pattern = True
            only_ids    = []
    elif query:
        only_ids = mapview.keyword_match_ids(conn, query)

    terms = [query] if (query and literal) else mapview.keyword_terms(query)

    places = mapview.filtered_places(
        conn, list_slugs, tag_slugs, query, show_excluded,
        has_media=has_media, unvisited_only=unvisited, visited_only=visited,
        price_level_min=price_min, price_level_max=price_max,
        include_free        = include_free,
        source_kinds        = source_slugs or None,
        only_ids            = only_ids,
        missing_google_info = missing_google_info,
        sort_by             = sort_by,
        sort_dir            = sort_dir,
    )
    places = mapview.apply_locations(places, location_slugs)
    before = len(places)
    places = mapview.apply_exclusions(places, exclude)

    seo_count = len(places)

    near_result = None
    if near:
        near_result = mapview.near_me_matches(places, *near, keep_order=bool(sort_by))
        places      = near_result["places"]
    elif viewport:
        near_result = mapview.viewport_matches(places, viewport, keep_order=bool(sort_by))
        places      = near_result["places"]

    viewport_empty = bool(viewport) and not places

    if viewport and map_view:
        resolved_map_view = list(map_view)
    elif not any(place["trusted"] for place in places):
        resolved_map_view = mapview.DEFAULT_MAP_VIEW
    else:
        resolved_map_view = None

    page_result = mapview.paginate_places(places, page=page)
    page_places = page_result["places"]

    for place in page_places:
        place["match_preview"] = mapview.match_preview(
            place, terms, matcher=preview_matcher
        )

    canonical_lists = sorted(set(list_slugs))
    canonical_tags  = sorted(set(tag_slugs))
    seo_title, seo_description = seo.search_page_seo(
        conn, canonical_lists, canonical_tags, seo_count
    )

    return render_template(
        "main/map.html",
        seo_title           = seo_title,
        seo_description     = seo_description,
        canonical_lists     = canonical_lists,
        canonical_tags      = canonical_tags,
        places              = places,
        page_places         = page_places,
        page                = page_result["page"],
        total_pages         = page_result["total_pages"],
        card_page_size      = mapview.CARD_PAGE_SIZE,
        exclusions          = mapview.EXCLUSIONS,
        locations           = mapview.LOCATIONS,
        selected_locations  = location_slugs,
        sort_by             = sort_by,
        sort_dir            = sort_dir,
        near_value          = near_value,
        near_point          = list(near) if near else None,
        viewport_value      = viewport_value,
        map_view            = resolved_map_view,
        viewport_empty      = viewport_empty,
        near_total          = near_result["total"] if near_result else 0,
        removed_count       = mapview.removed_count(conn),
        available           = mapview.available_filters(conn, exclude, query, only_ids),
        selected_exclusions = exclude,
        hit_cap             = before >= 5000,
        stats               = mapview.map_stats(conn, places),
        markers             = [
            {"id": p["id"], "name": p["name"], "lat": p["lat"], "lng": p["lng"],
             "excluded": bool(p["excluded"]), "lists": ", ".join(p["lists"]),
             "tags": ", ".join(p["tags"]), "address": p["address"] or "",
             "note": (p["note"] or "")[:160], "slug": p["slug"]}
            for p in places if p["trusted"]
        ],
        all_lists           = all_lists,
        tag_groups          = tags.grouped_tags(conn),
        bulk_lists          = membership.active_lists(conn),
        selected_lists      = list_slugs,
        selected_tags       = tag_slugs,
        selected_sources    = source_slugs,
        query               = query or "",
        search_terms        = terms,
        match_case          = match_case,
        whole_word          = whole_word,
        use_regex           = use_regex,
        bad_pattern         = bad_pattern,
        show_excluded       = show_excluded,
        has_media           = has_media,
        unvisited           = unvisited,
        visited             = visited,
        price_min           = price_min,
        price_max           = price_max,
        include_free        = include_free,
        missing_google_info = missing_google_info,
    )



# ========================================================================
#   Routes
# ========================================================================

@tagging_bp.route("/tags/")
def dashboard() -> str:
    """
    Shows tagging progress and the queue of places still waiting on a keyword-tag pass

    Args:
        None

    Returns:
        str: Rendered HTML for the tagging dashboard
    """

    conn = get_db()

    queue = [
        dict(row) for row in conn.execute(
            f"""
            SELECT p.id, p.slug, p.name, p.note, p.media_kind,
                   (SELECT GROUP_CONCAT(l.name, ' | ')
                      FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                     WHERE pl.place_id = p.id AND l.archived = 0) AS list_names
              FROM places p
             WHERE {tags.NEEDS_TAG_REVIEW_SCOPE}
             ORDER BY p.name COLLATE NOCASE, p.id
             LIMIT 60
            """
        )
    ]

    return render_template(
        "main/tags.html",
        tag_added  = request.args.get("tag_added"),
        tag_error  = request.args.get("tag_error"),
        progress   = tags.tagging_progress(conn),
        groups     = tags.grouped_tags(conn),
        vocabulary = tags.all_tags(conn),
        queue      = queue,
    )


@tagging_bp.route("/listing/<slug>/edit")
def tag_place(slug: str) -> str | Response:
    """
    Renders the edit screen for one place

    Args:
        slug (str): The place's keyword slug

    Returns:
        str | Response: Rendered HTML, or a redirect when the place is gone
    """

    conn = get_db()

    row = conn.execute("SELECT * FROM places WHERE slug = ?", (slug,)).fetchone()
    if not row:
        return redirect(url_for("tagging.dashboard"))

    place          = dict(row)
    place_id       = place["id"]
    place["lists"] = [
        r["name"] for r in conn.execute(
            "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
            " WHERE pl.place_id = ? AND l.archived = 0", (place_id,)
        )
    ]

    next_url = url_for("main.index")

    return render_template(
        "main/tag_place.html",
        place       = place,
        next_url    = next_url,
        groups      = tags.grouped_tags(conn, place_id),
        suggestions = suggest.suggest_for_place(conn, place),
        applied     = tags.tags_for_place(conn, place_id),
        progress    = tags.tagging_progress(conn),
        back        = _tagging_back_link(slug),
    )


@tagging_bp.route("/api/daily-review/")
def api_daily_review() -> Response:
    """
    Builds today's undone-tasks checklist, and marks today as shown

    Args:
        None

    Returns:
        Response: JSON {"tasks": [...]}
    """

    from services import daily_review

    conn = get_db()

    if not daily_review.should_show_today(conn):
        return jsonify({"tasks": []})

    tasks = daily_review.undone_tasks(conn)
    daily_review.mark_shown_today(conn)

    return jsonify({"tasks": tasks})


@tagging_bp.route("/api/tags/toggle/", methods=["POST"])
def api_toggle() -> Response:
    """
    Turns one tag on or off for one place, saving immediately

    Args:
        None

    Returns:
        Response: JSON carrying the new state and any implied tags
    """

    payload = request.get_json(silent=True) or request.form

    try:
        place_id = int(payload.get("place_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "A place id is required"}), 400

    slug = (payload.get("slug") or "").strip()
    if not slug:
        return jsonify({"error": "A tag slug is required"}), 400

    conn   = get_db()
    result = tags.toggle_tag(conn, place_id, slug)
    result["progress"] = tags.tagging_progress(conn)

    return jsonify(result)


@tagging_bp.route("/api/tags/apply/", methods=["POST"])
def api_apply_many() -> Response:
    """
    Applies several tags to one place in a single request

    Args:
        None

    Returns:
        Response: JSON listing what was applied, including implied tags
    """

    payload = request.get_json(silent=True) or request.form

    try:
        place_id = int(payload.get("place_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "A place id is required"}), 400

    slugs = payload.get("slugs") or []
    if isinstance(slugs, str):
        slugs = [slugs]

    conn    = get_db()
    applied = []

    for slug in slugs:
        applied.extend(tags.apply_tag(conn, place_id, slug))

    return jsonify({
        "applied":  sorted(set(applied)),
        "progress": tags.tagging_progress(conn),
    })


@tagging_bp.route("/tags/bulk/", methods=["POST"])
def bulk() -> Response:
    """
    Applies or removes a set of tags across every place on a list

    Args:
        None

    Returns:
        Response: Redirect back to the dashboard
    """

    conn = get_db()

    try:
        list_id = int(request.form.get("list_id"))
    except (TypeError, ValueError):
        return redirect(url_for("tagging.dashboard"))

    slugs = [s for s in request.form.getlist("slug") if s]

    if request.form.get("undo"):
        tags.undo_bulk(conn, list_id, slugs)
    else:
        tags.bulk_apply(conn, list_id, slugs)

    return redirect(url_for("tagging.dashboard"))


@tagging_bp.route("/lists/", methods=["GET", "POST"])
def list_picker() -> str | Response:
    """
    Shows the screen for choosing which lists the app pays attention to

    Args:
        None

    Returns:
        str | Response: Rendered HTML, or a redirect after saving
    """

    conn = get_db()

    if request.method == "POST":
        included = {int(v) for v in request.form.getlist("include") if v.isdigit()}
        lists.save_picks(conn, included)
        return redirect(url_for("tagging.dashboard"))

    buckets = lists.picker_buckets(conn)

    starting = [entry for bucket in buckets for entry in bucket["lists"]
                if entry["included"]]

    # Dedupe places across ticked lists
    start_places = set()
    for entry in starting:
        start_places.update(i for i in entry["place_ids"].split(",") if i)

    return render_template(
        "main/lists.html",
        buckets      = buckets,
        stats        = lists.inclusion_stats(conn),
        start_lists  = len(starting),
        start_places = len(start_places),
    )


@tagging_bp.route("/lists/<slug>/")
def list_detail(slug: str) -> Response:
    """
    Redirects one list into the map view, pre-filtered to it

    Args:
        slug (str): The list's keyword URL

    Returns:
        Response: Redirect into the map view filtered to this list
    """

    conn = get_db()

    row = conn.execute("SELECT slug FROM lists WHERE slug = ?", (slug,)).fetchone()
    if not row:
        return redirect(url_for("tagging.list_picker"))

    return redirect(url_for("main.index", **{"list": row["slug"]}))


@tagging_bp.route("/map/")
def map_view() -> Response:
    """
    Redirects the old map URL to the home screen it became

    Args:
        None

    Returns:
        Response: Permanent redirect to the home screen
    """

    return redirect(url_for("main.index", **request.args.to_dict(flat=False)), 301)


@tagging_bp.route("/admin/no-pin/")
def no_pin_view() -> str:
    """
    Lists every place still waiting on a confirmed location, as plain cards

    Args:
        None

    Returns:
        str: Rendered HTML for the no-pin admin screen
    """

    conn   = get_db()
    places = mapview.filtered_places(conn)
    no_pin = [
        p for p in places
        if not p["trusted"] and p["review_status"] != "accepted"
    ]

    healed = {
        p["id"] for p in no_pin
        if p.get("maps_url_override")
        and place_maintenance.adopt_pin_from_maps_url(conn, p["id"], p["maps_url_override"])
    }
    if healed:
        no_pin = [p for p in no_pin if p["id"] not in healed]

    return render_template("main/no_pin.html", places=no_pin)


@tagging_bp.route("/admin/link-sweep/")
def link_sweep_view() -> str:
    """
    Reviews every note whose bare address can become a [label](url) link

    Args:
        None

    Returns:
        str: Rendered HTML for the link-sweep review screen
    """

    conn       = get_db()
    candidates = link_sweep.find_sweep_candidates(conn)
    applied    = link_sweep.find_applied_for_qa(conn)
    return render_template(
        "main/link_sweep.html",
        candidates     = candidates,
        applied        = applied,
        verified_count = link_sweep.count_verified(conn),
        updated        = request.args.get("updated", type=int),
        unhidden       = request.args.get("unhidden", type=int),
    )


@tagging_bp.route("/admin/link-sweep/apply", methods=["POST"])
def link_sweep_apply() -> Response:
    """
    Writes the reviewed rewrite for every place checked on the sweep screen

    Args:
        None

    Returns:
        Response: Redirect back to the sweep screen, reporting how many notes were rewritten
    """

    place_ids = [int(v) for v in request.form.getlist("place_id") if v.isdigit()]
    updated   = link_sweep.apply_link_sweep(get_db(), place_ids)
    return redirect(url_for("tagging.link_sweep_view", updated=updated))


@tagging_bp.route("/admin/link-sweep/qa/<int:place_id>", methods=["POST"])
def link_sweep_qa(place_id: int) -> Response:
    """
    Marks one swept note as verified, hiding it from the sweep screen

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON {"ok": bool}
    """

    ok = link_sweep.mark_verified(get_db(), place_id)
    return jsonify({"ok": ok}), (200 if ok else 404)


@tagging_bp.route("/admin/link-sweep/unhide", methods=["POST"])
def link_sweep_unhide() -> Response:
    """
    Clears every verified mark so all hidden rows show again

    Args:
        None

    Returns:
        Response: Redirect back to the sweep screen
    """

    unhidden = link_sweep.unhide_all(get_db())
    return redirect(url_for("tagging.link_sweep_view", unhidden=unhidden))


@tagging_bp.route("/map/list/<list_path>/")
@tagging_bp.route("/map/tag/<tag_path>/")
@tagging_bp.route("/map/list/<list_path>/tag/<tag_path>/")
def legacy_map_filter_paths(list_path: str | None = None, tag_path: str | None = None) -> Response:
    """
    Redirects the retired path-segment map URLs to their query form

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


@tagging_bp.route("/api/places/exclude/", methods=["POST"])
def api_exclude() -> Response:
    """
    Includes or excludes places, saving straight away

    Args:
        None

    Returns:
        Response: JSON carrying the new state and updated counts
    """

    payload = request.get_json(silent=True) or request.form

    ids = payload.get("ids") or []
    if isinstance(ids, str):
        ids = [ids]

    try:
        ids = [int(v) for v in ids]
    except (TypeError, ValueError):
        return jsonify({"error": "Place ids must be numbers"}), 400

    excluded = bool(payload.get("excluded"))
    conn     = get_db()
    changed  = mapview.set_excluded(conn, ids, excluded)

    return jsonify({"changed": changed, "excluded": excluded, "ids": ids})


@tagging_bp.route("/api/places/current-selection/", methods=["POST"])
def api_current_selection() -> Response:
    """
    Reports which tags and lists already sit on every one of the given places

    Args:
        None

    Returns:
        Response: JSON with the tag slugs and list ids currently applied
    """

    payload = request.get_json(silent=True) or request.form

    ids = payload.get("ids") or []
    if isinstance(ids, str):
        ids = [ids]

    try:
        ids = [int(v) for v in ids]
    except (TypeError, ValueError):
        return jsonify({"error": "Place ids must be numbers"}), 400

    if not ids:
        return jsonify({"error": "No places were selected"}), 400

    conn = get_db()
    return jsonify({
        "tag_slugs": tags.tag_slugs_for_place_ids(conn, ids),
        "list_ids":  [str(v) for v in membership.list_ids_for_place_ids(conn, ids)],
    })


@tagging_bp.route("/api/places/tags/", methods=["POST"])
def api_bulk_tags() -> Response:
    """
    Applies or removes a set of tags across many places at once, e.g. a lassoed selection

    Args:
        None

    Returns:
        Response: JSON reporting how many places and assignments changed
    """

    payload = request.get_json(silent=True) or request.form

    ids = payload.get("ids") or []
    if isinstance(ids, str):
        ids = [ids]

    try:
        ids = [int(v) for v in ids]
    except (TypeError, ValueError):
        return jsonify({"error": "Place ids must be numbers"}), 400

    if not ids:
        return jsonify({"error": "No places were selected"}), 400

    slugs = payload.get("slugs") or []
    if isinstance(slugs, str):
        slugs = [slugs]
    slugs = [s for s in slugs if s]

    if not slugs:
        return jsonify({"error": "At least one tag is required"}), 400

    conn   = get_db()
    remove = bool(payload.get("remove"))

    if remove:
        result = tags.bulk_remove_from_ids(conn, ids, slugs)
    else:
        result = tags.bulk_apply_to_ids(conn, ids, slugs)

    return jsonify(result)


@tagging_bp.route("/api/places/lists/", methods=["POST"])
def api_bulk_lists() -> Response:
    """
    Adds many places to a list, takes them off one, or files them onto a new list

    Args:
        None

    Returns:
        Response: JSON reporting what changed, or an error
    """

    payload = request.get_json(silent=True) or request.form

    ids = payload.get("ids") or []
    if isinstance(ids, str):
        ids = [ids]

    try:
        ids = [int(v) for v in ids]
    except (TypeError, ValueError):
        return jsonify({"error": "Place ids must be numbers"}), 400

    if not ids:
        return jsonify({"error": "No places were selected"}), 400

    action = payload.get("action")
    conn   = get_db()

    if action in ("add", "remove"):
        try:
            list_id = int(payload.get("list_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Pick a list first"}), 400

        if action == "add":
            result = membership.add_places_to_list(conn, ids, list_id)
        else:
            result = membership.remove_places_from_list(conn, ids, list_id)

    elif action == "create":
        result = membership.create_list_with_many(conn, payload.get("new_list"), ids)
        if result.get("error"):
            return jsonify(result), 400

    else:
        return jsonify({"error": "Unknown action"}), 400

    return jsonify(result)


@tagging_bp.route("/api/places/restore-filtered/", methods=["POST"])
def api_restore_filtered() -> Response:
    """
    Puts back every place matching the current list, tag, and source filters and exclusion chips

    Args:
        None

    Returns:
        Response: JSON carrying how many rows changed
    """

    from blueprints.main.routes import slug_params

    list_slugs   = slug_params("list")
    tag_slugs    = slug_params("tag")
    source_slugs = slug_params("source")
    exclude      = [e for e in request.args.getlist("exclude") if e]

    conn   = get_db()
    places = mapview.filtered_places(
        conn, list_slugs, tag_slugs, None, show_excluded=True,
        source_kinds=source_slugs or None,
    )
    places = mapview.apply_exclusions(places, exclude)
    ids    = [p["id"] for p in places]

    changed = mapview.set_excluded(conn, ids, False)

    return jsonify({"changed": changed, "count": len(ids)})


@tagging_bp.route("/lists/<slug>/edit/", methods=["GET", "POST"])
def edit_list(slug: str) -> str | Response:
    """
    Renames a list and edits its blurb

    Args:
        slug (str): The list's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect after saving
    """

    conn = get_db()

    row = conn.execute("SELECT * FROM lists WHERE slug = ?", (slug,)).fetchone()

    if not row:
        return redirect(url_for("tagging.list_picker"))

    list_id = row["id"]
    error   = None

    if request.method == "POST":
        result = lists.rename_list(
            conn, list_id,
            request.form.get("name"),
            (request.form.get("description") or "").strip() or None,
        )
        error = result.get("error")

        if not error:
            return redirect(url_for("tagging.list_picker",
                                    renamed=result["now"]))

    place_count = conn.execute(
        "SELECT COUNT(*) FROM place_lists WHERE list_id = ?", (list_id,)
    ).fetchone()[0]

    return render_template("main/edit_list.html", list_row=dict(row),
                           place_count=place_count, error=error)


@tagging_bp.route("/closures/")
def closures_view() -> str:
    """
    Lists saved places Google reports as closed

    Args:
        None

    Returns:
        str: Rendered HTML for the closures screen
    """

    conn   = get_db()
    places = closures.closed_places(conn)

    return render_template(
        "main/closures.html",
        places    = places,
        permanent = [p for p in places if p["business_status"] == "CLOSED_PERMANENTLY"],
        temporary = [p for p in places if p["business_status"] == "CLOSED_TEMPORARILY"],
    )


@tagging_bp.route("/closures/remove/", methods=["POST"])
def remove_closed() -> Response:
    """
    Removes closed places for good, either one or a whole group

    Args:
        None

    Returns:
        Response: Redirect back to the closures screen
    """

    conn  = get_db()
    scope = request.form.get("scope")

    if scope in ("permanent", "temporary", "all"):
        wanted = {
            "permanent": ("CLOSED_PERMANENTLY",),
            "temporary": ("CLOSED_TEMPORARILY",),
            "all":       ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"),
        }[scope]

        ids = [p["id"] for p in closures.closed_places(conn)
               if p["business_status"] in wanted]
    else:
        try:
            ids = [int(request.form.get("place_id"))]
        except (TypeError, ValueError):
            ids = []

    for place_id in ids:
        place_maintenance.delete_place(conn, place_id)

    return redirect(url_for("tagging.closures_view", removed=len(ids)))


@tagging_bp.route("/places/<int:place_id>/note/", methods=["POST"])
def edit_note(place_id: int) -> Response:
    """
    Saves an edited note

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    notes.save(get_db(), place_id, request.form.get("note"))
    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/note/delete/", methods=["POST"])
def delete_note(place_id: int) -> Response:
    """
    Removes the note for one place

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    notes.save(get_db(), place_id, None)
    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/ai-guess/delete/", methods=["POST"])
def delete_ai_guess(place_id: int) -> Response:
    """
    Deletes the AI's guessed description for one place

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    conn = get_db()
    conn.execute(
        """
        UPDATE places SET
            description = NULL,
            description_source = NULL,
            updated_at = datetime('now')
         WHERE id = ? AND description_source = 'ai_inferred'
        """,
        (place_id,),
    )

    # Re-sync search text; the AI guess was indexed too
    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)

    conn.commit()

    return redirect(request.referrer or url_for("tagging.dashboard"))


@tagging_bp.route("/places/<int:place_id>/address/", methods=["POST"])
def edit_address(place_id: int) -> Response:
    """
    Saves a hand-corrected address

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    conn    = get_db()
    address = (request.form.get("address") or "").strip() or None

    conn.execute(
        """
        UPDATE places SET
            address = ?,
            review_status = CASE WHEN ? IS NOT NULL THEN 'accepted'
                                  ELSE review_status END,
            updated_at = datetime('now')
         WHERE id = ?
        """,
        (address, address, place_id),
    )
    conn.commit()

    return redirect(request.referrer or url_for("tagging.dashboard"))


@tagging_bp.route("/places/<int:place_id>/lists/", methods=["POST"])
def edit_place_lists(place_id: int) -> Response:
    """
    Adds a place to a list, takes it off one, or files it onto a new list

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back, carrying any error to display
    """

    conn   = get_db()
    action = request.form.get("action")
    error  = None

    if action == "add":
        try:
            membership.add_to_list(conn, place_id, int(request.form["list_id"]))
        except (KeyError, ValueError):
            error = "Pick a list first"

    elif action == "remove":
        try:
            result = membership.remove_from_list(
                conn, place_id, int(request.form["list_id"])
            )
            error = result.get("error")
        except (KeyError, ValueError):
            error = "That list does not exist"

    elif action == "create":
        result = membership.create_list_with(
            conn, request.form.get("new_list"), place_id
        )
        error = result.get("error")

    target = request.referrer or url_for("tagging.review")

    if error:
        joiner = "&" if "?" in target else "?"
        target = target + joiner + "list_error=" + quote(error)

    return redirect(target)


@tagging_bp.route("/places/<int:place_id>/map-link/", methods=["POST"])
def edit_map_link(place_id: int) -> Response:
    """
    Saves, or clears, a hand-typed override for this place's Open in Maps link

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    conn     = get_db()
    override = (None if request.form.get("clear")
                else (request.form.get("maps_url_override") or "").strip() or None)

    conn.execute(
        "UPDATE places SET maps_url_override = ?, updated_at = datetime('now')"
        " WHERE id = ?",
        (override, place_id),
    )
    conn.commit()

    if override:
        place_maintenance.refresh_from_maps_url(
            conn, place_id, override,
            api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
        )

    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/restroom/", methods=["POST"])
def edit_restroom(place_id: int) -> Response:
    """
    Hand-sets whether a place has a restroom, overriding Google or the AI guess

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    conn     = get_db()
    choice   = request.form.get("restroom")
    restroom = {"yes": 1, "no": 0}.get(choice)    # None for "unknown" or anything else
    source   = "user_confirmed" if restroom is not None else None

    conn.execute(
        "UPDATE places SET restroom = ?, restroom_source = ?,"
        "                  updated_at = datetime('now') WHERE id = ?",
        (restroom, source, place_id),
    )

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)

    conn.commit()

    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/restroom/search/", methods=["POST"])
def search_restroom_ai(place_id: int) -> Response:
    """
    Asks Claude to search the web for whether this place has a restroom

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON {status, verdict, note, applied}
    """

    conn  = get_db()
    place = conn.execute(
        "SELECT name, address FROM places WHERE id = ?", (place_id,)
    ).fetchone()

    if not place:
        return jsonify({"status": "error", "detail": "No such place"}), 404

    config = current_app.config
    if not config.get("ANTHROPIC_API_KEY"):
        return jsonify({"status": "error",
                        "detail": "No ANTHROPIC_API_KEY configured"}), 400

    result = ai_lookup.lookup_restroom(
        place["name"], place["address"],
        config["ANTHROPIC_API_KEY"], config["ANTHROPIC_MODEL"],
    )

    if result["status"] != "ok":
        return jsonify(result), 502

    applied = False
    if result["verdict"] == "yes":
        resolver.save_ai_inference(conn, place_id, restroom=True)
        applied = True

    return jsonify({
        "status":  "ok",
        "verdict": result["verdict"],
        "note":    result["note"],
        "applied": applied,
    })


@tagging_bp.route("/places/<int:place_id>/rename/", methods=["POST"])
def rename_place(place_id: int) -> Response:
    """
    Renames a place to whatever you actually call it

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    conn     = get_db()
    new_name = (request.form.get("name") or "").strip()

    if new_name:
        row = conn.execute(
            "SELECT name, original_name, note FROM places WHERE id = ?",
            (place_id,),
        ).fetchone()

        if row:
            conn.execute(
                "UPDATE places SET name = ?, original_name = ?,"
                "                  updated_at = datetime('now') WHERE id = ?",
                (new_name, row["original_name"] or row["name"], place_id),
            )

            from services.google_details import sync_place_search_text
            sync_place_search_text(conn, place_id)
            conn.commit()

    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/exclude/", methods=["POST"])
def exclude_place(place_id: int) -> Response:
    """
    Removes one place for good, or restores a place some earlier action left soft-excluded

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect to the next untagged place (when removing), back to where you came from (when restoring), or the dashboard when nothing is left to tag
    """

    conn     = get_db()
    excluded = request.form.get("excluded") == "1"

    if excluded:
        place_maintenance.delete_place(conn, place_id)
    else:
        mapview.set_excluded(conn, [place_id], False)

    if excluded:
        wanted_next = request.form.get("next") or ""
        if wanted_next.startswith("/"):
            return redirect(wanted_next)

        next_row = conn.execute(
            """
            SELECT slug FROM places p
             WHERE NOT EXISTS (SELECT 1 FROM place_tags pt WHERE pt.place_id = p.id)
               AND p.excluded = 0
               AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                            WHERE pl.place_id = p.id AND l.archived = 0)
               AND p.id != ?
             ORDER BY p.name COLLATE NOCASE LIMIT 1
            """,
            (place_id,),
        ).fetchone()

        if next_row:
            return redirect(url_for("tagging.tag_place", slug=next_row["slug"]))
        return redirect(url_for("tagging.dashboard"))

    return redirect(request.referrer or url_for("tagging.dashboard"))


@tagging_bp.route("/places/remove-selected/", methods=["POST"])
def remove_selected() -> Response:
    """
    Removes a hand-picked batch of places for good, in one action

    Args:
        None

    Returns:
        Response: Redirect back to where the selection was made, with how many were removed appended as a query param
    """

    conn = get_db()

    ids = []
    for raw in request.form.getlist("place_id"):
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue

    for place_id in ids:
        place_maintenance.delete_place(conn, place_id)

    wanted_next = request.form.get("next") or ""
    if wanted_next.startswith("/"):
        sep = "&" if "?" in wanted_next else "?"
        return redirect(f"{wanted_next}{sep}removed={len(ids)}")

    return redirect(url_for("tagging.no_pin_view", removed=len(ids)))


@tagging_bp.route("/places/<int:place_id>/adopt-name/", methods=["POST"])
def adopt_resolved_name(place_id: int) -> Response:
    """
    Adopts the name Google Maps has on file, from the tagging screen

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """

    conn = get_db()
    place_review.rename_to_match(conn, place_id)

    return redirect(request.referrer or url_for("tagging.dashboard"))


@tagging_bp.route("/review/")
def review() -> str:
    """
    Shows everything the resolver was unsure about, with one action each

    Args:
        None

    Returns:
        str: Rendered HTML for the review screen
    """

    conn = get_db()
    return render_template(
        "main/review.html",
        label_error=request.args.get("label_error"),
        **place_review.needs_review(conn),
    )


@tagging_bp.route("/review/<int:place_id>/<action>/", methods=["POST"])
def review_action(place_id: int, action: str) -> Response:
    """
    Accepts, rejects, consolidates, confirms, or deletes one flagged place

    Args:
        place_id (int): The place row id
        action (str): accept, rename, reject, consolidate, mark_okay, or remove

    Returns:
        Response: Redirect back to the review screen
    """

    conn = get_db()

    if action == "accept":
        place_review.accept(conn, place_id)
    elif action == "rename":
        place_review.rename_to_match(conn, place_id)
    elif action == "reject":
        place_review.reject(conn, place_id)
    elif action == "consolidate":
        note = request.form.get("note")
        name = request.form.get("name")
        place_maintenance.consolidate(
            conn, place_id,
            note = note if note else None,
            name = name if name else None,
        )
    elif action == "mark_okay":
        result = place_review.mark_okay(
            conn, place_id,
            name    = request.form.get("name"),
            address = request.form.get("address"),
        )
        if result.get("error"):
            return redirect(url_for("tagging.review", label_error=result["error"]))
    elif action == "remove":
        place_maintenance.delete_place(conn, place_id)

    return redirect(url_for("tagging.review"))


@tagging_bp.route("/review/consolidate-group/", methods=["POST"])
def consolidate_group() -> Response:
    """
    Folds every duplicate of one place into it in a single submit

    Args:
        None

    Returns:
        Response: Redirect back to the review screen
    """

    conn = get_db()

    ids = [
        int(raw) for raw in request.form.get("ids", "").split(",")
        if raw.strip().isdigit()
    ]
    note = request.form.get("note")
    name = request.form.get("name")

    if ids:
        place_maintenance.consolidate_many(
            conn, ids,
            note = note if note else None,
            name = name if name else None,
        )

    return redirect(url_for("tagging.review"))


@tagging_bp.route("/tags/archive/", methods=["POST"])
def archive() -> Response:
    """
    Hides a list, or brings it back

    Args:
        None

    Returns:
        Response: Redirect back to the dashboard
    """

    conn = get_db()

    try:
        list_id = int(request.form.get("list_id"))
    except (TypeError, ValueError):
        return redirect(url_for("tagging.dashboard"))

    row = conn.execute(
        "SELECT name, archived FROM lists WHERE id = ?", (list_id,)
    ).fetchone()

    if not row:
        return redirect(url_for("tagging.dashboard"))

    now_hidden = not row["archived"]

    conn.execute(
        "UPDATE lists SET archived = ?, decided = 1 WHERE id = ?",
        (1 if now_hidden else 0, list_id),
    )
    conn.commit()
    lists.write_selections(conn)

    if now_hidden:
        return redirect(url_for("tagging.dashboard",
                                hid=list_id, name=row["name"]))

    return redirect(url_for("tagging.dashboard"))


@tagging_bp.route("/tags/new/", methods=["POST"])
def new_tag() -> Response:
    """
    Creates a tag from the tags dashboard

    Args:
        None

    Returns:
        Response: Redirect back, carrying any error to display
    """

    conn   = get_db()
    result = tags.add_tag(
        conn,
        request.form.get("name"),
        request.form.get("group_slug"),
        tags.taxonomy_path(conn),
    )

    if result.get("error"):
        return redirect(url_for("tagging.dashboard", tag_error=result["error"]))

    return redirect(url_for("tagging.dashboard", tag_added=result["name"]))


@tagging_bp.route("/tags/reseed/", methods=["POST"])
def reseed() -> Response:
    """
    Reloads the vocabulary from taxonomy.json without losing assignments

    Args:
        None

    Returns:
        Response: Redirect back to the dashboard
    """

    conn = get_db()
    tags.seed_tags(conn, tags.taxonomy_path(conn))

    return redirect(url_for("tagging.dashboard"))