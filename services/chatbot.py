# ========================================================================
#   About This File
# ========================================================================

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
card, or joined late, ends up with all of them either way:

    {"type": "text", "text": "..."}          (the answer, as it's written)
    {"type": "tool_status", "tool": "...", "status": "start"|"done"}
    {"type": "result", "result": {...}, "index": 0}  (one finished card)
    {"type": "done", "summary": "...", "results": [...], "search_context": {...}|None, "usage": {...}}
    {"type": "error", "text": "..."}
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import sqlite3
from collections.abc import Callable, Generator
from datetime        import datetime, timedelta

# Third party
import anthropic

# Local
from services import chat_tools, llm, tags



# ========================================================================
#   Global Variables
# ========================================================================

MAX_ITERATIONS = 4

MAX_RESULTS    = 60



# ========================================================================
#   Budget and Rate Limiting
# ========================================================================

def check_rate_limit(conn: sqlite3.Connection, limit_per_hour: int) -> bool:
    """
    Reports whether another chatbot turn is allowed to start this hour

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage ledger (services/chat_db.get_chat_db())
        limit_per_hour (int): The configured hourly cap

    Returns:
        bool: True when under the cap
    """

    cutoff = (datetime.utcnow() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    count  = conn.execute(
        "SELECT COUNT(*) FROM chat_usage WHERE created_at > ?", (cutoff,)
    ).fetchone()[0]
    return count < limit_per_hour


def month_spend_cents(conn: sqlite3.Connection) -> float:
    """
    Totals the chatbot cost so far this calendar month

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage ledger (services/chat_db.get_chat_db())

    Returns:
        float: Cents spent since the 1st of the current month
    """

    month_start = datetime.utcnow().strftime("%Y-%m-01")
    total       = conn.execute(
        "SELECT COALESCE(SUM(cost_cents), 0) FROM chat_usage WHERE created_at >= ?",
        (month_start,),
    ).fetchone()[0]
    return total or 0.0


def check_budget(conn: sqlite3.Connection, monthly_budget_cents: float) -> bool:
    """
    Reports whether the month's spend is still under the configured budget

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage ledger (services/chat_db.get_chat_db())
        monthly_budget_cents (float): The configured monthly cap

    Returns:
        bool: True when there's budget left
    """

    return month_spend_cents(conn) < monthly_budget_cents


def reserve_usage_row(
    conn:         sqlite3.Connection,
    model:        str,
    scope:        str,
    user_message: str,
    source_env:   str | None = None,
) -> int:
    """
    Logs that a turn is starting, before the Anthropic call happens

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage ledger (services/chat_db.get_chat_db())
        model (str): The model this turn will call
        scope (str): "saved" or "all"
        user_message (str): The person's message, truncated for the log
        source_env (str | None): Which deployment is logging this ("staging", "production", or "local"), config's APP_ENV. A label only; it plays no part in the caps or totals above.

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


def finalize_usage_row(
    conn:           sqlite3.Connection,
    row_id:         int,
    usage:          anthropic.types.Usage | None = None,
    places_lookups: int                          = 0,
    error:          str | None                   = None,
) -> float:
    """
    Fills in what a reserved chat_usage row actually cost

    Args:
        conn (sqlite3.Connection): Open connection to the chat usage ledger (services/chat_db.get_chat_db())
        row_id (int): The id reserve_usage_row() returned
        usage (anthropic.types.Usage | None): The response's usage object, or None when the turn never got a billable response
        places_lookups (int): How many Google Places calls this turn made
        error (str | None): What went wrong, or None for a clean turn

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
#   System Prompt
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


def build_system_prompt(conn: sqlite3.Connection, scope: str, location: str | None = None) -> str:
    """
    Builds the instructions the model sees before the conversation

    Args:
        conn (sqlite3.Connection): Open database connection
        scope (str): "saved" (search_saved_places only), "new" (search_new_places only), or "all" (both)
        location (str | None): The Location filter's value (see services/geo.py), or None. The filter is already enforced on both searches before the model sees a result, so this only tells it where it is looking. Otherwise it writes "here are some places in New York" over a list of Catskills trailheads.

    Returns:
        str: The system prompt
    """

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

Never use an em dash or an en dash. Where one would go, use a comma, a
period, or a new sentence instead.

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
to its own page or to Google Maps. Carry `rating_count` through the same
way whenever the matching search result had one, so the card can show
how many reviews back up the rating."""



# ========================================================================
#   The Turn
# ========================================================================

def stream_ready_results(snapshot: object, already_seen: int) -> list:
    """
    Picks out the results the model has finished writing

    Args:
        snapshot (object): The SDK's running parse of the tool input
        already_seen (int): How many results this call has already handed back, whether or not they were worth sending

    Returns:
        list: The newly closed results, oldest first, exactly as they appear in the snapshot, including any the caller will decide not to send. Returning the whole slice is what keeps the caller's index in step with the snapshot's; filtering here would let the two drift and re-send a result.
    """

    if not isinstance(snapshot, dict):
        return []

    results = snapshot.get("results")
    if not isinstance(results, list):
        return []

    return results[already_seen:-1] if len(results) - 1 > already_seen else []


def build_search_context(saved_search_input: dict | None, location: str | None) -> dict | None:
    """
    Builds what "10 more" needs to repeat this turn's saved-library search

    Args:
        saved_search_input (dict | None): The last search_saved_places call's own input this turn, or None if it never ran
        location (str | None): The Location filter's value this turn used

    Returns:
        dict | None: {"filters", "tag_slugs", "location"}, or None when there is nothing to repeat -- no saved search ran, or Near me was not active, since "10 more by distance" has no point to measure from otherwise
    """

    from services import geo

    if saved_search_input is None or not location or not geo.parse_near(location):
        return None

    return {
        "filters": {
            "text":       saved_search_input.get("text") or "",
            "place_type": saved_search_input.get("place_type"),
            "price_max":  saved_search_input.get("price_max"),
            "vibes":      saved_search_input.get("vibes") or [],
            "dish":       saved_search_input.get("dish"),
        },
        "tag_slugs": saved_search_input.get("tag_slugs"),
        "location":  location,
    }


def run_chat_turn(
    conn:         sqlite3.Connection,
    message:      str,
    history:      list,
    scope:        str,
    config:       dict,
    usage_row_id: int,
    chat_conn:    sqlite3.Connection,
    on_complete:  Callable | None = None,
    location:     str | None      = None,
) -> Generator:
    """
    Runs one full chatbot turn and streams the result as SSE events

    Args:
        conn (sqlite3.Connection): Open connection to the main app database (services/db.get_db()), searches the saved library
        message (str): The person's new message
        history (list): Prior {"role", "content"} turns, already trimmed to a reasonable window by the caller
        scope (str): "saved", "new", or "all"
        config (dict): {"anthropic_key", "google_maps_key"}
        usage_row_id (int): The row reserve_usage_row() already created for this turn
        chat_conn (sqlite3.Connection): Open connection to the chat usage ledger (services/chat_db.get_chat_db()), a separate database from conn above, so finalize_usage_row() below is pointed at it explicitly rather than at conn
        on_complete (Callable | None): Called as (summary, results, tools_used) the moment a turn produces its final answer, however it ends, and before that answer is yielded. This is the seam saving a conversation hangs off (see blueprints/chat/routes.py). Keeping it a callback rather than a session id argument is what keeps this module about running a turn rather than about what the app does with one afterwards.
        location (str | None): The Location filter's value (see services/geo.py), applied to both searches and named in the system prompt

    Returns:
        Generator: Yields SSE-formatted event lines as str
    """

    model  = llm.SONNET_MODEL
    client = anthropic.Anthropic(api_key=config["anthropic_key"], max_retries=3)

    system_prompt = build_system_prompt(conn, scope, location)

    tools = [chat_tools.PRESENT_RESULTS_TOOL]
    if scope in ("saved", "all"):
        tools.append(chat_tools.SEARCH_SAVED_TOOL)
    if scope in ("new", "all"):
        tools.append(chat_tools.SEARCH_NEW_TOOL)

    def finish(summary: str, results: list, tools_used: list) -> None:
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
        except Exception:  # noqa: BLE001 (saving a thread never breaks an answer)
            pass

    messages = list(history) + [{"role": "user", "content": message}]

    import requests
    session                  = requests.Session()
    places_lookups           = 0
    final_usage              = None
    tools_called             = set()
    last_saved_search_input  = None

    try:
        for iteration in range(MAX_ITERATIONS):
            force_present = iteration == MAX_ITERATIONS - 1
            stream_kwargs = {
                "model":         model,
                "max_tokens":    4096,
                "system":        system_prompt,
                "tools":         tools,
                "output_config": {"effort": "low"},
            }
            if force_present:
                stream_kwargs["tool_choice"] = {
                    "type": "tool", "name": "present_results",
                }

            results_seen = 0
            with client.messages.stream(messages=messages, **stream_kwargs) as stream:
                for event in stream:
                    if event.type == "text":
                        yield f"data: {json.dumps({'type': 'text', 'text': event.text})}\n\n"
                    elif event.type == "input_json":
                        for result in stream_ready_results(event.snapshot, results_seen):
                            results_seen += 1
                            if isinstance(result, dict) and result.get("name"):
                                yield f"data: {json.dumps({'type': 'result', 'result': result, 'index': results_seen - 1})}\n\n"
                response = stream.get_final_message()

            final_usage = response.usage

            tool_use_blocks = [
                b for b in response.content if getattr(b, "type", "") == "tool_use"
            ]

            # Results call, whatever the stop reason
            present = next((b for b in tool_use_blocks if b.name == "present_results"), None)
            if present is not None:
                payload = present.input or {}

                raw_results = payload.get("results")
                results     = raw_results[:MAX_RESULTS] if isinstance(raw_results, list) else []
                results     = chat_tools.enrich_with_location(conn, results, location)

                streamed_text = "".join(
                    b.text for b in response.content if getattr(b, "type", "") == "text"
                ).strip()
                summary = streamed_text or payload.get("summary", "")

                search_context = build_search_context(last_saved_search_input, location)

                cost = finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups)
                finish(summary, results, sorted(tools_called))
                yield (
                    "data: "
                    + json.dumps({
                        "type": "done", "summary": summary, "results": results,
                        "tools_used": sorted(tools_called), "search_context": search_context,
                        "usage": {"cost_cents": round(cost, 4)},
                    })
                    + "\n\n"
                )
                return

            if response.stop_reason != "tool_use":
                text = "".join(
                    b.text for b in response.content if getattr(b, "type", "") == "text"
                )
                cost    = finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups)
                summary = text or "I could not find an answer."
                finish(summary, [], sorted(tools_called))
                yield f"data: {json.dumps({'type': 'done', 'summary': summary, 'results': [], 'tools_used': sorted(tools_called), 'usage': {'cost_cents': round(cost, 4)}})}\n\n"
                return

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
                    last_saved_search_input = block.input or {}
                    result = chat_tools.run_search_saved_places(
                        conn, last_saved_search_input, location=location,
                    )
                elif block.name == "search_new_places":
                    tools_called.add(block.name)
                    places_lookups += 1
                    result = chat_tools.run_search_new_places(
                        session, config["google_maps_key"], block.input or {},
                        location=location,
                    )
                    if scope == "new":
                        result = chat_tools.drop_already_saved(conn, result)
                else:
                    result = {"error": f"Unknown tool {block.name}"}

                yield f"data: {json.dumps({'type': 'tool_status', 'tool': block.name, 'status': 'done'})}\n\n"

                tool_results.append({
                    "type":        "tool_result",
                    "tool_use_id": block.id,
                    "content":     json.dumps(result),
                    "is_error":    bool(result.get("error")),
                })

            messages = messages + [
                {"role": "assistant", "content": assistant_blocks},
                {"role": "user", "content": tool_results},
            ]

        cost      = finalize_usage_row(chat_conn, usage_row_id, final_usage, places_lookups,
                                       error="no present_results after max iterations")
        exhausted = ("That took more searching than expected. Try asking again, "
                     "maybe more specifically.")
        finish(exhausted, [], sorted(tools_called))
        yield f"data: {json.dumps({'type': 'done', 'summary': exhausted, 'results': [], 'tools_used': sorted(tools_called), 'usage': {'cost_cents': round(cost, 4)}})}\n\n"

    except GeneratorExit:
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
    except Exception as error:  # noqa: BLE001 (last resort, never leave the stream hanging)
        finalize_usage_row(chat_conn, usage_row_id, None, places_lookups, error=str(error))
        yield f"data: {json.dumps({'type': 'error', 'text': 'Something went wrong. Try again.'})}\n\n"