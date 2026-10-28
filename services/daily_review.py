# ========================================================================
#   About This File
# ========================================================================

"""
Handles the daily "Undone tasks" modal.

Once a calendar day, across every device rather than once per browser
(the check below reads app_state, not localStorage), a checklist of
everything still waiting on you: Quick Add saves, places needing a
keyword-tag pass, weak/duplicate/unresolved matches, closed places, and
unconfirmed locations. Every bucket here already has its own screen and
its own count elsewhere in the app, and this only aggregates them into one
place, so a quiet queue on a screen you have not opened in a week does
not go unnoticed.

should_show_today() is deliberately cheap (one primary-key read), since
it runs on every page load via the context processor in app.py.
undone_tasks() only ever runs from the /api/daily-review/ route, which
fires at most once a day: the modal shell only asks for it when
should_show_today() said yes.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3
from datetime import datetime, timezone



# ========================================================================
#   Global Variables
# ========================================================================

SHOWN_KEY = "daily_review_shown_on"



# ========================================================================
#   Daily Review
# ========================================================================

def _today() -> str:
    """
    Returns today's date, as the app_state row stores it

    Args:
        None

    Returns:
        str: ISO date, e.g. "2026-09-03"
    """

    return datetime.now(timezone.utc).date().isoformat()


def should_show_today(conn: sqlite3.Connection) -> bool:
    """
    Decides whether today's modal has not been shown yet on any device

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        bool: True when today has not been recorded as shown
    """

    row = conn.execute(
        "SELECT value FROM app_state WHERE key = ?", (SHOWN_KEY,)
    ).fetchone()

    return (row is None) or (row["value"] != _today())


def mark_shown_today(conn: sqlite3.Connection) -> None:
    """
    Records that today's modal has been served

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """

    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (SHOWN_KEY, _today()),
    )
    conn.commit()


def undone_tasks(conn: sqlite3.Connection) -> list:
    """
    Builds the daily modal's checklist

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts with label, count, url, and description, one per bucket that actually has something waiting, and empty when nothing does
    """

    from flask import url_for

    from services import closures, mapview, place_review, quick_saves, tags

    buckets = [
        ("Quick Add", quick_saves.pending_count(conn), "quick_add.quick_add",
         "Pasted links still waiting to be filed."),
        ("Tags", tags.needs_tag_review_count(conn), "tagging.dashboard",
         "Places with no keyword tag confirmed yet."),
        ("Review", place_review.review_count(conn), "tagging.review",
         "Matches the lookup was unsure about."),
        ("Closed", closures.closed_count(conn), "tagging.closures_view",
         "Places Google now reports as closed."),
        ("No Pin", mapview.no_pin_count(conn), "tagging.no_pin_view",
         "Places with no confirmed location."),
    ]

    return [
        {"label": label, "count": count, "url": url_for(endpoint),
         "description": description}
        for label, count, endpoint, description in buckets
        if count
    ]