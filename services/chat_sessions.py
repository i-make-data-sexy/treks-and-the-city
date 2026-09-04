"""
Saved Chat conversations: creating them, appending turns, and reading
them back so a thread can be picked up where it was left.

Chat used to keep nothing at all. Every question started a blank screen,
a reload threw the conversation away, and the only trace a thread ever
left was whatever places got filed from it. That was a deliberate first
pass -- cross-page thread persistence is easy to get wrong -- but it
also meant the most useful thing about a conversation, that it happened
and what it turned up, was gone by the next morning. These tables are
that decision reversed (see chat_sessions/chat_messages in
services/db.py for why they live in places.db rather than beside the
cost ledger).

Two windows matter here and they are not the same size:

  * `history_for_model` is what the next turn is billed for, so it stays
    short (the last few turns, text only).
  * `messages_for_render` is what the person sees, so it is the whole
    thread, result cards included.
"""

import json
import re
import secrets

from services import geo

MAX_TITLE_LENGTH = 48

# How long the URL-facing id is, in bytes of randomness. Sixteen hex
# characters, which is short enough to read out and far past guessing.
TOKEN_BYTES = 8

# How many prior turns ride along to the model on a follow-up question.
# Matches the window blueprints/chat/routes.py already trimmed the
# client-sent history to, so a resumed thread costs exactly what an
# in-page one does rather than re-billing a long conversation in full.
MODEL_HISTORY_TURNS = 10

VALID_SCOPES = ("new", "saved", "all")


# ========================================================================
#   Titles
# ========================================================================

def derive_title(message):
    """
    Turns the first question of a thread into its title.

    Titles are derived rather than typed: naming a conversation before
    having it is a chore, and the question asked is already the best
    description of what the thread is about. Cut on a word boundary so
    the result reads as a phrase rather than a severed word.

    Args:
        message (str): The person's first message in the thread

    Returns:
        str: A short title, never empty
    """
    text = re.sub(r"\s+", " ", (message or "").strip())
    if not text:
        return "New conversation"

    # Drop a trailing question mark only on a title that gets truncated
    # below -- a short question keeps its punctuation, since "Any good
    # tacos?" reads as the question it was.
    if len(text) <= MAX_TITLE_LENGTH:
        return text

    cut = text[:MAX_TITLE_LENGTH].rstrip()
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,.;:!?-") + "…"


def normalize_scope(value):
    """
    Coerces whatever arrived into one of the three real scopes.

    Args:
        value (str): A scope name from a request or a database row

    Returns:
        str: 'new', 'saved', or 'all' -- defaulting to 'new'
    """
    return value if value in VALID_SCOPES else "new"


# ========================================================================
#   Writing
# ========================================================================

def new_token():
    """
    Makes a conversation's URL-facing id.

    Random rather than the row's own number. A sequential /chat/7/ says
    how many conversations came before it, and invites editing the
    number to reach one you did not open -- which is only harmless here
    because there is exactly one account. Random costs nothing and is
    the right habit either way.

    Returns:
        str: 16 lowercase hex characters
    """
    return secrets.token_hex(TOKEN_BYTES)


def backfill_tokens(conn):
    """
    Gives a token to any conversation saved before the column existed.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many rows were filled
    """
    rows = conn.execute(
        "SELECT id FROM chat_sessions WHERE token IS NULL OR token = ''"
    ).fetchall()

    for row in rows:
        conn.execute(
            "UPDATE chat_sessions SET token = ? WHERE id = ?",
            (new_token(), row["id"]),
        )

    if rows:
        conn.commit()
    return len(rows)


def create_session(conn, first_message, scope, location=None):
    """
    Opens a new conversation, titled from its first question.

    Called only once a turn is actually going to run, so a visit to the
    Chat screen that never asks anything leaves nothing behind.

    Args:
        conn (sqlite3.Connection): Open database connection
        first_message (str): The question that starts the thread
        scope (str): 'new', 'saved', or 'all'
        location (str): Where to look (see services/geo.py)

    Returns:
        int: The new session's id
    """
    cursor = conn.execute(
        "INSERT INTO chat_sessions (token, title, scope, location) VALUES (?, ?, ?, ?)",
        (new_token(), derive_title(first_message), normalize_scope(scope),
         geo.normalize(location)),
    )
    conn.commit()
    return cursor.lastrowid


