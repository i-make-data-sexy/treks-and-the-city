# ========================================================================
#   About This File
# ========================================================================

"""
Turns a saved list into a walking tour at /walks/<slug>/: a public page
with its stops in order on a map, and an editor (behind the admin role,
same as the rest of tagging_bp) where you reorder, add, and drop stops,
write the intro, rename the walk, or save a copy. Every edit saves
straight into the walk. The old /lists/<slug>/walk/ URLs redirect here.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import (current_app, jsonify, redirect, render_template,
                    request, Response, url_for)

# Local
from blueprints.main.tagging import tagging_bp
from services    import place_picker, quick_saves, walks
from services.db import get_db



# ========================================================================
#   Finding the Walk Behind a Slug
# ========================================================================

def _resolve_walk(slug: str):
    """
    Looks up the list a walk's slug points to

    Args:
        slug (str): The list's keyword URL

    Returns:
        sqlite3.Row | None: The list row, or None when the slug is unknown
    """

    return get_db().execute(
        "SELECT * FROM lists WHERE slug = ? AND draft_of IS NULL", (slug,)
    ).fetchone()



# ========================================================================
#   The Public Walk Page
# ========================================================================

@tagging_bp.route("/walks/")
def walks_index() -> str:
    """
    Lists every walk switched on for the Walks page

    Args:
        None

    Returns:
        str: Rendered HTML
    """

    return render_template("main/walks.html", walks=walks.list_walks(get_db()))


@tagging_bp.route("/walks/<slug>/")
def walk_view(slug: str) -> str | Response:
    """
    Shows one walk's stops in order on a map, with its intro paragraph

    Args:
        slug (str): The list's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect when the slug is unknown
    """

    conn = get_db()
    row  = _resolve_walk(slug)

    if not row:
        return redirect(url_for("tagging.list_picker"))

    stops = walks.ordered_stops(conn, row["id"])

    return render_template(
        "main/walk.html",
        list_row    = dict(row),
        stops       = stops,
        total_miles = walks.total_miles(stops),
    )


@tagging_bp.route("/lists/<slug>/walk/")
def legacy_walk_view(slug: str) -> Response:
    """
    Sends the old walk URL to its /walks/ home

    Args:
        slug (str): The list's keyword URL

    Returns:
        Response: A permanent redirect
    """

    return redirect(url_for("tagging.walk_view", slug=slug), code=301)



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
        str | Response: Rendered HTML, or a redirect when the slug is unknown
    """

    conn = get_db()
    walk = _resolve_walk(slug)

    if not walk:
        return redirect(url_for("tagging.list_picker"))

    stops = walks.ordered_stops(conn, walk["id"])

    return render_template(
        "main/walk_edit.html",
        walk_row    = dict(walk),
        stops       = stops,
        total_miles = walks.total_miles(stops),
        list_error  = request.args.get("list_error"),
        saved       = request.args.get("saved"),
    )


@tagging_bp.route("/lists/<slug>/walk/edit/")
def legacy_walk_edit(slug: str) -> Response:
    """
    Sends the old editor URL to its /walks/ home

    Args:
        slug (str): The list's keyword URL

    Returns:
        Response: A permanent redirect
    """

    return redirect(url_for("tagging.walk_edit", slug=slug), code=301)


