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
from services import chat_db, db, google_oauth, slugs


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
        # rather than piggybacking on the one above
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


def register_number_filters(app):
    """
    Registers the template filter that adds thousands separators to counts

    The filter works on any whole-number count.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.template_filter("commas")
    def commas(value):
        """
        Formats a count with a comma every three digits, so 49290 becomes 49,290

        Below 1,000 this is a no-op ("142" stays "142"), so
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
        Turns a stored timestamp into "2 hours ago"

        Every timestamp in the database is written by SQLite's
        datetime('now'), which is UTC, and this compares it against UTC
        now, so the answer is a duration and stays right regardless of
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
    Gives templates a filter that turns a place row's Google columns into blocks

    The blocks are display-ready for the shared _google_details.html
    partial to render.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    from services.google_details import display_fields

    app.template_filter("google_details")(display_fields)


def register_seo_helpers(app):
    """
    Gives templates the pieces a page needs to describe itself to a crawler

    The pieces serve a search engine or a link-sharing preview: a
    canonical URL builder and a default social-share image.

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
            dict: The two callables, plus the site name and the
                fallback description every page can fall back to
        """
        from flask import url_for

        from services.seo import DEFAULT_DESCRIPTION

        def canonical_url(**query):
            """
            Builds the canonical absolute URL for the current request

            Defaults to the current endpoint and its own path
            parameters with NO query string at all, which is the right choice
            for a standalone permalink like /listing/<slug>/ and a
            harmless one for the login-gated screens nobody indexes
            anyway. The filtered search screen (main.index) overrides
            this by calling canonical_url(list=..., tag=...) itself
            (see map.html), since which lists and tags are selected is
            real content worth its own canonical address, but a
            page number, a map viewport, or a "near me" coordinate is
            not, and dropping those here is what keeps one search
            result from fracturing into thousands of near-duplicate
            canonical URLs. https always, regardless of what scheme
            the request actually arrived on: nginx terminates TLS in
            front of every environment this app runs in (see
            DEPLOY.md), and the app itself has no way to see that
            without also wiring in ProxyFix, so this hardcodes the one
            scheme the site is actually ever served on. debug mode
            (the local dev server, which has no TLS at all) is the one
            exception.

            Args:
                **query: Query params to add, e.g. list=[...], tag=[...].
                    A falsy value (None, "", []) is dropped rather than
                    rendered as an empty param.

            Returns:
                str: The absolute canonical URL
            """
            scheme = "http" if app.debug else "https"

            # A request that matched no route has no endpoint, so there is
            # no route to rebuild a URL from, and url_for() raises on None.
            # That is exactly the case for an unmatched URL's 404 page, which
            # names no address of its own, so the site root is the fallback
            if not request.endpoint:
                return url_for("main.index", _external=True, _scheme=scheme)
            view_args = dict(request.view_args or {})
            clean_query = {k: v for k, v in query.items() if v}
            return url_for(request.endpoint, _external=True, _scheme=scheme,
                            **view_args, **clean_query)

        def og_image_url():
            """
            Returns the image a link-sharing preview falls back to

            No place in the library carries its own photo (Google's
            Place Photos API is a paid, per-request cost this app has
            not taken on), so every share preview uses the same
            purpose-built banner rather than shipping no image at all,
            which most chat apps and social platforms render as a
            broken box. 1200x630 (see og_image_width/og_image_height
            in this same context, used for the matching og:image:width
            / og:image:height meta tags) is the standard "large image"
            size every major platform (iMessage, Slack, LinkedIn,
            Facebook) renders full-width rather than as a small square
            thumbnail.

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

            A callable, not a plain dict, for the same reason
            canonical_url() is one: it needs url_for(), which only
            resolves inside a request. Built from main.index's own
            canonical (query-free) URL rather than whatever the current
            request's URL happens to be, so it reads the same
            regardless of which filtered view actually triggered the
            render.

            Args:
                None

            Returns:
                dict: A JSON-LD document, ready for |tojson
            """
            from services.seo import website_structured_data

            scheme = "http" if app.debug else "https"
            home_url = url_for("main.index", _external=True, _scheme=scheme)
            return website_structured_data(home_url)

        return {
            "canonical_url": canonical_url,
            "og_image_url": og_image_url,
            "og_image_width": 1200,
            "og_image_height": 630,
            # LinkedIn's own crawler docs list this alongside width/height
            # as what it looks for to identify and cache the image
            # correctly. A constant, not derived from the filename, for
            # the same reason width/height are constants above: there is
            # only the one shared fallback image, and it is always a PNG.
            "og_image_type": "image/png",
            "website_json_ld": website_json_ld,
            "site_name": "Treks and the City",
            "default_meta_description": DEFAULT_DESCRIPTION,
        }


