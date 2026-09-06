"""
App factory and entry point for Treks and the City.

A Flask app that indexes your Google Maps saved lists and custom maps
locally, so you can search and filter them the way Google will not. It is
served as a progressive web app, which means it installs to a phone home
screen from the browser with no app store involved.
"""

from pathlib import Path

from flask import Flask, request, send_from_directory

from config import get_config
from services import chat_db, db, google_oauth


def create_app(config_class=None):
    """
    Builds and configures the Flask application.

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

    # Create the schema on boot so a fresh clone just runs
    with app.app_context():
        # Snapshot first, before anything below touches the file. Hours of
        # tagging live in this one database and it has no other copy;
        # data/backups keeps the last 20 states it was ever booted on.
        db.backup_database(app.config["DATABASE_PATH"])

        conn = db.connect_standalone(app.config["DATABASE_PATH"])
        db.init_schema(conn)

        # The chat usage ledger is its own database (see
        # services/chat_db.py for why), so it gets its own schema call
        # rather than piggybacking on the one above.
        chat_conn = chat_db.connect_standalone(chat_db.resolve_chat_db_path(app.config))
        chat_db.init_schema(chat_conn)
        chat_conn.close()

        # Keep the tag vocabulary in step with taxonomy.json on every boot,
        # so editing that file is all it takes to change the taxonomy
        from pathlib import Path
        from services import tags as tag_service

        taxonomy = Path(app.root_path) / "taxonomy.json"
        if taxonomy.exists():
            tag_service.seed_tags(conn, taxonomy)

        # Reapply saved list choices to anything not yet decided, so a
        # rebuilt database comes back with your selection intact
        from services import lists as list_service
        list_service.restore_selections(conn)

        conn.close()

    from blueprints.auth.routes import auth_bp
    from blueprints.chat.routes import chat_bp
    from blueprints.main.quick_add import quick_add_bp
    from blueprints.main.routes import main_bp
    from blueprints.main.tagging import tagging_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(tagging_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(quick_add_bp)

    register_pwa_routes(app)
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

    return app


def register_number_filters(app):
    """
    Registers the template filter that adds thousands separators to a
    whole-number count.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.template_filter("commas")
    def commas(value):
        """
        Formats a count with a comma every three digits -- 49290 ->
        "49,290". Below 1,000 this is a no-op ("142" stays "142"), so
        it's safe to reach for on every count in the app rather than
        only the ones a page happens to expect will cross the line.

        Args:
            value (int): The count to format, or None

        Returns:
            str: The count with thousands separators, "0" for None
        """
        return "{:,}".format(value or 0)

    @app.template_filter("relative_time")
    def relative_time(value):
        """
        Turns a stored timestamp into "2 hours ago".

        Every timestamp in the database is written by SQLite's
        datetime('now'), which is UTC, and this compares it against UTC
        now -- so the answer is a duration and stays right regardless of
        which timezone the person reading it is in.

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
            # Never worth breaking a page over a timestamp that isn't one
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
            # Past a month, the actual date says more than a count of weeks
            return then.strftime("%b %-d, %Y")

        return f"{count} {unit}{'' if count == 1 else 's'} ago"


def register_google_details_filter(app):
    """
    Gives templates a filter that turns a place row's Google columns into
    the display-ready blocks the shared _google_details.html partial
    renders.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    from services.google_details import display_fields

    app.template_filter("google_details")(display_fields)