@tagging_bp.route("/walks/<slug>/edit/reorder/", methods=["POST"])
def walk_edit_reorder(slug: str) -> Response:
    """
    Renumbers the walk's stops to match a new order

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON {"status": "ok"}, or a 404/400 with an error
    """

    conn = get_db()
    walk = _resolve_walk(slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    place_ids = (request.get_json(silent=True) or {}).get("place_ids") or []
    if not place_ids:
        return jsonify({"error": "Nothing to reorder"}), 400

    walks.reorder_stops(conn, walk["id"], place_ids)

    stops = walks.ordered_stops(conn, walk["id"])
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


@tagging_bp.route("/walks/<slug>/edit/remove/", methods=["POST"])
def walk_edit_remove(slug: str) -> Response:
    """
    Drops one stop from the walk

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON {"status": "ok", "stops": [...], "total_miles": ...}, or a 404/400 with an error
    """

    conn = get_db()
    walk = _resolve_walk(slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    place_id = (request.get_json(silent=True) or {}).get("place_id")
    if not place_id:
        return jsonify({"error": "Nothing to remove"}), 400

    walks.remove_stop(conn, walk["id"], place_id)

    stops = walks.ordered_stops(conn, walk["id"])
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


@tagging_bp.route("/walks/<slug>/edit/log/", methods=["POST"])
def walk_edit_log(slug: str) -> Response:
    """
    Logs the Google places checked in the add-a-stop search, same path a pasted link takes

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON {"status": "ok", "picks": [...], "failed": int}, or a 404/400 with an error
    """

    conn = get_db()
    walk = _resolve_walk(slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    raw_ids = (request.get_json(silent=True) or {}).get("place_ids") or []
    picks   = place_picker.clean_picks(raw_ids)

    if not picks:
        return jsonify({"error": "Check a place to log first"}), 400

    result = place_picker.log_picks(
        conn, picks, list_hint=walk["name"], note=None,
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    picked = []
    for save_id in result["save_ids"]:
        row     = conn.execute("SELECT * FROM quick_saves WHERE id = ?", (save_id,)).fetchone()
        preview = quick_saves.parse_preview(dict(row)) if row else None

        picked.append({
            "save_id": save_id,
            "name":    (preview or {}).get("name") or "Unnamed place",
            "address": (preview or {}).get("address"),
            "rating":  (preview or {}).get("rating"),
        })

    return jsonify({"status": "ok", "picks": picked, "failed": result["failed"]})


@tagging_bp.route("/walks/<slug>/edit/commit/", methods=["POST"])
def walk_edit_commit(slug: str) -> Response:
    """
    Resolves one logged pick into the library and adds it to the walk

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: JSON {"status": "ok", "stops": [...], "total_miles": ...}, or a 404/400 with an error
    """

    conn = get_db()
    walk = _resolve_walk(slug)

    if not walk:
        return jsonify({"error": "No such walk"}), 404

    body    = request.get_json(silent=True) or {}
    save_id = body.get("save_id")

    if not save_id:
        return jsonify({"error": "Nothing to add"}), 400

    result = quick_saves.add(
        conn, save_id, [walk["id"]], note=body.get("note"),
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    if result["status"] != "ok":
        return jsonify({"error": result["detail"]}), 400

    walks.append_stop_position(conn, walk["id"], result["place_id"])

    stops = walks.ordered_stops(conn, walk["id"])
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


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
    walk = _resolve_walk(slug)

    if not walk:
        return redirect(url_for("tagging.list_picker"))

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
    walk = _resolve_walk(slug)

    if not walk:
        return redirect(url_for("tagging.list_picker"))

    result = walks.rename_walk(conn, walk["id"], request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walk_edit", slug=slug, list_error=result["error"]))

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
    walk = _resolve_walk(slug)

    if not walk:
        return redirect(url_for("tagging.list_picker"))

    result = walks.copy_walk(conn, walk["id"], request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walk_edit", slug=slug, list_error=result["error"]))

    return redirect(url_for("tagging.walk_edit", slug=result["slug"], saved="copy"))


@tagging_bp.route("/walks/<slug>/edit/visibility/", methods=["POST"])
def walk_edit_visibility(slug: str) -> Response:
    """
    Shows the walk on the Walks page, or takes it off

    Args:
        slug (str): The walk's keyword URL

    Returns:
        Response: A redirect back to the editor
    """

    conn = get_db()
    walk = _resolve_walk(slug)

    if not walk:
        return redirect(url_for("tagging.list_picker"))

    on = request.form.get("on") == "1"
    walks.set_on_walks_page(conn, walk["id"], on)
    return redirect(url_for("tagging.walk_edit", slug=slug, saved="shown" if on else "hidden"))