def register_error_pages(app):
    """
    Serves a real, branded 404 for anything unmatched

    That includes a listing whose slug no longer resolves.

    place_detail() used to redirect a stale or removed slug straight to
    the home screen, which is a "soft 404": the browser gets a normal
    200 for a URL that is genuinely gone, and search engines are
    explicit that this reads as broken rather than helpful. It indexes
    the redirect target under the dead URL's authority, and never
    learning the original URL should drop out of the index at all. A
    real 404 status with a page that still offers a way back (the
    search link below) gives a visitor the same way forward without
    that problem.

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.errorhandler(404)
    def not_found(_error):
        """
        Renders the branded not-found page, status 404

        A stale listing link also gets the place it most likely meant, when
        one is clear enough to offer.

        Args:
            _error (werkzeug.exceptions.NotFound): Unused; the message
                is the same regardless of which URL was unmatched

        Returns:
            tuple: The rendered HTML (str) and a 404 status (int)
        """
        from flask import render_template

        # A stale or mistyped listing slug can be matched to the place it
        # most likely meant. The lookup must never turn a 404 into a 500, so
        # any failure just means no suggestion is offered
        suggestion = None
        if request.endpoint == "main.place_detail":
            try:
                suggestion = slugs.suggest_place(
                    db.get_db(), (request.view_args or {}).get("slug", ""))
            except Exception:
                app.logger.exception("The did-you-mean lookup failed")

        return render_template("main/404.html", suggestion=suggestion), 404


def register_text_filters(app):
    """
    Registers the template filter that turns URLs in your notes into links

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
    # underscores, so an @ followed by that alone is unambiguous, since
    # nothing else in ordinary note text takes that shape.
    mention_pattern = r"@[A-Za-z0-9_.]{1,30}"

    # Markdown-style [label](url), the one the note editor's Ctrl/Cmd-K
    # shortcut writes (see the "Link shortcut" section of app.js). Checked
    # first in the alternation below so the URL inside the parens is
    # consumed as part of the link rather than separately matched by
    # url_pattern a moment later. The label stops at the first ']' and the
    # url at the first ')', which is the same boundary every other
    # Markdown renderer draws; a label or url that itself needs a literal
    # bracket or paren isn't supported.
    markdown_link_pattern = r"\[([^\[\]]{1,300})\]\((https?://[^\s()<>\"']+)\)"

    combined_pattern = re.compile(
        f"{markdown_link_pattern}|({url_pattern})|({mention_pattern})"
    )

    @app.template_filter("linkify")
    def linkify(value):
        """
        Escapes text and turns any URL, [label](url), or @handle into a link

        A bare URL links to itself, a Ctrl/Cmd-K-written [label](url) links
        its chosen label, and an @handle links to its Instagram profile.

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

            if match.group(1) is not None:
                # [label](url): the label is exactly what was typed or
                # selected when the link was made, so unlike a bare URL
                # there's no stub-label truncation to apply here. The url
                # is already bounded by the closing paren, so there's no
                # trailing sentence punctuation to strip off it either.
                label = match.group(1)
                url = match.group(2)

                out.append(
                    '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                    % (escape(url), escape(label))
                )
                cursor = match.end()
            elif match.group(3):
                # Stop before trailing punctuation, same reason as the note
                # above ("Reel: https://example.com/x. Press R...")
                url = match.group(3).rstrip(".,;:!?)")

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
                # punctuation, not part of the handle ("...for sledding.
                # @handle." reads as one credit at the end of a sentence).
                handle = match.group(4).rstrip(".,;:!?")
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

    # Lives in services/seo.py now, so the meta-description builders
    # there can call the exact same function this filter uses (see
    # its own docstring)
    from services.seo import short_address
    app.template_filter("short_address")(short_address)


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
        from services import membership
        from services.db import get_db

        return {
            "place_lists": lambda pid: membership.lists_for_place(get_db(), pid),
            "addable_lists": lambda pid: membership.addable_lists(get_db(), pid),
        }


def register_maps_links(app):
    """
    Gives templates a helper that links to a real place, not a pin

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
        Exposes the Maps link builder to the templates

        Args:
            None

        Returns:
            dict: A maps_link callable for the templates
        """

        def maps_link(place):
            """
            Builds the best available Google Maps URL for a place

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
            # rather than at the place, while ?cid= names the listing itself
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
    Gives templates one helper for building a filtered search/map URL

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
        Builds a URL for a filtered screen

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
    Appends a file's modification time to its static URL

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
        Counts every Manage-menu bucket for its nav badge

        Args:
            None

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
    Gives templates a link back into the login screen

    Every other way into /login/ (the Manage menu, the Chat nav pill,
    the floating Chat button) is itself hidden behind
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

    The flag reaches every template.

    Cheap by design (see daily_review.should_show_today()'s own
    docstring). The actual undone-tasks list is not computed here at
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
        Checks whether today's modal still needs to show

        Args:
            None

        Returns:
            dict: A show_daily_review value for the templates
        """
        from services.daily_review import should_show_today
        from services.db import get_db

        try:
            return {"show_daily_review": should_show_today(get_db())}
        except Exception:
            # Same call as the review banner above. Deciding whether
            # to show a modal is never worth breaking a page over
            return {"show_daily_review": False}


# ========================================================================
#   Progressive web app plumbing
# ========================================================================

def register_pwa_routes(app):
    """
    Serves the two files that turn a normal web app into an installable one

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
        Serves the service worker from the root so its scope covers the app

        Args:
            None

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
        Serves the web app manifest that drives home screen installation

        Args:
            None

        Returns:
            Response: The manifest JSON file
        """
        response = send_from_directory(app.static_folder, "manifest.webmanifest")
        response.headers["Content-Type"] = "application/manifest+json"
        return response


def register_no_cache_pages(app):
    """
    Stops the browser from reusing an old page for one it saved a note on

    Every page here is rendered fresh per request from live database state
    (a place's note, tags, or list membership), and Flask sends no
    Cache-Control of its own to say so. Without one, a browser is free to
    answer a later request for that same URL out of its own HTTP cache
    instead of asking the server again, using nothing more than its usual
    heuristics, with no error and no offline indicator to show it happened.
    That is how editing a note from a phone, then opening the place's own
    page on that SAME phone, could still show the note from before the
    edit: the second load was answered from the phone's cache rather than
    reaching this app at all. sw.js's networkFirst has its own matching
    fix for the service-worker path; this is the one that also covers a
    browser tab with no service worker installed.

    Static assets are versioned by static_url() instead (see
    register_static_versioning) and need to stay cacheable for that to
    pay off, so this only touches responses that were not served from
    Flask's /static/ route.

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


app = create_app()


if __name__ == "__main__":
    # Host 0.0.0.0 so you can open it from your phone on the same wifi
    app.run(host="0.0.0.0", port=5057, debug=True)
