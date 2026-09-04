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


# The password hash behind the default login (see AUTH_PASSWORD_HASH
# below), so a fresh clone has a working account with no setup. It is a
# werkzeug scrypt hash of "ch@ngeme!", the password Annie asked this app
# to launch with -- change it (see the comment on _resolve_auth_password_
# hash) rather than reading anything back out of this string.
_DEFAULT_AUTH_PASSWORD_HASH = (
    "scrypt:32768:8:1$7TSTpwHhY1X0uFp8$19ea0e9a7980ea3034406f3a39f2532a"
    "c14f46edaebf7a0fcd039e0a07c162730f04160890d7b4f4e10d288e32127c65c1"
    "b66d4be33fcb74b28432c7599cdcda"
)


def _resolve_auth_password_hash():
    """
    Works out the password hash the one account logs in against.

    AUTH_PASSWORD_HASH wins when set -- a precomputed werkzeug hash, for
    when you'd rather not put the plain password in .env at all. Failing
    that, AUTH_PASSWORD (plain text) is hashed once here, which is the
    easy way to reset the password: edit .env, restart the app. With
    neither set, the app still boots, logging in with anniecushing /
    ch@ngeme! (see _DEFAULT_AUTH_PASSWORD_HASH above).

    Returns:
        str: A werkzeug password hash, suitable for check_password_hash
    """
    precomputed = os.environ.get("AUTH_PASSWORD_HASH")
    if precomputed:
        return precomputed

    plain = os.environ.get("AUTH_PASSWORD")
    if plain:
        from werkzeug.security import generate_password_hash
        return generate_password_hash(plain)

    return _DEFAULT_AUTH_PASSWORD_HASH


class Config:
    """
    Base configuration shared by every environment.
    """

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")

    # SQLite lives beside the app so the whole thing is portable
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", str(BASE_DIR / "data" / "places.db")
    )

    # The chat usage ledger (services/chat_db.py) is a separate SQLite
    # file from DATABASE_PATH above, specifically so staging and
    # production -- which each run their own places.db on purpose -- can
    # be pointed at the SAME chat_usage.db and share one real-dollar
    # total instead of each only seeing its own half. Left unset (the
    # default for a local clone or a test run), it resolves to a file
    # beside DATABASE_PATH -- see chat_db.resolve_chat_db_path(). Only
    # set this explicitly on the server, to the same absolute path in
    # both staging's and production's .env.
    CHAT_DB_PATH = os.environ.get("CHAT_DB_PATH", "")

    # Which deployment this process is. Purely a label recorded on each
    # chat_usage row (see services/chat_db.py) so the usage page can show
    # a per-environment breakdown even though the ledger itself, and
    # every cap it enforces, is shared. FLASK_ENV can't do this job --
    # both staging and production set FLASK_ENV=production (see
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
    # touching code -- bump them in .env and restart. The monthly budget
    # blocks new turns once this month's logged cost (services/chatbot.py,
    # month_spend_cents) reaches it; the hourly cap blocks a burst of
    # turns regardless of cost, mostly to catch a runaway client loop.
    CHAT_MONTHLY_BUDGET_CENTS = float(os.environ.get("CHAT_MONTHLY_BUDGET_CENTS", "500"))
    CHAT_RATE_LIMIT_PER_HOUR = int(os.environ.get("CHAT_RATE_LIMIT_PER_HOUR", "20"))

    # Home coordinates, used as the default center for distance sorting
    HOME_LAT = float(os.environ.get("HOME_LAT", "40.7580"))
    HOME_LNG = float(os.environ.get("HOME_LNG", "-73.9855"))

    APPLICATION_ROOT = os.environ.get("APPLICATION_ROOT", "/")

    # ---------------------------------------------------------------
    # The one account that can reach the Manage menu and everything it
    # links to (lists, tags, review, closures, no pin), plus Import,
    # gated on its own route rather than being in the menu.
    # Reset by editing .env and restarting -- see _resolve_auth_password_
    # hash for the two ways to set a new password.
    # ---------------------------------------------------------------
    AUTH_USERNAME = os.environ.get("AUTH_USERNAME", "anniecushing")
    AUTH_PASSWORD_HASH = _resolve_auth_password_hash()

    # A signed-in session lasts 30 days, so the installed phone app
    # doesn't ask you to log back in every time it reopens.
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 30

    # Belt-and-suspenders on top of Flask's own HttpOnly default: never
    # readable from JS, and never sent on a cross-site request. Secure
    # (HTTPS-only) is turned on in ProdConfig -- forcing it here would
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


def get_config():
    """
    Selects the config class from the FLASK_ENV environment variable.

    Returns:
        type: The configuration class to hand to Flask
    """
    env = os.environ.get("FLASK_ENV", "development").lower()
    return ProdConfig if env.startswith("prod") else DevConfig
