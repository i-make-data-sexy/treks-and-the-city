# ========================================================================
#   About This File
# ========================================================================

"""
Google OAuth client setup for Sign in with Google.

One Authlib client, registered once at app startup against the
credentials in .env (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET, see
config.py). Discovery is via Google's own OpenID Connect metadata
document rather than hardcoded authorize/token URLs, so nothing here
breaks if Google ever moves them.

blueprints/auth/routes.py drives the actual sign-in handshake and checks
the result against the app's allowlist (services/auth.py); this module
only builds the client that handshake runs on.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from authlib.integrations.flask_client import OAuth
from flask                             import current_app, Flask



# ========================================================================
#   Global Variables
# ========================================================================

oauth                = OAuth()

GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"



# ========================================================================
#   OAuth Client
# ========================================================================

def init_app(app: Flask) -> None:
    """
    Registers the Google OAuth client against this app's credentials

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    if not app.config.get("GOOGLE_CLIENT_ID"):
        return

    oauth.init_app(app)
    oauth.register(
        name                = "google",
        client_id           = app.config["GOOGLE_CLIENT_ID"],
        client_secret       = app.config["GOOGLE_CLIENT_SECRET"],
        server_metadata_url = GOOGLE_DISCOVERY_URL,
        client_kwargs       = {"scope": "openid email profile"},
    )


def is_configured() -> bool:
    """
    Reports whether the current app has credentials to sign in with

    Args:
        None

    Returns:
        bool: True once GOOGLE_CLIENT_ID is set on the current app's config
    """

    return bool(current_app.config.get("GOOGLE_CLIENT_ID"))