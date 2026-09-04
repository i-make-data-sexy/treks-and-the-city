"""
Routes for the chatbot -- the "Ask" screen, the streaming chat endpoint,
and adding what it finds back into the library.

Gated the same way blueprints/main/tagging.py gates itself: every route
here costs real money or writes data, so a before_request covers the
whole blueprint rather than decorating each view.
"""

from datetime import datetime

from flask import (Blueprint, Response, current_app, jsonify, redirect,
                   render_template, request, stream_with_context, url_for)

from services import (chat_db, chatbot, importers, llm, membership,
                      quick_saves, resolver, search, suggest, tags)
from services.auth import is_logged_in, next_url_for_login
from services.db import get_db

chat_bp = Blueprint("chat", __name__, template_folder="templates")


@chat_bp.before_request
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


# ========================================================================
#   Screens
# ========================================================================

@chat_bp.route("/ask/")
def ask():
    """
    Renders the chat screen.

    Returns:
        str: Rendered HTML
    """
    conn = get_db()
    return render_template(
        "chat/ask.html",
        lists=search.all_lists(conn),
        # place_id=None here, unlike the tagging screen's own use of this
        # function, so every tag starts un-applied -- this is a fresh
        # picker for places not yet added, not an editor for one place.
        tag_groups=tags.grouped_tags(conn),
    )


