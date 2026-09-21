"""
Holds the routes for the chatbot

They cover the Chat screen, its saved conversations, the streaming chat
endpoint, and adding what it finds back into the library.

Gated the same way blueprints/main/tagging.py gates itself: every route
here costs real money or writes data, so a before_request covers the
whole blueprint rather than decorating each view.

The screen was called "Ask" until 2026-09-04. The blueprint, its
templates and its JS were always named for chat, so the rename mostly
brought the label into line with the code; /ask/ still redirects here so
an old bookmark or a pinned home-screen tile keeps working.
"""

import json
from datetime import datetime
from urllib.parse import urlparse

from flask import (Blueprint, Response, current_app, jsonify, redirect,
                   render_template, request, stream_with_context, url_for)

from services import (chat_db, chat_sessions, chatbot, geo, importers, llm,
                      membership, notes, quick_saves, resolver, search,
                      suggest, tags)
from services.auth import is_logged_in, next_url_for_login
from services.db import get_db

chat_bp = Blueprint("chat", __name__, template_folder="templates")

# The three search scopes, in menu order. New places leads because
# discovery is what the screen is mostly for: the saved library already
# has a search box of its own on every other screen, so opening Chat
# scoped to what is already on file was answering the question the rest
# of the app answers better.
SCOPE_OPTIONS = [
    {"value": "new", "label": "New only",
     "hint": "Only places you have not saved yet"},
    {"value": "saved", "label": "Saved only",
     "hint": "Only your own saved places"},
    {"value": "all", "label": "Both",
     "hint": "Your saved places and new ones together"},
]

SCOPE_LABELS = {option["value"]: option["label"] for option in SCOPE_OPTIONS}

DEFAULT_SCOPE = "new"

# Shown on an empty conversation, as tappable starters. Deliberately
# three: enough to show the range of what the thing answers, few enough
# to read at a glance above the keyboard.
SUGGESTED_PROMPTS = [
    "What's a good date-night spot near me?",
    "Find a quiet coffee shop with wifi",
    "Where can I take out-of-town guests this weekend?",
]


@chat_bp.before_request
def _require_login():
    """
    Locks every route on this blueprint behind a login, for either role

    Chat is chat-role territory (as is Quick Add, see quick_add_bp),
    so unlike tagging_bp this checks is_logged_in() rather than admin,
    and lets both roles through.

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
#   Screens
# ========================================================================

@chat_bp.route("/chat/")
def index():
    """
    Renders a fresh conversation

    Nothing is written for a visit that never asks anything. The
    session row is created by the first question (see api_chat), so
    opening this screen and walking away leaves no empty thread in the
    history.

    Args:
        None

    Returns:
        str: Rendered HTML
    """
    return _render_chat(session=None, messages=[])


@chat_bp.route("/chat/<token>/")
def thread(token):
    """
    Reopens a saved conversation, ready to carry on

    Addressed by its random token rather than its row number, see
    chat_sessions.new_token for why.

    Args:
        token (str): The conversation's URL-facing id

    Returns:
        str: Rendered HTML, or a redirect to a fresh chat when the thread is gone
    """
    conn = get_db()
    session = chat_sessions.get_session_by_token(conn, token)
    if session is None:
        return redirect(url_for("chat.index"))

    return _render_chat(
        session=session,
        messages=chat_sessions.messages_for_render(conn, session["id"]),
    )


@chat_bp.route("/chat/id/<int:session_id>/")
def thread_by_id(session_id):
    """
    Sends a conversation's old numeric URL to its token one

    Threads were addressed by row number until 2026-09-04. Nothing links
    here any more, but a browser history entry or an open tab might.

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
def rename(token):
    """
    Renames a conversation

    Args:
        token (str): The conversation's URL-facing id

    Returns:
        Response: A redirect back to the thread
    """
    conn = get_db()
    session = chat_sessions.get_session_by_token(conn, token)
    if session is None:
        return redirect(url_for("chat.index"))

    chat_sessions.rename(conn, session["id"], request.form.get("title", ""))
    return redirect(url_for("chat.thread", token=token))


