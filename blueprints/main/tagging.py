"""
Routes for the tagging dashboard.

The tagging pass is bulk data entry, so these screens are built for speed.
Bulk apply handles whole lists in one action, suggestions turn most places
into a confirm rather than a decision, and toggles save over fetch so the
page never reloads mid-pass.
"""

from urllib.parse import quote, urlparse

from flask import (Blueprint, current_app, jsonify, redirect, render_template,
                   request, url_for)

from services import (ai_lookup, closures, link_sweep, lists, mapview,
                      membership, notes, resolver, search, seo, suggest, tags)
from services.auth import is_logged_in, require_admin
from services.db import get_db

tagging_bp = Blueprint("tagging", __name__, template_folder="templates")


# The filters a cold open starts on. See render_map() for when they apply,
# which is only a bare "/" with no query string at all. A slug that no longer
# exists is dropped rather than filtering the map down to nothing.
# No list is preselected and nothing is excluded, so a cold open starts on
# every list.
#
# Outside NYC used to be excluded by default. Use my location already
# narrows a cold open to what is near you, so the exclusion was doing
# the same job twice. It is still in the Exclude dropdown for anyone
# who wants it.
DEFAULT_LISTS = []
DEFAULT_EXCLUSIONS = []


# Every route on this blueprint edits the library, except these three,
# which only ever redirect an old URL into the read-only map at "/". Gating
# the blueprint itself, rather than each view, means a route added here
# later is locked down by default and has to opt out on purpose, not the
# other way around.
_PUBLIC_ENDPOINTS = {
    "tagging.list_detail",
    "tagging.map_view",
    "tagging.legacy_map_filter_paths",
}


@tagging_bp.before_request
def _require_login_for_management():
    """
    Locks every management route on this blueprint behind the admin role

    A chat-only session (Destinee's account) never reaches any of this.
    Manage is admin-only. require_admin() covers the JSON-vs-redirect
    split and the logged-out-vs-wrong-role split; see its own docstring.

    Args:
        None

    Returns:
        Response: A redirect or JSON error response, otherwise None
            (Flask treats a before_request returning None as "carry on")
    """
    if request.endpoint in _PUBLIC_ENDPOINTS:
        return None

    return require_admin()


# ========================================================================
#   Screens
# ========================================================================

