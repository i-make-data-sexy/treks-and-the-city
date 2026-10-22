# ========================================================================
#   About This File
# ========================================================================

"""
App factory and entry point for Treks and the City.

A Flask app that indexes your Google Maps saved lists and custom maps
locally, so you can search and filter them the way Google will not. It is
served as a progressive web app, which means it installs to a phone home
screen from the browser with no app store involved.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from pathlib import Path

# Third party
from flask import Flask, request, send_from_directory

# Local
from config   import get_config
from services import chat_db, db, google_oauth, slugs
from services.security import register_security



# ========================================================================
#   App Setup
# ========================================================================

def create_app(config_class=None):
    """
    Builds and configures the Flask application

    Args:
        config_class (type): Config class to use, or None to pick from env

    Returns:
        Flask: The configured application instance
    """

    app = Flask(__name__)
    app.config.from_object(config_class or get_config())

    db.init_app(app)
    chat_db.init_app(app)
    google_oauth.init_app(app)
    register_security(app)

    # Create the schema on boot
    with app.app_context():
        db.backup_database(app.config["DATABASE_PATH"])

        conn = db.connect_standalone(app.config["DATABASE_PATH"])
        db.init_schema(conn)

        chat_conn = chat_db.connect_standalone(chat_db.resolve_chat_db_path(app.config))
        chat_db.init_schema(chat_conn)
        chat_conn.close()

        from pathlib  import Path
        from services import tags as tag_service

        taxonomy = Path(app.root_path) / "taxonomy.json"
        if taxonomy.exists():
            tag_service.seed_tags(conn, taxonomy)

        from services import lists as list_service
        list_service.restore_selections(conn)

        conn.close()

    from blueprints.auth.routes    import auth_bp
    from blueprints.chat.routes    import chat_bp
    from blueprints.main.quick_add import quick_add_bp
    from blueprints.main.routes    import main_bp
    from blueprints.main.tagging   import tagging_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(tagging_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(quick_add_bp)

    register_pwa_routes(app)
    register_no_cache_pages(app)
    register_review_banner(app)
    register_login_helper(app)
    register_daily_review(app)
    register_static_versioning(app)
    register_maps_links(app)
    register_filter_url_helper(app)
    register_membership_helpers(app)
    register_text_filters(app)
    register_number_filters(app)
    register_google_details_filter(app)
    register_seo_helpers(app)
    register_error_pages(app)

    return app



# ========================================================================
#   Template Filters
# ========================================================================

def register_number_filters(app):
    """
    Registers the template filter that adds thousands separators to counts

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.template_filter("commas")
    def commas(value):
        """
        Formats a count with a comma every three digits, so 49290 becomes 49,290

        Args:
            value (int): The count to format, or None

        Returns:
            str: The count with thousands separators, "0" for None
        """

        return "{:,}".format(value or 0)

    @app.template_filter("relative_time")
    def relative_time(value):
        """
        Turns a stored timestamp into "2 hours ago"

        Args:
            value (str): A "YYYY-MM-DD HH:MM:SS" timestamp, or None

        Returns:
            str: A short relative phrase, or "" when there's no timestamp
        """

        from datetime import datetime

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


def register_google_details_filter(app):
    """
    Gives templates a filter that turns a place row's Google columns into blocks

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    from services.google_details import display_fields

    app.template_filter("google_details")(display_fields)


def register_text_filters(app):
    """
    Registers the template filter that turns URLs in your notes into links

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    from services.link_text import linkify
    app.template_filter("linkify")(linkify)

    from services.media_labels import media_label
    app.template_filter("media_label")(media_label)

    from services.importers import all_media_from_note
    app.template_filter("media_sources")(all_media_from_note)

    from services.seo import short_address
    app.template_filter("short_address")(short_address)



# ========================================================================
#   Template Context
# ========================================================================