@chat_bp.route("/chat/history/")
def history():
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
        sessions=chat_sessions.recent_sessions(conn),
        scope_labels=SCOPE_LABELS,
        location_label=geo.label_for,
    )


@chat_bp.route("/ask/")
def ask():
    """
    Sends the screen's old URL to its new one

    Args:
        None

    Returns:
        Response: A permanent redirect to the Chat screen
    """
    return redirect(url_for("chat.index"), code=301)


def _render_chat(session, messages):
    """
    Renders the Chat screen for either a fresh or a resumed thread

    Args:
        session (dict): The conversation being resumed, or None
        messages (list): Its turns, ready to draw, or an empty list

    Returns:
        str: Rendered HTML
    """
    conn = get_db()
    return render_template(
        "chat/chat.html",
        chat_session=session,
        messages=messages,
        scope=session["scope"] if session else DEFAULT_SCOPE,
        scope_options=SCOPE_OPTIONS,
        location=session["location"] if session else geo.DEFAULT_LOCATION,
        location_options=geo.LOCATION_OPTIONS,
        suggested_prompts=SUGGESTED_PROMPTS,
        back=_map_back_link(),
        has_history=bool(session) or _has_any_session(conn),
        lists=search.all_lists(conn),
        # place_id=None here, unlike the tagging screen's own use of this
        # function, so every tag starts un-applied, since this is a fresh
        # picker for places not yet added, not an editor for one place.
        tag_groups=tags.grouped_tags(conn),
    )


def _is_search_path(path):
    """
    Says whether a path is one of the map or card-listing routes

    A third local copy of the same check main/routes.py and tagging.py
    each keep, for the reason their own copies give. The blueprints
    otherwise have no cause to know about each other, and a shared
    helper would be the only thing tying them together.

    Args:
        path (str): The path portion of a URL

    Returns:
        bool: Whether the path is a map or card-listing route
    """
    if path == url_for("main.index"):
        return True
    return path.startswith("/list/") or path.startswith("/tag/")


def _map_back_link():
    """
    Works out where the small "back" link under the Chat heading points

    Returns you to the map you came from, filters and all, the same way
    the listing page's back link returns you to the search you came from.
    That is the common case, since Chat is usually opened from the floating
    button while looking at a filtered map, and dropping those filters on
    the way back would undo the work that prompted the question.
    The label is "map" either way, since the map is the home screen, so
    it stays true whether the referrer carried filters or there was no
    referrer at all.

    Args:
        None

    Returns:
        dict: Holds "url" (str) and "label" (str) for the template
    """
    ref = request.referrer or ""
    parsed = urlparse(ref)
    same_site = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
    if ref and same_site and _is_search_path(parsed.path):
        return {"url": ref, "label": "map"}
    return {"url": url_for("main.index"), "label": "map"}


def _has_any_session(conn):
    """
    Says whether any conversation has ever been saved

    Drives whether the History control is worth showing at all. An
    empty history behind a button is a dead end, so the button waits
    until there is something behind it.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        bool: True when at least one conversation exists
    """
    return conn.execute("SELECT 1 FROM chat_sessions LIMIT 1").fetchone() is not None


