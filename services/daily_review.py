"""
The daily "Undone tasks" modal.

Once a calendar day, across every device rather than once per browser
(the check below reads app_state, not localStorage), a checklist of
everything still waiting on you: Quick Add saves, places needing a
keyword-tag pass, weak/duplicate/unresolved matches, closed places,
unconfirmed locations, and seasonal tag suggestions. Every bucket here
already has its own screen and its own count elsewhere in the app --
this only aggregates them into one place, so a quiet queue on a screen
you have not opened in a week does not go unnoticed (Annie's call,
2026-09-03).

should_show_today() is deliberately cheap (one primary-key read), since
it runs on every page load via the context processor in app.py.
undone_tasks() is not cheap -- seasonal_candidates() alone scans every
saved place -- so it only ever runs from the /api/daily-review/ route,
which fires at most once a day: the modal shell only asks for it when
should_show_today() said yes.
"""

from datetime import datetime, timezone

# The two app_state rows this module owns. A real key rather than a
# dedicated table for each, since a second standalone flag later (if
# one ever shows up) can share the same tiny table without its own
# migration.
SHOWN_KEY = "daily_review_shown_on"

# The Seasonal nav badge's own cache -- see cached_seasonal_count() and
# the caching note on undone_tasks() below for why this exists at all.
SEASONAL_CACHE_KEY = "seasonal_count_cache"


def _today():
    """
    Today's date, as the app_state row stores it.

    UTC rather than a local timezone, matching every other timestamp in
    this app (datetime('now') in SQLite is UTC) -- the boundary can land
    an hour or two off from Annie's own midnight, which is an acceptable
    trade for staying consistent with the rest of the schema rather than
    threading a timezone through a single-user, single-modal check.

    Returns:
        str: ISO date, e.g. "2026-09-03"
    """
    return datetime.now(timezone.utc).date().isoformat()


def should_show_today(conn):
    """
    Whether today's modal has not been shown yet on any device.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        bool: True when today has not been recorded as shown
    """
    row = conn.execute(
        "SELECT value FROM app_state WHERE key = ?", (SHOWN_KEY,)
    ).fetchone()

    return (row is None) or (row["value"] != _today())


def mark_shown_today(conn):
    """
    Records that today's modal has been served, so no other device
    fetches it again before tomorrow.

    Called from inside the /api/daily-review/ route itself, at the point
    it actually builds a response -- not from should_show_today() above,
    so a page that merely renders the shell (but where the fetch never
    fires, say with JS disabled) leaves today still eligible to try
    again on the next page load.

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


def cached_seasonal_count(conn):
    """
    Reads the Seasonal nav badge's own cached count, without ever
    running suggest.seasonal_candidates() itself.

    That scan (suggest_for_place() over every saved place) is cheap
    enough once a day but not on every request, which is what a nav
    badge needs to be -- see the Manage panel in base.html, present on
    every page. undone_tasks() below is the only thing that refreshes
    this, once a day, as a side effect of the daily modal's own scan --
    so the badge can be up to a day behind a place you just tagged
    seasonal yourself, the same trade the modal itself already makes.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: The count as of the last daily review run, 0 before the
            very first one has happened
    """
    row = conn.execute(
        "SELECT value FROM app_state WHERE key = ?", (SEASONAL_CACHE_KEY,)
    ).fetchone()

    try:
        return int(row["value"]) if row else 0
    except (TypeError, ValueError):
        return 0


def _cache_seasonal_count(conn, count):
    """
    Stamps the Seasonal nav badge's cache with a freshly computed count.

    Args:
        conn (sqlite3.Connection): Open database connection
        count (int): The just-computed seasonal candidate count

    Returns:
        None
    """
    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (SEASONAL_CACHE_KEY, str(count)),
    )
    conn.commit()


def undone_tasks(conn):
    """
    Builds the daily modal's checklist.

    Every count is read from the same function that already drives that
    bucket's own badge, banner, or page elsewhere in the app, so this
    cannot drift out of sync with what you would see by visiting each
    screen yourself. Genuinely not cheap -- seasonal_candidates() scans
    every saved place -- so this only ever runs once a day, from the
    /api/daily-review/ route, never from a context processor that would
    run it on every request. That same seasonal count is cached here
    (see _cache_seasonal_count()) so the Seasonal nav badge, which DOES
    render on every request, can read a cheap number instead of paying
    for the scan itself.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts with label, count, url, and description -- one per
            bucket that actually has something waiting, empty when
            nothing does
    """
    from flask import url_for

    from services import closures, mapview, quick_saves, resolver, suggest, tags

    seasonal_count = len(suggest.seasonal_candidates(conn))
    _cache_seasonal_count(conn, seasonal_count)

    buckets = [
        ("Quick Add", quick_saves.pending_count(conn), "quick_add.quick_add",
         "Pasted links still waiting to be filed."),
        ("Tags", tags.needs_tag_review_count(conn), "tagging.dashboard",
         "Places with no keyword tag confirmed yet."),
        ("Review", resolver.review_count(conn), "tagging.review",
         "Matches the lookup was unsure about."),
        ("Closed", closures.closed_count(conn), "tagging.closures_view",
         "Places Google now reports as closed."),
        ("No Pin", mapview.no_pin_count(conn), "tagging.no_pin_view",
         "Places with no confirmed location."),
        ("Seasonal", seasonal_count, "tagging.seasonal_review",
         "Seasonal tag suggestions worth a second look."),
    ]

    return [
        {"label": label, "count": count, "url": url_for(endpoint),
         "description": description}
        for label, count, endpoint, description in buckets
        if count
    ]
