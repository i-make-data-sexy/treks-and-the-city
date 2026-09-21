"""
Session-based login for the accounts that can use this library.

There is no password any more -- every session starts from a Google
Sign-In (see blueprints/auth/routes.py and services/google_oauth.py) and
the account's own email decides what it can do, checked against the two
allowlists in config.py. admin reaches everything reachable from the
header's Manage menu -- lists, tags, review, closures, no pin -- plus
Import, gated on its own route rather than being in the menu, plus Chat.
chat reaches Chat and Quick Add (pasting a Google Maps link and filing
it with a list and a note -- Annie applies the tags afterward), nothing
else under Manage. Anyone
whose Google account is on neither list never gets a session at all, no
matter what they sign in with.

The read-only map and search screens check none of this, and never call
anything in this file.
"""

from functools import wraps
from urllib.parse import urlparse

from flask import current_app, jsonify, redirect, request, session, url_for

# What a session actually stores. SESSION_EMAIL_KEY is display-only (the
# "Signed in as ..." line by the logout button) -- every access check
# below reads SESSION_ROLE_KEY, never the email itself.
SESSION_ROLE_KEY = "role"
SESSION_EMAIL_KEY = "email"

ROLE_ADMIN = "admin"
ROLE_CHAT = "chat"


def is_logged_in():
    """
    Reports whether the current session belongs to either role

    Args:
        None

    Returns:
        bool: True once start_session has run this session, for either
            ROLE_ADMIN or ROLE_CHAT
    """
    return bool(session.get(SESSION_ROLE_KEY))


def is_admin():
    """
    Reports whether the current session is the admin role

    Args:
        None

    Returns:
        bool: True only for ROLE_ADMIN, since a chat-only session or no
            session at all both return False
    """
    return session.get(SESSION_ROLE_KEY) == ROLE_ADMIN


def current_email():
    """
    Returns the signed-in account's email, for display only

    Args:
        None

    Returns:
        str: The email start_session recorded this session, or None
    """
    return session.get(SESSION_EMAIL_KEY)


def resolve_role_for_email(email):
    """
    Looks up which role, if any, a Google account is allowed

    admin is checked first so an address that somehow landed on both
    lists gets the wider role rather than the narrower one -- in
    practice the two lists in config.py don't overlap, but the check
    costs nothing and removes any ambiguity if they ever do.

    Args:
        email (str): The Google account's own email address, exactly as
            the ID token returned it (see blueprints/auth/routes.py)

    Returns:
        str: ROLE_ADMIN or ROLE_CHAT, or None when the address is on
            neither allowlist
    """
    normalized = (email or "").strip().lower()
    if not normalized:
        return None

    if normalized in current_app.config["ADMIN_EMAILS"]:
        return ROLE_ADMIN
    if normalized in current_app.config["CHAT_EMAILS"]:
        return ROLE_CHAT
    return None


def start_session(email, role):
    """
    Starts a fresh session for a Google account that passed the allowlist check

    A fresh session on every login, rather than reusing whatever an
    earlier, logged-out visit left behind, same reasoning the old
    password login followed here.

    Args:
        email (str): The signed-in account's email address
        role (str): ROLE_ADMIN or ROLE_CHAT, from resolve_role_for_email

    Returns:
        None
    """
    session.clear()
    session[SESSION_ROLE_KEY] = role
    session[SESSION_EMAIL_KEY] = email
    session.permanent = True


def next_url_for_login():
    """
    Builds the ?next= value that sends login back where a visit was headed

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

    Args:
        None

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
            # again here or the prefix ends up doubled
            return parsed.path + (("?" + parsed.query) if parsed.query else "")
        # url_for() also resolves against the current SCRIPT_NAME on its
        # own, so this needs no script_root prefix either
        return url_for("main.index")

    path = request.full_path if request.query_string else request.path
    return request.script_root + path


def login_required(view):
    """
    Wraps a view so it redirects to the login screen when logged out

    Use this for a route any signed-in account -- admin or chat -- may
    reach. For a Manage-only route, use admin_required below instead.

    Args:
        view (callable): The view function to protect

    Returns:
        callable: The wrapped view
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        """
        Redirects to the login screen when logged out, otherwise runs the wrapped view

        Args:
            *args (tuple): Positional arguments passed through to the view
            **kwargs (dict): Keyword arguments passed through to the view

        Returns:
            Response: A login redirect, or whatever the wrapped view returns
        """
        if not is_logged_in():
            return redirect(url_for("auth.login", next=next_url_for_login()))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    """
    Wraps a view so only the admin role can reach it

    A chat-only session that hits an admin-only route directly -- a
    typed URL, an old bookmark, a stale Manage link -- is sent to Chat
    rather than back to the login screen: it is already signed in, so
    showing login again would just be a dead end (that Google account
    will never satisfy the check). Logged-out visits still go to
    /login/, same as login_required.

    Args:
        view (callable): The view function to protect

    Returns:
        callable: The wrapped view
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        """
        Redirects logged-out visits to login and non-admin sessions to Chat, otherwise runs the wrapped view

        Args:
            *args (tuple): Positional arguments passed through to the view
            **kwargs (dict): Keyword arguments passed through to the view

        Returns:
            Response: A redirect, or whatever the wrapped view returns
        """
        if not is_logged_in():
            return redirect(url_for("auth.login", next=next_url_for_login()))
        if not is_admin():
            return redirect(url_for("chat.index"))
        return view(*args, **kwargs)

    return wrapped


def require_admin(json_error="login required"):
    """
    Gates a whole Manage blueprint behind the admin role, as the shared before_request body

    Every Manage blueprint (tagging, quick_add) uses this to gate itself in
    one place, rather than decorating each view. Mirrors admin_required's
    redirect and response choices; the JSON branch exists because these
    blueprints' /api/ routes are called by fetch(), which expects JSON back
    rather than a redirect to an HTML page.

    Args:
        json_error (str): The message returned when reporting an unmet
            login requirement on an /api/ path (a chat-only session
            reaching an admin route gets its own fixed "forbidden"
            message instead, regardless of this argument)

    Returns:
        Response: A redirect or JSON error response to return directly
            from the caller's before_request, or None to let the
            request through
    """
    if is_admin():
        return None

    is_api = request.path.startswith("/api/")

    if not is_logged_in():
        if is_api:
            return jsonify({"error": json_error}), 401
        return redirect(url_for("auth.login", next=next_url_for_login()))

    # Logged in, but as chat rather than admin -- Chat is the one place
    # this session is actually allowed, so that's where it goes instead
    # of a login screen it would already pass
    if is_api:
        return jsonify({"error": "forbidden"}), 403
    return redirect(url_for("chat.index"))
