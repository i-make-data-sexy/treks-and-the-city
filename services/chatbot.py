"""
Runs one chatbot turn: a Sonnet tool-use loop over the saved library and,
when the person has switched discovery on, real Google Places results,
finishing with a forced present_results call so the UI always gets one
predictable, renderable shape back.

Streams as server-sent events so the caller (blueprints/chat/routes.py)
can hand the response straight to the browser as it's generated. Both
halves of an answer stream: the text as the model writes it, and the
result cards one at a time as each is finished, read off the running
parse of the present_results tool call (see stream_ready_results). The
done event still carries the complete set, so a client that missed a
card -- or joined late -- ends up with all of them either way:

    {"type": "text", "text": "..."}          -- the answer, as it's written
    {"type": "tool_status", "tool": "...", "status": "start"|"done"}
    {"type": "result", "result": {...}, "index": 0}  -- one finished card
    {"type": "done", "summary": "...", "results": [...], "usage": {...}}
    {"type": "error", "text": "..."}
"""

import json
from datetime import datetime, timedelta

import anthropic

from services import chat_tools, llm, tags

MAX_ITERATIONS = 4

# A backstop against a runaway answer, not a cap on a real one. It was 10,
# which quietly truncated genuine results: ask for every pedestrian bridge
# in the city and you got ten, with nothing saying there were more. What
# each search can actually find is set per source in services/chat_tools.py
# (the saved library is generous, discovery stops at one Google page), and
# this only exists so a malformed tool call cannot dump the whole library
# into one answer.
MAX_RESULTS = 60


# ========================================================================
#   Budget and rate limiting
# ========================================================================

#
# chat_usage does three jobs from one table: the cost ledger the usage
# page reads, the request log, and the rate-limit counter. A row is
# reserved (reserve_usage_row) the moment a turn is allowed to start --
# before the Anthropic call, not after it succeeds -- so a crash or a
# lost connection mid-turn still counts toward the hourly cap the same
# way a clean turn does. finalize_usage_row then fills in what actually
# happened once the turn ends, however it ends.
#
# Every function below takes a `conn` that must be the chat usage ledger
# connection (services/chat_db.get_chat_db()), NOT the main app database
# connection (services/db.get_db()) -- the ledger has lived in its own
# database, separate from places.db, since 2026-09-04, so staging and
# production can be pointed at the same file and share one real total.
# See services/chat_db.py's module docstring for why.

