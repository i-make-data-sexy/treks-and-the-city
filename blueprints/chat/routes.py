# ========================================================================
#   About This File
# ========================================================================

"""
Holds the routes for the chatbot

They cover the Chat screen, its saved conversations, the streaming chat
endpoint, and adding what it finds back into the library.

Gated the same way blueprints/main/tagging.py gates itself: every route
here costs real money or writes data, so a before_request covers the
whole blueprint rather than decorating each view.

/ask/ still redirects here, so an old bookmark or a pinned home-screen
tile keeps working.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import sqlite3
from collections.abc import Generator
from datetime        import datetime
from urllib.parse    import urlparse

# Third party
from flask import (Blueprint, Response, current_app, jsonify, redirect,
                   render_template, request, stream_with_context, url_for)

# Local
from services import (chat_db, chat_sessions, chat_tools, chatbot, geo, google_places,
                      importers, llm, membership, notes, place_review, resolver, search,
                      semantic_search, suggest, tags)
from services.auth import is_logged_in, next_url_for_login
from services.db   import get_db



# ========================================================================
#   Global Variables
# ========================================================================

chat_bp       = Blueprint("chat", __name__)

SCOPE_OPTIONS = [
    {"value": "new", "label": "New only",
     "hint": "Only places you have not saved yet"},
    {"value": "saved", "label": "Saved only",
     "hint": "Only your own saved places"},
    {"value": "all", "label": "Both",
     "hint": "Your saved places and new ones together"},
]

SCOPE_LABELS      = {option["value"]: option["label"] for option in SCOPE_OPTIONS}

DEFAULT_SCOPE     = "new"

SUGGESTED_PROMPTS = [
    "What's a good date-night spot near me?",
    "Find a quiet coffee shop with wifi",
    "Where can I take out-of-town guests this weekend?",
]



# ========================================================================
#   Guarding the Blueprint
# ========================================================================

@chat_bp.before_request
def _require_login() -> Response:
    """
    Locks every route on this blueprint behind a login, for either role

    Args:
        None

    Returns:
        Response: A redirect or 401 when logged out, otherwise None
    """

    if is_logged_in():
        return None

    if request.path.startswith("/api/"):
        return jsonify({"error": "login required"}), 401

    return redirect(url_for("auth.login", next=next_url_for_login()))



# ========================================================================
#   Chat Screen Helpers
# ========================================================================

def _render_chat(session: dict | None, messages: list) -> str:
    """
    Renders the Chat screen for either a fresh or a resumed thread

    Args:
        session (dict | None): The conversation being resumed, or None
        messages (list): Its turns, ready to draw, or an empty list

    Returns:
        str: Rendered HTML
    """

    conn = get_db()
    return render_template(
        "chat/chat.html",
        chat_session      = session,
        messages          = messages,
        scope             = session["scope"] if session else DEFAULT_SCOPE,
        scope_options     = SCOPE_OPTIONS,
        location          = session["location"] if session else geo.DEFAULT_LOCATION,
        location_options  = geo.LOCATION_OPTIONS,
        suggested_prompts = SUGGESTED_PROMPTS,
        back              = _map_back_link(),
        has_history       = bool(session) or _has_any_session(conn),
        lists             = search.all_lists(conn),
        tag_groups        = tags.grouped_tags(conn),
    )


def _is_search_path(path: str) -> bool:
    """
    Says whether a path is one of the map or card-listing routes

    Args:
        path (str): The path portion of a URL

    Returns:
        bool: Whether the path is a map or card-listing route
    """

    if path == url_for("main.index"):
        return True
    return path.startswith("/list/") or path.startswith("/tag/")


def _map_back_link() -> dict:
    """
    Works out where the small "back" link under the Chat heading points

    Args:
        None

    Returns:
        dict: Holds "url" (str) and "label" (str) for the template
    """

    ref       = request.referrer or ""
    parsed    = urlparse(ref)
    same_site = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
    if ref and same_site and _is_search_path(parsed.path):
        return {"url": ref, "label": "map"}
    return {"url": url_for("main.index"), "label": "map"}


def _has_any_session(conn: sqlite3.Connection) -> bool:
    """
    Says whether any conversation has ever been saved

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        bool: True when at least one conversation exists
    """

    return conn.execute("SELECT 1 FROM chat_sessions LIMIT 1").fetchone() is not None



# ========================================================================
#   Adding What It Found
# ========================================================================

def _write_note(conn: sqlite3.Connection, place_id: int, note: str) -> list:
    """
    Puts a note on a place, appending to one already there

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        note (str): The note just written

    Returns:
        list: One entry describing the merge when two notes were actually joined, so the caller can offer it back for editing, and an empty list otherwise, since a blank note, a first note, and a repeat all need nothing from anyone
    """

    row = conn.execute(
        "SELECT name, note FROM places WHERE id = ?", (place_id,)).fetchone()
    if not row:
        return []

    text, appended = notes.merge(row["note"], note)
    notes.save(conn, place_id, text)

    if not appended:
        return []

    return [{"place_id": place_id, "name": row["name"], "note": text}]



# ========================================================================
#   Routes
# ========================================================================

@chat_bp.route("/chat/")
def index() -> str:
    """
    Renders a fresh conversation

    Args:
        None

    Returns:
        str: Rendered HTML
    """

    return _render_chat(session=None, messages=[])


@chat_bp.route("/chat/<token>/")
def thread(token: str) -> str | Response:
    """
    Reopens a saved conversation, ready to carry on

    Args:
        token (str): The conversation's URL-facing id

    Returns:
        str | Response: Rendered HTML, or a redirect to a fresh chat when the thread is gone
    """

    conn    = get_db()
    session = chat_sessions.get_session_by_token(conn, token)
    if session is None:
        return redirect(url_for("chat.index"))

    return _render_chat(
        session  = session,
        messages = chat_sessions.messages_for_render(conn, session["id"]),
    )


@chat_bp.route("/chat/id/<int:session_id>/")
def thread_by_id(session_id: int) -> Response:
    """
    Sends a conversation's old numeric URL to its token one

    Args:
        session_id (int): The row number from the old URL

    Returns:
        Response: A redirect to the thread, or to a fresh chat
    """

    session = chat_sessions.get_session(get_db(), session_id)
    if session is None:
        return redirect(url_for("chat.index"))

    return redirect(url_for("chat.thread", token=session["token"]), code=301)


@chat_bp.route("/chat/<token>/rename/", methods=["POST"])
def rename(token: str) -> Response:
    """
    Renames a conversation

    Args:
        token (str): The conversation's URL-facing id

    Returns:
        Response: A redirect back to the thread
    """

    conn    = get_db()
    session = chat_sessions.get_session_by_token(conn, token)
    if session is None:
        return redirect(url_for("chat.index"))

    chat_sessions.rename(conn, session["id"], request.form.get("title", ""))
    return redirect(url_for("chat.thread", token=token))


@chat_bp.route("/chat/history/")
def history() -> str:
    """
    Lists every saved conversation, newest first

    Args:
        None

    Returns:
        str: Rendered HTML
    """

    conn = get_db()
    return render_template(
        "chat/history.html",
        sessions       = chat_sessions.recent_sessions(conn),
        scope_labels   = SCOPE_LABELS,
        location_label = geo.label_for,
    )


@chat_bp.route("/ask/")
def ask() -> Response:
    """
    Sends the screen's old URL to its new one

    Args:
        None

    Returns:
        Response: A permanent redirect to the Chat screen
    """

    return redirect(url_for("chat.index"), code=301)


@chat_bp.route("/manage/chat-usage/")
def usage() -> str:
    """
    Shows what the chatbot has cost, day by day, against the configured monthly budget

    Args:
        None

    Returns:
        str: Rendered HTML
    """

    conn   = chat_db.get_chat_db()
    config = current_app.config

    days = [
        dict(row) for row in conn.execute(
            """
            SELECT date(created_at) AS day,
                   COUNT(*) AS requests,
                   SUM(input_tokens) AS input_tokens,
                   SUM(output_tokens) AS output_tokens,
                   SUM(places_lookups) AS places_lookups,
                   SUM(cost_cents) AS cost_cents
              FROM chat_usage
             GROUP BY date(created_at)
             ORDER BY day DESC
             LIMIT 60
            """
        )
    ]

    month_spend    = chatbot.month_spend_cents(conn)
    month_start    = datetime.utcnow().strftime("%Y-%m-01")
    month_requests = conn.execute(
        "SELECT COUNT(*) FROM chat_usage WHERE created_at >= ?", (month_start,)
    ).fetchone()[0]

    env_spend = [
        dict(row) for row in conn.execute(
            """
            SELECT COALESCE(source_env, 'local') AS source_env,
                   SUM(cost_cents) AS cost_cents
              FROM chat_usage
             WHERE created_at >= ?
             GROUP BY COALESCE(source_env, 'local')
             ORDER BY cost_cents DESC
            """,
            (month_start,),
        )
    ]

    places_conn        = get_db()
    search_month_spend = semantic_search.month_spend_cents(places_conn)  # Creates the table too

    search_days = [
        dict(row) for row in places_conn.execute(
            """
            SELECT date(created_at) AS day,
                   COUNT(*) AS calls,
                   SUM(cost_cents) AS cost_cents
              FROM semantic_search_cache
             GROUP BY date(created_at)
             ORDER BY day DESC
             LIMIT 60
            """
        )
    ]
    search_month_requests = places_conn.execute(
        "SELECT COUNT(*) FROM semantic_search_cache WHERE created_at >= date('now', 'start of month')"
    ).fetchone()[0]

    return render_template(
        "chat/usage.html",
        days                      = days,
        month_spend_cents         = month_spend,
        month_budget_cents        = config["CHAT_MONTHLY_BUDGET_CENTS"],
        month_requests            = month_requests,
        rate_limit_per_hour       = config["CHAT_RATE_LIMIT_PER_HOUR"],
        env_spend                 = env_spend,
        search_days               = search_days,
        search_month_spend_cents  = search_month_spend,
        search_month_budget_cents = config["SEMANTIC_SEARCH_MONTHLY_BUDGET_CENTS"],
        search_month_requests     = search_month_requests,
    )


@chat_bp.route("/api/chat/", methods=["POST"])
def api_chat() -> Response:
    """
    Runs one chatbot turn and streams the answer back as SSE

    Args:
        None

    Returns:
        Response: A text/event-stream response, or a plain JSON error when the turn is blocked before it starts
    """

    conn      = get_db()
    chat_conn = chat_db.get_chat_db()
    config    = current_app.config

    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    if not message:
        return jsonify({"error": "A message is required"}), 400

    scope    = chat_sessions.normalize_scope(payload.get("scope"))
    location = geo.normalize(payload.get("location"))

    session = chat_sessions.get_session_by_token(conn, payload.get("session_token"))

    if not config.get("ANTHROPIC_API_KEY"):
        return jsonify({"error": "No ANTHROPIC_API_KEY configured"}), 400

    if scope in ("all", "new") and not config.get("GOOGLE_MAPS_API_KEY"):
        return jsonify({
            "error": "Searching for new places needs GOOGLE_MAPS_API_KEY. "
                     "Switch to Saved only, or add the key.",
        }), 400

    if not chatbot.check_rate_limit(chat_conn, config["CHAT_RATE_LIMIT_PER_HOUR"]):
        return jsonify({
            "error": f"That's {config['CHAT_RATE_LIMIT_PER_HOUR']} questions in "
                     "the last hour. Try again shortly.",
        }), 429

    if not chatbot.check_budget(chat_conn, config["CHAT_MONTHLY_BUDGET_CENTS"]):
        return jsonify({
            "error": "The chatbot has used this month's budget. Raise "
                     "CHAT_MONTHLY_BUDGET_CENTS in .env to keep going.",
        }), 402

    usage_row_id = chatbot.reserve_usage_row(
        chat_conn, llm.SONNET_MODEL, scope, message, source_env=config.get("APP_ENV"),
    )

    if session is None:
        session_id = chat_sessions.create_session(conn, message, scope, location)
        session    = chat_sessions.get_session(conn, session_id)
        history    = []
    else:
        session_id = session["id"]
        history    = chat_sessions.history_for_model(conn, session_id)
        if session["scope"] != scope or session["location"] != location:
            chat_sessions.set_filters(conn, session_id, scope, location)

    chat_sessions.append_message(conn, session_id, "user", message)

    def save_answer(summary: str, results: list, tools_used: list) -> None:
        """
        Writes the finished answer into the thread

        Args:
            summary (str): The answer text
            results (list): The result cards it produced
            tools_used (list): Which search tools ran

        Returns:
            None
        """

        # Reopened: the one above is already closed
        chat_sessions.append_message(
            get_db(), session_id, "assistant", summary,
            results=results, tools=tools_used,
        )

    run_config = {
        "anthropic_key":   config["ANTHROPIC_API_KEY"],
        "google_maps_key": config.get("GOOGLE_MAPS_API_KEY"),
    }

    def stream() -> Generator:
        """
        Announces the thread, then streams the turn itself

        Args:
            None

        Returns:
            Generator: Yields SSE-formatted event lines as strings
        """

        yield (
            "data: "
            + json.dumps({
                "type":  "session",
                "token": session["token"],
                "title": session["title"],
                "url":   url_for("chat.thread", token=session["token"]),
            })
            + "\n\n"
        )
        # Reopened: outer conn/chat_conn already closed
        yield from chatbot.run_chat_turn(
            get_db(), message, history, scope, run_config, usage_row_id, chat_db.get_chat_db(),
            on_complete=save_answer, location=location,
        )

    return Response(
        stream_with_context(stream()),
        mimetype = "text/event-stream",
        headers  = {
            "Cache-Control":     "no-cache",
            "Connection":        "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@chat_bp.route("/api/chat/note/", methods=["POST"])
def api_note() -> Response:
    """
    Saves a note edited in the merge modal

    Args:
        None

    Returns:
        Response: JSON {"ok": true} once written
    """

    payload = request.get_json(silent=True) or {}

    try:
        place_id = int(payload.get("place_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Missing place id"}), 400

    if not notes.save(get_db(), place_id, payload.get("note")):
        return jsonify({"error": "No such place"}), 404

    return jsonify({"ok": True})


@chat_bp.route("/api/chat/add/", methods=["POST"])
def api_add() -> Response:
    """
    Adds selected chat results to a list, either an existing one already saved or a brand new one named on the spot

    added_detail walks alongside items, in the same order, so a card can be filed onto a second list without ever becoming unselectable

    Args:
        None

    Returns:
        Response: JSON {"added": [place ids], "errors": [...], "added_detail": [...], "list_id": int, "list_name": str}
    """

    payload = request.get_json(silent=True) or {}
    items   = payload.get("items") or []
    if not items:
        return jsonify({"error": "No items to add"}), 400

    from_session = chat_sessions.get_session_by_token(
        get_db(), payload.get("session_token")
    )
    from_session_id = from_session["id"] if from_session else None

    conn   = get_db()
    config = current_app.config

    new_list_name = (payload.get("new_list_name") or "").strip()
    if new_list_name:
        list_id            = importers.upsert_list(conn, new_list_name, "saved_list", "chatbot")
        list_name_for_hint = new_list_name
    else:
        try:
            list_id = int(payload.get("list_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Pick a list first"}), 400
        row                = conn.execute("SELECT name FROM lists WHERE id = ?", (list_id,)).fetchone()
        list_name_for_hint = row["name"] if row else None

    note = (payload.get("note") or "").strip() or None

    tag_slugs = payload.get("tags") or []
    if isinstance(tag_slugs, str):
        tag_slugs = [tag_slugs]
    tag_slugs = [s for s in tag_slugs if isinstance(s, str) and s.strip()]

    added        = []
    errors       = []
    merged       = []
    added_detail = []
    session      = None

    for item in items:
        source = item.get("source")

        if source == "saved":
            try:
                place_id = int(item.get("place_id"))
            except (TypeError, ValueError):
                errors.append({"item": item, "error": "Missing place id"})
                added_detail.append({"ok": False})
                continue

            membership.add_to_list(conn, place_id, list_id)

            if note:
                merged.extend(_write_note(conn, place_id, note))

            for slug in tag_slugs:
                tags.apply_tag(conn, place_id, slug)

            place_row = conn.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()
            if place_row:
                suggest.apply_google_confirmed_tags(conn, place_id, dict(place_row))

            added.append(place_id)
            added_detail.append({"ok": True, "place_id": place_id, "source": "saved"})
            continue

        if source != "new":
            errors.append({"item": item, "error": "Unknown source"})
            added_detail.append({"ok": False})
            continue

        google_place_id = item.get("google_place_id")
        if not google_place_id:
            errors.append({"item": item, "error": "Missing Google place id"})
            added_detail.append({"ok": False})
            continue

        key = config.get("GOOGLE_MAPS_API_KEY")
        if not key:
            errors.append({"item": item, "error": "No GOOGLE_MAPS_API_KEY configured"})
            added_detail.append({"ok": False})
            continue

        if session is None:
            import requests
            session = requests.Session()

        details = google_places.fetch_place_details(session, key, google_place_id)
        if details.get("status") != "ok":
            errors.append({
                "item":  item,
                "error": details.get("detail") or "Google Places lookup failed",
            })
            added_detail.append({"ok": False})
            continue

        record = importers.build_record(
            name    = item.get("name") or "Untitled place",
            note    = note or "",
            address = details.get("address") or item.get("address") or "",
            lat     = item.get("lat"),
            lng     = item.get("lng"),
        )
        record["place_id"] = google_place_id

        prior_id   = importers.find_existing_place(conn, record)
        prior_note = None
        if prior_id:
            prior = conn.execute(
                "SELECT note FROM places WHERE id = ?", (prior_id,)).fetchone()
            prior_note = prior["note"] if prior else None

        importers.write_records(conn, [record], list_id)

        new_local_id = importers.find_existing_place(conn, record)
        if new_local_id:
            resolver.save_place_details(conn, new_local_id, details)
            conn.commit()

            place_review.accept(conn, new_local_id)

            if note and prior_note:
                merged.extend(_write_note(conn, new_local_id, note))

            for slug in tag_slugs:
                tags.apply_tag(conn, new_local_id, slug)

            added.append(new_local_id)
            added_detail.append({
                "ok":       True,
                "place_id": new_local_id,
                "source":   "new",
            })
        else:
            errors.append({"item": item, "error": "Could not save this place"})
            added_detail.append({"ok": False})

    chat_sessions.bump_places_added(conn, from_session_id, len(added))

    return jsonify({
        "added":        added,
        "errors":       errors,
        "merged":       merged,
        "added_detail": added_detail,
        "list_id":      list_id,
        "list_name":    list_name_for_hint,
    })


@chat_bp.route("/api/chat/more/", methods=["POST"])
def api_more() -> Response:
    """
    Fetches the next nearest saved places beyond what an answer already showed

    Args:
        None

    Returns:
        Response: JSON {"results": [...]}, or a 400 with an error when the search context does not resolve to a real point
    """

    payload = request.get_json(silent=True) or {}
    context = payload.get("search_context") or {}

    filters = context.get("filters") or {}
    exclude = [pid for pid in (payload.get("exclude_place_ids") or []) if isinstance(pid, int)]

    result = chat_tools.run_search_more_saved(
        get_db(), filters, context.get("tag_slugs"), context.get("location"),
        exclude_place_ids=exclude,
    )

    if result.get("error"):
        return jsonify(result), 400

    return jsonify(result)