# ========================================================================
#   About This File
# ========================================================================

"""
Editing one saved place: its note, address, lists, map link, restroom, name, and removing it.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from urllib.parse import quote

# Third party
from flask import current_app, jsonify, redirect, request, Response, url_for

# Local
from blueprints.main.tagging import tagging_bp
from services                import (ai_lookup, mapview, membership, notes,
                                     place_maintenance, place_review, resolver)
from services.db             import get_db



# ========================================================================
#   Place Edit Routes
# ========================================================================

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