def register_text_filters(app):
    """
    Registers the template filter that turns URLs in your notes into links.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    import re

    from markupsafe import Markup, escape

    # Stop before trailing punctuation, since a note usually reads
    # "Reel: https://example.com/x. Press R in the elevator." and the full
    # stop belongs to the sentence rather than to the link
    url_pattern = r"https?://[^\s<>\"']+"

    # A credited Instagrammer's handle ("Instagrammer @handle"), linked to
    # their profile. Instagram usernames are letters, digits, periods, and
    # underscores, so an @ followed by that alone is unambiguous -- nothing
    # else in ordinary note text takes that shape.
    mention_pattern = r"@[A-Za-z0-9_.]{1,30}"

    combined_pattern = re.compile(f"({url_pattern})|({mention_pattern})")

    @app.template_filter("linkify")
    def linkify(value):
        """
        Escapes text and turns any URL or @handle in it into a clickable
        link -- a URL to itself, an @handle to its Instagram profile.

        Splitting on the matches and escaping each part separately avoids
        double-escaping the href, which is what breaks a link carrying a
        query string.

        Args:
            value (str): The raw note text

        Returns:
            Markup: Safe HTML with links in place
        """
        if not value:
            return Markup("")

        out = []
        cursor = 0

        for match in combined_pattern.finditer(value):
            out.append(str(escape(value[cursor:match.start()])))

            if match.group(1):
                # Stop before trailing punctuation, same reason as the note
                # above -- "Reel: https://example.com/x. Press R..."
                url = match.group(1).rstrip(".,;:!?)")

                # Show a readable stub rather than a 90 character URL. A
                # short link keeps its whole path; a long one shows just
                # its domain, since a label chopped mid-path with an
                # ellipsis reads as a rendering bug rather than a choice.
                # The href always carries the full URL either way.
                label = url.split("://", 1)[-1]
                if len(label) > 42:
                    label = label.split("/", 1)[0].removeprefix("www.")

                out.append(
                    '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                    % (escape(url), escape(label))
                )
                cursor = match.start() + len(url)
            else:
                # A trailing period after a mention is ordinarily sentence
                # punctuation, not part of the handle -- "...for sledding.
                # @handle." reads as one credit at the end of a sentence.
                handle = match.group(2).rstrip(".,;:!?")
                profile_url = "https://www.instagram.com/%s/" % handle[1:]

                out.append(
                    '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                    % (escape(profile_url), escape(handle))
                )
                cursor = match.start() + len(handle)

        out.append(str(escape(value[cursor:])))
        return Markup("".join(out))

    from services.media_labels import media_label
    app.template_filter("media_label")(media_label)

    from services.importers import all_media_from_note
    app.template_filter("media_sources")(all_media_from_note)

    @app.template_filter("short_address")
    def short_address(value):
        """
        Drops the trailing country from a display address.

        Every place here is stateside, so the ", USA" Google appends to
        each formatted address says nothing and just pads every card.
        Display-only on purpose: the stored address stays exactly as
        Google returned it (and address form fields render the stored
        value, not this), so nothing round-trips a truncated string
        back into the database.

        Args:
            value (str): A formatted address, or None

        Returns:
            str: The address without its trailing ", USA" /
                ", United States", or the value untouched when empty
        """
        if not value:
            return value
        return re.sub(r",\s*(?:USA|United States)\s*$", "", value.strip())


def register_membership_helpers(app):
    """
    Gives templates the list-membership lookups the editor needs.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def membership_helpers():
        """
        Exposes the per-place list lookups to the templates.

        Returns:
            dict: place_lists and addable_lists callables
        """
        from services import membership
        from services.db import get_db

        return {
            "place_lists": lambda pid: membership.lists_for_place(get_db(), pid),
            "addable_lists": lambda pid: membership.addable_lists(get_db(), pid),
        }


def register_maps_links(app):
    """
    Gives templates a helper that links to a real place, not a pin.

    A link built from coordinates opens Google Maps on a bare dropped pin
    titled with the latitude and longitude, which tells you nothing. A
    link carrying an identifier opens the place itself, with its name,
    hours, photos, and your own saved note attached.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def maps_helper():
        """
        Exposes the Maps link builder to the templates.

        Returns:
            dict: A maps_link callable for the templates
        """

        def maps_link(place):
            """
            Builds the best available Google Maps URL for a place.

            A hand-typed override always wins, for the rare place where
            none of the automatic options actually open the right thing
            (see tagging.edit_map_link). Short of that, the place id wins
            when there is one. It opens the real listing, with its name,
            hours, photos, and reviews attached, and does not depend on
            the exact link Google happened to hand back at export time
            the way the saved link does. That link format (the old
            data=!4m2!3m1!1s... shape Takeout exports) sometimes fails to
            resolve to anything at all and opens Maps on a generic
            dropped pin instead, offering nothing but "Add a label". The
            legacy cid comes next, since it names the same listing in a
            form Maps still resolves. The saved link is the fallback for
            a place carrying neither (Google never matched one), and a
            bare coordinate pin is the last resort, since that is a
            dropped pin too.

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

            # Every identifier we hold builds a short link, so the raw
            # pasted URL is a last resort rather than the ordinary case.
            # A place link copied from the address bar can run to 600
            # characters of viewport, zoom and session junk, and the
            # viewport in it points at wherever the map happened to be
            # rather than at the place -- ?cid= names the listing itself
            # in about 50. This alone moves 132 of the 153 places that
            # were falling back to the raw paste onto a built link.
            cid = place.get("cid")
            if cid:
                return "https://www.google.com/maps?cid=" + str(cid)

            saved = place.get("maps_url")
            if saved:
                return saved

            if place.get("lat") is not None:
                # Last resort. This is the bare pin, so only when there is
                # genuinely no identifier to use.
                return ("https://www.google.com/maps/search/?api=1&query="
                        + str(place["lat"]) + "," + str(place["lng"]))

            return None

        return {"maps_link": maps_link}


