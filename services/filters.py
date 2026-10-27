# ========================================================================
#   About This File
# ========================================================================

"""
The Jinja template filters the pages use: comma-formatted counts,
relative timestamps, the Google-details block, note linkification, a
plain-text note preview for tooltips, and media labeling. Wired in
with one register_filters(app) call from create_app().
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from datetime import datetime

# Third party
from flask import Flask

# Local
from services.google_details import display_fields
from services.importers      import all_media_from_note
from services.link_text      import linkify, note_preview
from services.media_labels   import media_label
from services.seo            import short_address



# ========================================================================
#   Number Formatting
# ========================================================================

def commas(value: int | None) -> str:
    """
    Formats a count with a comma every three digits, so 49290 becomes 49,290

    Args:
        value (int | None): The count to format, or None

    Returns:
        str: The count with thousands separators, "0" for None
    """

    return "{:,}".format(value or 0)


def relative_time(value: str | None) -> str:
    """
    Turns a stored timestamp into "2 hours ago"

    Args:
        value (str | None): A "YYYY-MM-DD HH:MM:SS" timestamp, or None

    Returns:
        str: A short relative phrase, or "" when there's no timestamp
    """

    if not value:
        return ""

    try:
        then = datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        # Fall back to the raw value on a bad timestamp
        return str(value)

    seconds = max(0, (datetime.utcnow() - then).total_seconds())

    if seconds < 90:
        return "just now"
    if seconds < 3600:
        count, unit = int(seconds // 60), "minute"
    elif seconds < 86400:
        count, unit = int(seconds // 3600), "hour"
    elif seconds < 604800:
        count, unit = int(seconds // 86400), "day"
    elif seconds < 2419200:
        count, unit = int(seconds // 604800), "week"
    else:
        # Past a month, show the date instead
        return then.strftime("%b %-d, %Y")

    return f"{count} {unit}{'' if count == 1 else 's'} ago"



# ========================================================================
#   Registration
# ========================================================================

def register_filters(app: Flask) -> None:
    """
    Registers every Jinja template filter the pages use

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    app.template_filter("commas")(commas)
    app.template_filter("relative_time")(relative_time)
    app.template_filter("google_details")(display_fields)
    app.template_filter("linkify")(linkify)
    app.template_filter("note_preview")(note_preview)
    app.template_filter("media_label")(media_label)
    app.template_filter("media_sources")(all_media_from_note)
    app.template_filter("short_address")(short_address)