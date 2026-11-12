# ========================================================================
#   About This File
# ========================================================================

"""
Handles Google Sign-In for the two roles this app knows about.

There is no password to check any more. Google verifies who someone
is, and this app's own job is only to decide whether that particular
Google account is allowed in at all, and with which role. See
services/auth.py's resolve_role_for_email for the allowlists that
decision runs against, and services/google_oauth.py for the client the
handshake below runs on.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from urllib.parse import urlparse

# Third party
from flask import Blueprint, redirect, render_template, request, Response, session, url_for

# Local
from services               import google_calendar
from services.auth          import (current_email, is_admin, is_logged_in,
                                  next_url_for_login, resolve_role_for_email,
                                  start_session)
from services.db           import get_db
from services.google_oauth import is_configured, oauth



# ========================================================================
#   Global Variables
# ========================================================================

auth_bp           = Blueprint("auth", __name__, url_prefix="/auth")

_NEXT_SESSION_KEY          = "oauth_next"
_CALENDAR_NEXT_SESSION_KEY = "calendar_connect_next"

# Only asked on Connect, never on regular sign-in
_CALENDAR_SCOPE = "openid email https://www.googleapis.com/auth/calendar.events"



# ========================================================================
#   Safe Redirects
# ========================================================================

def _safe_next(candidate: str) -> str | None:
    """
    Redirects back only to a path inside this app

    Args:
        candidate (str): The raw next value from the query string

    Returns:
        str | None: The candidate, or None when it is not a safe local path
    """

    if not candidate or not candidate.startswith("/"):
        return None

    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc:
        return None

    return candidate



# ========================================================================
#   Routes
# ========================================================================

@auth_bp.route("/login/")
def login() -> str | Response:
    """
    Shows the "Sign in with Google" screen

    Args:
        None

    Returns:
        str | Response: Rendered HTML, or a redirect once already logged in
    """

    next_url = _safe_next(request.args.get("next"))

    if is_logged_in():
        return redirect(next_url or url_for("main.index"))

    return render_template(
        "auth/login.html",
        next       = next_url or "",
        denied     = bool(request.args.get("denied")),
        configured = is_configured(),
    )


@auth_bp.route("/google/")
def google_login() -> Response:
    """
    Starts the Google OAuth handshake

    Args:
        None

    Returns:
        Response: Redirect to Google's own sign-in screen, or back to /auth/login/ when this app has no Google credentials configured
    """

    if not is_configured():
        return redirect(url_for("auth.login"))

    session[_NEXT_SESSION_KEY] = _safe_next(request.args.get("next")) or ""
    redirect_uri               = url_for("auth.google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@auth_bp.route("/google/callback/")
def google_callback() -> Response:
    """
    Finishes the handshake Google sends the browser back from

    Args:
        None

    Returns:
        Response: Redirect to wherever the visit was headed, or back to a "you're not on the list" login screen
    """

    token    = oauth.google.authorize_access_token()
    userinfo = token.get("userinfo") or {}

    next_url = _safe_next(session.pop(_NEXT_SESSION_KEY, ""))

    email = (userinfo.get("email") or "").strip().lower()
    role  = resolve_role_for_email(email) if userinfo.get("email_verified") else None

    if not role:
        return redirect(url_for("auth.login", denied="1"))

    start_session(email, role)
    return redirect(next_url or url_for("main.index"))


@auth_bp.route("/google/calendar/connect/")
def calendar_connect() -> Response:
    """
    Starts the separate handshake that grants Calendar access, admin-only

    Args:
        None

    Returns:
        Response: Redirect to Google's consent screen, or back to wherever this was reached from when the account cannot use it
    """

    if not is_admin():
        return redirect(_safe_next(request.args.get("next")) or url_for("main.index"))

    session[_CALENDAR_NEXT_SESSION_KEY] = _safe_next(request.args.get("next")) or ""
    redirect_uri                        = url_for("auth.calendar_callback", _external=True)
    return oauth.google.authorize_redirect(
        redirect_uri, scope=_CALENDAR_SCOPE, access_type="offline", prompt="consent"
    )


@auth_bp.route("/google/calendar/callback/")
def calendar_callback() -> Response:
    """
    Finishes the Calendar connect handshake and stores the grant

    Args:
        None

    Returns:
        Response: Redirect to wherever the connect was started from
    """

    next_url = _safe_next(session.pop(_CALENDAR_NEXT_SESSION_KEY, "")) or url_for("main.index")

    if not is_admin():
        return redirect(next_url)

    token     = oauth.google.authorize_access_token()
    userinfo  = token.get("userinfo") or {}
    granted   = (userinfo.get("email") or "").strip().lower()
    separator = "&" if "?" in next_url else "?"

    # Save only when the account matches signed-in one
    if granted != current_email():
        return redirect(f"{next_url}{separator}calendar_error=mismatch")

    google_calendar.save_tokens(get_db(), granted, token)
    return redirect(f"{next_url}{separator}calendar_connected=1")


@auth_bp.route("/logout/", methods=["POST"])
def logout() -> Response:
    """
    Ends the session, POST-only so a stray link or a prefetch can never trigger it

    Args:
        None

    Returns:
        Response: Redirect to the home screen
    """

    session.clear()
    return redirect(url_for("main.index"))