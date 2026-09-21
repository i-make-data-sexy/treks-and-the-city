"""
Handles Google Sign-In for the two roles this app knows about.

There is no password to check any more. Google verifies who someone
is, and this app's own job is only to decide whether that particular
Google account is allowed in at all, and with which role. See
services/auth.py's resolve_role_for_email for the allowlists that
decision runs against, and services/google_oauth.py for the client the
handshake below runs on.
"""

from urllib.parse import urlparse

from flask import Blueprint, redirect, render_template, request, session, url_for

from services.auth import (is_logged_in, next_url_for_login,
                           resolve_role_for_email, start_session)
from services.google_oauth import is_configured, oauth

#: url_prefix, route names (google_login/google_callback), and the
#: oauth_next session key all match the pattern Cloud Kingdom's own
#: auth.py uses, so the two apps read the same way side by side
auth_bp = Blueprint("auth", __name__, url_prefix="/auth", template_folder="templates")

# Where authorize_redirect() stashes the post-login destination while
# Google owns the browser (see google_login()'s docstring for why this
# can't just ride along on the redirect URI itself)
_NEXT_SESSION_KEY = "oauth_next"


def _safe_next(candidate):
    """
    Redirects back only to a path inside this app

    An unchecked next value is an open-redirect hole. A link posted
    with next=https://evil.example could send a just-logged-in session
    wherever it wants. A bare path with no scheme or host is the only
    shape allowed through.

    Args:
        candidate (str): The raw next value from the query string

    Returns:
        str: The candidate, or None when it is not a safe local path
    """
    if not candidate or not candidate.startswith("/"):
        return None

    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc:
        return None

    return candidate


@auth_bp.route("/login/")
def login():
    """
    Shows the "Sign in with Google" screen

    Already-logged-in visits (a bookmark, a link from an old session
    that never got cleaned up) skip straight past it, same as the old
    password form did.

    Args:
        None

    Returns:
        str: Rendered HTML, or a redirect once already logged in
    """
    next_url = _safe_next(request.args.get("next"))

    if is_logged_in():
        return redirect(next_url or url_for("main.index"))

    # The configured flag drives its own message on its own, so no denied=config
    # query param is needed, since is_configured() reads the same app
    # config either way, whether this is a cold visit to /auth/login/ or
    # a bounce-back from google_login() below
    return render_template(
        "auth/login.html",
        next=next_url or "",
        denied=bool(request.args.get("denied")),
        configured=is_configured(),
    )


@auth_bp.route("/google/")
def google_login():
    """
    Starts the Google OAuth handshake

    The next value travels in the session rather than as a query
    parameter appended to the redirect URI, since Google's console only
    accepts an exact, pre-registered redirect URI for a given OAuth
    client, so nothing can be tacked onto that URL per-request. The state
    CSRF protection and the OpenID nonce are both handled by Authlib
    on its own.

    Args:
        None

    Returns:
        Response: Redirect to Google's own sign-in screen, or back to
            /auth/login/ when this app has no Google credentials
            configured
    """
    if not is_configured():
        return redirect(url_for("auth.login"))

    session[_NEXT_SESSION_KEY] = _safe_next(request.args.get("next")) or ""
    redirect_uri = url_for("auth.google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@auth_bp.route("/google/callback/")
def google_callback():
    """
    Finishes the handshake Google sends the browser back from

    Verifies the token, reads the account's own email out of it, and
    checks that email against the allowlists in config.py. An account
    that passes gets a session with the matching role. One that doesn't,
    literally any Google account other than the three this app
    knows about, is sent back to /auth/login/ with nothing set, no
    matter how valid its Google sign-in was.

    Args:
        None

    Returns:
        Response: Redirect to wherever the visit was headed, or back to
            a "you're not on the list" login screen
    """
    token = oauth.google.authorize_access_token()
    userinfo = token.get("userinfo") or {}

    next_url = _safe_next(session.pop(_NEXT_SESSION_KEY, ""))

    # Google always verifies the email on a consumer Gmail (or Google
    # Workspace) account before issuing it in an ID token, but the check
    # is free and this is exactly the kind of thing worth not trusting
    # blindly
    email = (userinfo.get("email") or "").strip().lower()
    role = resolve_role_for_email(email) if userinfo.get("email_verified") else None

    if not role:
        return redirect(url_for("auth.login", denied="1"))

    start_session(email, role)
    return redirect(next_url or url_for("main.index"))


@auth_bp.route("/logout/", methods=["POST"])
def logout():
    """
    Ends the session, POST-only so a stray link or a prefetch can never trigger it

    Args:
        None

    Returns:
        Response: Redirect to the home screen
    """
    session.clear()
    return redirect(url_for("main.index"))