def register_seo_helpers(app):
    """
    Gives templates the pieces a page needs to describe itself to a crawler

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def seo_helpers():
        """
        Exposes canonical_url() and og_image_url() to the templates

        Args:
            None

        Returns:
            dict: The two callables, plus the site name and the fallback description every page can fall back to
        """

        from flask import url_for

        from services.seo import DEFAULT_DESCRIPTION

        def canonical_url(**query):
            """
            Builds the canonical absolute URL for the current request

            Args:
                **query: Query params to add, e.g. list=[...], tag=[...]. A falsy value (None, "", []) is dropped rather than rendered as an empty param.

            Returns:
                str: The absolute canonical URL
            """

            scheme = "http" if app.debug else "https"

            if not request.endpoint:
                return url_for("main.index", _external=True, _scheme=scheme)
            view_args   = dict(request.view_args or {})
            clean_query = {k: v for k, v in query.items() if v}
            return url_for(request.endpoint, _external=True, _scheme=scheme,
                            **view_args, **clean_query)

        def og_image_url():
            """
            Returns the image a link-sharing preview falls back to

            Args:
                None

            Returns:
                str: The absolute URL of the fallback image
            """

            scheme = "http" if app.debug else "https"
            return url_for("static", filename="img/social/treks-and-the-city-1200x630.png",
                            _external=True, _scheme=scheme)

        def website_json_ld():
            """
            Builds the home screen's own WebSite + SearchAction JSON-LD block

            Args:
                None

            Returns:
                dict: A JSON-LD document, ready for |tojson
            """

            from services.seo import website_structured_data

            scheme   = "http" if app.debug else "https"
            home_url = url_for("main.index", _external=True, _scheme=scheme)
            return website_structured_data(home_url)

        return {
            "canonical_url":   canonical_url,
            "og_image_url":    og_image_url,
            "og_image_width":  1200,
            "og_image_height": 630,
            "og_image_type":   "image/png",
            "website_json_ld": website_json_ld,
            "site_name":       "Treks and the City",
            "default_meta_description": DEFAULT_DESCRIPTION,
        }


def register_membership_helpers(app):
    """
    Gives templates the list-membership lookups the editor needs

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def membership_helpers():
        """
        Exposes the per-place list lookups to the templates

        Args:
            None

        Returns:
            dict: place_lists and addable_lists callables
        """

        from services    import membership
        from services.db import get_db

        return {
            "place_lists":   lambda pid: membership.lists_for_place(get_db(), pid),
            "addable_lists": lambda pid: membership.addable_lists(get_db(), pid),
        }


def register_maps_links(app):
    """
    Gives templates a helper that links to a real place, not a pin

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def maps_helper():
        """
        Exposes the Maps link builder to the templates

        Args:
            None

        Returns:
            dict: A maps_link callable for the templates
        """

        def maps_link(place):
            """
            Builds the best available Google Maps URL for a place

            Args:
                place (dict): A place row

            Returns:
                str: A Google Maps URL, or None when there is nothing to link
            """

            from services.importers import google_maps_search_url

            override = place.get("maps_url_override")
            if override:
                return override

            place_id = place.get("place_id")
            if place_id:
                return google_maps_search_url(place.get("name"), place_id)

            cid = place.get("cid")
            if cid:
                return "https://www.google.com/maps?cid=" + str(cid)

            saved = place.get("maps_url")
            if saved:
                return saved

            if place.get("lat") is not None:
                return ("https://www.google.com/maps/search/?api=1&query="
                        + str(place["lat"]) + "," + str(place["lng"]))

            return None

        return {"maps_link": maps_link}


def register_filter_url_helper(app):
    """
    Gives templates one helper for building a filtered search/map URL

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    from flask import url_for

    @app.template_global("filter_url")
    def filter_url(endpoint, list_slugs=None, tag_slugs=None, **query):
        """
        Builds a URL for a filtered screen

        Args:
            endpoint (str): The Flask endpoint, e.g. "tagging.map_view"
            list_slugs (list): List slugs to filter by, or None/[] for none
            tag_slugs (list): Tag slugs to filter by, or None/[] for none
            **query: Everything else, passed straight through as query parameters (a None value is dropped, same as url_for)

        Returns:
            str: The built URL
        """

        if list_slugs:
            query["list"] = [s.lower() for s in list_slugs]
        if tag_slugs:
            query["tag"] = [t.lower() for t in tag_slugs]
        if query.get("source"):
            query["source"] = [s.lower() for s in query["source"]]
        return url_for(endpoint, **query)


