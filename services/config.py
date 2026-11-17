# ========================================================================
#   About This File
# ========================================================================

"""
Environment-based configuration for Treks and the City.

Holds every tunable the app reads at startup, sourced from environment
variables with local-friendly defaults so the app runs with no setup.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
from pathlib import Path

# Third party
from dotenv import load_dotenv



# ========================================================================
#   Global Variables
# ========================================================================

# Repo root, two levels up from services/
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

_DEFAULT_ADMIN_EMAILS        = "annie.cushing@gmail.com,annie@annielytics.com"
_DEFAULT_CHAT_EMAILS         = "destineeryan118@gmail.com"
_DEFAULT_SHARED_QUEUE_EMAILS = "annie.cushing@gmail.com,annie@annielytics.com"

_DEV_SECRET_KEY       = "dev-only-change-me"



# ========================================================================
#   Configuration Classes
# ========================================================================

def _parse_email_list(raw: str) -> set:
    """
    Turns a comma-separated .env value into a set of lowercased addresses

    Args:
        raw (str): The raw comma-separated env value

    Returns:
        set: The addresses, lowercased and stripped, empty strings dropped
    """

    return {address.strip().lower() for address in raw.split(",") if address.strip()}


def _parse_email_groups(raw: str) -> list:
    """
    Turns a semicolon-separated .env value of comma-separated groups into a list of address sets

    Args:
        raw (str): The raw env value, e.g. "a@x.com,b@y.com;c@z.com,d@w.com"

    Returns:
        list: One set of lowercased addresses per group, groups of fewer than two dropped
    """

    groups = [_parse_email_list(chunk) for chunk in raw.split(";")]
    return [group for group in groups if len(group) > 1]


class Config:
    """
    Base configuration shared by every environment.
    """

    SECRET_KEY = os.environ.get("SECRET_KEY", _DEV_SECRET_KEY)

    # SQLite lives beside the app
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", str(BASE_DIR / "data" / "places.db")
    )

    CHAT_DB_PATH = os.environ.get("CHAT_DB_PATH", "")

    APP_ENV = os.environ.get("APP_ENV", "local")

    # Drop folder for Takeout CSVs and My Maps KML files
    IMPORT_DIR = os.environ.get("IMPORT_DIR", str(BASE_DIR / "data" / "imports"))

    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    ANTHROPIC_API_KEY   = os.environ.get("ANTHROPIC_API_KEY", "")

    # Claude model used for query parsing and enrichment
    ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")

    CHAT_MONTHLY_BUDGET_CENTS = float(os.environ.get("CHAT_MONTHLY_BUDGET_CENTS", "500"))
    CHAT_RATE_LIMIT_PER_HOUR  = int(os.environ.get("CHAT_RATE_LIMIT_PER_HOUR", "20"))

    SEMANTIC_SEARCH_MONTHLY_BUDGET_CENTS = float(
        os.environ.get("SEMANTIC_SEARCH_MONTHLY_BUDGET_CENTS", "1000")
    )

    # The SMTP relay other Annielytics apps already use
    SMTP_HOST       = os.environ.get("SMTP_HOST", "smtp-relay.gmail.com")
    SMTP_PORT       = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USER       = os.environ.get("SMTP_USER", "")
    SMTP_PASSWORD   = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "support@annielytics.com")
    SMTP_FROM_NAME  = os.environ.get("SMTP_FROM_NAME", "Treks and the City")

    # Default center for distance sorting
    HOME_LAT = float(os.environ.get("HOME_LAT", "40.7580"))
    HOME_LNG = float(os.environ.get("HOME_LNG", "-73.9855"))

    APPLICATION_ROOT = os.environ.get("APPLICATION_ROOT", "/")



    # ========================================================================
    #   Google Sign-In
    # ========================================================================

    GOOGLE_CLIENT_ID     = os.environ.get("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    ADMIN_EMAILS         = _parse_email_list(os.environ.get("ADMIN_EMAILS", _DEFAULT_ADMIN_EMAILS))
    CHAT_EMAILS          = _parse_email_list(os.environ.get("CHAT_EMAILS", _DEFAULT_CHAT_EMAILS))
    SHARED_QUEUE_EMAILS  = _parse_email_groups(os.environ.get("SHARED_QUEUE_EMAILS", _DEFAULT_SHARED_QUEUE_EMAILS))

    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 30

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE   = False


class DevConfig(Config):
    """
    Local development settings.
    """

    DEBUG = True


class ProdConfig(Config):
    """
    Production settings for the server deploy.
    """

    DEBUG                 = False
    SESSION_COOKIE_SECURE = True



# ========================================================================
#   Choosing the Config
# ========================================================================

def _require_real_secret_key() -> None:
    """
    Refuses to resolve ProdConfig while SECRET_KEY isn't set to a real value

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


def get_config() -> type:
    """
    Selects the config class from the FLASK_ENV environment variable

    Args:
        None

    Returns:
        type: The configuration class to hand to Flask

    Raises:
        RuntimeError: When FLASK_ENV resolves to production and SECRET_KEY is unset or still the development placeholder
    """

    env = os.environ.get("FLASK_ENV", "production").lower()

    if env.startswith("prod"):
        _require_real_secret_key()
        return ProdConfig

    return DevConfig