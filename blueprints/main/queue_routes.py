# ========================================================================
#   About This File
# ========================================================================

"""
Routes for the personal priority queue: flag a place for yourself from
its card, then work through your own list from the drawer at the
bottom of the screen.

Gated behind a login, open to BOTH roles -- this is a personal list,
not a Manage-menu tool, so chat reaches it the same way admin does, the
same shape as quick_add_bp. Every route reads and writes only the
signed-in account's own rows; see services/priority_queue.py for the
email-scoped queries.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import Blueprint, jsonify, redirect, request, Response, url_for

# Local
from services      import priority_queue
from services.auth import current_email, is_logged_in, next_url_for_login
from services.db   import get_db



# ========================================================================
#   Global Variables
# ========================================================================

queue_bp = Blueprint("queue", __name__)



# ========================================================================
#   Request Hooks
# ========================================================================

@queue_bp.before_request
def _require_login() -> Response:
    """
    Locks every route on this blueprint behind a login, either role

    Args:
        None

    Returns:
        Response: A redirect when logged out, otherwise None
    """

    if is_logged_in():
        return None

    return redirect(url_for("auth.login", next=next_url_for_login()))



# ========================================================================
#   Routes
# ========================================================================

@queue_bp.route("/queue/toggle/<int:place_id>/", methods=["POST"])
def toggle(place_id: int) -> Response:
    """
    Adds or removes one place from the signed-in account's own queue

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON with queued, place_id, and the account's full queue
    """

    result = priority_queue.toggle(get_db(), current_email(), place_id)
    return jsonify(result)


@queue_bp.route("/queue/move/<int:place_id>/", methods=["POST"])
def move(place_id: int) -> Response:
    """
    Moves one queued place up or down in the signed-in account's own order

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON with count and the account's full, re-ordered queue
    """

    payload = request.get_json(silent=True) or {}

    try:
        direction = int(payload.get("direction", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "direction must be -1 or 1"}), 400

    if direction not in (-1, 1):
        return jsonify({"error": "direction must be -1 or 1"}), 400

    items = priority_queue.move(get_db(), current_email(), place_id, direction)
    return jsonify({"queue": items, "count": len(items)})


@queue_bp.route("/queue/remove/<int:place_id>/", methods=["POST"])
def remove(place_id: int) -> Response:
    """
    Removes one place from the signed-in account's own queue

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON with count and the account's remaining queue
    """

    items = priority_queue.remove(get_db(), current_email(), place_id)
    return jsonify({"queue": items, "count": len(items)})


@queue_bp.route("/queue/remove-many/", methods=["POST"])
def remove_many() -> Response:
    """
    Removes several places from the signed-in account's own queue at once

    Args:
        None

    Returns:
        Response: JSON with count and the account's remaining queue, or an error when place_ids is not a list of numbers
    """

    payload   = request.get_json(silent=True) or {}
    place_ids = payload.get("place_ids") or []

    try:
        place_ids = [int(value) for value in place_ids]
    except (TypeError, ValueError):
        return jsonify({"error": "place_ids must be numbers"}), 400

    items = priority_queue.remove_many(get_db(), current_email(), place_ids)
    return jsonify({"queue": items, "count": len(items)})