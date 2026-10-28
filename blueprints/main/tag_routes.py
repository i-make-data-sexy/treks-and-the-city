# ========================================================================
#   About This File
# ========================================================================

"""
The tagging dashboard and the routes that apply, add, archive, or reseed tags, plus the back link the tag page shows.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from urllib.parse import urlparse

# Third party
from flask import jsonify, redirect, render_template, request, Response, url_for

# Local
from blueprints.main.tagging import tagging_bp
from services                import lists, suggest, tags
from services.db             import get_db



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
#   Tag Routes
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