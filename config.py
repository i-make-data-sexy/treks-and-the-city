"""
Environment-based configuration for Treks and the City.

Holds every tunable the app reads at startup, sourced from environment
variables with local-friendly defaults so the app runs with no setup.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# Read .env before any Config class body runs, since those read os.environ
# at class definition time. Without this the file is simply never opened.
load_dotenv(BASE_DIR / ".env")


# Who Google Sign-In lets in, and with which role (see
# services/auth.py's resolve_role_for_email). admin gets Manage and Chat
# both; chat gets Chat plus Quick Add (add a listing from a Google Maps
# link). Anyone else's Google account is turned away at the callback, no
# matter how they got a link to the login screen.
#
# The defaults are the three real accounts this app is for, so a fresh
# clone or a server deploy with no ADMIN_EMAILS/CHAT_EMAILS set in .env
# still enforces the right allowlist rather than defaulting open. Override
# either in .env (comma-separated) if the roster ever changes.
_DEFAULT_ADMIN_EMAILS = "annie.cushing@gmail.com,annie@annielytics.com"
_DEFAULT_CHAT_EMAILS = "destineeryan118@gmail.com"

# The checked-in placeholder SECRET_KEY falls back to below. Fine for a
# local clone, since anyone reading this file already knows it; never
# safe on a server other people can reach, since it would sign every
# session with a secret that's public. get_config() refuses to resolve
# ProdConfig while SECRET_KEY is still unset or still equals this.
_DEV_SECRET_KEY = "dev-only-change-me"


def _parse_email_list(raw):
    """
    Turns a comma-separated .env value into a set of lowercased addresses

    Lowercased so a comparison against a signed-in Google account's own email (also lowercased, see resolve_role_for_email) never fails over a stray capital letter.

    Args:
        raw (str): The raw comma-separated env value

    Returns:
        set: The addresses, lowercased and stripped, empty strings dropped
    """
    return {address.strip().lower() for address in raw.split(",") if address.strip()}


class Config:
    """
    Base configuration shared by every environment.
    """

    SECRET_KEY = os.environ.get("SECRET_KEY", _DEV_SECRET_KEY)

    # SQLite lives beside the app so the whole thing is portable
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", str(BASE_DIR / "data" / "places.db")
    )

    # The chat usage ledger (services/chat_db.py) is a separate SQLite
    # file from DATABASE_PATH above, specifically so staging and
    # production, which each run their own places.db on purpose, can
    # be pointed at the SAME chat_usage.db and share one real-dollar
    # total instead of each only seeing its own half. Left unset (the
    # default for a local clone or a test run), it resolves to a file
    # beside DATABASE_PATH (see chat_db.resolve_chat_db_path()). Only
    # set this explicitly on the server, to the same absolute path in
    # both staging's and production's .env.
    CHAT_DB_PATH = os.environ.get("CHAT_DB_PATH", "")

    # Which deployment this process is. Purely a label recorded on each
    # chat_usage row (see services/chat_db.py) so the usage page can show
    # a per-environment breakdown even though the ledger itself, and
    # every cap it enforces, is shared. FLASK_ENV can't do this job,
    # since both staging and production set FLASK_ENV=production (see
    # DEPLOY.md) so ProdConfig applies to both.
    APP_ENV = os.environ.get("APP_ENV", "local")

    # Where Takeout CSVs and My Maps KML files get dropped for import
    IMPORT_DIR = os.environ.get("IMPORT_DIR", str(BASE_DIR / "data" / "imports"))

    # Optional API keys. The app runs without them; enrichment and live
    # search stay switched off until they are set.
    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

    # Claude model used for query parsing and enrichment
    ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")

    # The chatbot's own spending caps. Both are adjustable here without
    # touching code, so bump them in .env and restart. The monthly budget
    # blocks new turns once this month's logged cost (services/chatbot.py,
    # month_spend_cents) reaches it; the hourly cap blocks a burst of
    # turns regardless of cost, mostly to catch a runaway client loop.
    CHAT_MONTHLY_BUDGET_CENTS = float(os.environ.get("CHAT_MONTHLY_BUDGET_CENTS", "500"))
    CHAT_RATE_LIMIT_PER_HOUR = int(os.environ.get("CHAT_RATE_LIMIT_PER_HOUR", "20"))

    # Home coordinates, used as the default center for distance sorting
    HOME_LAT = float(os.environ.get("HOME_LAT", "40.7580"))
    HOME_LNG = float(os.environ.get("HOME_LNG", "-73.9855"))

    APPLICATION_ROOT = os.environ.get("APPLICATION_ROOT", "/")

    # ========================================================================
    #   Google Sign-In
    # ========================================================================

    # The client id/secret come from the Google Cloud Console (APIs &
    # Services > Credentials > OAuth client ID, type "Web application")
    # and identify this app to Google; they are not
    # secret in the way a password is, but GOOGLE_CLIENT_SECRET still
    # only belongs in .env, never in code. See services/google_oauth.py
    # for how they're used and DEPLOY.md for the redirect URI each
    # environment needs registered on that OAuth client.
    #
    # ADMIN_EMAILS reaches Manage and Chat both; CHAT_EMAILS reaches
    # Chat and Quick Add. See _DEFAULT_ADMIN_EMAILS/_DEFAULT_CHAT_EMAILS
    # above for what they default to when unset.
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    ADMIN_EMAILS = _parse_email_list(os.environ.get("ADMIN_EMAILS", _DEFAULT_ADMIN_EMAILS))
    CHAT_EMAILS = _parse_email_list(os.environ.get("CHAT_EMAILS", _DEFAULT_CHAT_EMAILS))

    # A signed-in session lasts 30 days, so the installed phone app
    # doesn't ask you to log back in every time it reopens
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 30

    # Belt-and-suspenders on top of Flask's own HttpOnly default: never
    # readable from JS, and never sent on a cross-site request. Secure
    # (HTTPS-only) is turned on in ProdConfig, since forcing it here would
    # stop the login cookie from being set at all over local http.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False


class DevConfig(Config):
    """
    Local development settings.
    """

    DEBUG = True


class ProdConfig(Config):
    """
    Production settings for the server deploy.
    """

    DEBUG = False
    SESSION_COOKIE_SECURE = True


def _require_real_secret_key():
    """
    Refuses to resolve ProdConfig while SECRET_KEY isn't set to a real value

    A server that lost its SECRET_KEY line, or never had one, would
    otherwise boot fine and sign every session with the checked-in
    development placeholder, a secret anyone who has read this file
    also knows. Raising here instead means that server fails to start
    at all, rather than running with a forgeable session cookie.

    Args:
        None

    Returns:
        None
    """
    key = os.environ.get("SECRET_KEY", "")
    if not key or key == _DEV_SECRET_KEY:
        raise RuntimeError(
            "SECRET_KEY must be set to a real value when FLASK_ENV is "
            "production. Generate one with: "
            'python3 -c "import secrets; print(secrets.token_hex(32))"'
        )


def get_config():
    """
    Selects the config class from the FLASK_ENV environment variable

    Defaults to production rather than development, so a server whose
    FLASK_ENV line goes missing serves safely, debug off, with the
    secret-key guard above in force, instead of quietly turning debug
    mode on. A local clone sets FLASK_ENV=development in its own .env
    to opt back into DevConfig.

    Args:
        None

    Returns:
        type: The configuration class to hand to Flask

    Raises:
        RuntimeError: When FLASK_ENV resolves to production and
            SECRET_KEY is unset or still the development placeholder
    """
    env = os.environ.get("FLASK_ENV", "production").lower()

    if env.startswith("prod"):
        _require_real_secret_key()
        return ProdConfig

    return DevConfig