def register_filter_url_helper(app):
    """
    Gives templates one helper for building a filtered search/map URL.

    Filters ride as ordinary query parameters (?list=a&list=b&tag=c),
    lowercased, since filtered views are dynamic screens rather than
    permanent addresses. Only a place's own listing page (/place/<slug>/)
    is a permalink; everything else is a query you can rebuild.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    from flask import url_for

    @app.template_global("filter_url")
    def filter_url(endpoint, list_slugs=None, tag_slugs=None, **query):
        """
        Builds a URL for a filtered screen.

        Args:
            endpoint (str): The Flask endpoint, e.g. "tagging.map_view"
            list_slugs (list): List slugs to filter by, or None/[] for none
            tag_slugs (list): Tag slugs to filter by, or None/[] for none
            **query: Everything else, passed straight through as query
                parameters (a None value is dropped, same as url_for)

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
    Appends a file's modification time to its static URL.

    Without this, a browser or the service worker can hold an old
    stylesheet or script indefinitely, which presents as a feature simply
    not working rather than as a caching problem.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    from flask import url_for

    @app.context_processor
    def static_helper():
        """
        Exposes a versioned static URL builder to the templates.

        Returns:
            dict: A static_url callable for the templates
        """

        def static_url(filename):
            """
            Builds a static URL carrying the file's modification time.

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
    Makes every Manage-menu badge count available to every template.

    Kept as a context processor so a banner or badge can appear wherever
    you happen to be, rather than only on a screen you might not visit.
    Every value here is a cheap COUNT(*)-shaped query, safe to run on
    every single request.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def review_count():
        """
        Counts every Manage-menu bucket for its nav badge.

        Returns:
            dict: One *_count value per badge for the templates
        """
        from services.db import get_db

        try:
            # One function answers both the badge and the page, so they
            # cannot drift apart the way two hand-written queries did
            from services.closures import closed_count
            from services.mapview import no_pin_count
            from services.quick_saves import pending_count
            from services.resolver import review_count as count_reviews
            from services.tags import needs_tag_review_count

            conn = get_db()

            return {"review_count": count_reviews(conn),
                    "closed_count": closed_count(conn),
                    "quick_save_count": pending_count(conn),
                    "tag_review_count": needs_tag_review_count(conn),
                    "no_pin_count": no_pin_count(conn)}
        except Exception:
            # A banner is never worth breaking a page over
            return {"review_count": 0, "closed_count": 0, "quick_save_count": 0,
                    "tag_review_count": 0, "no_pin_count": 0}


def register_login_helper(app):
    """
    Gives templates a link back into the login screen.

    Every other way into /login/ -- the Manage menu, the Chat nav pill,
    the floating Chat button -- is itself hidden behind
    session.get('role'), so a logged-out visit has nothing to click
    through to reach it otherwise. See the footer comment in base.html
    for why that is a real dead end on the installed PWA, not just a
    desktop inconvenience.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def login_helper():
        """
        Exposes a login_url callable that returns to wherever you were.

        Returns:
            dict: A login_url callable for the templates
        """
        from flask import url_for

        from services.auth import next_url_for_login

        def login_url():
            """
            Builds a login link carrying the current page as ?next=.

            Returns:
                str: The URL for the login screen
            """
            return url_for("auth.login", next=next_url_for_login())

        return {"login_url": login_url}


def register_daily_review(app):
    """
    Makes today's "has the daily review modal already shown" flag
    available to every template.

    Cheap by design (see daily_review.should_show_today()'s own
    docstring) -- the actual undone-tasks list is not computed here at
    all, only whether it is worth asking for. The modal shell in
    base.html reads this flag and, only when it is true, fetches
    /api/daily-review/ once to build the list and mark today as shown,
    so it runs at most once a day, not once per request the way this
    flag does.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def daily_review_flag():
        """
        Checks whether today's modal still needs to show.

        Returns:
            dict: A show_daily_review value for the templates
        """
        from services.daily_review import should_show_today
        from services.db import get_db

        try:
            return {"show_daily_review": should_show_today(get_db())}
        except Exception:
            # Same call as the review banner above -- deciding whether
            # to show a modal is never worth breaking a page over
            return {"show_daily_review": False}


# ========================================================================
#   Progressive web app plumbing
# ========================================================================

def register_pwa_routes(app):
    """
    Serves the two files that turn a normal web app into an installable one.

    A service worker may only control pages at or below its own URL path,
    so it has to be served from the site root rather than from /static/.
    The manifest is what makes the browser offer "Add to Home Screen" and
    what makes the installed app open without browser chrome.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.route("/sw.js")
    def service_worker():
        """
        Serves the service worker from the root so its scope covers the app.

        Returns:
            Response: The service worker JavaScript file
        """
        response = send_from_directory(app.static_folder, "js/sw.js")
        response.headers["Content-Type"] = "application/javascript"

        # request.script_root is "" locally and the app's own path prefix
        # (e.g. /tools/treks-and-the-city) on staging/prod, where this
        # domain also serves other apps. Scoping the header to just this
        # app's own prefix, rather than the whole domain, is what app.js
        # actually registers with anyway (see APP_PREFIX there).
        response.headers["Service-Worker-Allowed"] = request.script_root + "/"

        # The worker itself must never be cached, or updates never land
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.route("/manifest.webmanifest")
    def manifest():
        """
        Serves the web app manifest that drives home screen installation.

        Returns:
            Response: The manifest JSON file
        """
        response = send_from_directory(app.static_folder, "manifest.webmanifest")
        response.headers["Content-Type"] = "application/manifest+json"
        return response


app = create_app()


if __name__ == "__main__":
    # Host 0.0.0.0 so you can open it from your phone on the same wifi
    app.run(host="0.0.0.0", port=5057, debug=True)
