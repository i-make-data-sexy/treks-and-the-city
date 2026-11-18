# ========================================================================
#   About This File
# ========================================================================

"""
The map screen and the map's bulk actions: exclude, restore, and file places onto tags or lists.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import current_app, jsonify, redirect, render_template, request, Response, url_for

# Local
from blueprints.main.tagging import tagging_bp
from services                import (geo, map_keywords, map_nearby, mapview, membership,
                                     search, search_suggest, semantic_search, seo, tags)
from services.auth import is_logged_in
from services.db   import get_db
from services.google_details import PRICE_LEVEL_DISPLAY, rating_summary



# ========================================================================
#   Global Variables
# ========================================================================

DEFAULT_LISTS      = []
DEFAULT_EXCLUSIONS = []

# Below this many hits, also try the fallback
THIN_LITERAL_MATCH = 5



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

    near       = geo.parse_near(request.args.get("near"))
    near_value = request.args.get("near") if near else ""

    # Blank out a stale label when near is gone
    near_label     = (request.args.get("near_label") or "").strip() if near else ""
    near_query_raw = (request.args.get("near_q") or "").strip()
    near_error     = request.args.get("near_error") or ""

    viewport       = map_nearby.parse_viewport(request.args.get("viewport"))
    viewport_value = request.args.get("viewport") if viewport else ""

    map_view = map_nearby.parse_map_view(request.args.get("view"))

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
    smart_fallback  = False
    had_literal     = True
    suggestion      = None

    if query and literal:
        only_ids = map_keywords.literal_match_ids(
            conn, query, match_case=match_case,
            whole_word=whole_word, regex=use_regex,
        )

        if only_ids is not None:
            preview_matcher = map_keywords.literal_matcher(
                query, match_case, whole_word, use_regex
            )

        if only_ids is None:
            bad_pattern = True
            only_ids    = []
    elif query:
        only_ids    = map_keywords.keyword_match_ids(conn, query)
        had_literal = bool(only_ids)
        is_thin     = len(only_ids) < THIN_LITERAL_MATCH

        if is_thin:
            smart_ids = semantic_search.semantic_match_ids(
                conn, query, current_app.config
            )
            added = [i for i in (smart_ids or []) if i not in only_ids]
            if added:
                only_ids       = only_ids + added
                smart_fallback = True

        if is_thin:
            try:
                suggestion = search_suggest.suggest_query(conn, query, only_ids)
            except Exception:
                current_app.logger.exception("The did-you-mean lookup failed")

    terms = [query] if (query and literal) else map_keywords.keyword_terms(query)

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
        near_result = map_nearby.near_me_matches(places, *near, keep_order=bool(sort_by))
        places      = near_result["places"]
    elif viewport:
        near_result = map_nearby.viewport_matches(places, viewport, keep_order=bool(sort_by))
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
        place["match_preview"] = map_keywords.match_preview(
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
        near_label          = near_label,
        near_query_raw      = near_query_raw,
        near_error          = near_error,
        viewport_value      = viewport_value,
        map_view            = resolved_map_view,
        viewport_empty      = viewport_empty,
        near_total          = near_result["total"] if near_result else 0,
        available           = mapview.available_filters(conn, exclude, query, only_ids),
        selected_exclusions = exclude,
        hit_cap             = before >= 5000,
        stats               = mapview.map_stats(conn, places),
        markers             = [
            {"id": p["id"], "name": p["name"], "lat": p["lat"], "lng": p["lng"],
             "excluded": bool(p["excluded"]), "lists": ", ".join(p["lists"]),
             "tags": ", ".join(p["tags"]), "address": p["address"] or "",
             "note": (p["note"] or "")[:160], "slug": p["slug"],
             "rating_caption": rating_summary(p["rating"], p["rating_count"])[1],
             "price_display":  PRICE_LEVEL_DISPLAY.get(p["price_level"])}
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
        smart_fallback      = smart_fallback,
        had_literal         = had_literal,
        suggestion          = suggestion,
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
#   Map Routes
# ========================================================================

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