@tagging_bp.route("/tags/")
def dashboard():
    """
    Shows tagging progress and the queue of places still waiting on a keyword-tag pass

    The "tag a whole list at once" bulk UI this page used to lead with
    is gone, since it was only ever needed once, to bootstrap the
    taxonomy. The queue itself, one tap per place
    straight into tag_place(), is the page's whole job now. That also
    means this route no longer needs to build a suggestion set for
    every list (suggest.suggest_for_list() per list) just to throw it
    away unrendered.

    The list-count scope-callout and its progress bar are gone too.
    Both "how many lists are in the app" and
    the same tagged/untagged percentage the meta line below already
    states as a fraction were chrome the page didn't need to do its
    job, and "Choose lists, or hide several at once" already has its
    own real home under Manage.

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
        tag_added=request.args.get("tag_added"),
        tag_error=request.args.get("tag_error"),
        progress=tags.tagging_progress(conn),
        groups=tags.grouped_tags(conn),
        vocabulary=tags.all_tags(conn),
        queue=queue,
    )


def _is_search_path(path):
    """
    Reports whether a path is one of the card-listing or search routes

    The plain search screen is main.index ("/"), and its filtered forms
    live under /list/... and /tag/... (see main.index's extra routes).

    Args:
        path (str): The path portion of a URL

    Returns:
        bool: Whether the path is a search / card-listing route
    """
    if path == url_for("main.index"):
        return True
    return path.startswith("/list/") or path.startswith("/tag/")


def _tagging_back_link(slug):
    """
    Builds where the small "back" link under the tagging screen's H1 points

    Returns you to the search / card listing you came from, filters and
    all, when that is the referrer. Otherwise it drops back to this
    place's own listing page, which is always a valid parent for the
    tagging screen.

    Args:
        slug (str): The slug of the place being tagged

    Returns:
        dict: {"url": str, "label": str} for the template
    """
    ref = request.referrer or ""
    parsed = urlparse(ref)
    same_site = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
    if ref and same_site and _is_search_path(parsed.path):
        return {"url": ref, "label": "search"}
    return {"url": url_for("main.place_detail", slug=slug), "label": "listing"}


@tagging_bp.route("/listing/<slug>/edit")
def tag_place(slug):
    """
    Renders the edit screen for one place

    Per-fact editors, with suggestions surfaced first. The user-facing
    name is "Edit Listing"; internally this is still the tagging screen
    (tags.py, tag_place.html) since that's what most of the work on it
    actually is.

    Addressed by its keyword slug rather than a numeric id, so the URL
    itself names the place, and /listing/<slug>/edit sits right next to its
    listing page at /listing/<slug>/. See services/slugs.py for how the
    slug is assigned.

    Args:
        slug (str): The place's keyword slug

    Returns:
        str: Rendered HTML, or a redirect when the place is gone
    """
    conn = get_db()

    row = conn.execute("SELECT * FROM places WHERE slug = ?", (slug,)).fetchone()
    if not row:
        return redirect(url_for("tagging.dashboard"))

    place = dict(row)
    place_id = place["id"]
    # Only the lists you kept, matching what /lists/ shows as approved. A
    # list you excluded there should never surface by name again. The
    # list editor further down still shows it (muted) since removing a
    # place from a hidden list is a real action, but this badge row is
    # read-only status and has no business naming a list you hid.
    place["lists"] = [
        r["name"] for r in conn.execute(
            "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
            " WHERE pl.place_id = ? AND l.archived = 0", (place_id,)
        )
    ]

    # Where the Commit button at the bottom sends you, the next place
    # still needing a keyword-tag pass, in the exact order the /tags/
    # queue itself uses, computed once at render time the same way the
    # back link above already is. Nothing left in the queue lands you
    # back on the dashboard instead of a dead link.
    next_place = tags.next_needing_tag(conn, after_name=place["name"], after_id=place_id)
    next_url = (
        url_for("tagging.tag_place", slug=next_place["slug"]) if next_place
        else url_for("tagging.dashboard")
    )

    return render_template(
        "main/tag_place.html",
        place=place,
        next_url=next_url,
        groups=tags.grouped_tags(conn, place_id),
        suggestions=suggest.suggest_for_place(conn, place),
        applied=tags.tags_for_place(conn, place_id),
        progress=tags.tagging_progress(conn),
        back=_tagging_back_link(slug),
    )


# ========================================================================
#   Actions
# ========================================================================

@tagging_bp.route("/api/daily-review/")
def api_daily_review():
    """
    Builds today's undone-tasks checklist, and marks today as shown

    Fired by the daily review modal shell in base.html, only when the
    show_daily_review context-processor flag said today has not shown it
    yet on any device, so this route, and daily_review.undone_tasks(),
    only actually run about once a day, not once per page load.

    Marking shown happens here, at the point a response is actually
    about to go out, rather than earlier when the flag was merely
    checked, so a page that renders the (still-hidden) shell but never
    runs this fetch, say with JS disabled, leaves today still eligible
    to try again on the next page load instead of silently never showing.

    Re-checks should_show_today() itself rather than trusting the caller,
    since two tabs open at once can both render the shell before either
    one's fetch has had a chance to mark today shown. The second
    request in returns an empty list instead of running the whole
    checklist a second time for a day already answered.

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
def api_toggle():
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

    conn = get_db()
    result = tags.toggle_tag(conn, place_id, slug)
    result["progress"] = tags.tagging_progress(conn)

    return jsonify(result)


@tagging_bp.route("/api/tags/apply/", methods=["POST"])
def api_apply_many():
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

    conn = get_db()
    applied = []

    for slug in slugs:
        applied.extend(tags.apply_tag(conn, place_id, slug))

    return jsonify({
        "applied": sorted(set(applied)),
        "progress": tags.tagging_progress(conn),
    })


@tagging_bp.route("/tags/bulk/", methods=["POST"])
def bulk():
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
def list_picker():
    """
    Shows the screen for choosing which lists the app pays attention to

    Excluding a list never deletes anything. It drops the list from the
    filter chips, keeps its places out of the tagging queue, and hides
    them from search, all of which is reversible from this same screen.

    Args:
        None

    Returns:
        str: Rendered HTML, or a redirect after saving
    """
    conn = get_db()

    if request.method == "POST":
        included = {int(v) for v in request.form.getlist("include") if v.isdigit()}
        lists.save_picks(conn, included)
        return redirect(url_for("tagging.dashboard"))

    buckets = lists.picker_buckets(conn)

    # Render the running total server side too, so the bar never shows a
    # zero before the script has counted the boxes
    starting = [entry for bucket in buckets for entry in bucket["lists"]
                if entry["included"]]

    # Count each place once, even when it sits on several ticked lists
    start_places = set()
    for entry in starting:
        start_places.update(i for i in entry["place_ids"].split(",") if i)

    return render_template(
        "main/lists.html",
        buckets=buckets,
        stats=lists.inclusion_stats(conn),
        start_lists=len(starting),
        start_places=len(start_places),
    )


@tagging_bp.route("/lists/<slug>/")
def list_detail(slug):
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


def _old_list_detail(list_id):
    """
    Shows one list on a map, with its places underneath

    Places that have not been resolved to coordinates yet are listed
    separately rather than silently left off the map, so the map never
    quietly under-reports what is on the list.

    Args:
        list_id (int): The list row id

    Returns:
        str: Rendered HTML, or a redirect when the list is gone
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

    # A doubtful match stays off the map until you have confirmed it, since
    # a wrong pin sends you to a wrong address
    def is_trusted(place):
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

    mapped = [p for p in places if is_trusted(p)]
    unmapped = [p for p in places if not is_trusted(p)]

    # Everything the map needs, kept out of the template's markup
    markers = [
        {
            "name": p["name"],
            "lat": p["lat"],
            "lng": p["lng"],
            "note": (p["note"] or "")[:180],
            "address": p["address"] or "",
            "tags": p["tag_names"] or "",
            "media": p["media_url"] or "",
            "maps": p["maps_url"] or "",
            "score": p["match_score"],
        }
        for p in mapped
    ]

    return render_template(
        "main/list_detail.html",
        list_row=dict(row),
        places=places,
        mapped=mapped,
        unmapped=unmapped,
        markers=markers,
    )


@tagging_bp.route("/map/")
def map_view():
    """
    Redirects the old map URL to the home screen it became

    The map used to be a second screen you switched to from a list of
    cards. It is the whole app now and lives at "/", so a bookmark or an
    old link to /map/ lands there with its filters intact.

    Args:
        None

    Returns:
        Response: Permanent redirect to the home screen
    """
    return redirect(url_for("main.index", **request.args.to_dict(flat=False)), 301)


def render_map():
    """
    Builds the home screen, a filtered map with a card per place

    Called by main.index, which owns the "/" route. Judging whether a
    place belongs is far easier as a pin than as a row of text, which is
    the whole reason this screen exists.

    Every filter, list and tag included, is a query parameter
    (?list=a&list=b&tag=c). Only a place's own listing page is a
    permalink.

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

    list_slugs = slug_params("list")
    tag_slugs = slug_params("tag")
    source_slugs = slug_params("source")
    location_slugs = slug_params("location")

    # "Near me" is the device's own coordinates, written into the form
    # by app.js after a geolocation prompt (see the Near me section
    # there). Garbage or unparseable input is treated as absent rather
    # than passed through, so a hand-edited URL can't leave the "near
    # me" chip showing with nothing actually sorted.
    near = mapview.parse_near(request.args.get("near"))
    near_value = request.args.get("near") if near else ""

    # "Update" is the map's own current bounds, written into the form
    # by app.js when that button is tapped (see the "Search this area"
    # section there). Near me and Update are alternate ways to anchor
    # the same closest-first sort (device location, or whatever's on
    # screen), so app.js keeps them mutually exclusive on the client
    # side; near takes precedence here too, on the off chance a
    # hand-edited URL carries both.
    viewport = mapview.parse_viewport(request.args.get("viewport"))
    viewport_value = request.args.get("viewport") if viewport else ""

    # The exact camera Update was tapped from. See parse_map_view()'s
    # own docstring for why this rides alongside viewport rather than
    # being derived from it. Only meaningful paired with viewport
    # itself: a bare "view" with no "viewport" (a hand-edited URL, or a
    # stale field left over from before near me cleared it) has nothing
    # to confirm it against, so it's dropped rather than trusted on its
    # own, via `if viewport else None` below rather than `map_view`'s own
    # truthiness.
    map_view = mapview.parse_map_view(request.args.get("view"))

    # The page of the card gallery to show. See mapview.paginate_places()
    # for the pagination itself and its own docstring for why only the
    # cards paginate, never the map. A bad or missing value falls back to
    # page 1 rather than erroring; paginate_places() clamps it into range
    # regardless, so a stale ?page= left over from a longer result set
    # can't strand you on a blank page once a filter narrows things down.
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    query = (request.args.get("q") or "").strip() or None

    # The Sort toggle (see map.html) only ever sends these two together,
    # and only from its own fixed <select> options, so a sort_by that
    # isn't one of mapview's own keys, or that's missing its matching
    # sort_dir, is treated as sort being off altogether -- the plain
    # A-to-Z default -- rather than a hand-edited URL reaching some
    # half-applied ordering by typo. The query params themselves are
    # "sort-by"/"sort-dir", hyphenated; mapview's own sort_by/sort_dir
    # stay underscored, since those are Python keyword arguments, not
    # URL text, and can't take a hyphen at all.
    sort_by = request.args.get("sort-by")
    sort_dir = request.args.get("sort-dir")

    if sort_by not in mapview.SORT_BY_SQL or sort_dir not in mapview.SORT_DIR_SQL:
        sort_by = None
        sort_dir = None

    # Default to hiding what you removed. Seeing your own rejections on
    # every pass is the wrong default; wanting to look back at them is the
    # occasional case, so that is what the toggle is for.
    show_excluded = request.args.get("show_removed") == "1"

    exclude = [e for e in request.args.getlist("exclude") if e]

    # Opening the app cold starts you on the defaults above, which now
    # means every list with nothing excluded. Keyed on the query string
    # being completely empty, which is what a bare visit to "/" looks
    # like. Both defaults are empty now, so a cold open and a deliberate
    # clear render the same page. The browser alone tells the two apart,
    # to decide whether to start Use my location (see CLEARED_KEY in
    # app.js).
    all_lists = search.all_lists(conn)

    if not request.args:
        known = {row["slug"] for row in all_lists}
        list_slugs = [slug for slug in DEFAULT_LISTS if slug in known]
        exclude = list(DEFAULT_EXCLUSIONS)

    # The same Include filters the card view offers, so the two screens
    # are two renderings of one filtered collection
    has_media = request.args.get("media") == "1"
    include_free = request.args.get("include_free") == "1"

    # Visited, Never visited, and Missing Google info are for the
    # signed-in accounts only, so map.html
    # hides their switches from everyone else. Ignored here too, so a
    # link carrying one never narrows a signed-out visitor's map by a
    # filter they can't see or turn off.
    signed_in = is_logged_in()
    unvisited = signed_in and request.args.get("unvisited") == "1"
    visited = signed_in and request.args.get("visited") == "1"
    missing_google_info = signed_in and request.args.get("missing_info") == "1"

    def parsed_price_bound(name):
        """
        Reads a price-level query parameter and keeps it only when it is 1 to 4

        Args:
            name (str): The query parameter name to read

        Returns:
            int: The price level, or None when missing or out of range
        """
        raw = request.args.get(name)
        if raw and raw.isdigit() and 1 <= int(raw) <= 4:
            return int(raw)
        return None

    price_min = parsed_price_bound("price_min")
    price_max = parsed_price_bound("price_max")

    # The search box is a keyword search. With no switches on, every word
    # you type has to appear somewhere in a place's text, matched partially
    # and without regard to case, so "tech" finds techno and technical too.
    # Aa, ab, and .* each tighten that: any of them on reads the whole box
    # as one pattern instead (see mapview.literal_match_ids).
    #
    # 2026-10-03: this used to hand the box to a language model to split
    # into a place type, a price cap, and "vibes". Vibes only reordered
    # results, so a word the model filed as a vibe was dropped from the
    # search entirely, and "tech" returned the whole library. Removed.
    match_case = request.args.get("case") == "1"
    whole_word = request.args.get("word") == "1"
    use_regex = request.args.get("re") == "1"
    literal = match_case or whole_word or use_regex

    only_ids = None
    bad_pattern = False
    preview_matcher = None

    if query and literal:
        only_ids = mapview.literal_match_ids(
            conn, query, match_case=match_case,
            whole_word=whole_word, regex=use_regex,
        )

        if only_ids is not None:
            # The same pattern again, so the excerpt on each card is cut
            # around what actually matched rather than around a literal
            # search for the characters "^The"
            preview_matcher = mapview.literal_matcher(
                query, match_case, whole_word, use_regex
            )

        if only_ids is None:
            # An unfinished regex is a typo mid-thought, not a search
            # that found nothing, and the box says so rather than
            # showing an empty map as if the answer were zero
            bad_pattern = True
            only_ids = []
    elif query:
        only_ids = mapview.keyword_match_ids(conn, query)

    # The highlighter underlines exactly what was searched for: the whole
    # pattern under a switch, each keyword otherwise
    terms = [query] if (query and literal) else mapview.keyword_terms(query)

    # REVERTED 2026-08-31: a places-always-visible-on-the-map version of
    # this lived here for a few hours so a drawn polygon could catch a
    # removed place and put it back. It was wrong. A place you removed
    # is often removed BECAUSE its pin is bad (a wrong-city geocode, a
    # closed location), and putting it back on the map, greyed or not,
    # both looked like the delete had silently undone itself AND, worse,
    # dragged fitBounds() out to fit its bad coordinates, distorting the
    # whole map's zoom around a single outlier (see
    # tests/test_render_map.py, which asserts a removed place is absent
    # from markers, so keep this guarded before touching it again). The
    # map's markers go back to matching the card list exactly: both
    # respect show_excluded, so a removed place has no pin unless you're
    # deliberately looking at the removed pile.
    places = mapview.filtered_places(
        conn, list_slugs, tag_slugs, query, show_excluded,
        has_media=has_media, unvisited_only=unvisited, visited_only=visited,
        price_level_min=price_min, price_level_max=price_max,
        include_free=include_free,
        source_kinds=source_slugs or None,
        only_ids=only_ids,
        missing_google_info=missing_google_info,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    # Location narrows like every other Include filter, so it runs before
    # `before` is captured, since the hit_cap check further down (see
    # render_template()) reads it as the pre-Exclude count, the same one
    # the 5,000-row cap in filtered_places() would have applied against
    places = mapview.apply_locations(places, location_slugs)
    before = len(places)
    places = mapview.apply_exclusions(places, exclude)

    # The count the <title>/description describe (see seo.search_page_seo
    # below) is captured here, before near-me/viewport narrow `places`
    # further. Those two are session-specific (a device's own location,
    # whatever the map happened to be zoomed to) and dropped from the
    # canonical URL entirely, so the count a search engine sees should
    # describe the same list/tag-filtered set the canonical URL points
    # at, not whatever happened to be on screen for the visit that
    # triggered a crawl.
    seo_count = len(places)

    # "Near me" and "Update" are both a zoom-and-filter, not just a
    # sort: each narrows to matches near its own point (device
    # location, or the map's own current bounds), sorted closest
    # first, and the map/card gallery/count all key off this same
    # places list afterward. Both are uncapped for the same reason.
    # Each is already exactly what's inside a real geographic box, so
    # there's nothing left to reconcile. Update's box is whatever the
    # map was just zoomed to; near me's is built around the device
    # itself (see near_me_matches()'s own docstring for why a fixed
    # box beats a fixed headcount, which is what used to stand in here
    # before this box existed). near wins if a hand-edited URL somehow
    # carries both.
    near_result = None
    if near:
        near_result = mapview.near_me_matches(places, *near)
        places = near_result["places"]
    elif viewport:
        near_result = mapview.viewport_matches(places, viewport)
        places = near_result["places"]

    # Near me always widens its own search box until something turns up
    # (see near_me_matches()'s own docstring), so it can only ever come
    # back with nothing if the filters already zeroed out `places`
    # before it ran. Update has no such widening: zoom in far enough
    # and the box it reads off the map can genuinely hold nothing.
    # Either way the map stays up now (see map.html), empty of pins,
    # with a notice modal over it. The viewport_empty flag only decides which
    # copy that modal shows (Update's "pan or zoom out" reads oddly for
    # a plain filter mismatch, and vice versa).
    viewport_empty = bool(viewport) and not places

    # The camera an empty map opens on. Update's own exact camera wins
    # when there is one (view.tojson on the client re-centers there
    # instead of re-deriving a view with fitBounds, which would have
    # nothing to fit anyway). Any other result with nothing to fit
    # bounds to (an empty `places`, or a `places` that isn't empty but
    # holds no TRUSTED match, see the trusted flag in
    # mapview.filtered_places()) has no camera of its own to reopen
    # on, so it falls back to a standing wide view of the city rather
    # than leaving the map with nowhere to point.
    #
    # 2026-09-03: this used to key off `not places` alone. A search that
    # matched one real place with no confirmed location yet (pending
    # review, or too low a match_score to trust the geocode) left
    # `places` non-empty (one card, one "1 Listing" count) but zero
    # TRUSTED rows, so `markers` below came back empty too. app.js only
    # creates the map at all `if (places.length || mapView)` (its
    # `places` is this response's `markers`, not the fuller list here),
    # so with neither, the map never rendered: no tiles, no pins, no
    # notice modal, nothing. That was the exact "just no map" state that must
    # never happen. Checking every place's trusted flag, not just
    # whether the list is empty, is what keeps `mapView` populated for
    # that case too.
    if viewport and map_view:
        resolved_map_view = list(map_view)
    elif not any(place["trusted"] for place in places):
        resolved_map_view = mapview.DEFAULT_MAP_VIEW
    else:
        resolved_map_view = None

    # Only the card gallery paginates. The map's own marker set (built
    # from the full `places` list below) always carries every pin that
    # matches the current filters, whichever page of cards is showing
    # alongside it. See mapview.paginate_places()'s own docstring.
    page_result = mapview.paginate_places(places, page=page)
    page_places = page_result["places"]

    # Why this place answered that search, ready for the card to fold
    # away. Only built for the page actually shown, since match_preview is a
    # card-only affordance, so there's no reason to compute it for
    # places that won't render on this load.
    for place in page_places:
        place["match_preview"] = mapview.match_preview(
            place, terms, matcher=preview_matcher
        )

    # Sorted and deduped, independent of selected_lists/selected_tags
    # below. Those stay in whatever order the URL carried them
    # (checkbox render order depends on it), but the canonical URL and
    # the <title>/description need one stable order regardless of how
    # the query string happened to list them, or ?list=b&list=a and
    # ?list=a&list=b would read as two different canonical pages for
    # what is exactly the same result set. See services.seo.
    # search_page_seo and app.py's canonical_url().
    canonical_lists = sorted(set(list_slugs))
    canonical_tags = sorted(set(tag_slugs))
    seo_title, seo_description = seo.search_page_seo(
        conn, canonical_lists, canonical_tags, seo_count
    )

    return render_template(
        "main/map.html",
        seo_title=seo_title,
        seo_description=seo_description,
        canonical_lists=canonical_lists,
        canonical_tags=canonical_tags,
        places=places,
        page_places=page_places,
        page=page_result["page"],
        total_pages=page_result["total_pages"],
        card_page_size=mapview.CARD_PAGE_SIZE,
        exclusions=mapview.EXCLUSIONS,
        locations=mapview.LOCATIONS,
        selected_locations=location_slugs,
        sort_by=sort_by,
        sort_dir=sort_dir,
        near_value=near_value,
        near_point=list(near) if near else None,
        viewport_value=viewport_value,
        map_view=resolved_map_view,
        viewport_empty=viewport_empty,
        near_total=near_result["total"] if near_result else 0,
        removed_count=mapview.removed_count(conn),
        available=mapview.available_filters(conn, exclude, query, only_ids),
        selected_exclusions=exclude,
        hit_cap=before >= 5000,
        stats=mapview.map_stats(conn, places),
        markers=[
            {"id": p["id"], "name": p["name"], "lat": p["lat"], "lng": p["lng"],
             "excluded": bool(p["excluded"]), "lists": ", ".join(p["lists"]),
             "tags": ", ".join(p["tags"]), "address": p["address"] or "",
             "note": (p["note"] or "")[:160], "slug": p["slug"]}
            for p in places if p["trusted"]
        ],
        all_lists=all_lists,
        tag_groups=tags.grouped_tags(conn),
        selected_lists=list_slugs,
        selected_tags=tag_slugs,
        selected_sources=source_slugs,
        query=query or "",
        search_terms=terms,
        match_case=match_case,
        whole_word=whole_word,
        use_regex=use_regex,
        bad_pattern=bad_pattern,
        show_excluded=show_excluded,
        has_media=has_media,
        unvisited=unvisited,
        visited=visited,
        price_min=price_min,
        price_max=price_max,
        include_free=include_free,
        missing_google_info=missing_google_info,
    )


@tagging_bp.route("/admin/no-pin/")
def no_pin_view():
    """
    Lists every place still waiting on a confirmed location, as plain cards

    The map view's own "no pin" count is scoped to whatever list, tag,
    and filter selections happen to be active there, so it never shows
    the whole picture in one place. This pulls every included place,
    unfiltered, and keeps only the ones still needing your attention.

    "Confirmed" here is broader than "has a pin to draw" (mapview's
    trusted flag): a place with no numbered address at all (a
    trailhead, an overlook, a spot only ever described by its cross
    streets) will never get a Google match or coordinates, so
    requiring a literal pin left it nagging you forever even after you
    told the app exactly where it is. review_status == accepted (set
    by resolver.mark_okay on the Review screen, or by saving any
    non-blank address here, per edit_address) counts as confirmed
    too, pin or no pin, and drops a place off this screen for good.

    Before rendering, any remaining place carrying a hand-pasted map
    link gets that link's coordinates adopted as its pin (see
    resolver.adopt_pin_from_maps_url). Links pasted before that
    mechanism existed would otherwise leave their places stranded here
    despite you having already told the app exactly where they are.

    Args:
        None

    Returns:
        str: Rendered HTML for the no-pin admin screen
    """
    conn = get_db()
    places = mapview.filtered_places(conn)
    no_pin = [
        p for p in places
        if not p["trusted"] and p["review_status"] != "accepted"
    ]

    healed = {
        p["id"] for p in no_pin
        if p.get("maps_url_override")
        and resolver.adopt_pin_from_maps_url(conn, p["id"], p["maps_url_override"])
    }
    if healed:
        no_pin = [p for p in no_pin if p["id"] not in healed]

    return render_template("main/no_pin.html", places=no_pin)


@tagging_bp.route("/admin/link-sweep/")
def link_sweep_view():
    """
    Reviews every note whose bare address can become a [label](url) link

    A one-time cleanup screen: every note still carrying a plain,
    unlinked http(s) address gets a proposed before/after side by side,
    so the rewrite (see services/link_sweep.py) can be checked for
    anything that reads wrong before it's actually saved. Nothing here
    writes to the database -- that's apply_link_sweep below, and only
    for whichever rows get checked and submitted.

    Args:
        None

    Returns:
        str: Rendered HTML for the link-sweep review screen
    """
    conn = get_db()
    candidates = link_sweep.find_sweep_candidates(conn)
    applied = link_sweep.find_applied_for_qa(conn)
    return render_template(
        "main/link_sweep.html",
        candidates=candidates,
        applied=applied,
        verified_count=link_sweep.count_verified(conn),
        updated=request.args.get("updated", type=int),
        unhidden=request.args.get("unhidden", type=int),
    )


@tagging_bp.route("/admin/link-sweep/apply", methods=["POST"])
def link_sweep_apply():
    """
    Writes the reviewed rewrite for every place checked on the sweep screen

    Args:
        None

    Returns:
        Response: Redirect back to the sweep screen, reporting how many
            notes were rewritten
    """
    place_ids = [int(v) for v in request.form.getlist("place_id") if v.isdigit()]
    updated = link_sweep.apply_link_sweep(get_db(), place_ids)
    return redirect(url_for("tagging.link_sweep_view", updated=updated))


@tagging_bp.route("/admin/link-sweep/qa/<int:place_id>", methods=["POST"])
def link_sweep_qa(place_id):
    """
    Marks one swept note as verified, hiding it from the sweep screen

    Called by the QA checkbox, which hides its row in place without a
    page reload. Verified only hides the row; the note itself is
    untouched, and Unhide all brings it back.

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON {"ok": bool}
    """
    ok = link_sweep.mark_verified(get_db(), place_id)
    return jsonify({"ok": ok}), (200 if ok else 404)


@tagging_bp.route("/admin/link-sweep/unhide", methods=["POST"])
def link_sweep_unhide():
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
def legacy_map_filter_paths(list_path=None, tag_path=None):
    """
    Redirects the retired path-segment map URLs to their query form

    Same reversal as the search screen's legacy_filter_paths: filters
    are query parameters now, and only listing pages are permalinks.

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


@tagging_bp.route("/api/places/exclude/", methods=["POST"])
def api_exclude():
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
    conn = get_db()
    changed = mapview.set_excluded(conn, ids, excluded)

    return jsonify({"changed": changed, "excluded": excluded, "ids": ids})


@tagging_bp.route("/api/places/restore-filtered/", methods=["POST"])
def api_restore_filtered():
    """
    Puts back every place matching the current list, tag, and source filters and exclusion chips

    Applies whether or not a place currently has a pin.

    "Undo selection" on the map needs this precisely because a removed
    place has no pin by default (see render_map()). The client's own
    markers dict, which every other bulk action reads from, was never
    told those places exist, so it can never restore them. This answers
    the same question against the database instead: "everything the
    filters at the top of the page currently match", independent of
    what any one page load happened to render.

    Deliberately narrower than render_map()'s own filtering: it reads
    list/tag/source and the exclusion chips, the same structural filters
    the URL always carries, but not the free-text search box or the
    media/unvisited/price toggles. Undo selection is meant to answer
    "put back what I excluded while working this list/tag/area", not to
    re-run a natural-language search server round trip on every click.

    Args:
        None

    Returns:
        Response: JSON carrying how many rows changed
    """
    from blueprints.main.routes import slug_params

    list_slugs = slug_params("list")
    tag_slugs = slug_params("tag")
    source_slugs = slug_params("source")
    exclude = [e for e in request.args.getlist("exclude") if e]

    conn = get_db()
    places = mapview.filtered_places(
        conn, list_slugs, tag_slugs, None, show_excluded=True,
        source_kinds=source_slugs or None,
    )
    places = mapview.apply_exclusions(places, exclude)
    ids = [p["id"] for p in places]

    changed = mapview.set_excluded(conn, ids, False)

    return jsonify({"changed": changed, "count": len(ids)})


@tagging_bp.route("/lists/<slug>/edit/", methods=["GET", "POST"])
def edit_list(slug):
    """
    Renames a list and edits its blurb

    Args:
        slug (str): The list's keyword URL

    Returns:
        str: Rendered HTML, or a redirect after saving
    """
    conn = get_db()

    row = conn.execute("SELECT * FROM lists WHERE slug = ?", (slug,)).fetchone()

    if not row:
        return redirect(url_for("tagging.list_picker"))

    list_id = row["id"]
    error = None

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
def closures_view():
    """
    Lists saved places Google reports as closed

    Args:
        None

    Returns:
        str: Rendered HTML for the closures screen
    """
    conn = get_db()
    places = closures.closed_places(conn)

    return render_template(
        "main/closures.html",
        places=places,
        permanent=[p for p in places if p["business_status"] == "CLOSED_PERMANENTLY"],
        temporary=[p for p in places if p["business_status"] == "CLOSED_TEMPORARILY"],
    )


@tagging_bp.route("/closures/remove/", methods=["POST"])
def remove_closed():
    """
    Removes closed places for good, either one or a whole group

    Google already reports these as gone, so there's nothing to keep a
    soft-excluded row around for the way there is for a place you're
    only unsure about. This deletes the row outright (see
    resolver.delete_place), with no undo.

    Args:
        None

    Returns:
        Response: Redirect back to the closures screen
    """
    conn = get_db()
    scope = request.form.get("scope")

    if scope in ("permanent", "temporary", "all"):
        wanted = {
            "permanent": ("CLOSED_PERMANENTLY",),
            "temporary": ("CLOSED_TEMPORARILY",),
            "all": ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"),
        }[scope]

        ids = [p["id"] for p in closures.closed_places(conn)
               if p["business_status"] in wanted]
    else:
        try:
            ids = [int(request.form.get("place_id"))]
        except (TypeError, ValueError):
            ids = []

    for place_id in ids:
        resolver.delete_place(conn, place_id)

    return redirect(url_for("tagging.closures_view", removed=len(ids)))


@tagging_bp.route("/places/<int:place_id>/note/", methods=["POST"])
def edit_note(place_id):
    """
    Saves an edited note

    The writing itself is notes.save()'s, which every note-writer in the
    app goes through. See it for the search-index and empty-note rules.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """
    notes.save(get_db(), place_id, request.form.get("note"))
    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/ai-guess/delete/", methods=["POST"])
def delete_ai_guess(place_id):
    """
    Deletes the AI's guessed description for one place

    The guess exists to fill a hole Google left, but a wrong or useless
    one is worse than the hole. The WHERE guard means this can only
    ever delete an ai_inferred description, since a real Google description
    shares the same column and must be untouchable from here.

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

    # The deleted guess was searchable text, so drop it from the index too
    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)

    conn.commit()

    return redirect(request.referrer or url_for("tagging.dashboard"))


@tagging_bp.route("/places/<int:place_id>/address/", methods=["POST"])
def edit_address(place_id):
    """
    Saves a hand-corrected address

    The lookup writes most addresses, but when it matched the wrong
    listing or found nothing, the address you know is better than the
    one Google guessed. An emptied field clears the address rather than
    storing an empty string.

    A place with no numbered street address at all (a trailhead, a
    scenic overlook, a spot only ever described by its cross streets)
    will never get a Google match or a pin, so it was stuck on the No
    Pin screen forever even after you told the app exactly where it is.
    Saving ANY non-blank address here, cross streets included, marks
    review_status accepted the same way resolver.mark_okay does for the
    Review screen, so a hand-confirmed location is what graduates a
    place off No Pin, not a literal lat/lng pin. Clearing the address
    back to blank leaves review_status alone rather than un-confirming
    it, since there is nothing to un-confirm from an empty field.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """
    conn = get_db()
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
def edit_place_lists(place_id):
    """
    Adds a place to a list, takes it off one, or files it onto a new list

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back, carrying any error to display
    """
    conn = get_db()
    action = request.form.get("action")
    error = None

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
def edit_map_link(place_id):
    """
    Saves, or clears, a hand-typed override for this place's Open in Maps link

    The automatic link (place id, then the saved link, then bare
    coordinates, per app.py's maps_link()) is right for most places, but
    the wrong branch of a chain or a place id that resolved to the wrong
    location needs an escape hatch. A URL pasted in here always wins.
    Clearing it goes back to whatever the automatic link would build.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """
    conn = get_db()
    override = (None if request.form.get("clear")
                else (request.form.get("maps_url_override") or "").strip() or None)

    conn.execute(
        "UPDATE places SET maps_url_override = ?, updated_at = datetime('now')"
        " WHERE id = ?",
        (override, place_id),
    )
    conn.commit()

    # A pasted link is the last word on this listing: its coordinates
    # become the pin, AND the entity it names has its details (rating,
    # hours, type, amenities) fetched fresh. Adopting only the pin here
    # (the old behavior) is exactly what left a listing filed under
    # the wrong Google entity showing none of what Google Maps shows, no
    # matter how many corrected links got pasted in. A link naming an
    # entity another listing already owns (a curated sub-spot like
    # "Riverside Park hill", whose only real link is the park's) still
    # gets the details; refresh_from_maps_url just leaves the Google id
    # with the listing that holds it.
    if override:
        resolver.refresh_from_maps_url(
            conn, place_id, override,
            api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
        )

    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/restroom/", methods=["POST"])
def edit_restroom(place_id):
    """
    Hand-sets whether a place has a restroom, overriding Google or the AI guess

    Google leaves this blank far more often than not, and the AI research
    step is only ever a guess, but you often just know, from having been
    there. Picking Yes or No here becomes the fact the app shows from now
    on; picking Unknown clears it back to unconfirmed. Either way it is
    recorded as user_confirmed, so a real answer never looks like an
    unconfirmed AI guess again.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """
    conn = get_db()
    choice = request.form.get("restroom")
    restroom = {"yes": 1, "no": 0}.get(choice)  # None for "unknown" or anything else
    source = "user_confirmed" if restroom is not None else None

    conn.execute(
        "UPDATE places SET restroom = ?, restroom_source = ?,"
        "                  updated_at = datetime('now') WHERE id = ?",
        (restroom, source, place_id),
    )

    # Restroom is one of the amenities in the search index. See
    # google_details.google_search_text().
    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)

    conn.commit()

    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/restroom/search/", methods=["POST"])