def check_rate_limit(conn, limit_per_hour):
    """
    Reports whether another chatbot turn is allowed to start this hour

    Counts every chat_usage row in the last hour, including rows still
    mid-turn or that ended in an error -- see the module docstring above
    for why every attempt has to count, not just the billed ones.

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage
            ledger (services/chat_db.get_chat_db())
        limit_per_hour (int): The configured hourly cap

    Returns:
        bool: True when under the cap
    """
    cutoff = (datetime.utcnow() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    count = conn.execute(
        "SELECT COUNT(*) FROM chat_usage WHERE created_at > ?", (cutoff,)
    ).fetchone()[0]
    return count < limit_per_hour


def month_spend_cents(conn):
    """
    Totals the chatbot cost so far this calendar month

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage
            ledger (services/chat_db.get_chat_db())

    Returns:
        float: Cents spent since the 1st of the current month
    """
    month_start = datetime.utcnow().strftime("%Y-%m-01")
    total = conn.execute(
        "SELECT COALESCE(SUM(cost_cents), 0) FROM chat_usage WHERE created_at >= ?",
        (month_start,),
    ).fetchone()[0]
    return total or 0.0


def check_budget(conn, monthly_budget_cents):
    """
    Reports whether the month's spend is still under the configured budget

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage
            ledger (services/chat_db.get_chat_db())
        monthly_budget_cents (float): The configured monthly cap

    Returns:
        bool: True when there's budget left
    """
    return month_spend_cents(conn) < monthly_budget_cents


def reserve_usage_row(conn, model, scope, user_message, source_env=None):
    """
    Logs that a turn is starting, before the Anthropic call happens

    Call this only after check_rate_limit() and check_budget() both pass
    -- it counts as an attempt from the moment it commits, so calling it
    unconditionally would let a blocked request still eat into the next
    caller's rate-limit window.

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage
            ledger (services/chat_db.get_chat_db())
        model (str): The model this turn will call
        scope (str): "saved" or "all"
        user_message (str): The person's message, truncated for the log
        source_env (str): Which deployment is logging this ("staging",
            "production", or "local") -- config's APP_ENV. A label only;
            it plays no part in the caps or totals above.

    Returns:
        int: The new chat_usage row id, to pass to finalize_usage_row()
    """
    cursor = conn.execute(
        "INSERT INTO chat_usage (model, scope, user_message, source_env) "
        "VALUES (?, ?, ?, ?)",
        (model, scope, (user_message or "")[:200], source_env),
    )
    conn.commit()
    return cursor.lastrowid


def finalize_usage_row(conn, row_id, usage=None, places_lookups=0, error=None):
    """
    Fills in what a reserved chat_usage row actually cost

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage
            ledger (services/chat_db.get_chat_db())
        row_id (int): The id reserve_usage_row() returned
        usage (anthropic.types.Usage): The response's usage object, or
            None when the turn never got a billable response
        places_lookups (int): How many Google Places calls this turn made
        error (str): What went wrong, or None for a clean turn

    Returns:
        float: The cost recorded, in cents
    """
    model = conn.execute(
        "SELECT model FROM chat_usage WHERE id = ?", (row_id,)
    ).fetchone()["model"]
    cost = llm.usage_cost_cents(model, usage) if usage else 0.0

    conn.execute(
        """
        UPDATE chat_usage SET
            input_tokens = ?, output_tokens = ?, cache_read_tokens = ?,
            cache_creation_tokens = ?, places_lookups = ?, cost_cents = ?,
            error = ?
        WHERE id = ?
        """,
        (
            getattr(usage, "input_tokens", 0) or 0 if usage else 0,
            getattr(usage, "output_tokens", 0) or 0 if usage else 0,
            getattr(usage, "cache_read_input_tokens", 0) or 0 if usage else 0,
            getattr(usage, "cache_creation_input_tokens", 0) or 0 if usage else 0,
            places_lookups, cost, error, row_id,
        ),
    )
    conn.commit()

    return cost


# ========================================================================
#   System prompt
# ========================================================================

DISCOVERY_NOTES = {
    "all": (
        "Discovery is ON for this turn. The person explicitly asked to see "
        "beyond their saved places, so that's a standing instruction for "
        "this question, not a last resort to reach for only when "
        "search_saved_places comes back empty. Call search_new_places on "
        "every question here, in parallel with search_saved_places, UNLESS "
        "the question is unambiguously and explicitly only about saved "
        "data (e.g. 'in my NYC Tacos list', 'that I've already saved', "
        "'on my map') -- in that narrow case, saved data is the actual "
        "answer and reaching outside it would be wrong, not thorough. "
        "When both tools return results, don't silently drop the new ones "
        "just because saved already had enough -- blend them, and let each "
        "result's own source (saved vs. new) speak for itself. Prefer "
        "real, currently-open places over guessing."
    ),
    "saved": (
        "Discovery is OFF for this turn: answer only from "
        "search_saved_places. If nothing matches, say so plainly rather "
        "than guessing at a place that might exist -- do not invent an "
        "answer, and do not suggest turning discovery on unless the person "
        "asks why nothing came back."
    ),
    "new": (
        "This turn is discovery ONLY: search_new_places is your one search "
        "tool, and anything already in the library has been filtered out "
        "of its results before you see them. So every place you get back "
        "is genuinely new to this person -- treat it that way, and never "
        "claim or imply a result is already saved. Do not apologise for "
        "not searching their saved places; not searching them is the "
        "point of this mode. If a question is unmistakably about what they "
        "have already saved ('which of my places...', 'on my map'), say "
        "plainly that this mode only looks for new places and that Saved "
        "only or All listings would answer it. Prefer real, currently-open "
        "places over guessing."
    ),
}


def build_system_prompt(conn, scope, location=None):
    """
    Builds the instructions the model sees before the conversation

    Args:
        conn (sqlite3.Connection): Open database connection
        scope (str): "saved" (search_saved_places only), "new"
            (search_new_places only), or "all" (both)
        location (str): The Location filter's value (see services/geo.py),
            or None. The filter is already enforced on both searches
            before the model sees a result, so this only tells it where
            it is looking -- otherwise it writes "here are some places in
            New York" over a list of Catskills trailheads.

    Returns:
        str: The system prompt
    """
    # The tag vocabulary only filters search_saved_places, so a
    # discovery-only turn -- which never gets that tool -- would be paying
    # for a list of slugs it has no way to use
    if scope == "new":
        tag_section = ""
    else:
        tag_lines = "\n".join(
            f"- {t['slug']} ({t['name']})" for t in tags.all_tags(conn)
        )
        tag_section = (
            "\nThe tag vocabulary you can filter search_saved_places by "
            f"(use the slug, not the name):\n{tag_lines}\n"
        )

    discovery_note = DISCOVERY_NOTES.get(scope, DISCOVERY_NOTES["saved"])

    if location:
        from services import geo
        location_note = (
            f"\nThis search is confined to {geo.phrase_for(location)}. That "
            "is already applied to every search you run, so you do not need "
            "to add it to your query and must not widen it. Say where you "
            "looked if the answer comes back thin -- an empty list is much "
            "easier to read as \"nothing there\" than as \"nothing anywhere\".\n"
        )
    else:
        location_note = ""

    return f"""You are the search assistant inside Treks and the City, a
private app that indexes one person's saved Google Maps places so they can
search and filter them in plain English.

You have up to {MAX_ITERATIONS} turns to use your tools, and you must end
by calling present_results exactly once, even when you found nothing.

Write your actual answer as ordinary text, not inside the tool call --
the person watches this text appear as you write it, which is the whole
point, so writing the answer only inside present_results' `summary` field
means they see nothing until the very end and then everything at once.
On the turn you call present_results, write the answer as text first,
then call present_results right after with just the `results` array.
present_results' own `summary` field is a fallback only, for the rare
turn where you have no room left to write text first -- leave it
matching whatever you already wrote, or fill it in fresh if that
happens.

Return every place that genuinely answers the question, not a sample of
them. If fifteen fit, present fifteen. Do not trim a real list down to a
round number, and do not pad a short one to reach one -- ask your search
tools for as many as the question needs (their `limit` argument), and
leave a result out only when it does not actually answer what was asked.

{discovery_note}
{location_note}{tag_section}
Be concrete and brief in your answer -- one to three sentences. The
results render as their own cards below it, so do not repeat their
names, addresses, or ratings inside the text.

Write about the places, never about your own search. Do not mention
which tools you called, what a search returned before you narrowed it,
or what you discarded on the way -- "I filtered out the zoos and
bridges that came up" tells the person about your process and quietly
invites them to doubt the answers you kept. They asked for museums; a
list of museums is the whole answer. Same for apologies about a thin
result: say plainly that few matched, not why your first attempt was
wrong.

Every result's `address` field must carry through whatever address the
matching search result had -- never drop it, and never leave it blank
just because it was already in your summary. The same goes for `slug`
on a 'saved' result and `lat`/`lng`/`google_place_id` on a 'new' one --
copy them through unchanged, since the app uses them to link each result
to its own page or to Google Maps."""


# ========================================================================
#   The turn
# ========================================================================

def stream_ready_results(snapshot, already_seen):
    """
    Picks out the results the model has finished writing

    present_results arrives as one tool call, but the SDK hands back a
    running parse of it as the JSON streams in (the `snapshot` on each
    input_json event). So the results can be shown one at a time, as they
    are written, instead of all landing together at the end -- which on a
    ten-result answer is the difference between watching a list build and
    staring at a spinner.

    Only results the model has moved PAST are returned: the last entry in
    the snapshot is usually still half-written (a name cut mid-word, an
    address not started), and the `done` event carries the complete set
    anyway, so the tail is left for it.

    Args:
        snapshot (object): The SDK's running parse of the tool input
        already_seen (int): How many results this call has already
            handed back, whether or not they were worth sending

    Returns:
        list: The newly closed results, oldest first, exactly as they
            appear in the snapshot -- including any the caller will
            decide not to send. Returning the whole slice is what keeps
            the caller's index in step with the snapshot's; filtering
            here would let the two drift and re-send a result.
    """
    if not isinstance(snapshot, dict):
        return []

    results = snapshot.get("results")
    # The only tool with a `results` array is present_results, which is
    # what makes this safe to run against every tool's input stream
    if not isinstance(results, list):
        return []

    return results[already_seen:-1] if len(results) - 1 > already_seen else []


def run_chat_turn(conn, message, history, scope, config, usage_row_id, chat_conn,
                  on_complete=None, location=None):
    """
    Runs one full chatbot turn and streams the result as SSE events

    Args:
        conn (sqlite3.Connection): Open connection to the main app
            database (services/db.get_db()) -- searches the saved library
        message (str): The person's new message
        history (list): Prior {"role", "content"} turns, already trimmed
            to a reasonable window by the caller
        scope (str): "saved", "new", or "all"
        config (dict): {"anthropic_key", "google_maps_key"}
        usage_row_id (int): The row reserve_usage_row() already created
            for this turn
        chat_conn (sqlite3.Connection): Open connection to the chat usage
            ledger (services/chat_db.get_chat_db()) -- a separate
            database from conn above, so finalize_usage_row() below is
            pointed at it explicitly rather than at conn
        on_complete (callable): Called as (summary, results, tools_used)
            the moment a turn produces its final answer, however it ends,
            and before that answer is yielded. This is the seam saving a
            conversation hangs off (see blueprints/chat/routes.py) --
            keeping it a callback rather than a session id argument is
            what keeps this module about running a turn rather than about
            what the app does with one afterwards.
        location (str): The Location filter's value (see services/geo.py),
            applied to both searches and named in the system prompt

    Returns:
        Generator: Yields SSE-formatted event lines as str
    """
    model = llm.SONNET_MODEL
    client = anthropic.Anthropic(api_key=config["anthropic_key"], max_retries=3)

    system_prompt = build_system_prompt(conn, scope, location)

    # Which tools exist at all is how each scope is actually enforced. A
    # prompt asking the model not to search saved places is a request; not
    # handing it the tool is a guarantee.
    tools = [chat_tools.PRESENT_RESULTS_TOOL]
    if scope in ("saved", "all"):
        tools.append(chat_tools.SEARCH_SAVED_TOOL)
    if scope in ("new", "all"):
        tools.append(chat_tools.SEARCH_NEW_TOOL)

    def finish(summary, results, tools_used):
        """
        Hands the finished answer to the caller's on_complete, if any

        Args:
            summary (str): The answer text
            results (list): The result cards
            tools_used (list): Which search tools ran

        Returns:
            None
        """
        if on_complete is None:
            return
        try:
            on_complete(summary, results, tools_used)
        except Exception:  # noqa: BLE001 -- saving a thread never breaks an answer
            pass

    messages = list(history) + [{"role": "user", "content": message}]

    import requests
    session = requests.Session()
    places_lookups = 0
    final_usage = None
    # Which search tools this turn actually called, surfaced in the done
    # event so the UI can show what was searched rather than leaving the
    # person to infer it from the result badges -- see the "searched"
    # caption in chat.js
    tools_called = set()

    try:
        for iteration in range(MAX_ITERATIONS):
            force_present = iteration == MAX_ITERATIONS - 1
            stream_kwargs = {
                "model": model,
                "max_tokens": 4096,
                "system": system_prompt,
                "tools": tools,
                "output_config": {"effort": "low"},
            }
            if force_present:
                stream_kwargs["tool_choice"] = {
                    "type": "tool", "name": "present_results",
                }

            # Iterating the events rather than stream.text_stream, which
            # only ever yields text: the results are written as a tool
            # call, and streaming those out card by card (see
            # stream_ready_results) is what this loop is for.
            # Counts every result the snapshot has closed, sent or not, so
            # it stays a straight index into that array.
            results_seen = 0
            with client.messages.stream(messages=messages, **stream_kwargs) as stream:
                for event in stream:
                    if event.type == "text":
                        yield f"data: {json.dumps({'type': 'text', 'text': event.text})}\n\n"
                    elif event.type == "input_json":
                        for result in stream_ready_results(event.snapshot, results_seen):
                            results_seen += 1
                            # A card with no name has nothing to draw. It
                            # still counts above, and the done event will
                            # carry it if it turns out to be real.
                            if isinstance(result, dict) and result.get("name"):
                                yield f"data: {json.dumps({'type': 'result', 'result': result, 'index': results_seen - 1})}\n\n"
                response = stream.get_final_message()

            final_usage = response.usage

            if response.stop_reason != "tool_use":
                # The model answered in plain text instead of calling
                # present_results -- treat it as a summary with no
                # results rather than losing the response entirely
                text = "".join(
                    b.text for b in response.content if getattr(b, "type", "") == "text"
                )
                cost = finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups)
                summary = text or "I could not find an answer."
                finish(summary, [], sorted(tools_called))
                yield f"data: {json.dumps({'type': 'done', 'summary': summary, 'results': [], 'tools_used': sorted(tools_called), 'usage': {'cost_cents': round(cost, 4)}})}\n\n"
                return

            tool_use_blocks = [
                b for b in response.content if getattr(b, "type", "") == "tool_use"
            ]

            present = next((b for b in tool_use_blocks if b.name == "present_results"), None)
            if present is not None:
                payload = present.input or {}

                # present_results' schema declares `results` as an array,
                # but a tool call is still just JSON the model wrote --
                # it can occasionally hand back something else for a
                # field (a bare string has been seen in practice) even
                # with tool_choice forcing the call. Slicing a string
                # here used to silently turn it into a short string
                # instead of a list, which the browser then hit as
                # "results.forEach is not a function" with nothing
                # upstream showing anything went wrong. Guard the type
                # explicitly rather than trusting the schema held.
                raw_results = payload.get("results")
                results = raw_results[:MAX_RESULTS] if isinstance(raw_results, list) else []

                # The text the model wrote in this same response already
                # streamed to the client via stream.text_stream above, so
                # that's the real answer -- present_results' own summary
                # field is only a fallback for the turn tool_choice forces
                # present_results with no text alongside it (the last
                # iteration). Preferring the streamed text is what makes
                # the answer appear progressively instead of arriving all
                # at once with the results.
                streamed_text = "".join(
                    b.text for b in response.content if getattr(b, "type", "") == "text"
                ).strip()
                summary = streamed_text or payload.get("summary", "")

                cost = finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups)
                finish(summary, results, sorted(tools_called))
                yield f"data: {json.dumps({'type': 'done', 'summary': summary, 'results': results, 'tools_used': sorted(tools_called), 'usage': {'cost_cents': round(cost, 4)}})}\n\n"
                return

            # Run every other tool call this turn (parallel tool use is on
            # by default), then return every tool_result in one user
            # message -- splitting them across messages is what silently
            # trains the model to stop calling tools in parallel.
            assistant_blocks = []
            for b in response.content:
                btype = getattr(b, "type", None)
                if btype == "text":
                    assistant_blocks.append({"type": "text", "text": b.text})
                elif btype == "tool_use":
                    assistant_blocks.append({
                        "type": "tool_use", "id": b.id, "name": b.name, "input": b.input,
                    })

            tool_results = []
            for block in tool_use_blocks:
                yield f"data: {json.dumps({'type': 'tool_status', 'tool': block.name, 'status': 'start'})}\n\n"

                if block.name == "search_saved_places":
                    tools_called.add(block.name)
                    result = chat_tools.run_search_saved_places(
                        conn, block.input or {}, location=location,
                    )
                elif block.name == "search_new_places":
                    tools_called.add(block.name)
                    places_lookups += 1
                    result = chat_tools.run_search_new_places(
                        session, config["google_maps_key"], block.input or {},
                        location=location,
                    )
                    if scope == "new":
                        # "New only" means places not already on file, so
                        # the filtering happens here rather than in the
                        # prompt: the model never sees a place the
                        # library already has, and so cannot present one
                        result = chat_tools.drop_already_saved(conn, result)
                else:
                    result = {"error": f"Unknown tool {block.name}"}

                yield f"data: {json.dumps({'type': 'tool_status', 'tool': block.name, 'status': 'done'})}\n\n"

                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(result),
                    "is_error": bool(result.get("error")),
                })

            messages = messages + [
                {"role": "assistant", "content": assistant_blocks},
                {"role": "user", "content": tool_results},
            ]

        # Exhausted MAX_ITERATIONS without present_results ever landing
        # (the forced tool_choice on the last iteration should prevent
        # this, but a model that still answers in text on a forced turn
        # is not impossible) -- log what happened and tell the person
        # plainly rather than hanging
        cost = finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups,
                                  error="no present_results after max iterations")
        exhausted = ("That took more searching than expected. Try asking again, "
                     "maybe more specifically.")
        finish(exhausted, [], sorted(tools_called))
        yield f"data: {json.dumps({'type': 'done', 'summary': exhausted, 'results': [], 'tools_used': sorted(tools_called), 'usage': {'cost_cents': round(cost, 4)}})}\n\n"

    except GeneratorExit:
        # The browser tab closed or navigated away. Exiting the `with
        # client.messages.stream(...)` block on the way out closes the
        # connection, which stops Anthropic generating any more of this
        # response. final_usage may still be None (a disconnect during
        # the very first stream), in which case this records a 0-cost
        # row -- which is honest, since a mid-token cancel gives no
        # usage object to read a real count from -- but it still counts
        # as an attempt for the rate limit, which is the point.
        finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups,
                           error="client disconnected")
        raise
    except anthropic.RateLimitError as error:
        finalize_usage_row(chat_conn, usage_row_id, None, places_lookups, error=str(error))
        yield f"data: {json.dumps({'type': 'error', 'text': 'Anthropic is rate-limiting this key right now. Try again in a moment.'})}\n\n"
    except anthropic.APIStatusError as error:
        finalize_usage_row(chat_conn, usage_row_id, None, places_lookups, error=str(error))
        yield f"data: {json.dumps({'type': 'error', 'text': 'The chatbot is momentarily unavailable. Try again.'})}\n\n"
    except anthropic.APIConnectionError as error:
        finalize_usage_row(chat_conn, usage_row_id, None, places_lookups, error=str(error))
        yield f"data: {json.dumps({'type': 'error', 'text': 'Could not reach Anthropic. Check the connection and try again.'})}\n\n"
    except Exception as error:  # noqa: BLE001 -- last resort, never leave the stream hanging
        finalize_usage_row(chat_conn, usage_row_id, None, places_lookups, error=str(error))
        yield f"data: {json.dumps({'type': 'error', 'text': 'Something went wrong. Try again.'})}\n\n"
