"""
Google OAuth client setup for Sign in with Google.

One Authlib client, registered once at app startup against the
credentials in .env (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET -- see
config.py). Discovery is via Google's own OpenID Connect metadata
document rather than hardcoded authorize/token URLs, so nothing here
breaks if Google ever moves them.

blueprints/auth/routes.py drives the actual sign-in handshake and checks
the result against the app's allowlist (services/auth.py); this module
only builds the client that handshake runs on.
"""

from authlib.integrations.flask_client import OAuth
from flask import current_app

# Module-level so every request sees the same registered client rather
# than re-registering one per request. init_app() below is what actually
# wires it to this process's Flask app and credentials.
oauth = OAuth()

GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"


def init_app(app):
    """
    Registers the Google OAuth client against this app's credentials.

    A no-op when GOOGLE_CLIENT_ID isn't set -- a fresh clone, or the
    test suite's own Config, boots fine with no Google credentials at
    all; the login screen still renders, its "Sign in with Google"
    button just has nowhere to send you until the two env vars are set.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    if not app.config.get("GOOGLE_CLIENT_ID"):
        return

    oauth.init_app(app)
    oauth.register(
        name="google",
        client_id=app.config["GOOGLE_CLIENT_ID"],
        client_secret=app.config["GOOGLE_CLIENT_SECRET"],
        server_metadata_url=GOOGLE_DISCOVERY_URL,
        client_kwargs={"scope": "openid email profile"},
    )


def is_configured():
    """
    Reports whether the current app has credentials to sign in with.

    Reads current_app.config directly, rather than remembering whether
    init_app() ever registered a client, so this stays correct even
    across several Flask app instances sharing this one process -- the
    test suite builds a fresh app per test, and oauth itself (an Authlib
    OAuth registry) is a module-level singleton that would otherwise
    still show "configured" for an app that was never given credentials
    at all, just because an earlier app in the same process was.

    Returns:
        bool: True once GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET are set
            on the current app's config
    """
    return bool(current_app.config.get("GOOGLE_CLIENT_ID"))
