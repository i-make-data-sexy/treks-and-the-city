# ========================================================================
#   About This File
# ========================================================================

"""
Provides the connection and schema for the chat usage ledger.

Staging and production each run their own places.db (deliberately,
since one is a real library, the other is a scratch copy for testing
changes before they reach the real one), but they spend from the same
Anthropic API key, so a dollar spent on staging is a dollar spent on
the real monthly budget. The ledger lives in its own file (see
resolve_chat_db_path) that both environments point at via
CHAT_DB_PATH, so there is one row-per-turn ledger and one true total
for the Chat Usage page, the monthly budget cap, and the hourly rate
cap, no matter which environment placed the call. A local clone or a
test run never sets CHAT_DB_PATH, so it falls back to a file that sits
beside places.db.

Mirrors get_db()/close_db()/connect_standalone() in services/db.py.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3
from pathlib import Path

# Third party
from flask import current_app, Flask, g

# Local
from services.db import apply_pragmas



# ========================================================================
#   Global Variables
# ========================================================================

CHAT_SCHEMA = """
-- One row per chatbot turn, whether it was billed or blocked. Doubles as
-- the rate-limit log (count rows in the last hour) and the source for
-- the Chat Usage admin page (group by date for the daily cost table).
-- Blocked and errored attempts get a row too, with cost_cents left at
-- 0, so a runaway retry loop still trips the hourly cap.
CREATE TABLE IF NOT EXISTS chat_usage (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now')),
    model                   TEXT NOT NULL,
    scope                   TEXT NOT NULL,   -- 'saved' or 'all'
    input_tokens            INTEGER NOT NULL DEFAULT 0,
    output_tokens           INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens       INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens   INTEGER NOT NULL DEFAULT 0,
    places_lookups          INTEGER NOT NULL DEFAULT 0,  -- Google Places calls this turn made
    cost_cents              REAL NOT NULL DEFAULT 0,
    user_message            TEXT,             -- first ~200 chars, for the usage log
    error                   TEXT,             -- set on a failed or blocked turn
    source_env              TEXT              -- 'staging', 'production', or 'local' --
                                               -- which deployment logged this turn, purely
                                               -- for the usage page's breakdown; every cap
                                               -- and total reads across all of them
);

CREATE INDEX IF NOT EXISTS idx_chat_usage_created ON chat_usage(created_at);
"""



# ========================================================================
#   Connection Handling
# ========================================================================

def resolve_chat_db_path(config: dict) -> str:
    """
    Works out where the chat usage ledger lives

    Args:
        config (dict): The Flask app's config mapping

    Returns:
        str: Filesystem path to the chat usage database
    """

    explicit = config.get("CHAT_DB_PATH")
    if explicit:
        return explicit

    database_path = Path(config["DATABASE_PATH"])
    return str(database_path.with_name(f"{database_path.stem}-chat.db"))


def get_chat_db() -> sqlite3.Connection:
    """
    Returns the request-scoped connection to the chat usage ledger

    Args:
        None

    Returns:
        sqlite3.Connection: Connection with row access by column name
    """

    if "chat_db" not in g:
        path = Path(resolve_chat_db_path(current_app.config))
        path.parent.mkdir(parents=True, exist_ok=True)
        g.chat_db             = sqlite3.connect(str(path), timeout=15)
        g.chat_db.row_factory = sqlite3.Row

        apply_pragmas(g.chat_db)

    return g.chat_db


def close_chat_db(exc: Exception | None = None) -> None:
    """
    Closes the request-scoped ledger connection at the end of the request

    Args:
        exc (Exception | None): Exception that ended the request, if any

    Returns:
        None
    """

    db = g.pop("chat_db", None)
    if db is not None:
        db.close()


def connect_standalone(chat_db_path: str) -> sqlite3.Connection:
    """
    Opens a connection outside a Flask request, for the migration script

    Args:
        chat_db_path (str): Filesystem path to the chat usage database

    Returns:
        sqlite3.Connection: Connection with row access by column name
    """

    path = Path(chat_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn             = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    apply_pragmas(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """
    Creates the chat_usage table and index if they do not exist yet

    Args:
        conn (sqlite3.Connection): Open connection to the ledger

    Returns:
        None
    """

    conn.executescript(CHAT_SCHEMA)
    conn.commit()

    existing = {row[1] for row in conn.execute("PRAGMA table_info(chat_usage)")}
    if "source_env" not in existing:
        conn.execute("ALTER TABLE chat_usage ADD COLUMN source_env TEXT")
        conn.commit()


def init_app(app: Flask) -> None:
    """
    Registers the connection teardown with the Flask app

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    app.teardown_appcontext(close_chat_db)