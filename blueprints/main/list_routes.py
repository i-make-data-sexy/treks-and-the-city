# ========================================================================
#   About This File
# ========================================================================

"""
The list picker, a list's own page, and editing a list.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import redirect, render_template, request, Response, url_for

# Local
from blueprints.main.tagging import tagging_bp
from services                import lists
from services.db             import get_db



# ========================================================================
#   A List's Places on a Map
# ========================================================================

def _old_list_detail(list_id: int) -> str | Response:
    """
    Shows one list on a map, with its places underneath

    Args:
        list_id (int): The list row id

    Returns:
        str | Response: Rendered HTML, or a redirect when the list is gone
    """

    conn = get_db()

    row = conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
    if not row:
        return redirect(url_for("tagging.list_picker"))

    places = [
        dict(entry) for entry in conn.execute(
            """
            SELECT p.*,
                   (SELECT GROUP_CONCAT(t.name, ', ')
                      FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                     WHERE pt.place_id = p.id
                     ORDER BY t.sort_order) AS tag_names
              FROM places p
              JOIN place_lists pl ON pl.place_id = p.id
             WHERE pl.list_id = ?
             ORDER BY p.name COLLATE NOCASE
            """,
            (list_id,),
        )
    ]

    def is_trusted(place: dict) -> bool:
        """
        Reports whether a place has a trustworthy pin for the map

        Args:
            place (dict): A place row with lat, review_status, and match_score

        Returns:
            bool: True when it has coordinates and is accepted or scores at least 0.6
        """

        return (place["lat"] is not None
                and (place["review_status"] == "accepted"
                     or (place["match_score"] or 0) >= 0.6))

    mapped   = [p for p in places if is_trusted(p)]
    unmapped = [p for p in places if not is_trusted(p)]

    # Build the map markers
    markers = [
        {
            "name":    p["name"],
            "lat":     p["lat"],
            "lng":     p["lng"],
            "note":    (p["note"] or "")[:180],
            "address": p["address"] or "",
            "tags":    p["tag_names"] or "",
            "media":   p["media_url"] or "",
            "maps":    p["maps_url"] or "",
            "score":   p["match_score"],
        }
        for p in mapped
    ]

    return render_template(
        "main/list-detail.html",
        list_row = dict(row),
        places   = places,
        mapped   = mapped,
        unmapped = unmapped,
        markers  = markers,
    )



# ========================================================================
#   List Routes
# ========================================================================

@tagging_bp.route("/lists/", methods=["GET", "POST"])
def list_picker() -> str | Response:
    """
    Shows the screen for choosing which lists the app pays attention to

    Args:
        None

    Returns:
        str | Response: Rendered HTML, or a redirect after saving
    """

    conn = get_db()

    if request.method == "POST":
        included = {int(v) for v in request.form.getlist("include") if v.isdigit()}
        lists.save_picks(conn, included)
        return redirect(url_for("tagging.dashboard"))

    buckets = lists.picker_buckets(conn)

    starting = [entry for bucket in buckets for entry in bucket["lists"]
                if entry["included"]]

    # Dedupe places across ticked lists
    start_places = set()
    for entry in starting:
        start_places.update(i for i in entry["place_ids"].split(",") if i)

    return render_template(
        "main/lists.html",
        buckets      = buckets,
        stats        = lists.inclusion_stats(conn),
        start_lists  = len(starting),
        start_places = len(start_places),
    )


@tagging_bp.route("/lists/<slug>/")
def list_detail(slug: str) -> Response:
    """
    Redirects one list into the map view, pre-filtered to it

    Args:
        slug (str): The list's keyword URL

    Returns:
        Response: Redirect into the map view filtered to this list
    """

    conn = get_db()

    row = conn.execute("SELECT slug FROM lists WHERE slug = ?", (slug,)).fetchone()
    if not row:
        return redirect(url_for("tagging.list_picker"))

    return redirect(url_for("main.index", **{"list": row["slug"]}))


@tagging_bp.route("/lists/<slug>/edit/", methods=["GET", "POST"])
def edit_list(slug: str) -> str | Response:
    """
    Renames a list and edits its blurb

    Args:
        slug (str): The list's keyword URL

    Returns:
        str | Response: Rendered HTML, or a redirect after saving
    """

    conn = get_db()

    row = conn.execute("SELECT * FROM lists WHERE slug = ?", (slug,)).fetchone()

    if not row:
        return redirect(url_for("tagging.list_picker"))

    list_id = row["id"]
    error   = None

    if request.method == "POST":
        result = lists.rename_list(
            conn, list_id,
            request.form.get("name"),
            (request.form.get("description") or "").strip() or None,
        )
        error = result.get("error")

        if not error:
            return redirect(url_for("tagging.list_picker",
                                    renamed=result["now"]))

    place_count = conn.execute(
        "SELECT COUNT(*) FROM place_lists WHERE list_id = ?", (list_id,)
    ).fetchone()[0]

    return render_template("main/edit-list.html", list_row=dict(row),
                           place_count=place_count, error=error)