def search_restroom_ai(place_id):
    """
    Asks Claude to search the web for whether this place has a restroom

    The same way you'd search it by hand. See ai_lookup.lookup_restroom.

    Only an affirmative answer gets saved automatically, as
    restroom_source='ai_inferred' (see resolver.save_ai_inference, which
    only ever fills a field that is still genuinely empty). A no or an
    inconclusive answer is reported back but left for you to confirm
    through the Yes/No/Unknown picker above, since "no" is still a real
    claim worth a second look rather than something to write on Claude's
    say-so alone.

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON {status, verdict, note, applied}
    """
    conn = get_db()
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
        "status": "ok",
        "verdict": result["verdict"],
        "note": result["note"],
        "applied": applied,
    })


@tagging_bp.route("/places/<int:place_id>/rename/", methods=["POST"])
def rename_place(place_id):
    """
    Renames a place to whatever you actually call it

    Neither the name you saved nor the one Google returned has to win. The
    original is kept either way, so the place stays recognisable.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """
    conn = get_db()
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

            # Rebuild the search index on the new name, as a full rebuild
            # (not just the name) so any Google/AI text already on the
            # place survives (see
            # google_details.sync_place_search_text())
            from services.google_details import sync_place_search_text
            sync_place_search_text(conn, place_id)
            conn.commit()

    return redirect(request.referrer or url_for("tagging.review"))