@chat_bp.route("/manage/chat-usage/")
def usage():
    """
    Shows what the chatbot has cost, day by day, against the configured monthly budget

    Reads the shared chat usage ledger (services/chat_db.py), not the
    main app database. Staging and production each keep their own
    places.db, but this table can be pointed at the same file on both
    (CHAT_DB_PATH), so this page is one combined total rather than each
    environment only ever seeing its own half.

    Args:
        None

    Returns:
        str: Rendered HTML
    """
    conn = chat_db.get_chat_db()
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

    month_spend = chatbot.month_spend_cents(conn)
    month_start = datetime.utcnow().strftime("%Y-%m-01")
    month_requests = conn.execute(
        "SELECT COUNT(*) FROM chat_usage WHERE created_at >= ?", (month_start,)
    ).fetchone()[0]

    # Purely a transparency line under the tiles ("is this really
    # combined?"), so it only needs this month's split, not history,
    # and only renders (see usage.html) when more than one environment
    # has actually logged something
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

    return render_template(
        "chat/usage.html",
        days=days,
        month_spend_cents=month_spend,
        month_budget_cents=config["CHAT_MONTHLY_BUDGET_CENTS"],
        month_requests=month_requests,
        rate_limit_per_hour=config["CHAT_RATE_LIMIT_PER_HOUR"],
        env_spend=env_spend,
    )


# ========================================================================
#   The chat itself
# ========================================================================

