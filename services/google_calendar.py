# ========================================================================
#   About This File
# ========================================================================

"""
Pushes dated My Queue items out to Google Calendar as all-day events.

One signed-in account's own Google Calendar grant lives in the
google_calendar_tokens table (see services/db.py), keyed by that
account's real email, separate from the shared queue it may be
reading. A queued place that already has a calendar_event_id gets
updated in place instead of duplicated; one that was synced from the
other signed-in account gets a fresh event of its own, since neither
account can write into the other's calendar.

Talks to the Calendar API with plain requests calls rather than the
googleapiclient library, since this app only ever needs two endpoints
(insert/update an event, refresh a token).
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3
from datetime import date, datetime, timedelta

# Third party
import requests
from flask import current_app



# ========================================================================
#   Global Variables
# ========================================================================

TOKEN_URL  = "https://oauth2.googleapis.com/token"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

# Refresh tokens this many seconds before expiry
_EXPIRY_BUFFER_SECONDS = 60


class GoogleCalendarNotConnected(Exception):
    """
    Raised when an account has never completed the Calendar connect flow.
    """



# ========================================================================
#   Tokens
# ========================================================================

def save_tokens(conn: sqlite3.Connection, email: str, token: dict) -> None:
    """
    Stores one account's Calendar grant from the connect callback

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's own email
        token (dict): Authlib's token response (access_token, expires_in, and refresh_token on first consent)

    Returns:
        None
    """

    access_token  = token.get("access_token", "")
    expires_at    = (datetime.utcnow() + timedelta(seconds=token.get("expires_in", 3600))).isoformat()
    refresh_token = token.get("refresh_token")

    if refresh_token:
        conn.execute(
            """
            INSERT INTO google_calendar_tokens (email, refresh_token, access_token, access_token_expires, updated_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT (email) DO UPDATE SET
                refresh_token        = excluded.refresh_token,
                access_token         = excluded.access_token,
                access_token_expires = excluded.access_token_expires,
                updated_at           = excluded.updated_at
            """,
            (email, refresh_token, access_token, expires_at),
        )
    else:
        # A later connect only refreshes the access token
        conn.execute(
            """
            UPDATE google_calendar_tokens
               SET access_token = ?, access_token_expires = ?, updated_at = datetime('now')
             WHERE email = ?
            """,
            (access_token, expires_at, email),
        )

    conn.commit()


def is_connected(conn: sqlite3.Connection, email: str) -> bool:
    """
    Reports whether an account has completed the Calendar connect flow

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's own email

    Returns:
        bool: True once a refresh token is on file for that email
    """

    row = conn.execute(
        "SELECT 1 FROM google_calendar_tokens WHERE email = ?", (email,)
    ).fetchone()

    return row is not None


def _access_token(conn: sqlite3.Connection, email: str) -> str:
    """
    Returns a currently-valid access token, refreshing it if needed

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's own email

    Returns:
        str: A valid Calendar access token

    Raises:
        GoogleCalendarNotConnected: When this account never completed the connect flow
    """

    row = conn.execute(
        "SELECT refresh_token, access_token, access_token_expires FROM google_calendar_tokens WHERE email = ?",
        (email,),
    ).fetchone()

    if not row:
        raise GoogleCalendarNotConnected(email)

    expires_at = datetime.fromisoformat(row["access_token_expires"]) if row["access_token_expires"] else datetime.min
    if row["access_token"] and datetime.utcnow() < expires_at - timedelta(seconds=_EXPIRY_BUFFER_SECONDS):
        return row["access_token"]

    response = requests.post(
        TOKEN_URL,
        data = {
            "client_id":     current_app.config["GOOGLE_CLIENT_ID"],
            "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
            "refresh_token": row["refresh_token"],
            "grant_type":    "refresh_token",
        },
        timeout = 10,
    )
    response.raise_for_status()
    refreshed    = response.json()
    access_token = refreshed["access_token"]
    expires_at   = (datetime.utcnow() + timedelta(seconds=refreshed.get("expires_in", 3600))).isoformat()

    conn.execute(
        "UPDATE google_calendar_tokens SET access_token = ?, access_token_expires = ?, updated_at = datetime('now') WHERE email = ?",
        (access_token, expires_at, email),
    )
    conn.commit()

    return access_token



# ========================================================================
#   The Event Body
# ========================================================================

def _event_body(item: dict, listing_url: str) -> dict:
    """
    Builds the Calendar API event for one dated queue item

    Args:
        item (dict): A row from priority_queue.queue_for_user (name, address, planned_date, ...)
        listing_url (str): The absolute URL for this place on the app, or ""

    Returns:
        dict: An all-day Calendar API event body
    """

    start   = date.fromisoformat(item["planned_date"])
    end     = start + timedelta(days=1)   # All-day events use an exclusive end date
    lines   = [line for line in (listing_url, "Added from My Queue on Treks and the City") if line]

    return {
        "summary":     item["name"],
        "location":    item.get("address") or "",
        "description": "\n".join(lines),
        "start":       {"date": start.isoformat()},
        "end":         {"date": end.isoformat()},
    }



# ========================================================================
#   Syncing
# ========================================================================

def upsert_event_for_item(conn: sqlite3.Connection, email: str, item: dict, listing_url: str) -> str:
    """
    Creates or updates the Calendar event for one dated queue item

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The account whose calendar this event belongs on
        item (dict): A row from priority_queue.queue_for_user, with a planned_date set
        listing_url (str): The absolute URL for this place on the app, or ""

    Returns:
        str: The Calendar event id
    """

    token   = _access_token(conn, email)
    body    = _event_body(item, listing_url)
    headers = {"Authorization": f"Bearer {token}"}

    # Patch only this account's own existing event
    can_update = item.get("calendar_event_id") and item.get("synced_by_email") == email

    if can_update:
        response = requests.patch(f"{EVENTS_URL}/{item['calendar_event_id']}", json=body, headers=headers, timeout=10)
    else:
        response = requests.post(EVENTS_URL, json=body, headers=headers, timeout=10)

    response.raise_for_status()
    return response.json()["id"]


def delete_event(conn: sqlite3.Connection, email: str, event_id: str) -> bool:
    """
    Deletes one event from an account's own Calendar, best-effort

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The account whose calendar the event is on
        event_id (str): The Calendar event id to delete

    Returns:
        bool: True once deleted or already gone, False on any failure
    """

    try:
        token = _access_token(conn, email)
    except GoogleCalendarNotConnected:
        return False

    headers = {"Authorization": f"Bearer {token}"}

    try:
        response = requests.delete(f"{EVENTS_URL}/{event_id}", headers=headers, timeout=10)
    except requests.RequestException:
        return False

    # A 410 means the event was already gone
    if response.status_code in (204, 410):
        return True

    try:
        response.raise_for_status()
    except requests.RequestException:
        return False

    return True


def sync_dated_items(conn: sqlite3.Connection, queue_owner_email: str, signed_in_email: str, items: list, listing_url_for: object) -> dict:
    """
    Pushes every dated queue item out to the signed-in account's own Calendar

    Args:
        conn (sqlite3.Connection): Open database connection
        queue_owner_email (str): The shared queue's own owner, for writing calendar_event_id back onto its rows
        signed_in_email (str): The real signed-in account, whose Calendar grant this sync uses
        items (list): The queue, from priority_queue.queue_for_user
        listing_url_for (object): A callable(place_id) -> absolute listing URL, or ""

    Returns:
        dict: {"synced": int, "failed": [{"name": str, "reason": str}]}
    """

    dated  = [item for item in items if item.get("planned_date")]
    synced = 0
    failed = []

    for item in dated:
        try:
            event_id = upsert_event_for_item(conn, signed_in_email, item, listing_url_for(item["place_id"]))
        except requests.RequestException as error:
            failed.append({"name": item["name"], "reason": str(error)})
            continue

        conn.execute(
            """
            UPDATE priority_queue
               SET calendar_event_id = ?, calendar_synced_at = datetime('now'), synced_by_email = ?
             WHERE user_email = ? AND place_id = ?
            """,
            (event_id, signed_in_email, queue_owner_email, item["place_id"]),
        )
        synced += 1

    conn.commit()

    return {"synced": synced, "failed": failed}