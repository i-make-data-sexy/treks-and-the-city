"""
Login and logout for the one account that can edit this library.
"""

from urllib.parse import urlparse

from flask import Blueprint, redirect, render_template, request, session, url_for

from services.auth import is_locked_out, is_logged_in, verify_credentials

auth_bp = Blueprint("auth", __name__, template_folder="templates")


def _safe_next(candidate):
    """
    Only ever redirects back to a path inside this app.

    An unchecked next value is an open-redirect hole -- a link posted
    with next=https://evil.example could send a just-logged-in session
    wherever it wants. A bare path with no scheme or host is the only
    shape allowed through.

    Args:
        candidate (str): The raw next value from the query string or form

    Returns:
        str: The candidate, or None when it is not a safe local path
    """
    if not candidate or not candidate.startswith("/"):
        return None

    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc:
        return None

    return candidate


@auth_bp.route("/login/", methods=["GET", "POST"])
def login():
    """
    Shows the login form and starts a session on a correct password.

    Returns:
        str: Rendered HTML, or a redirect once logged in
    """
    next_url = _safe_next(request.values.get("next"))

    if is_logged_in():
        return redirect(next_url or url_for("main.index"))

    error = None

    if request.method == "POST":
        if is_locked_out():
            error = "Too many attempts. Wait a few minutes and try again."
        elif verify_credentials(request.form.get("username", ""),
                                 request.form.get("password", "")):
            # A fresh session on every login, rather than reusing
            # whatever an earlier, logged-out visit left behind
            session.clear()
            session["logged_in"] = True
            session.permanent = True
            return redirect(_safe_next(request.form.get("next"))
                             or url_for("main.index"))
        else:
            error = "Wrong username or password."

    return render_template("auth/login.html", error=error, next=next_url or "")


@auth_bp.route("/logout/", methods=["POST"])
def logout():
    """
    Ends the session. POST-only so a stray link or a prefetch can never
    trigger it.

    Returns:
        Response: Redirect to the home screen
    """
    session.clear()
    return redirect(url_for("main.index"))
