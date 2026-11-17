# ========================================================================
#   About This File
# ========================================================================

"""
Walks at /walks/: the Walks page, each walk's public page with its stops
in order on a map, and an editor (behind the admin role, same as the rest
of tagging_bp) where you reorder, add, and drop stops, write the intro,
rename, copy, or delete the walk. Every edit saves straight into the walk.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import (current_app, jsonify, redirect, render_template,
                    request, Response, url_for)

# Local
from blueprints.main.tagging import tagging_bp
from services                import place_picker, quick_saves, walks, walk_directions
from services.db             import get_db
from services.list_slugs     import current_slug



# ========================================================================
#   Shared Helpers
# ========================================================================

def _stops_json(conn, walk_id: int) -> Response:
    """
    Answers an editor action with the walk's stops as they now stand

    Args:
        conn: Open database connection
        walk_id (int): The walk row id

    Returns:
        Response: JSON {"status": "ok", "stops": [...], "total_miles": ...}
    """

    stops = walks.ordered_stops(conn, walk_id)
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


def _list_choices(conn) -> list:
    """
    Reads every list a new stop can be filed under, by name

    Args:
        conn: Open database connection

    Returns:
        list: List dicts (id, name)
    """

    return [dict(r) for r in conn.execute(
        "SELECT id, name FROM lists WHERE archived = 0 ORDER BY name COLLATE NOCASE"
    ).fetchall()]



# ========================================================================
#   The Walks Page
# ========================================================================

@tagging_bp.route("/walks/")
def walks_index() -> str:
    """
    Lists every walk

    Args:
        None

    Returns:
        str: Rendered HTML
    """

    return render_template(
        "main/walks.html",
        walks      = walks.list_walks(get_db()),
        walk_error = request.args.get("walk_error"),
    )


@tagging_bp.route("/walks/new/", methods=["POST"])
def walk_new() -> Response:
    """
    Starts a new, empty walk and opens its editor

    Args:
        None

    Returns:
        Response: A redirect to the new walk's editor, or back to the Walks page with an error
    """

    result = walks.create_walk(get_db(), request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walks_index", walk_error=result["error"]))

    return redirect(url_for("tagging.walk_edit", slug=result["slug"]))



# ========================================================================
#   A Walk's Public Page
# ========================================================================

@tagging_bp.route("/walks/<slug>/")
def walk_view(slug: str) -> str | Response:
    """
    Shows one walk's stops in order on a map, with its intro paragraph

    Args:
        slug (str): The walk's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect to the Walks page when the slug is unknown
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return redirect(url_for("tagging.walks_index"))

    stops = walks.ordered_stops(conn, walk["id"])
    route = walk_directions.walking_route(
        current_app.config.get("GOOGLE_MAPS_API_KEY"), stops, walk["id"],
    )

    for stop, leg in zip(stops, walk_directions.legs_by_stop(stops, route)):
        stop["leg_to_next"] = leg

    return render_template(
        "main/walk.html",
        walk_row    = walk,
        stops       = stops,
        total_miles = walks.total_miles(stops),
        route       = route,
    )


@tagging_bp.route("/lists/<slug>/walk/")
def legacy_walk_view(slug: str) -> Response:
    """
    Sends an old list-based walk URL to the walk it became, or to the list

    Args:
        slug (str): The old keyword URL

    Returns:
        Response: A permanent redirect
    """

    conn = get_db()
    now  = walks.current_walk_slug(conn, slug)

    if now:
        return redirect(url_for("tagging.walk_view", slug=now), code=301)

    list_slug = current_slug(conn, slug)
    if list_slug:
        return redirect(url_for("tagging.list_detail", slug=list_slug), code=301)

    return redirect(url_for("tagging.walks_index"), code=301)



# ========================================================================
#   The Editor
# ========================================================================

@tagging_bp.route("/walks/<slug>/edit/")
def walk_edit(slug: str) -> str | Response:
    """
    Shows the editor for a walk

    Args:
        slug (str): The walk's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect to the Walks page when the slug is unknown
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return redirect(url_for("tagging.walks_index"))

    stops = walks.ordered_stops(conn, walk["id"])

    return render_template(
        "main/walk-edit.html",
        walk_row    = walk,
        stops       = stops,
        total_miles = walks.total_miles(stops),
        lists       = _list_choices(conn),
        walk_error  = request.args.get("walk_error"),
        saved       = request.args.get("saved"),
    )


@tagging_bp.route("/walks/<slug>/edit/reorder/", methods=["POST"])
def walk_edit_reorder(slug: str) -> Response:
    """
    Renumbers the walk's stops to match a new order

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON with the walk's stops, or a 404/400 with an error
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    place_ids = (request.get_json(silent=True) or {}).get("place_ids") or []
    if not place_ids:
        return jsonify({"error": "Nothing to reorder"}), 400

    walks.reorder_stops(conn, walk["id"], place_ids)
    return _stops_json(conn, walk["id"])


