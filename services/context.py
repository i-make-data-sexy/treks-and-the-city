# ========================================================================
#   About This File
# ========================================================================

"""
The template context helpers every page can reach: list membership,
Google Maps links, a filtered-screen URL builder, versioned static
URLs, the Manage-menu review banner, the login link, and today's
daily-review flag. Wired in with one register_context(app) call from
create_app().
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
from pathlib import Path

# Third party
from flask import Flask, url_for



# ========================================================================
#   Context Processors
# ========================================================================

def register_membership_helpers(app: Flask) -> None:
    """
    Gives templates the list-membership lookups the editor needs

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def membership_helpers() -> dict:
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


def register_maps_links(app: Flask) -> None:
    """
    Gives templates a helper that links to a real place, not a pin

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def maps_helper() -> dict:
        """
        Exposes the Maps link builders to the templates

        Args:
            None

        Returns:
            dict: The maps_link, directions_link, and place_detail_url callables for the templates
        """

        def maps_link(place: dict) -> str | None:
            """
            Builds the best available Google Maps URL for a place

            Args:
                place (dict): A place row

            Returns:
                str | None: A Google Maps URL, or None when there is nothing to link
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

        def directions_link(place: dict) -> str | None:
            """
            Builds a Google Maps directions URL from the active near point to a place

            Args:
                place (dict): A place row

            Returns:
                str | None: A maps/dir URL, driving/walking/transit left for Google's own picker, or None when the place has no coordinates. The origin is left blank (Google asks) when no near search is active.
            """

            from urllib.parse import quote

            from flask        import request
            from services.geo import parse_near

            if place.get("lat") is None or place.get("lng") is None:
                return None

            url = ("https://www.google.com/maps/dir/?api=1&destination="
                   + str(place["lat"]) + "," + str(place["lng"]))

            place_id = place.get("place_id")
            if place_id:
                url += "&destination_place_id=" + quote(place_id)

            near = parse_near(request.args.get("near"))
            if near:
                url += "&origin=" + str(near[0]) + "," + str(near[1])

            return url

        def place_detail_url(place: dict) -> str:
            """
            Builds a place's own page URL, carrying the active near point along

            Args:
                place (dict): A place row

            Returns:
                str: The main.place_detail URL, with the current near point appended so Directions still has an origin once there
            """

            from flask import request

            return url_for(
                "main.place_detail", slug=place["slug"],
                near=request.args.get("near") or None,
            )

        return {
            "maps_link":        maps_link,
            "directions_link":  directions_link,
            "place_detail_url": place_detail_url,
        }


def register_static_versioning(app: Flask) -> None:
    """
    Appends a file's modification time to its static URL

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def static_helper() -> dict:
        """
        Exposes a versioned static URL builder to the templates

        Args:
            None

        Returns:
            dict: A static_url callable for the templates
        """

        def static_url(filename: str) -> str:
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


def register_review_banner(app: Flask) -> None:
    """
    Makes every Manage-menu badge count available to every template

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def review_count() -> dict:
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
            from services.place_review    import review_count as count_reviews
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


def register_login_helper(app: Flask) -> None:
    """
    Gives templates a link back into the login screen

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def login_helper() -> dict:
        """
        Exposes a login_url callable that returns to wherever you were

        Args:
            None

        Returns:
            dict: A login_url callable for the templates
        """

        from services.auth import next_url_for_login

        def login_url() -> str:
            """
            Builds a login link carrying the current page as ?next=

            Args:
                None

            Returns:
                str: The URL for the login screen
            """

            return url_for("auth.login", next=next_url_for_login())

        return {"login_url": login_url}


def register_priority_queue(app: Flask) -> None:
    """
    Gives templates the signed-in account's own queue, and an is_queued() lookup for cards

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def priority_queue_helpers() -> dict:
        """
        Exposes queue_items, queue_count, calendar_connected, and an is_queued(place_id) callable

        Args:
            None

        Returns:
            dict: queue_items, queue_count, calendar_connected, is_queued -- all empty/false when logged out
        """

        from flask                   import g
        from services                import google_calendar
        from services.auth           import current_email, is_admin, is_logged_in, queue_email
        from services.db             import get_db
        from services.priority_queue import queue_for_user

        empty = {
            "queue_items":        [],
            "queue_count":        0,
            "calendar_connected": False,
            "is_queued":          lambda place_id: False,
            "queued_date":        lambda place_id: None,
        }

        if not is_logged_in():
            return empty

        try:
            # Computed once per request, since every card asks
            if "queue_items" not in g:
                g.queue_items   = queue_for_user(get_db(), queue_email())
                g.queued_ids    = {item["place_id"] for item in g.queue_items}
                g.queued_dates  = {item["place_id"]: item["planned_date"] for item in g.queue_items}

            # Planned-date sync is admin-only
            connected = is_admin() and google_calendar.is_connected(get_db(), current_email())

            return {
                "queue_items":        g.queue_items,
                "queue_count":        len(g.queue_items),
                "calendar_connected": connected,
                "is_queued":          lambda place_id: place_id in g.queued_ids,
                "queued_date":        lambda place_id: g.queued_dates.get(place_id),
            }
        except Exception:
            # A drawer is never worth breaking a page over
            return empty


def register_daily_review(app: Flask) -> None:
    """
    Makes the "has today's daily review modal already shown" flag available

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.context_processor
    def daily_review_flag() -> dict:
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
#   Template Global
# ========================================================================

def register_filter_url_helper(app: Flask) -> None:
    """
    Gives templates one helper for building a filtered search/map URL

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.template_global("filter_url")
    def filter_url(
        endpoint:   str,
        list_slugs: list | None = None,
        tag_slugs:  list | None = None,
        **query:    object,
    ) -> str:
        """
        Builds a URL for a filtered screen

        Args:
            endpoint (str): The Flask endpoint, e.g. "tagging.map_view"
            list_slugs (list | None): List slugs to filter by, or None/[] for none
            tag_slugs (list | None): Tag slugs to filter by, or None/[] for none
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



# ========================================================================
#   Registration
# ========================================================================

def register_context(app: Flask) -> None:
    """
    Attaches every template context helper and global to the app

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    register_membership_helpers(app)
    register_maps_links(app)
    register_static_versioning(app)
    register_review_banner(app)
    register_login_helper(app)
    register_priority_queue(app)
    register_daily_review(app)
    register_filter_url_helper(app)