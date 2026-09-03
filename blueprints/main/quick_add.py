"""
Routes for Quick Add -- a fast, log-it-now-file-it-later queue for
places saved on Google Maps. See services/quick_saves.py for why this
is a separate step from capture()'s immediate share-sheet write.

Gated the same way tagging_bp gates itself: every route here writes
data, so a before_request covers the whole blueprint.
"""

from flask import (Blueprint, jsonify, redirect, render_template, request,
                   url_for)

from services import importers, quick_saves, search
from services.auth import is_logged_in, next_url_for_login
from services.db import get_db

quick_add_bp = Blueprint("quick_add", __name__, template_folder="templates")


@quick_add_bp.before_request
def _require_login():
    """
    Locks every route on this blueprint behind the one login, same as
    tagging_bp.before_request.

    Returns:
        Response: A redirect or 401 when logged out, otherwise None
    """
    if is_logged_in():
        return None

    if request.path.startswith("/api/"):
        return jsonify({"error": "login required"}), 401

    return redirect(url_for("auth.login", next=next_url_for_login()))


@quick_add_bp.route("/manage/quick-add/", methods=["GET", "POST"])
def quick_add():
    """
    Shows the Quick Add screen, and logs a new save when the capture
    form is posted.

    Returns:
        str: Rendered HTML, or a redirect after logging a save
    """
    conn = get_db()

    if request.method == "POST":
        maps_url = (request.form.get("maps_url") or "").strip()
        if maps_url:
            quick_saves.log_save(
                conn, maps_url,
                list_hint=request.form.get("list_hint"),
                note=request.form.get("note"),
            )
        return redirect(url_for("quick_add.quick_add"))

    all_lists = search.all_lists(conn)

    # Split into two queues, not one -- a plain paste still needs the
    # full add flow (pick a list, confirm a note), but a row the chatbot
    # already added to the app (added_place_id set) only needs the one
    # manual step left: actually saving it on Google Maps. Mixing them
    # into one form-per-row list was the "chaotic" menu.
    to_file = []
    to_resave = []
    for row in quick_saves.pending_saves(conn):
        (to_resave if row["added_place_id"] else to_file).append(row)

    for row in to_file:
        # Prefills the list-name field with whatever hint came in --
        # upsert_list() at Add time either matches an existing list by
        # that exact name or creates one, so there's no separate
        # "existing vs. new" choice to make here.
        row["list_hint"] = (row.get("list_hint") or "").strip()

    return render_template(
        "main/quick_add.html", to_file=to_file, to_resave=to_resave, lists=all_lists,
    )


@quick_add_bp.route("/manage/quick-add/<int:save_id>/add/", methods=["POST"])
def add(save_id):
    """
    Resolves one pending save and writes it into the library.

    Returns:
        Response: Redirect back to Quick Add, carrying any error
    """
    conn = get_db()

    # One field for the list, matched or created by name -- upsert_list()
    # already does the "does this list exist?" check, so there's no
    # separate picker-vs-new-name choice for the form to offer.
    list_name = (request.form.get("list_name") or "").strip()
    if not list_name:
        return redirect(url_for("quick_add.quick_add", add_error="Name a list first"))

    list_id = importers.upsert_list(conn, list_name, "saved_list", "quick-add")
    result = quick_saves.add(conn, save_id, list_id, note=request.form.get("note"))

    if result["status"] != "ok":
        return redirect(url_for("quick_add.quick_add", add_error=result["detail"]))

    return redirect(url_for("quick_add.quick_add"))


@quick_add_bp.route("/manage/quick-add/<int:save_id>/discard/", methods=["POST"])
def discard(save_id):
    """
    Drops a pending save without adding it.

    Returns:
        Response: Redirect back to Quick Add
    """
    quick_saves.discard(get_db(), save_id)
    return redirect(url_for("quick_add.quick_add"))