@tagging_bp.route("/places/<int:place_id>/exclude/", methods=["POST"])
def exclude_place(place_id):
    """
    Removes one place for good, or restores a place some earlier action left soft-excluded

    Works from the tagging screen, a listing card, or a detail page.

    Removing now deletes the row outright (see resolver.delete_place)
    rather than the old reversible exclusion, so there is no undo and no
    "removed" pile to put it back from. Restoring (excluded=0) is only
    ever reachable for a place still marked excluded from before this
    changed, or from the map's bulk "Exclude all shown" / polygon-select
    tool, which is deliberately left working the old, reversible way
    (see api_exclude below), and restoring still just un-excludes it
    rather than deleting anything.

    Removing (not restoring) advances straight to the next untagged
    place, so a removal keeps a tagging pass moving instead of stranding
    you on the just-removed place's screen.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect to the next untagged place (when removing),
            back to where you came from (when restoring), or the
            dashboard when nothing is left to tag
    """
    conn = get_db()
    excluded = request.form.get("excluded") == "1"

    if excluded:
        resolver.delete_place(conn, place_id)
    else:
        mapview.set_excluded(conn, [place_id], False)

    if excluded:
        # A removal from a listing page names its own destination (the
        # search screen), since the page just removed no longer exists
        # to go back to and the mid-tagging-pass flow below would land
        # somewhere surprising. Only an in-app path is honored.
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
def remove_selected():
    """
    Removes a hand-picked batch of places for good, in one action

    The bulk counterpart to exclude_place's single removal. It uses the same
    resolver.delete_place underneath (a real hard delete, cascades,
    tombstoned for the other environments' next sync, no undo), just
    looped over however many checkboxes a "Select all" pass ticked.
    Anything not actually checked is left untouched; a request with no
    place_id at all is a no-op, not an error, since submitting with
    nothing selected is a plain click, not a mistake worth surfacing.

    Args:
        None

    Returns:
        Response: Redirect back to where the selection was made, with
            how many were removed appended as a query param
    """
    conn = get_db()

    ids = []
    for raw in request.form.getlist("place_id"):
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue

    for place_id in ids:
        resolver.delete_place(conn, place_id)

    wanted_next = request.form.get("next") or ""
    if wanted_next.startswith("/"):
        sep = "&" if "?" in wanted_next else "?"
        return redirect(f"{wanted_next}{sep}removed={len(ids)}")

    return redirect(url_for("tagging.no_pin_view", removed=len(ids)))