def register_static_versioning(app):
    """
    Appends a file's modification time to its static URL

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    from flask import url_for

    @app.context_processor
    def static_helper():
        """
        Exposes a versioned static URL builder to the templates

        Args:
            None

        Returns:
            dict: A static_url callable for the templates
        """

        def static_url(filename):
            """
            Builds a static URL carrying the file's modification time

            Args:
                filename (str): Path under the static folder

            Returns:
                str: The URL, with a version query when the file exists
            """

            path = Path(app.static_folder) / filename

            try:
                stamp = int(path.stat().st_mtime)
            except OSError:
                return url_for("static", filename=filename)

            return url_for("static", filename=filename, v=stamp)

        return {"static_url": static_url}


def register_review_banner(app):
    """
    Makes every Manage-menu badge count available to every template

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def review_count():
        """
        Counts every Manage-menu bucket for its nav badge

        Args:
            None

        Returns:
            dict: One *_count value per badge for the templates
        """

        from services.db import get_db

        try:
            from services.closures    import closed_count
            from services.mapview     import no_pin_count
            from services.quick_saves import pending_count
            from services.resolver    import review_count as count_reviews
            from services.tags        import needs_tag_review_count

            conn = get_db()

            return {"review_count": count_reviews(conn),
                    "closed_count":     closed_count(conn),
                    "quick_save_count": pending_count(conn),
                    "tag_review_count": needs_tag_review_count(conn),
                    "no_pin_count":     no_pin_count(conn)}
        except Exception:
            # A banner is never worth breaking a page over
            return {"review_count": 0, "closed_count": 0, "quick_save_count": 0,
                    "tag_review_count": 0, "no_pin_count": 0}


def register_login_helper(app):
    """
    Gives templates a link back into the login screen

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def login_helper():
        """
        Exposes a login_url callable that returns to wherever you were

        Args:
            None

        Returns:
            dict: A login_url callable for the templates
        """

        from flask import url_for

        from services.auth import next_url_for_login

        def login_url():
            """
            Builds a login link carrying the current page as ?next=

            Args:
                None

            Returns:
                str: The URL for the login screen
            """

            return url_for("auth.login", next=next_url_for_login())

        return {"login_url": login_url}


def register_daily_review(app):
    """
    Makes the "has today's daily review modal already shown" flag available

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def daily_review_flag():
        """
        Checks whether today's modal still needs to show

        Args:
            None

        Returns:
            dict: A show_daily_review value for the templates
        """

        from services.daily_review import should_show_today
        from services.db           import get_db

        try:
            return {"show_daily_review": should_show_today(get_db())}
        except Exception:
            return {"show_daily_review": False}



# ========================================================================
#   Progressive Web App Plumbing
# ========================================================================

def register_pwa_routes(app):
    """
    Serves the two files that turn a normal web app into an installable one

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.route("/sw.js")
    def service_worker():
        """
        Serves the service worker from the root so its scope covers the app

        Args:
            None

        Returns:
            Response: The service worker JavaScript file
        """

        response                         = send_from_directory(app.static_folder, "js/sw.js")
        response.headers["Content-Type"] = "application/javascript"

        response.headers["Service-Worker-Allowed"] = request.script_root + "/"

        # Never cache the worker, or updates never land
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.route("/manifest.webmanifest")
    def manifest():
        """
        Serves the web app manifest that drives home screen installation

        Args:
            None

        Returns:
            Response: The manifest JSON file
        """

        response                         = send_from_directory(app.static_folder, "manifest.webmanifest")
        response.headers["Content-Type"] = "application/manifest+json"
        return response



# ========================================================================
#   Responses
# ========================================================================

def register_no_cache_pages(app):
    """
    Stops the browser from reusing an old page for one it saved a note on

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.after_request
    def add_no_cache_header(response):
        """
        Adds Cache-Control: no-store to every non-static response

        Args:
            response (Response): The response about to go out

        Returns:
            Response: The same response, header added
        """

        if not request.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")

        return response



# ========================================================================
#   Error Pages
# ========================================================================

def register_error_pages(app):
    """
    Serves a real, branded 404 for anything unmatched

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.errorhandler(404)
    def not_found(_error):
        """
        Renders the branded not-found page, status 404

        Args:
            _error (werkzeug.exceptions.NotFound): Unused; the message is the same regardless of which URL was unmatched

        Returns:
            tuple: The rendered HTML (str) and a 404 status (int)
        """

        from flask import render_template

        suggestion = None
        if request.endpoint == "main.place_detail":
            try:
                suggestion = slugs.suggest_place(
                    db.get_db(), (request.view_args or {}).get("slug", ""))
            except Exception:
                app.logger.exception("The did-you-mean lookup failed")

        return render_template("main/404.html", suggestion=suggestion), 404



# ========================================================================
#   Create the App
# ========================================================================

app = create_app()



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    # Host 0.0.0.0 for phone access on the same wifi
    app.run(host="0.0.0.0", port=5057, debug=True)