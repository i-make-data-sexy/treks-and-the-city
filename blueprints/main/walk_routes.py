# ========================================================================
#   About This File
# ========================================================================

"""
Turns a saved list into a walking tour: a public page with its stops in
order on a map, and an editor (behind the admin role, same as the rest
of tagging_bp) where you drag or arrow them into a new order, search
Google Maps to add another stop, drop one, write the intro paragraph,
then publish the result as a new walk or discard it. See services/walks.py
for how the draft fork underneath all of this actually works.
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
#   Finding the Draft Behind a Slug
# ========================================================================

def _resolve_original(slug: str):
    """
    Looks up the list a walk's slug points to

    Args:
        slug (str): The list's keyword URL

    Returns:
        sqlite3.Row | None: The list row, or None when the slug is unknown
    """

    return get_db().execute(
        "SELECT * FROM lists WHERE slug = ?", (slug,)
    ).fetchone()


def _resolve_draft(conn, original_id: int) -> dict | None:
    """
    Finds the in-progress draft for a walk being edited

    Args:
        conn: Open database connection
        original_id (int): The original list's row id

    Returns:
        dict | None: The draft's own row, or None when nothing is being edited
    """

    row = conn.execute(
        "SELECT * FROM lists WHERE draft_of = ?", (original_id,)
    ).fetchone()

    return dict(row) if row else None



# ========================================================================
#   The Public Walk Page
# ========================================================================

@tagging_bp.route("/lists/<slug>/walk/")
def walk_view(slug: str) -> str | Response:
    """
    Shows one walk's stops in order on a map, with its intro paragraph

    Args:
        slug (str): The list's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect when the slug is unknown or still a draft
    """

    conn = get_db()
    row  = _resolve_original(slug)

    if not row or row["draft_of"] is not None:
        return redirect(url_for("tagging.list_picker"))

    stops = walks.ordered_stops(conn, row["id"])

    return render_template(
        "main/walk.html",
        list_row    = dict(row),
        stops       = stops,
        total_miles = walks.total_miles(stops),
        has_draft   = _resolve_draft(conn, row["id"]) is not None,
    )



# ========================================================================
#   The Editor
# ========================================================================

@tagging_bp.route("/lists/<slug>/walk/edit/")
def walk_edit(slug: str) -> str | Response:
    """
    Opens (or resumes) a walk's draft and shows the editor

    Args:
        slug (str): The original list's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect when the slug is unknown
    """

    conn     = get_db()
    original = _resolve_original(slug)

    if not original:
        return redirect(url_for("tagging.list_picker"))

    draft = (dict(original) if original["draft_of"] is not None
             else walks.get_or_create_draft(conn, original["id"]))

    stops = walks.ordered_stops(conn, draft["id"])

    return render_template(
        "main/walk_edit.html",
        original_row = dict(original),
        draft_row    = draft,
        stops        = stops,
        total_miles  = walks.total_miles(stops),
        list_error   = request.args.get("list_error"),
        renamed      = request.args.get("renamed"),
    )


@tagging_bp.route("/lists/<slug>/walk/edit/reorder/", methods=["POST"])
def walk_edit_reorder(slug: str) -> Response:
    """
    Renumbers the draft's stops to match a new order

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: JSON {"status": "ok"}, or a 404/400 with an error
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if not draft:
        return jsonify({"error": "No draft to edit"}), 404

    place_ids = (request.get_json(silent=True) or {}).get("place_ids") or []
    if not place_ids:
        return jsonify({"error": "Nothing to reorder"}), 400

    walks.reorder_stops(conn, draft["id"], place_ids)

    stops = walks.ordered_stops(conn, draft["id"])
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


