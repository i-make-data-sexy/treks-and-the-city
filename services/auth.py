"""
Session-based login for the one account that can edit this library.

There is exactly one user. A username and a password hash, both read from
the environment (see config.py), decide whether a browser session is
trusted. Everything reachable from the header's Manage menu -- lists,
tags, review, closures, no pin -- checks this before doing anything (as
does Import, gated on its own route rather than being in the menu); the
read-only map and search screens never do, and never call anything in
this file.
"""

import secrets
import time
from functools import wraps
from urllib.parse import urlparse

from flask import current_app, redirect, request, session, url_for
from werkzeug.security import check_password_hash

SESSION_KEY = "logged_in"

# Per-worker, in-memory brute-force throttle. Gunicorn runs this app as
# several processes with nothing shared between them (no Redis, no DB
# table), so a caller spread across workers gets a higher effective
# ceiling than the numbers below suggest. That tradeoff is deliberate --
# it still cuts a naive password-guessing script down by roughly the
# worker count for zero added infrastructure, which is the right amount
# of defense for a single-account personal app sitting on a public URL.
_MAX_ATTEMPTS = 5
_LOCKOUT_SECONDS = 15 * 60
_failed_attempts = {}


def is_logged_in():
    """
    Reports whether the current session is the logged-in account.

    Returns:
        bool: True once verify_credentials has succeeded this session
    """
    return bool(session.get(SESSION_KEY))


def _client_key():
    """
    Identifies the caller for the login throttle.

    Returns:
        str: The caller's IP address, as Werkzeug resolves it
    """
    return request.remote_addr or "unknown"


def is_locked_out():
    """
    Reports whether this caller has failed too many attempts recently.

    Returns:
        bool: True while the caller is inside its lockout window
    """
    entry = _failed_attempts.get(_client_key())
    if not entry:
        return False

    count, first_seen = entry
    if time.time() - first_seen > _LOCKOUT_SECONDS:
        _failed_attempts.pop(_client_key(), None)
        return False

    return count >= _MAX_ATTEMPTS


def _record_failure():
    """
    Notes one more failed attempt from this caller, starting its window
    on the first failure so it expires _LOCKOUT_SECONDS after that.
    """
    key = _client_key()
    count, first_seen = _failed_attempts.get(key, (0, time.time()))
    _failed_attempts[key] = (count + 1, first_seen)


def _clear_failures():
    """
    Forgets this caller's failed attempts after a successful login.
    """
    _failed_attempts.pop(_client_key(), None)


def verify_credentials(username, password):
    """
    Checks a submitted username and password against the one account.

    Records the attempt against the per-caller throttle either way, and
    pauses briefly on a wrong guess so a script gains little by trying
    faster than a real person would type.

    Args:
        username (str): The submitted username
        password (str): The submitted password

    Returns:
        bool: True when both match
    """
    expected_user = current_app.config["AUTH_USERNAME"]
    expected_hash = current_app.config["AUTH_PASSWORD_HASH"]

    # compare_digest keeps the username check constant-time too, so a
    # wrong username can't be timed apart from a wrong password
    username_ok = secrets.compare_digest(username or "", expected_user)
    password_ok = check_password_hash(expected_hash, password or "")

    if username_ok and password_ok:
        _clear_failures()
        return True

    _record_failure()
    time.sleep(0.5)
    return False


def next_url_for_login():
    """
    Builds the ?next= value that sends login back where a visit was headed.

    A GET is safe to point straight back at (request.path/full_path,
    prefixed -- see below). A POST is not: after login, the browser
    follows the redirect with a GET (redirects always downgrade to GET),
    so pointing next at a POST-only action route -- log_visit, exclude,
    a tag toggle -- lands on a 405 instead of ever running the action.
    A logged-out click on Mark visited (or the trash icon on a public
    card) would log in successfully and then hit that 405, which reads
    as "logging in did nothing" -- exactly what surfaced this. For a
    POST, send login back to wherever the form that submitted it lived
    instead, so the visitor lands on a normal page, logged in, and can
    just repeat the click that failed the first time. same_origin_path()
    is the same referrer check _place_detail_back_link() already applies
    in routes.py for the "back to search results" link.

    request.path/full_path are relative to the WSGI application (Werkzeug
    strips SCRIPT_NAME before either is set), which is correct while this
    app runs at "/" locally but wrong on staging/prod, where it's mounted
    under an app prefix. A bare path handed to the login screen and then
    redirected to as-is would land one level too shallow there -- e.g.
    "/places/9/visit/" instead of "/tools/treks-and-the-city/places/9/visit/"
    -- which 404s on a domain serving other apps at other prefixes.
    request.script_root is that missing prefix ("" locally, the app's own
    prefix on staging/prod -- see the matching comment on the "next" hidden
    field in _place_card.html), so prepending it is what keeps the
    redirect inside this app everywhere it runs.

    Returns:
        str: The path (plus query string, if any) to send login back to
    """
    if request.method != "GET":
        ref = request.referrer or ""
        parsed = urlparse(ref)
        same_origin = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
        if ref and same_origin:
            # The referrer is the full URL the browser actually visited,
            # which already carries the app prefix (it's a real browsing
            # history entry, not something built from request.path) --
            # unlike the GET branch below, script_root must NOT be added
            # again here or the prefix ends up doubled.
            return parsed.path + (("?" + parsed.query) if parsed.query else "")
        # url_for() also resolves against the current SCRIPT_NAME on its
        # own, so this needs no script_root prefix either.
        return url_for("main.index")

    path = request.full_path if request.query_string else request.path
    return request.script_root + path


def login_required(view):
    """
    Wraps a view so it redirects to the login screen when logged out.

    Use this on any individual route outside the tagging blueprint (see
    that blueprint's own before_request for how it covers itself in one
    place). The wrapped view carries the original URL through as
    ?next=..., so login lands back where the visit was headed.

    Args:
        view (callable): The view function to protect

    Returns:
        callable: The wrapped view
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_logged_in():
            return redirect(url_for("auth.login", next=next_url_for_login()))
        return view(*args, **kwargs)

    return wrapped