@tagging_bp.route("/walks/<slug>/edit/remove/", methods=["POST"])
def walk_edit_remove(slug: str) -> Response:
    """
    Drops one stop from the walk

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON with the walk's stops, or a 404/400 with an error
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    place_id = (request.get_json(silent=True) or {}).get("place_id")
    if not place_id:
        return jsonify({"error": "Nothing to remove"}), 400

    walks.remove_stop(conn, walk["id"], place_id)
    return _stops_json(conn, walk["id"])


@tagging_bp.route("/walks/<slug>/edit/log/", methods=["POST"])
def walk_edit_log(slug: str) -> Response:
    """
    Logs the Google places checked in the add-a-stop search, same path a pasted link takes

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON {"status": "ok", "picks": [...], "failed": int}, each pick saying whether the library already has it, or a 404/400 with an error
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    raw_ids = (request.get_json(silent=True) or {}).get("place_ids") or []
    picks   = place_picker.clean_picks(raw_ids)

    if not picks:
        return jsonify({"error": "Check a place to log first"}), 400

    result = place_picker.log_picks(
        conn, picks, list_hint=None, note=None,
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    picked = []
    for save_id in result["save_ids"]:
        row     = conn.execute("SELECT * FROM quick_saves WHERE id = ?", (save_id,)).fetchone()
        preview = quick_saves.parse_preview(dict(row)) if row else None

        picked.append({
            "save_id":    save_id,
            "name":       (preview or {}).get("name") or "Unnamed place",
            "address":    (preview or {}).get("address"),
            "rating":     (preview or {}).get("rating"),
            "in_library": walks.library_place_for_save(conn, save_id) is not None,
        })

    return jsonify({"status": "ok", "picks": picked, "failed": result["failed"]})


@tagging_bp.route("/walks/<slug>/edit/commit/", methods=["POST"])
def walk_edit_commit(slug: str) -> Response:
    """
    Adds one logged pick to the walk, filing a place new to the library under the chosen list

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON with the walk's stops, or a 404/400 with an error
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    body    = request.get_json(silent=True) or {}
    save_id = body.get("save_id")

    if not save_id:
        return jsonify({"error": "Nothing to add"}), 400

    try:
        list_id = int(body.get("list_id") or 0) or None
    except (TypeError, ValueError):
        list_id = None

    result = walks.stop_place_for_save(
        conn, save_id, list_id, note=body.get("note"),
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    if result["status"] != "ok":
        return jsonify({"error": result["detail"]}), 400

    walks.add_stop(conn, walk["id"], result["place_id"])
    return _stops_json(conn, walk["id"])


@tagging_bp.route("/walks/<slug>/edit/description/", methods=["POST"])
def walk_edit_description(slug: str) -> Response:
    """
    Saves the walk's intro paragraph

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: A redirect back to the editor
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return redirect(url_for("tagging.walks_index"))

    walks.set_description(conn, walk["id"], request.form.get("description"))
    return redirect(url_for("tagging.walk_edit", slug=slug, saved="description"))


@tagging_bp.route("/walks/<slug>/edit/rename/", methods=["POST"])
def walk_edit_rename(slug: str) -> Response:
    """
    Renames the walk and moves its URL to match

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: A redirect to the editor at its new URL, or back with an error when the name is taken or blank
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return redirect(url_for("tagging.walks_index"))

    result = walks.rename_walk(conn, walk["id"], request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walk_edit", slug=slug, walk_error=result["error"]))

    return redirect(url_for("tagging.walk_edit", slug=result["slug"], saved="name"))


@tagging_bp.route("/walks/<slug>/edit/copy/", methods=["POST"])
def walk_edit_copy(slug: str) -> Response:
    """
    Saves a copy of the walk under a new name and opens the copy's editor

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: A redirect to the copy's editor, or back with an error
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if not walk:
        return redirect(url_for("tagging.walks_index"))

    result = walks.copy_walk(conn, walk["id"], request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walk_edit", slug=slug, walk_error=result["error"]))

    return redirect(url_for("tagging.walk_edit", slug=result["slug"], saved="copy"))


@tagging_bp.route("/walks/<slug>/edit/delete/", methods=["POST"])
def walk_edit_delete(slug: str) -> Response:
    """
    Deletes the walk, leaving its places in the library

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: A redirect to the Walks page
    """

    conn = get_db()
    walk = walks.get_walk(conn, slug)

    if walk:
        walks.delete_walk(conn, walk["id"])

    return redirect(url_for("tagging.walks_index"))