# ========================================================================
#   About This File
# ========================================================================

"""
The cleanup screens: the review queue, closed places, places with no pin, the link sweep, and the daily review.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import jsonify, redirect, render_template, request, Response, url_for

# Local
from blueprints.main.tagging import tagging_bp
from services                import (closures, link_sweep, mapview, place_maintenance,
                                     place_review)
from services.db             import get_db



# ========================================================================
#   Review and Cleanup Routes
# ========================================================================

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