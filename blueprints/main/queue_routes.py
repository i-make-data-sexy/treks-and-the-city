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

# Python built-ins
from datetime import date

# Third party
from flask import Blueprint, jsonify, redirect, request, Response, url_for

# Local
from services      import google_calendar, priority_queue
from services.auth import current_email, is_logged_in, next_url_for_login, queue_email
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

    result = priority_queue.toggle(get_db(), queue_email(), place_id)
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

    items = priority_queue.move(get_db(), queue_email(), place_id, direction)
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

    items = priority_queue.remove(get_db(), queue_email(), place_id)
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

    items = priority_queue.remove_many(get_db(), queue_email(), place_ids)
    return jsonify({"queue": items, "count": len(items)})


def _delete_synced_event(conn: object, email: str, place_id: int) -> None:
    """
    Removes the Calendar event behind a place's date, before it clears

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The shared queue's own owner
        place_id (int): The place row id whose date is being cleared

    Returns:
        None
    """

    existing = next(
        (item for item in priority_queue.queue_for_user(conn, email) if item["place_id"] == place_id),
        None,
    )
    if existing and existing.get("calendar_event_id"):
        google_calendar.delete_event(conn, existing["synced_by_email"], existing["calendar_event_id"])


@queue_bp.route("/queue/date/<int:place_id>/", methods=["POST"])
def set_date(place_id: int) -> Response:
    """
    Sets or clears one queued place's planned date

    Args:
        place_id (int): The place row id

    Returns:
        Response: JSON with the account's full queue, or an error when the date is not a plain YYYY-MM-DD
    """

    payload = request.get_json(silent=True) or {}
    raw     = payload.get("date")

    if raw:
        try:
            date.fromisoformat(raw)
        except ValueError:
            return jsonify({"error": "date must be YYYY-MM-DD"}), 400

    conn  = get_db()
    email = queue_email()

    if not raw:
        _delete_synced_event(conn, email, place_id)

    items = priority_queue.set_date(conn, email, place_id, raw or None)
    return jsonify({"queue": items})


@queue_bp.route("/queue/sync/", methods=["POST"])
def sync() -> Response:
    """
    Pushes every dated queue item out to the signed-in account's own Google Calendar

    Args:
        None

    Returns:
        Response: JSON with the account's queue, a connected flag, and (once connected) synced/failed counts
    """

    conn  = get_db()
    email = current_email()
    items = priority_queue.queue_for_user(conn, queue_email())

    if not google_calendar.is_connected(conn, email):
        return jsonify({"queue": items, "connected": False})

    slugs = {item["place_id"]: item.get("slug") for item in items}

    def listing_url_for(place_id: int) -> str:
        """
        Returns the absolute listing page URL for one place, or ""

        Args:
            place_id (int): The place row id

        Returns:
            str: The absolute URL, or "" when the place has no slug yet
        """

        slug = slugs.get(place_id)
        return url_for("main.place_detail", slug=slug, _external=True) if slug else ""

    try:
        result = google_calendar.sync_dated_items(conn, queue_email(), email, items, listing_url_for)
    except google_calendar.GoogleCalendarNotConnected:
        return jsonify({"queue": items, "connected": False})

    items = priority_queue.queue_for_user(conn, queue_email())
    return jsonify({"queue": items, "connected": True, **result})