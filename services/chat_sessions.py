# ========================================================================
#   About This File
# ========================================================================

"""
Handles saved Chat conversations, creating them, appending turns, and
reading them back so a thread can be picked up where it was left.

Every conversation is persisted in full, including its result cards, so
what a thread found is still there the next time it's opened. See
chat_sessions/chat_messages in services/db.py for why they live in
places.db rather than beside the cost ledger.

Two windows matter here and they are not the same size:

  * `history_for_model` is what the next turn is billed for, so it stays
    short (the last few turns, text only).
  * `messages_for_render` is what the person sees, so it is the whole
    thread, result cards included.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re
import secrets
import sqlite3

# Local
from services import geo



# ========================================================================
#   Global Variables
# ========================================================================

MAX_TITLE_LENGTH    = 48

TOKEN_BYTES         = 8

MODEL_HISTORY_TURNS = 10

VALID_SCOPES        = ("new", "saved", "all")



# ========================================================================
#   Titles
# ========================================================================

def derive_title(message: str) -> str:
    """
    Turns the first question of a thread into its title

    Args:
        message (str): The person's first message in the thread

    Returns:
        str: A short title, never empty
    """

    text = re.sub(r"\s+", " ", (message or "").strip())
    if not text:
        return "New conversation"

    if len(text) <= MAX_TITLE_LENGTH:
        return text

    cut = text[:MAX_TITLE_LENGTH].rstrip()
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,.;:!?-") + "…"


def normalize_scope(value: str) -> str:
    """
    Coerces whatever arrived into one of the three real scopes

    Args:
        value (str): A scope name from a request or a database row

    Returns:
        str: 'new', 'saved', or 'all', defaulting to 'new'
    """

    return value if value in VALID_SCOPES else "new"



# ========================================================================
#   Writing
# ========================================================================

def new_token() -> str:
    """
    Makes a conversation's URL-facing id

    Args:
        None

    Returns:
        str: 16 lowercase hex characters
    """

    return secrets.token_hex(TOKEN_BYTES)


def backfill_tokens(conn: sqlite3.Connection) -> int:
    """
    Gives a token to any conversation saved before the column existed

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


def create_session(
    conn:          sqlite3.Connection,
    first_message: str,
    scope:         str,
    location:      str | None = None,
) -> int:
    """
    Opens a new conversation, titled from its first question

    Args:
        conn (sqlite3.Connection): Open database connection
        first_message (str): The question that starts the thread
        scope (str): 'new', 'saved', or 'all'
        location (str | None): Where to look (see services/geo.py)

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


def append_message(
    conn:       sqlite3.Connection,
    session_id: int,
    role:       str,
    content:    str,
    results:    list | None = None,
    tools:      list | None = None,
) -> int:
    """
    Adds one turn to a conversation and marks the thread as touched

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation this turn belongs to
        role (str): 'user' or 'assistant'
        content (str): The visible text of the turn
        results (list | None): Assistant turns only, the result cards produced
        tools (list | None): Assistant turns only, which search tools ran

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


def set_filters(conn: sqlite3.Connection, session_id: int, scope: str, location: str) -> None:
    """
    Records the two menus a thread is now being asked under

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


def bump_places_added(conn: sqlite3.Connection, session_id: int, count: int) -> None:
    """
    Credits a conversation with the places filed from it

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

def get_session_by_token(conn: sqlite3.Connection, token: str) -> dict | None:
    """
    Looks up one conversation by its URL-facing id

    Args:
        conn (sqlite3.Connection): Open database connection
        token (str): The token from the URL

    Returns:
        dict | None: The session row, or None when there is no such thread
    """

    if not token:
        return None

    row = conn.execute(
        "SELECT * FROM chat_sessions WHERE token = ?", (token,)
    ).fetchone()
    return dict(row) if row else None


def rename(conn: sqlite3.Connection, session_id: int, title: str) -> str:
    """
    Renames a conversation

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


def get_session(conn: sqlite3.Connection, session_id: int) -> dict | None:
    """
    Looks up one conversation

    Args:
        conn (sqlite3.Connection): Open database connection
        session_id (int): The conversation to fetch

    Returns:
        dict | None: The session row, or None when there is no such thread
    """

    row = conn.execute(
        "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    return dict(row) if row else None


def history_for_model(conn: sqlite3.Connection, session_id: int) -> list:
    """
    Returns the last few turns of a thread in the shape the model expects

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

    while turns and turns[0]["role"] != "user":
        turns.pop(0)

    if turns and turns[-1]["role"] == "user":
        turns.pop()

    return turns


def messages_for_render(conn: sqlite3.Connection, session_id: int) -> list:
    """
    Returns the whole thread, ready for the browser to draw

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
        tools   = json.loads(row["tools_json"]) if row["tools_json"] else []
        messages.append({
            "role":       row["role"],
            "content":    row["content"],
            "results":    _mark_already_saved(conn, results),
            "tools_used": tools,
        })
    return messages


def _mark_already_saved(conn: sqlite3.Connection, results: list) -> list:
    """
    Flags any 'new' result that has since been saved to the library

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
        saved_ids    = {
            row["place_id"] for row in conn.execute(
                f"SELECT place_id FROM places WHERE place_id IN ({placeholders})",
                google_ids,
            )
        }

    for result in results:
        if result.get("source") == "saved":
            # Already in the library by definition
            result["added"] = False
        else:
            result["added"] = result.get("google_place_id") in saved_ids

    return results


def recent_sessions(conn: sqlite3.Connection, limit: int = 60) -> list:
    """
    Returns the conversation list behind the History screen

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