@tagging_bp.route("/places/<int:place_id>/adopt-name/", methods=["POST"])
def adopt_resolved_name(place_id):
    """
    Adopts the name Google Maps has on file, from the tagging screen

    The same rename the review queue offers for a weak match, made
    available here too, since a place can drift out of date (renamed or
    taken over) long after you already accepted it.

    Args:
        place_id (int): The place row id

    Returns:
        Response: Redirect back to where you came from
    """
    conn = get_db()
    resolver.rename_to_match(conn, place_id)

    return redirect(request.referrer or url_for("tagging.dashboard"))


@tagging_bp.route("/review/")
def review():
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
        **resolver.needs_review(conn),
    )


@tagging_bp.route("/review/<int:place_id>/<action>/", methods=["POST"])
def review_action(place_id, action):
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
        resolver.accept(conn, place_id)
    elif action == "rename":
        resolver.rename_to_match(conn, place_id)
    elif action == "reject":
        resolver.reject(conn, place_id)
    elif action == "consolidate":
        # A blank field means nothing to decide, so None tells
        # consolidate() to fall back to whichever row already had a
        # note, and to leave the name exactly as it already was
        note = request.form.get("note")
        name = request.form.get("name")
        resolver.consolidate(
            conn, place_id,
            note=note if note else None,
            name=name if name else None,
        )
    elif action == "mark_okay":
        # A label is required (see resolver.mark_okay's own docstring
        # for why). A blank one bounces back to the review screen with
        # the place still sitting right where it was, rather than
        # silently confirming it under whatever weak name it had.
        result = resolver.mark_okay(
            conn, place_id,
            name=request.form.get("name"),
            address=request.form.get("address"),
        )
        if result.get("error"):
            return redirect(url_for("tagging.review", label_error=result["error"]))
    elif action == "remove":
        resolver.delete_place(conn, place_id)

    return redirect(url_for("tagging.review"))


