# ========================================================================
#   About This File
# ========================================================================

"""
Routes for Quick Add. Paste a Google Maps link and see the real place
(its name, rating, review count, and address) right away, then file it
under a list with a note and a tag or two, all on the one screen. See
services/quick_saves.py for why this is still a separate step from
capture()'s immediate share-sheet write.

Gated behind a login, but open to BOTH roles, unlike tagging_bp.
Pasting a Google Maps link and filing it with a list and a note is
exactly the kind of contribution the chat role exists for, so a
chat-role account reaches this screen the same way it reaches Chat.
The rest of Manage stays admin-only, and so does the tag-suggestion
step within this screen itself (see quick_add()'s show_tag_suggestions
below).
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Third party
from flask import (Blueprint, current_app, jsonify, redirect, render_template,
                   request, Response, url_for)

# Local
from services      import importers, notes, place_picker, priority_queue, quick_saves, search, suggest, tags
from services.auth import is_admin, is_logged_in, next_url_for_login, queue_email
from services.db   import get_db



# ========================================================================
#   Global Variables
# ========================================================================

quick_add_bp = Blueprint("quick_add", __name__)



# ========================================================================
#   Request Hooks
# ========================================================================

@quick_add_bp.before_request
def _require_login() -> Response:
    """
    Locks every route on this blueprint behind a login

    Args:
        None

    Returns:
        Response: A redirect when logged out, otherwise None
    """

    if is_logged_in():
        return None

    return redirect(url_for("auth.login", next=next_url_for_login()))



# ========================================================================
#   Confirmation Messages
# ========================================================================

def _added_notice_parts(conn: sqlite3.Connection, place_id: int) -> dict:
    """
    Builds the pieces of the "here's what got added" confirmation, so the template can link the place name to its library page

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row just written

    Returns:
        dict: {"name", "slug", "tail"} where name and slug are None when the place could not be re-read, so the template falls back to tail alone with no link
    """

    place = conn.execute(
        "SELECT name, slug, rating, rating_count, primary_type_label"
        " FROM places WHERE id = ?", (place_id,),
    ).fetchone()

    if not place:
        return {"name": None, "slug": None, "tail": "Added to your library."}

    facts = []
    if place["rating"] is not None:
        stars = "★%.1f" % place["rating"]
        if place["rating_count"]:
            noun = "review" if place["rating_count"] == 1 else "reviews"
            stars += " (%s %s)" % (format(place["rating_count"], ","), noun)
        facts.append(stars)
    if place["primary_type_label"]:
        facts.append(place["primary_type_label"])

    tail = (" -- " + " · ".join(facts) if facts else "") + " to your library."
    return {"name": place["name"], "slug": place["slug"], "tail": tail}



# ========================================================================
#   Picked Places
# ========================================================================

def _log_picks(conn: sqlite3.Connection, picks: list) -> Response:
    """
    Logs the places checked in a name search and returns to the Waiting list

    Args:
        conn (sqlite3.Connection): Open database connection
        picks (list): Google place ids from place_picker.clean_picks()

    Returns:
        Response: Redirect back to Quick Add, highlighting the new saves
    """

    result = place_picker.log_picks(
        conn, picks, list_hint=None, note=None,
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    logged = len(result["save_ids"])
    if not logged:
        return redirect(url_for(
            "quick_add.quick_add",
            add_error="Google could not look that place up just now. Try again in a minute.",
        ))

    notice = "Looked up %d place%s below." % (logged, "" if logged == 1 else "s")
    if result["failed"]:
        notice += (" %d more could not be looked up, so search again for it."
                   % result["failed"])

    return redirect(url_for(
        "quick_add.quick_add", add_notice=notice,
        added=",".join(str(save_id) for save_id in result["save_ids"]),
    ))



# ========================================================================
#   Routes
# ========================================================================

@quick_add_bp.route("/manage/quick-add/", methods=["GET", "POST"])
def quick_add() -> str | Response:
    """
    Shows the Quick Add screen and logs a new save when the capture form is posted

    Args:
        None

    Returns:
        str | Response: Rendered HTML, or a redirect after logging a save
    """

    conn = get_db()

    if request.method == "POST":
        picks = place_picker.clean_picks(request.form.getlist("pick"))
        if picks:
            return _log_picks(conn, picks)

        maps_url = (request.form.get("maps_url") or "").strip()
        if maps_url and not importers.URL_RE.search(maps_url):
            return redirect(url_for(
                "quick_add.quick_add",
                add_error="Search for that name, then check the place you mean.",
            ))

        save_id  = None
        if maps_url:
            preview = quick_saves.fetch_preview(
                maps_url, current_app.config.get("GOOGLE_MAPS_API_KEY")
            )
            save_id = quick_saves.log_save(conn, maps_url, preview=preview)
        return redirect(url_for(
            "quick_add.quick_add", added=save_id if save_id else None,
        ))

    all_lists = search.all_lists(conn)

    show_tag_suggestions = is_admin()

    to_file   = []
    to_resave = []
    for row in quick_saves.pending_saves(conn):
        (to_resave if row["added_place_id"] else to_file).append(row)

    for row in to_file:
        row["list_hints"] = quick_saves.unpack_list_hints(row.get("list_hint"))
        row["list_hint"]  = ", ".join(row["list_hints"])

        row["existing"] = quick_saves.existing_match(conn, row)
        if row["existing"]:
            existing          = row["existing"]
            row["list_hints"] = list(dict.fromkeys(existing["list_names"] + row["list_hints"]))
            row["note"]       = notes.merge(existing["note"], row.get("note"))[0]

        row["preview"] = quick_saves.parse_preview(row)

        lat, lng = quick_saves.pending_location(row["maps_url"])
        row["location_hint"] = quick_saves.location_hint(lat, lng)

        if not show_tag_suggestions:
            row["suggested_tags"] = []
            row["tag_groups"]     = []
            continue

        row["suggested_tags"] = suggest.suggest_from_text(
            conn, name=row.get("resolved_name"), note=row.get("note"),
            list_hint=row["list_hint"],
        )
        row["tag_groups"] = tags.grouped_tags_marked(conn, row["suggested_tags"])

    for row in to_resave:
        row["list_hint"] = ", ".join(quick_saves.unpack_list_hints(row.get("list_hint")))

        place_row = conn.execute(
            "SELECT * FROM places WHERE id = ?", (row["added_place_id"],)
        ).fetchone()

        row["preview"]       = quick_saves.preview_from_place(dict(place_row)) if place_row else None
        row["address"]       = place_row["address"] if place_row else None
        row["location_hint"] = (
            None if row["address"] or not place_row
            else quick_saves.location_hint(place_row["lat"], place_row["lng"])
        )

        if not show_tag_suggestions:
            row["suggested_tags"] = []
            row["tag_groups"]     = []
            continue

        row["suggested_tags"] = suggest.suggest_for_place(conn, dict(place_row)) if place_row else []

        row["tag_groups"] = (
            tags.grouped_tags_marked(conn, row["suggested_tags"], place_id=row["added_place_id"])
            if place_row else []
        )

    return render_template(
        "main/quick-add.html", to_file=to_file, to_resave=to_resave, lists=all_lists,
    )


@quick_add_bp.route("/manage/quick-add/search/")
def search_by_name() -> Response:
    """
    Searches Google for a typed place name, for Quick Add's place picker

    Args:
        None

    Returns:
        Response: JSON of place_picker.search_places(), each match already in the library carrying a link to its edit page
    """

    conn   = get_db()
    result = place_picker.search_places(
        conn, request.args.get("q", ""), current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    # Edit page for admins, listing for the chat role
    edit_endpoint = "tagging.tag_place" if is_admin() else "main.place_detail"

    for candidate in result.get("candidates", []):
        mine = candidate["in_library"]
        if mine and mine.get("slug"):
            mine["url"] = url_for(edit_endpoint, slug=mine["slug"])

    return jsonify(result)


@quick_add_bp.route("/manage/quick-add/<int:save_id>/add/", methods=["POST"])
def add(save_id: int) -> Response:
    """
    Resolves one pending save and writes it into the library

    Args:
        save_id (int): Id of the pending quick save

    Returns:
        Response: Redirect back to Quick Add, carrying any error
    """

    conn = get_db()

    list_names = []
    seen       = set()
    for raw in request.form.getlist("list_name"):
        name = (raw or "").strip()
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            list_names.append(name)

    if not list_names:
        return redirect(url_for("quick_add.quick_add", add_error="Name a list first"))

    list_ids = [
        importers.upsert_list(conn, name, "saved_list", "quick-add")
        for name in list_names
    ]
    result = quick_saves.add(
        conn, save_id, list_ids,
        note      = request.form.get("note"),
        api_key   = current_app.config.get("GOOGLE_MAPS_API_KEY"),
        edited_id = request.form.get("existing_place_id", type=int),
    )

    if result["status"] != "ok":
        return redirect(url_for("quick_add.quick_add", add_error=result["detail"]))

    for slug in request.form.getlist("tags"):
        tags.apply_tag(conn, result["place_id"], slug)

    if request.form.get("also_queue"):
        priority_queue.ensure_queued(conn, queue_email(), result["place_id"])

    already_had_it = result.get("already_had_it")
    if already_had_it and request.form.get("existing_place_id", type=int) == result["place_id"]:
        return redirect(url_for(
            "quick_add.quick_add", add_notice='Updated "%s".' % already_had_it,
            add_notice_slug=_added_notice_parts(conn, result["place_id"])["slug"],
        ))

    if already_had_it:
        refreshed = (result.get("enriched") or {}).get("details") == "saved"
        notice    = ('Already in your library as "%s", so the list went onto'
                     " that one rather than adding a second copy."
                     % already_had_it)
        if result.get("note_merged"):
            notice += (" Your note was added below the one already there --"
                       " open the listing to tidy the two into one.")
        if refreshed:
            notice += (" Its pin and Google details were refreshed from"
                       " your link.")
        return redirect(url_for(
            "quick_add.quick_add", add_notice=notice,
            add_notice_slug=_added_notice_parts(conn, result["place_id"])["slug"],
        ))

    duplicate_of = (result.get("enriched") or {}).get("duplicate_of")
    if duplicate_of:
        return redirect(url_for(
            "quick_add.quick_add",
            add_notice='Added. Heads up: Google matches this to "%s", which is'
                       " already in your library, so you may now have it twice."
                       % duplicate_of,
            add_notice_slug=_added_notice_parts(conn, result["place_id"])["slug"],
        ))

    parts = _added_notice_parts(conn, result["place_id"])
    if parts["slug"]:
        return redirect(url_for(
            "quick_add.quick_add", add_place_name=parts["name"],
            add_place_slug=parts["slug"], add_place_tail=parts["tail"],
        ))
    return redirect(url_for("quick_add.quick_add", add_notice=parts["tail"]))


@quick_add_bp.route("/manage/quick-add/<int:save_id>/apply-tags/", methods=["POST"])
def apply_tags(save_id: int) -> Response:
    """
    Applies whichever suggested tags got checked on an already-added row

    Args:
        save_id (int): Id of the pending quick save

    Returns:
        Response: Redirect back to Quick Add
    """

    conn = get_db()

    row = conn.execute(
        "SELECT added_place_id FROM quick_saves WHERE id = ? AND status = 'pending'",
        (save_id,),
    ).fetchone()

    if not row or not row["added_place_id"]:
        return redirect(url_for("quick_add.quick_add"))

    applied = []
    for slug in request.form.getlist("tags"):
        applied.extend(tags.apply_tag(conn, row["added_place_id"], slug))

    if not applied:
        return redirect(url_for("quick_add.quick_add"))

    parts = _added_notice_parts(conn, row["added_place_id"])
    return redirect(url_for(
        "quick_add.quick_add",
        add_notice      = "Tags applied.",
        add_notice_slug = parts["slug"],
    ))


@quick_add_bp.route("/manage/quick-add/<int:save_id>/discard/", methods=["POST"])
def discard(save_id: int) -> Response:
    """
    Drops a pending save without adding it

    Args:
        save_id (int): Id of the pending quick save

    Returns:
        Response: Redirect back to Quick Add
    """

    quick_saves.discard(get_db(), save_id)
    return redirect(url_for("quick_add.quick_add"))