@tagging_bp.route("/lists/<slug>/walk/edit/remove/", methods=["POST"])
def walk_edit_remove(slug: str) -> Response:
    """
    Drops one stop from the draft

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: JSON {"status": "ok", "stops": [...], "total_miles": ...}, or a 404/400 with an error
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if not draft:
        return jsonify({"error": "No draft to edit"}), 404

    place_id = (request.get_json(silent=True) or {}).get("place_id")
    if not place_id:
        return jsonify({"error": "Nothing to remove"}), 400

    walks.remove_stop(conn, draft["id"], place_id)

    stops = walks.ordered_stops(conn, draft["id"])
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


@tagging_bp.route("/lists/<slug>/walk/edit/log/", methods=["POST"])
def walk_edit_log(slug: str) -> Response:
    """
    Logs the Google places checked in the add-a-stop search, same path a pasted link takes

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: JSON {"status": "ok", "picks": [...], "failed": int}, or a 404/400 with an error
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if not draft:
        return jsonify({"error": "No draft to edit"}), 404

    raw_ids = (request.get_json(silent=True) or {}).get("place_ids") or []
    picks   = place_picker.clean_picks(raw_ids)

    if not picks:
        return jsonify({"error": "Check a place to log first"}), 400

    result = place_picker.log_picks(
        conn, picks, list_hint=draft["name"], note=None,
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


@tagging_bp.route("/lists/<slug>/walk/edit/commit/", methods=["POST"])
def walk_edit_commit(slug: str) -> Response:
    """
    Resolves one logged pick into the library and adds it to the draft

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: JSON {"status": "ok", "stops": [...], "total_miles": ...}, or a 404/400 with an error
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if not draft:
        return jsonify({"error": "No draft to edit"}), 404

    body    = request.get_json(silent=True) or {}
    save_id = body.get("save_id")

    if not save_id:
        return jsonify({"error": "Nothing to add"}), 400

    result = quick_saves.add(
        conn, save_id, [draft["id"]], note=body.get("note"),
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    if result["status"] != "ok":
        return jsonify({"error": result["detail"]}), 400

    walks.append_stop_position(conn, draft["id"], result["place_id"])

    stops = walks.ordered_stops(conn, draft["id"])
    return jsonify({"status": "ok", "stops": stops, "total_miles": walks.total_miles(stops)})


@tagging_bp.route("/lists/<slug>/walk/edit/description/", methods=["POST"])
def walk_edit_description(slug: str) -> Response:
    """
    Saves the draft's intro paragraph

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: A redirect back to the editor
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if draft:
        walks.set_draft_description(conn, draft["id"], request.form.get("description"))

    return redirect(url_for("tagging.walk_edit", slug=slug))


@tagging_bp.route("/lists/<slug>/walk/edit/rename/", methods=["POST"])
def walk_edit_rename(slug: str) -> Response:
    """
    Renames the real walk in place, keeping its link

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: A redirect back to the editor, with an error when the name is taken or blank
    """

    conn     = get_db()
    original = _resolve_original(slug)

    if not original or original["draft_of"] is not None:
        return redirect(url_for("tagging.list_picker"))

    result = walks.rename_walk(conn, original["id"], request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walk_edit", slug=slug, list_error=result["error"]))

    return redirect(url_for("tagging.walk_edit", slug=slug, renamed=result["now"]))


@tagging_bp.route("/lists/<slug>/walk/edit/publish/", methods=["POST"])
def walk_edit_publish(slug: str) -> Response:
    """
    Turns the draft into a real walk, under whatever name it's given

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: A redirect to the new walk, or back to the editor with an error
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if not draft:
        return redirect(url_for("tagging.list_picker"))

    result = walks.publish_draft(conn, draft["id"], request.form.get("name"))

    if "error" in result:
        return redirect(url_for("tagging.walk_edit", slug=slug, list_error=result["error"]))

    return redirect(url_for("tagging.walk_view", slug=result["slug"]))


@tagging_bp.route("/lists/<slug>/walk/edit/discard/", methods=["POST"])
def walk_edit_discard(slug: str) -> Response:
    """
    Deletes the draft outright, leaving the original walk untouched

    Args:
        slug (str): The original list's keyword URL

    Returns:
        Response: A redirect back to the original walk
    """

    conn     = get_db()
    original = _resolve_original(slug)
    draft    = original and _resolve_draft(conn, original["id"])

    if draft:
        walks.discard_draft(conn, draft["id"])

    return redirect(url_for("tagging.walk_view", slug=slug))