@tagging_bp.route("/review/consolidate-group/", methods=["POST"])
def consolidate_group():
    """
    Folds every duplicate of one place into it in a single submit

    A place saved three times over shows up as three separate cards, and
    this is what lets one click clear all three rather than sending you
    back to the review screen after each one.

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
        resolver.consolidate_many(
            conn, ids,
            note=note if note else None,
            name=name if name else None,
        )

    return redirect(url_for("tagging.review"))


@tagging_bp.route("/tags/archive/", methods=["POST"])
def archive():
    """
    Hides a list, or brings it back

    An archived list keeps all its places and tags. It simply stops
    appearing as a filter chip and stops feeding the tagging queue, which
    is what you want for lists like Medical or Former Addresses that are
    not outings.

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

    # Mark it decided as well, so the picker treats this as your choice
    # rather than re-guessing the list from its name next time you open it
    conn.execute(
        "UPDATE lists SET archived = ?, decided = 1 WHERE id = ?",
        (1 if now_hidden else 0, list_id),
    )
    conn.commit()
    lists.write_selections(conn)

    # Hand the dashboard what it needs to offer an undo, since hiding the
    # wrong list should cost one click to reverse rather than a trip to
    # the picker and back
    if now_hidden:
        return redirect(url_for("tagging.dashboard",
                                hid=list_id, name=row["name"]))

    return redirect(url_for("tagging.dashboard"))


@tagging_bp.route("/tags/new/", methods=["POST"])
def new_tag():
    """
    Creates a tag from the tags dashboard

    Args:
        None

    Returns:
        Response: Redirect back, carrying any error to display
    """
    from pathlib import Path

    conn = get_db()
    result = tags.add_tag(
        conn,
        request.form.get("name"),
        request.form.get("group_slug"),
        Path(current_app.root_path) / "taxonomy.json",
    )

    if result.get("error"):
        return redirect(url_for("tagging.dashboard", tag_error=result["error"]))

    return redirect(url_for("tagging.dashboard", tag_added=result["name"]))


@tagging_bp.route("/tags/reseed/", methods=["POST"])
def reseed():
    """
    Reloads the vocabulary from taxonomy.json without losing assignments

    Args:
        None

    Returns:
        Response: Redirect back to the dashboard
    """
    from pathlib import Path

    conn = get_db()
    tags.seed_tags(conn, Path(current_app.root_path) / "taxonomy.json")

    return redirect(url_for("tagging.dashboard"))
