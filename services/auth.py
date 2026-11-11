# ========================================================================
#   About This File
# ========================================================================

"""
Session-based login for the accounts that can use this library.

There is no password any more. Every session starts from a Google
Sign-In (see blueprints/auth/routes.py and services/google_oauth.py) and
the account's own email decides what it can do, checked against the two
allowlists in config.py. admin reaches everything reachable from the
header's Manage menu (lists, tags, review, closures, no pin) plus
Import, gated on its own route rather than being in the menu, plus Chat.
chat reaches Chat and Quick Add (pasting a Google Maps link and filing
it with a list and a note, with the admin applying the tags afterward), nothing
else under Manage. Anyone whose Google account is on neither list never
gets a session at all, no matter what they sign in with.

The read-only map and search screens check none of this, and never call
anything in this file.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from collections.abc import Callable
from functools       import wraps
from urllib.parse    import urlparse

# Third party
from flask import current_app, jsonify, redirect, request, Response, session, url_for



# ========================================================================
#   Global Variables
# ========================================================================

SESSION_ROLE_KEY  = "role"
SESSION_EMAIL_KEY = "email"

ROLE_ADMIN        = "admin"
ROLE_CHAT         = "chat"



# ========================================================================
#   Session State
# ========================================================================

def is_logged_in() -> bool:
    """
    Reports whether the current session belongs to either role

    Args:
        None

    Returns:
        bool: True once start_session has run this session, for either ROLE_ADMIN or ROLE_CHAT
    """

    return bool(session.get(SESSION_ROLE_KEY))


def is_admin() -> bool:
    """
    Reports whether the current session is the admin role

    Args:
        None

    Returns:
        bool: True only for ROLE_ADMIN, since a chat-only session or no session at all both return False
    """

    return session.get(SESSION_ROLE_KEY) == ROLE_ADMIN


def current_email() -> str | None:
    """
    Returns the signed-in account's email, for display only

    Args:
        None

    Returns:
        str | None: The email start_session recorded this session, or None
    """

    return session.get(SESSION_EMAIL_KEY)


def queue_email() -> str | None:
    """
    Returns the address whose queue the signed-in account shares

    Args:
        None

    Returns:
        str | None: The SHARED_QUEUE_EMAILS group owner for this account, else its own email, or None when signed out
    """

    from services.priority_queue import queue_owner

    return queue_owner(current_email(), current_app.config.get("SHARED_QUEUE_EMAILS", []))


def resolve_role_for_email(email: str) -> str | None:
    """
    Looks up which role, if any, a Google account may hold

    Args:
        email (str): The Google account's own email address, exactly as the ID token returned it (see blueprints/auth/routes.py)

    Returns:
        str | None: ROLE_ADMIN or ROLE_CHAT, or None when the address is on neither allowlist
    """

    normalized = (email or "").strip().lower()
    if not normalized:
        return None

    if normalized in current_app.config["ADMIN_EMAILS"]:
        return ROLE_ADMIN
    if normalized in current_app.config["CHAT_EMAILS"]:
        return ROLE_CHAT
    return None


def start_session(email: str, role: str) -> None:
    """
    Starts a fresh session for a Google account that passed the allowlist check

    Args:
        email (str): The signed-in account's email address
        role (str): ROLE_ADMIN or ROLE_CHAT, from resolve_role_for_email

    Returns:
        None
    """

    session.clear()
    session[SESSION_ROLE_KEY]  = role
    session[SESSION_EMAIL_KEY] = email
    session.permanent          = True


def next_url_for_login() -> str:
    """
    Builds the ?next= value that sends login back where a visit was headed

    Args:
        None

    Returns:
        str: The path (plus query string, if any) to send login back to
    """

    if request.method != "GET":
        ref         = request.referrer or ""
        parsed      = urlparse(ref)
        same_origin = (not parsed.netloc) or parsed.netloc == urlparse(request.host_url).netloc
        if ref and same_origin:
            return parsed.path + (("?" + parsed.query) if parsed.query else "")
        return url_for("main.index")

    path = request.full_path if request.query_string else request.path
    return request.script_root + path



# ========================================================================
#   Guarding Routes
# ========================================================================

def login_required(view: Callable) -> Callable:
    """
    Wraps a view so it redirects to the login screen when logged out

    Args:
        view (Callable): The view function to protect

    Returns:
        Callable: The wrapped view
    """

    @wraps(view)
    def wrapped(*args: object, **kwargs: object) -> Response:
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


def admin_required(view: Callable) -> Callable:
    """
    Wraps a view so only the admin role can reach it

    Args:
        view (Callable): The view function to protect

    Returns:
        Callable: The wrapped view
    """

    @wraps(view)
    def wrapped(*args: object, **kwargs: object) -> Response:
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


def require_admin(json_error: str = "login required") -> Response | None:
    """
    Gates a whole Manage blueprint behind the admin role, as the shared before_request body

    Args:
        json_error (str): The message returned when reporting an unmet login requirement on an /api/ path (a chat-only session reaching an admin route gets its own fixed "forbidden" message instead, regardless of this argument)

    Returns:
        Response | None: A redirect or JSON error response to return directly from the caller's before_request, or None to let the request through
    """

    if is_admin():
        return None

    is_api = request.path.startswith("/api/")

    if not is_logged_in():
        if is_api:
            return jsonify({"error": json_error}), 401
        return redirect(url_for("auth.login", next=next_url_for_login()))

    if is_api:
        return jsonify({"error": "forbidden"}), 403
    return redirect(url_for("chat.index"))