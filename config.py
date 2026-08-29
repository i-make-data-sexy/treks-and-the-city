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


class Config:
    """
    Base configuration shared by every environment.
    """

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")

    # SQLite lives beside the app so the whole thing is portable
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", str(BASE_DIR / "data" / "places.db")
    )

    # Where Takeout CSVs and My Maps KML files get dropped for import
    IMPORT_DIR = os.environ.get("IMPORT_DIR", str(BASE_DIR / "data" / "imports"))

    # Optional API keys. The app runs without them; enrichment and live
    # search stay switched off until they are set.
    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

    # Claude model used for query parsing and enrichment
    ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")

    # Home coordinates, used as the default center for distance sorting
    HOME_LAT = float(os.environ.get("HOME_LAT", "40.7580"))
    HOME_LNG = float(os.environ.get("HOME_LNG", "-73.9855"))

    APPLICATION_ROOT = os.environ.get("APPLICATION_ROOT", "/")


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


def get_config():
    """
    Selects the config class from the FLASK_ENV environment variable.

    Returns:
        type: The configuration class to hand to Flask
    """
    env = os.environ.get("FLASK_ENV", "development").lower()
    return ProdConfig if env.startswith("prod") else DevConfig