@chat_bp.route("/manage/chat-usage/")
def usage():
    """
    Shows what the chatbot has cost, day by day, against the configured
    monthly budget.

    Reads the shared chat usage ledger (services/chat_db.py), not the
    main app database -- staging and production each keep their own
    places.db, but this table can be pointed at the same file on both
    (CHAT_DB_PATH), so this page is one combined total rather than each
    environment only ever seeing its own half.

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

    # Purely a transparency line under the tiles -- "is this really
    # combined?" -- so it only needs this month's split, not history,
    # and only renders (see usage.html) when more than one environment
    # has actually logged something.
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

def _trim_history(raw_history):
    """
    Keeps the client-sent conversation to a sane window and shape.

    Args:
        raw_history (list): Whatever the client posted as history

    Returns:
        list: Up to the last 10 valid {"role", "content"} turns
    """
    trimmed = []
    for turn in (raw_history or [])[-10:]:
        role = turn.get("role")
        content = turn.get("content")
        if role in ("user", "assistant") and content:
            trimmed.append({"role": role, "content": content})
    return trimmed


@chat_bp.route("/api/chat/", methods=["POST"])
def api_chat():
    """
    Runs one chatbot turn and streams the answer back as SSE.

    Returns:
        Response: A text/event-stream response, or a plain JSON error when
            the turn is blocked before it starts
    """
    conn = get_db()
    # A separate connection -- possibly to a separate database file, see
    # services/chat_db.py -- so the rate limit, the budget, and the
    # eventual cost all read against the shared ledger rather than
    # against just this environment's own places.db.
    chat_conn = chat_db.get_chat_db()
    config = current_app.config

    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    if not message:
        return jsonify({"error": "A message is required"}), 400

    scope = "all" if payload.get("scope") == "all" else "saved"
    history = _trim_history(payload.get("history"))

    if not config.get("ANTHROPIC_API_KEY"):
        return jsonify({"error": "No ANTHROPIC_API_KEY configured"}), 400

    if scope == "all" and not config.get("GOOGLE_MAPS_API_KEY"):
        return jsonify({
            "error": "All-listings discovery needs GOOGLE_MAPS_API_KEY. "
                     "Switch to saved places only, or add the key.",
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

    run_config = {
        "anthropic_key": config["ANTHROPIC_API_KEY"],
        "google_maps_key": config.get("GOOGLE_MAPS_API_KEY"),
    }

    return Response(
        stream_with_context(
            chatbot.run_chat_turn(
                conn, message, history, scope, run_config, usage_row_id, chat_conn,
            )
        ),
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

@chat_bp.route("/api/chat/add/", methods=["POST"])
def api_add():
    """
    Adds selected chat results to a list -- an existing one already
    saved, or a brand new one named on the spot.

    A "saved" item just links an existing place to the list. A "new" item
    re-fetches full details by its Google place id (rather than trusting
    the chat-time snapshot, which may be a few minutes stale) and writes
    it through the same import pipeline every Takeout/capture record goes
    through, so it dedups and slugs exactly the same way. A brand-new
    place is also marked reviewed right away (resolver.accept) -- the
    Google place id lookup that just resolved it IS the confirmation, so
    it gets a pin immediately instead of waiting behind a second,
    redundant look on the review or no-pin screens.

    Tags, when given, apply to every place in the batch the same way the
    note does -- this is a quick first pass, not a replacement for the
    tagging screen's per-place editor. Every place in the batch also
    picks up whatever tags Google itself has already confirmed (see
    suggest.apply_google_confirmed_tags, called for the "new" branch as
    a side effect of resolver.save_place_details, and directly here for
    "saved") -- those are real answers, not a keyword guess, so they
    skip the usual "click to confirm" step. A keyword-guessed tag is the
    only kind still left for the tagging
    screen to offer as a suggestion.

    Returns:
        Response: JSON {"added": [place ids], "errors": [...]}
    """
    payload = request.get_json(silent=True) or {}
    items = payload.get("items") or []
    if not items:
        return jsonify({"error": "No items to add"}), 400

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
        # For the Quick Add reminder below -- display only, so a list
        # that's somehow gone by the time this runs just leaves it blank
        # rather than failing the add.
        row = conn.execute("SELECT name FROM lists WHERE id = ?", (list_id,)).fetchone()
        list_name_for_hint = row["name"] if row else None

    note = (payload.get("note") or "").strip() or None

    tag_slugs = payload.get("tags") or []
    if isinstance(tag_slugs, str):
        tag_slugs = [tag_slugs]
    # apply_tag() silently no-ops on a slug that doesn't exist, so a stray
    # value here just does nothing rather than erroring the whole add.
    tag_slugs = [s for s in tag_slugs if isinstance(s, str) and s.strip()]

    added = []
    errors = []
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
                # Fill a blank note only -- never overwrite one already there,
                # the same rule every other note-writer in the app follows.
                conn.execute(
                    "UPDATE places SET note = COALESCE(NULLIF(note, ''), ?),"
                    "                  updated_at = datetime('now') WHERE id = ?",
                    (note, place_id),
                )
                conn.commit()

            for slug in tag_slugs:
                tags.apply_tag(conn, place_id, slug)

            # Whatever Google has already confirmed for this place (from
            # an earlier backfill, if one ran) gets applied too, the same
            # as for a brand-new place below -- no extra API call, just
            # reading what's already on the row.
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
        # path has none of -- it's already known from the chat result.
        record["place_id"] = google_place_id

        importers.write_records(conn, [record], list_id)

        new_local_id = importers.find_existing_place(conn, record)
        if new_local_id:
            # save_place_details() doesn't commit on its own -- every other
            # caller (resolver.backfill_place_details) commits right after
            # it, so this does too.
            resolver.save_place_details(conn, new_local_id, details)
            conn.commit()

            # This place was written from a live Google Place Details
            # lookup by its own place id (google_place_id above), not a
            # name the resolver had to guess a match for -- that is
            # exactly the confidence resolver.accept() exists to record
            # for a match you have looked at and confirmed by hand.
            # Leaving review_status/match_score unset here would send it
            # straight into the no-pin and review queues for a second,
            # redundant approval pass on a place that was never actually
            # uncertain (Annie's call, 2026-09-03: adding a place should
            # add its pin, not a follow-up chore).
            resolver.accept(conn, new_local_id)

            for slug in tag_slugs:
                tags.apply_tag(conn, new_local_id, slug)

            # Google-confirmed facts (outdoor seating, wheelchair access,
            # and the rest of google_tag_overrides()) already became real
            # tags as a side effect of save_place_details() above -- no
            # separate call needed here now, since that is the one place
            # every caller of it funnels through (see its own docstring,
            # 2026-09-04).

            # The app now knows this place, but Google Maps itself doesn't
            # yet -- queue a Quick Add reminder so that manual step isn't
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

    return jsonify({"added": added, "errors": errors})