@chat_bp.route("/api/chat/", methods=["POST"])
def api_chat():
    """
    Runs one chatbot turn and streams the answer back as SSE

    The conversation is read from and written to the database rather than
    carried by the client. That is what makes a thread resumable, and it
    also means the window the model is billed for is decided here (see
    chat_sessions.history_for_model) instead of by whatever the browser
    happened to post.

    Args:
        None

    Returns:
        Response: A text/event-stream response, or a plain JSON error when the turn is blocked before it starts
    """
    conn = get_db()
    # A separate connection, possibly to a separate database file (see
    # services/chat_db.py), so the rate limit, the budget, and the
    # eventual cost all read against the shared ledger rather than
    # against just this environment's own places.db
    chat_conn = chat_db.get_chat_db()
    config = current_app.config

    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    if not message:
        return jsonify({"error": "A message is required"}), 400

    scope = chat_sessions.normalize_scope(payload.get("scope"))
    location = geo.normalize(payload.get("location"))

    # An unknown or missing token starts a new thread rather than
    # failing. A conversation whose row was deleted mid-session should
    # cost the person their history, not their question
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

    # Only now, once the turn is definitely going to run, does a thread
    # come into existence. A question blocked by the rate limit or the
    # budget above leaves no empty conversation behind it
    if session is None:
        session_id = chat_sessions.create_session(conn, message, scope, location)
        session = chat_sessions.get_session(conn, session_id)
        history = []
    else:
        session_id = session["id"]
        history = chat_sessions.history_for_model(conn, session_id)
        if session["scope"] != scope or session["location"] != location:
            chat_sessions.set_filters(conn, session_id, scope, location)

    chat_sessions.append_message(conn, session_id, "user", message)

    def save_answer(summary, results, tools_used):
        """
        Writes the finished answer into the thread

        Args:
            summary (str): The answer text
            results (list): The result cards it produced
            tools_used (list): Which search tools ran

        Returns:
            None
        """
        chat_sessions.append_message(
            conn, session_id, "assistant", summary,
            results=results, tools=tools_used,
        )

    run_config = {
        "anthropic_key": config["ANTHROPIC_API_KEY"],
        "google_maps_key": config.get("GOOGLE_MAPS_API_KEY"),
    }

    def stream():
        """
        Announces the thread, then streams the turn itself

        The session event goes first so the browser can put the
        conversation's id and title in the address bar immediately. A
        turn that dies halfway is then still a thread you can reopen,
        rather than one whose id only ever arrived with a successful
        answer.

        Args:
            None

        Returns:
            Generator: Yields SSE-formatted event lines as strings
        """
        yield (
            "data: "
            + json.dumps({
                "type": "session",
                "token": session["token"],
                "title": session["title"],
                "url": url_for("chat.thread", token=session["token"]),
            })
            + "\n\n"
        )
        yield from chatbot.run_chat_turn(
            conn, message, history, scope, run_config, usage_row_id, chat_conn,
            on_complete=save_answer, location=location,
        )

    return Response(
        stream_with_context(stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ========================================================================
#   Adding what it found
# ========================================================================

def _write_note(conn, place_id, note):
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


@chat_bp.route("/api/chat/note/", methods=["POST"])
def api_note():
    """
    Saves a note edited in the merge modal

    The modal opens holding two notes joined end to end, which is a
    rescue rather than a finished note. This is where the version a
    person has actually read comes back.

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
def api_add():
    """
    Adds selected chat results to a list, either an existing one already saved or a brand new one named on the spot

    A "saved" item just links an existing place to the list. A "new" item
    re-fetches full details by its Google place id (rather than trusting
    the chat-time snapshot, which may be a few minutes stale) and writes
    it through the same import pipeline every Takeout and capture record goes
    through, so it dedups and slugs exactly the same way. A brand-new
    place is also marked reviewed right away (resolver.accept), since the
    Google place id lookup that just resolved it is the confirmation, so
    it gets a pin immediately instead of waiting behind a second,
    redundant look on the review or no-pin screens.
    Tags, when given, apply to every place in the batch the same way the
    note does. This is a quick first pass, not a replacement for the
    tagging screen's per-place editor. Every place in the batch also
    picks up whatever tags Google itself has already confirmed (see
    suggest.apply_google_confirmed_tags, called for the "new" branch as
    a side effect of resolver.save_place_details, and directly here for
    "saved"). Those are real answers, not a keyword guess, so they
    skip the usual "click to confirm" step. A keyword-guessed tag is the
    only kind still left for the tagging screen to offer as a suggestion.

    Args:
        None

    Returns:
        Response: JSON {"added": [place ids], "errors": [...]}
    """
    payload = request.get_json(silent=True) or {}
    items = payload.get("items") or []
    if not items:
        return jsonify({"error": "No items to add"}), 400

    # Which conversation this add came from, so the History screen can
    # show that a thread actually produced something. Optional, and an
    # unknown token is simply not credited rather than failing the add.
    from_session = chat_sessions.get_session_by_token(
        get_db(), payload.get("session_token")
    )
    from_session_id = from_session["id"] if from_session else None

    conn = get_db()
    config = current_app.config

    new_list_name = (payload.get("new_list_name") or "").strip()
    if new_list_name:
        list_id = importers.upsert_list(conn, new_list_name, "saved_list", "chatbot")
        list_name_for_hint = new_list_name
    else:
        try:
            list_id = int(payload.get("list_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Pick a list first"}), 400
        # For the Quick Add reminder below. It is display only, so a list
        # that's somehow gone by the time this runs just leaves it blank
        # rather than failing the add
        row = conn.execute("SELECT name FROM lists WHERE id = ?", (list_id,)).fetchone()
        list_name_for_hint = row["name"] if row else None

    note = (payload.get("note") or "").strip() or None

    tag_slugs = payload.get("tags") or []
    if isinstance(tag_slugs, str):
        tag_slugs = [tag_slugs]
    # apply_tag() silently no-ops on a slug that doesn't exist, so a stray
    # value here just does nothing rather than erroring the whole add
    tag_slugs = [s for s in tag_slugs if isinstance(s, str) and s.strip()]

    added = []
    errors = []
    merged = []
    session = None

    for item in items:
        source = item.get("source")

        if source == "saved":
            try:
                place_id = int(item.get("place_id"))
            except (TypeError, ValueError):
                errors.append({"item": item, "error": "Missing place id"})
                continue

            membership.add_to_list(conn, place_id, list_id)

            if note:
                merged.extend(_write_note(conn, place_id, note))

            for slug in tag_slugs:
                tags.apply_tag(conn, place_id, slug)

            # Whatever Google has already confirmed for this place (from
            # an earlier backfill, if one ran) gets applied too, the same
            # as for a brand-new place below, with no extra API call, just
            # reading what's already on the row
            place_row = conn.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()
            if place_row:
                suggest.apply_google_confirmed_tags(conn, place_id, dict(place_row))

            added.append(place_id)
            continue

        if source != "new":
            errors.append({"item": item, "error": "Unknown source"})
            continue

        google_place_id = item.get("google_place_id")
        if not google_place_id:
            errors.append({"item": item, "error": "Missing Google place id"})
            continue

        key = config.get("GOOGLE_MAPS_API_KEY")
        if not key:
            errors.append({"item": item, "error": "No GOOGLE_MAPS_API_KEY configured"})
            continue

        if session is None:
            import requests
            session = requests.Session()

        details = resolver.fetch_place_details(session, key, google_place_id)
        if details.get("status") != "ok":
            errors.append({
                "item": item,
                "error": details.get("detail") or "Google Places lookup failed",
            })
            continue

        record = importers.build_record(
            name=item.get("name") or "Untitled place",
            note=note or "",
            address=details.get("address") or item.get("address") or "",
            lat=item.get("lat"),
            lng=item.get("lng"),
        )
        # build_record() only fills place_id from a maps_url, which this
        # path has none of, since it's already known from the chat result
        record["place_id"] = google_place_id

        # Read the note BEFORE the write, because write_records fills a
        # blank one itself. After it has run there is no way to tell a
        # note that was already there from the one just written
        prior_id = importers.find_existing_place(conn, record)
        prior_note = None
        if prior_id:
            prior = conn.execute(
                "SELECT note FROM places WHERE id = ?", (prior_id,)).fetchone()
            prior_note = prior["note"] if prior else None

        importers.write_records(conn, [record], list_id)

        new_local_id = importers.find_existing_place(conn, record)
        if new_local_id:
            # save_place_details() doesn't commit on its own. Every other
            # caller (resolver.backfill_place_details) commits right after
            # it, so this does too
            resolver.save_place_details(conn, new_local_id, details)
            conn.commit()

            # This place was written from a live Google Place Details
            # lookup by its own place id (google_place_id above), not a
            # name the resolver had to guess a match for. That is
            # exactly the confidence resolver.accept() exists to record
            # for a match you have looked at and confirmed by hand.
            # Leaving review_status/match_score unset here would send it
            # straight into the no-pin and review queues for a second,
            # redundant approval pass on a place that was never actually
            # uncertain (Annie's call, 2026-09-03: adding a place should
            # add its pin, not a follow-up chore).
            resolver.accept(conn, new_local_id)

            # write_records only fills a BLANK note, so a place that
            # already had one still needs the append (and the offer to
            # edit it) that the saved branch above makes
            if note and prior_note:
                merged.extend(_write_note(conn, new_local_id, note))

            for slug in tag_slugs:
                tags.apply_tag(conn, new_local_id, slug)

            # Google-confirmed facts (outdoor seating, wheelchair access,
            # and the rest of google_tag_overrides()) already became real
            # tags as a side effect of save_place_details() above, so no
            # separate call is needed here now, since that is the one place
            # every caller of it funnels through (see its own docstring,
            # 2026-09-04)

            # The app now knows this place, but Google Maps itself doesn't
            # yet, so queue a Quick Add reminder so that manual step isn't
            # forgotten. Only this path needs one: a Takeout import or a
            # capture() share-sheet save already exists on Maps by
            # definition, so neither of those queues anything.
            quick_saves.log_already_added(
                conn, importers.google_maps_search_url(record["name"], google_place_id),
                new_local_id, record["name"], list_hint=list_name_for_hint, note=note,
            )

            added.append(new_local_id)
        else:
            errors.append({"item": item, "error": "Could not save this place"})

    chat_sessions.bump_places_added(conn, from_session_id, len(added))

    # The merged list carries the places whose existing note the new one was
    # appended to, so the client can offer them back for editing,
    # since joining two notes is a rescue, not a finished note
    return jsonify({"added": added, "errors": errors, "merged": merged})