def append_message(conn, session_id, role, content, results=None, tools=None):
    """
    Adds one turn to a conversation and marks the thread as touched.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation this turn belongs to
        role (str): 'user' or 'assistant'
        content (str): The visible text of the turn
        results (list): Assistant turns only -- the result cards produced
        tools (list): Assistant turns only -- which search tools ran

    Returns:
        int: The new message's id
    """
    cursor = conn.execute(
        """
        INSERT INTO chat_messages (session_id, role, content, results_json, tools_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            session_id,
            role,
            content or "",
            json.dumps(results) if results else None,
            json.dumps(tools) if tools else None,
        ),
    )
    conn.execute(
        "UPDATE chat_sessions SET updated_at = datetime('now') WHERE id = ?",
        (session_id,),
    )
    conn.commit()
    return cursor.lastrowid


def set_filters(conn, session_id, scope, location):
    """
    Records the two menus a thread is now being asked under.

    Either can move mid-conversation, and the thread remembers wherever
    it was left, so reopening it comes back to the same settings rather
    than the app's defaults.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation to update
        scope (str): 'new', 'saved', or 'all'
        location (str): Where to look (see services/geo.py)

    Returns:
        None
    """
    conn.execute(
        "UPDATE chat_sessions SET scope = ?, location = ? WHERE id = ?",
        (normalize_scope(scope), geo.normalize(location), session_id),
    )
    conn.commit()


def bump_places_added(conn, session_id, count):
    """
    Credits a conversation with the places filed from it.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation the add came from
        count (int): How many places were actually written

    Returns:
        None
    """
    if not session_id or count <= 0:
        return

    conn.execute(
        "UPDATE chat_sessions SET places_added = places_added + ?,"
        "                         updated_at = datetime('now') WHERE id = ?",
        (count, session_id),
    )
    conn.commit()


# ========================================================================
#   Reading
# ========================================================================

def get_session_by_token(conn, token):
    """
    Looks up one conversation by its URL-facing id.

    Args:
        conn (sqlite3.Connection): Open database connection
        token (str): The token from the URL

    Returns:
        dict: The session row, or None when there is no such thread
    """
    if not token:
        return None

    row = conn.execute(
        "SELECT * FROM chat_sessions WHERE token = ?", (token,)
    ).fetchone()
    return dict(row) if row else None


def rename(conn, session_id, title):
    """
    Renames a conversation.

    A thread is titled from its first question, which is a good guess and
    sometimes only that -- this is how a guess becomes the name you
    actually want. A blank name falls back to the derived one rather than
    leaving a row with no title at all.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation to rename
        title (str): The new name

    Returns:
        str: The title actually stored
    """
    cleaned = re.sub(r"\s+", " ", (title or "").strip())[:MAX_TITLE_LENGTH * 3]

    if not cleaned:
        row = conn.execute(
            "SELECT content FROM chat_messages WHERE session_id = ? AND role = 'user'"
            " ORDER BY id LIMIT 1",
            (session_id,),
        ).fetchone()
        cleaned = derive_title(row["content"] if row else "")

    conn.execute(
        "UPDATE chat_sessions SET title = ?, updated_at = datetime('now') WHERE id = ?",
        (cleaned, session_id),
    )
    conn.commit()
    return cleaned


def get_session(conn, session_id):
    """
    Looks up one conversation.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation to fetch

    Returns:
        dict: The session row, or None when there is no such thread
    """
    row = conn.execute(
        "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    return dict(row) if row else None


def history_for_model(conn, session_id):
    """
    The last few turns of a thread, in the shape the model expects.

    Text only, and capped -- see MODEL_HISTORY_TURNS. The result cards
    that rode along with each answer are deliberately left out: the model
    already summarized them in its own text, and re-sending the whole
    findings payload on every follow-up is what would make a long thread
    expensive.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation to read

    Returns:
        list: Up to MODEL_HISTORY_TURNS {"role", "content"} dicts, oldest first
    """
    rows = conn.execute(
        """
        SELECT role, content FROM chat_messages
         WHERE session_id = ? AND content != ''
         ORDER BY id DESC LIMIT ?
        """,
        (session_id, MODEL_HISTORY_TURNS),
    ).fetchall()

    turns = [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    # This is a slice out of the middle of a thread, so it can easily
    # begin mid-exchange -- and the API rejects a conversation whose
    # first message is an assistant turn, which would fail the whole
    # question rather than just losing a bit of context. An answer whose
    # question fell outside the window goes.
    while turns and turns[0]["role"] != "user":
        turns.pop(0)

    # The mirror of that at the other end: a question whose answer was
    # never saved (the tab closed mid-answer, the model errored -- see
    # run_chat_turn's error paths, which have no answer to hand back)
    # leaves a user turn with nothing after it. The new question is
    # about to be appended right behind it, so it goes too.
    if turns and turns[-1]["role"] == "user":
        turns.pop()

    return turns


def messages_for_render(conn, session_id):
    """
    The whole thread, ready for the browser to draw.

    Each assistant turn comes back with its result cards rebuilt, and
    every card carries whether that place is on file NOW rather than
    whether it was when the answer was written -- a place added since
    (from this thread or anywhere else) comes back marked as added, so
    reopening a conversation never invites filing the same place twice.

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation to read

    Returns:
        list: Message dicts with role, content, results, and tools_used
    """
    rows = conn.execute(
        "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()

    messages = []
    for row in rows:
        results = json.loads(row["results_json"]) if row["results_json"] else []
        tools = json.loads(row["tools_json"]) if row["tools_json"] else []
        messages.append({
            "role": row["role"],
            "content": row["content"],
            "results": _mark_already_saved(conn, results),
            "tools_used": tools,
        })
    return messages


def _mark_already_saved(conn, results):
    """
    Flags any 'new' result that has since been saved to the library.

    Args:
        conn (sqlite3.Connection): Open database connection
        results (list): Result cards read back from a stored answer

    Returns:
        list: The same cards, each with an "added" flag set honestly
    """
    if not results:
        return results

    google_ids = [
        r.get("google_place_id") for r in results
        if r.get("source") == "new" and r.get("google_place_id")
    ]

    saved_ids = set()
    if google_ids:
        placeholders = ",".join("?" * len(google_ids))
        saved_ids = {
            row["place_id"] for row in conn.execute(
                f"SELECT place_id FROM places WHERE place_id IN ({placeholders})",
                google_ids,
            )
        }

    for result in results:
        if result.get("source") == "saved":
            # Already in the library by definition -- it was found there.
            result["added"] = False
        else:
            result["added"] = result.get("google_place_id") in saved_ids

    return results


def recent_sessions(conn, limit=60):
    """
    The conversation list behind the History screen.

    Each row carries a snippet of the last thing said in the thread, so
    the list reads as what happened rather than a column of titles and
    dates.

    Args:
        conn (sqlite3.Connection): Open database connection
        limit (int): How many threads to return, newest first

    Returns:
        list: Session dicts with a `snippet` and `message_count` added
    """
    rows = conn.execute(
        """
        SELECT s.*,
               (SELECT COUNT(*) FROM chat_messages m
                 WHERE m.session_id = s.id) AS message_count,
               (SELECT m.content FROM chat_messages m
                 WHERE m.session_id = s.id AND m.content != ''
                 ORDER BY m.id DESC LIMIT 1) AS snippet
          FROM chat_sessions s
         ORDER BY s.updated_at DESC, s.id DESC
         LIMIT ?
        """,
        (limit,),
    ).fetchall()

    return [dict(row) for row in rows]
