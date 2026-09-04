"""
Connection and schema for the chat usage ledger.

Split out of services/db.py's places.db on 2026-09-04. Staging and
production each run their own places.db (deliberately -- one is a real
library, the other is a scratch copy for testing changes before they
reach the real one), but they spend from the same Anthropic API key, so
a dollar spent on staging is a dollar spent on the real monthly budget.
Two separate chat_usage tables meant the Chat Usage page, the monthly
budget cap, and the hourly rate cap all silently only saw half the
picture depending on which environment you asked.

The fix is to give the ledger its own file (see resolve_chat_db_path)
that both environments can be pointed at via CHAT_DB_PATH, so there is
one row-per-turn ledger and one true total, no matter which environment
placed the call. A local clone or a test run never sets CHAT_DB_PATH, so
it falls back to a file that sits beside places.db -- exactly as
self-contained as before the split.

Mirrors get_db()/close_db()/connect_standalone() in services/db.py.
"""

import sqlite3
from pathlib import Path

from flask import current_app, g

from services.db import apply_pragmas


# ========================================================================
#   Schema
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
#   Connection handling
# ========================================================================

def resolve_chat_db_path(config):
    """
    Works out where the chat usage ledger lives.

    CHAT_DB_PATH wins when set. Point staging's and production's .env at
    the same absolute path -- outside either app's own directory, so a
    redeploy of either one can never delete it -- to share one ledger.

    Left unset, the ledger sits beside DATABASE_PATH, named after it
    (places.db gets places-chat.db) rather than a fixed "chat_usage.db"
    -- DATABASE_PATH's directory alone isn't a unique enough fallback,
    since a test run gives every temp places.db the SAME parent (the
    OS's shared temp folder), which a fixed filename would turn into one
    chat_usage.db shared -- and its rows leaked -- across every test.
    Naming it after DATABASE_PATH's own filename keeps it exactly as
    self-contained as places.db already is, in a real deploy or a test.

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


def get_chat_db():
    """
    Returns the request-scoped connection to the chat usage ledger.

    A second connection, not a second table on g.db's connection --
    resolve_chat_db_path() can point this at an entirely different file
    than DATABASE_PATH, so it needs its own sqlite3.connect() call.

    Returns:
        sqlite3.Connection: Connection with row access by column name
    """
    if "chat_db" not in g:
        path = Path(resolve_chat_db_path(current_app.config))
        path.parent.mkdir(parents=True, exist_ok=True)
        g.chat_db = sqlite3.connect(str(path), timeout=15)
        g.chat_db.row_factory = sqlite3.Row

        apply_pragmas(g.chat_db)

    return g.chat_db


def close_chat_db(exc=None):
    """
    Closes the request-scoped ledger connection at the end of the request.

    Args:
        exc (Exception): Exception that ended the request, if any

    Returns:
        None
    """
    db = g.pop("chat_db", None)
    if db is not None:
        db.close()


def connect_standalone(chat_db_path):
    """
    Opens a connection outside a Flask request, for the migration script.

    Args:
        chat_db_path (str): Filesystem path to the chat usage database

    Returns:
        sqlite3.Connection: Connection with row access by column name
    """
    path = Path(chat_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    apply_pragmas(conn)
    return conn


def init_schema(conn):
    """
    Creates the chat_usage table and index if they don't exist yet, and
    adds source_env to a ledger file created before that column existed.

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


def init_app(app):
    """
    Registers the connection teardown with the Flask app.

    Schema creation is a separate, explicit step (app.py calls
    init_schema() itself, right beside its call to db.init_schema()) so
    both databases get set up in the same place rather than one of them
    happening as a side effect of registering the teardown.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    app.teardown_appcontext(close_chat_db)
