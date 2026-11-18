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
from flask               import Flask, Response, request, send_from_directory
from werkzeug.exceptions import InternalServerError, NotFound

# Local
from services           import chat_db, db, google_oauth, slugs
from services.config    import get_config
from services.context   import register_context
from services.filters   import register_filters
from services.seo       import register_seo_helpers
from services.security  import register_security



# ========================================================================
#   App Setup
# ========================================================================

def create_app(config_class: type | None = None) -> Flask:
    """
    Builds and configures the Flask application

    Args:
        config_class (type | None): Config class to use, or None to pick from env

    Returns:
        Flask: The configured application instance
    """

    app = Flask(__name__, template_folder="templates")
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

        from services import priority_queue
        priority_queue.merge_shared_queues(conn, app.config.get("SHARED_QUEUE_EMAILS", []))

        chat_conn = chat_db.connect_standalone(chat_db.resolve_chat_db_path(app.config))
        chat_db.init_schema(chat_conn)
        chat_conn.close()

        from services import tags as tag_service

        seed_taxonomy = Path(app.root_path) / "data" / "taxonomy.json"
        taxonomy      = tag_service.ensure_taxonomy_file(conn, seed_taxonomy)
        if taxonomy.exists():
            tag_service.seed_tags(conn, taxonomy)

        from services import lists as list_service
        list_service.restore_selections(conn)

        conn.close()

    from blueprints.auth.routes      import auth_bp
    from blueprints.chat.routes      import chat_bp
    from blueprints.main.queue_routes import queue_bp
    from blueprints.main.quick_add   import quick_add_bp
    from blueprints.main.routes      import main_bp
    from blueprints.main.tagging     import tagging_bp

    # Registers the tagging routes
    from blueprints.main import (list_routes, map_routes, place_edit_routes,
                                 review_routes, tag_routes, walk_routes)

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(tagging_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(quick_add_bp)
    app.register_blueprint(queue_bp)

    register_pwa_routes(app)
    register_no_cache_pages(app)
    register_error_pages(app)
    register_filters(app)
    register_context(app)
    register_seo_helpers(app)

    return app



# ========================================================================
#   Progressive Web App Plumbing
# ========================================================================

def register_pwa_routes(app: Flask) -> None:
    """
    Serves the two files that turn a normal web app into an installable one

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.route("/sw.js")
    def service_worker() -> Response:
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
    def manifest() -> Response:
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

def register_no_cache_pages(app: Flask) -> None:
    """
    Stops the browser from reusing an old page for one it saved a note on

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.after_request
    def add_no_cache_header(response: Response) -> Response:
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

def register_error_pages(app: Flask) -> None:
    """
    Serves a real, branded 404 and 500 for anything that fails

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.errorhandler(404)
    def not_found(_error: NotFound) -> tuple:
        """
        Renders the branded not-found page, status 404

        Args:
            _error (NotFound): Unused; the message is the same regardless of which URL was unmatched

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

    @app.errorhandler(500)
    def server_error(_error: InternalServerError) -> tuple:
        """
        Logs an unhandled exception and renders a branded page with no detail

        Flask wraps a non-HTTPException crash as an InternalServerError before it reaches here

        Args:
            _error (InternalServerError): Unused; the page is the same regardless of what crashed

        Returns:
            tuple: The rendered HTML (str) and a 500 status (int)
        """

        from flask import render_template

        app.logger.exception("Unhandled exception")
        return render_template("main/500.html"), 500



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