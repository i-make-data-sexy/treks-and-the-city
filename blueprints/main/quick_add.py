"""
Routes for Quick Add. Paste a Google Maps link and see the real place
(its name, rating, review count, and address) right away, then file it
under a list with a note and a tag or two, all on the one screen. See
services/quick_saves.py for why this is still a separate step from
capture()'s immediate share-sheet write.

Gated behind a login, but open to BOTH roles, unlike tagging_bp.
Pasting a Google Maps link and filing it with a list and a note is
exactly the kind of contribution the chat role exists for (Annie's
call, 2026-09-04), so Destinee's account reaches this screen the same
way it reaches Chat. The rest of Manage stays admin-only, and so does
the tag-suggestion step within this screen itself (see quick_add()'s
show_tag_suggestions below).
"""

from flask import (Blueprint, current_app, redirect, render_template, request,
                   url_for)

from services import importers, quick_saves, search, suggest, tags
from services.auth import is_admin, is_logged_in, next_url_for_login
from services.db import get_db

quick_add_bp = Blueprint("quick_add", __name__, template_folder="templates")


@quick_add_bp.before_request
def _require_login():
    """
    Locks every route on this blueprint behind a login

    Either role gets in, the same as chat_bp.before_request rather than
    tagging_bp's admin gate. See the module docstring for why the chat
    role belongs here

    Args:
        None

    Returns:
        Response: A redirect when logged out, otherwise None
    """
    if is_logged_in():
        return None

    return redirect(url_for("auth.login", next=next_url_for_login()))


def _added_notice(conn, place_id):
    """
    Builds the "here's what got added" confirmation for a plain add

    This covers the nothing-went-wrong case. It shows the name, rating,
    review count, and type Google confirmed, so the click that just
    happened has something to show for it instead of a quiet redirect.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row just written

    Returns:
        str: The notice text
    """
    place = conn.execute(
        "SELECT name, rating, rating_count, primary_type_label"
        " FROM places WHERE id = ?", (place_id,),
    ).fetchone()

    if not place:
        return "Added to your library."

    facts = []
    if place["rating"] is not None:
        stars = "★%.1f" % place["rating"]
        if place["rating_count"]:
            noun = "review" if place["rating_count"] == 1 else "reviews"
            stars += " (%s %s)" % (format(place["rating_count"], ","), noun)
        facts.append(stars)
    if place["primary_type_label"]:
        facts.append(place["primary_type_label"])

    notice = 'Added "%s"' % place["name"]
    if facts:
        notice += " -- " + " · ".join(facts)
    return notice + " to your library."


@quick_add_bp.route("/manage/quick-add/", methods=["GET", "POST"])
def quick_add():
    """
    Shows the Quick Add screen and logs a new save when the capture form is posted

    Args:
        None

    Returns:
        str: Rendered HTML, or a redirect after logging a save
    """
    conn = get_db()

    if request.method == "POST":
        maps_url = (request.form.get("maps_url") or "").strip()
        save_id = None
        if maps_url:
            # The real lookup runs right here, before the row is even
            # written (see quick_saves.fetch_preview's own docstring for why
            # this no longer waits for Add time). Several list boxes, same
            # as the Add form further down, and log_save packs them one per
            # line (see pack_list_hints).
            preview = quick_saves.fetch_preview(
                maps_url, current_app.config.get("GOOGLE_MAPS_API_KEY")
            )
            save_id = quick_saves.log_save(
                conn, maps_url,
                list_hint=request.form.getlist("list_hint"),
                note=request.form.get("note"),
                preview=preview,
            )
        # ?added=N (not a #save-N fragment) lands the browser on the card
        # this paste just created, so "paste a link" and "see the place,
        # ready to file" read as one motion instead of a reload followed
        # by a hunt down the Waiting list. A query string, not a fragment,
        # is deliberate: iOS Safari/Chrome (both WebKit) treat a redirect
        # differing from the CURRENT page only by fragment as an in-page
        # anchor jump and skip re-fetching the document. Posted from this
        # very page, that meant the phone kept showing whatever it
        # looked like BEFORE the paste, forever. See the matching JS
        # ("Land on the card you just pasted") in app.js for the scroll
        # and highlight a fragment would otherwise have done for free.
        return redirect(url_for(
            "quick_add.quick_add", added=save_id if save_id else None,
        ))

    all_lists = search.all_lists(conn)

    # Only admin sees the suggested-tag chips (and, in turn, the Apply
    # tags / Apply all buttons that ride along with them in the
    # template, both conditioned on tag_groups being non-empty, so
    # leaving it [] below is enough to hide the whole tagging step
    # for the chat role, no template change needed). This
    # role logs a place; Annie tags it afterward through her own Manage
    # > Manage tags queue, the same place any place with no keyword tag
    # yet already surfaces (see tags.needs_tag_review_count). Nothing
    # here is skipped, just moved to where Annie already looks.
    show_tag_suggestions = is_admin()

    # Split into two queues, not one. A plain paste still needs the
    # full add flow (pick a list, confirm a note), but a row the chatbot
    # already added to the app (added_place_id set) only needs the one
    # manual step left: actually saving it on Google Maps. Mixing them
    # into one form-per-row list was the "chaotic" menu.
    to_file = []
    to_resave = []
    for row in quick_saves.pending_saves(conn):
        (to_resave if row["added_place_id"] else to_file).append(row)

    for row in to_file:
        # Prefills a list-name box per hint that came in. upsert_list()
        # at Add time either matches an existing list by that exact name
        # or creates one, so there's no separate "existing vs. new"
        # choice to make here. list_hint stays a plain string for the
        # keyword guess and for display; list_hints is what the form
        # renders a box from.
        row["list_hints"] = quick_saves.unpack_list_hints(row.get("list_hint"))
        row["list_hint"] = ", ".join(row["list_hints"])

        # The rating, review count, and address fetch_preview() already
        # ran at paste time, read back from the cache rather than spent
        # again on every reload of this screen. None whenever the lookup
        # never ran (no key configured) or came back empty, and the
        # free coordinate-only hint below still covers that case.
        row["preview"] = quick_saves.parse_preview(row)

        # A free, best-effort location, for whenever there's no richer
        # preview to show instead (see pending_location's own docstring)
        lat, lng = quick_saves.pending_location(row["maps_url"])
        row["location_hint"] = quick_saves.location_hint(lat, lng)

        if not show_tag_suggestions:
            row["suggested_tags"] = []
            row["tag_groups"] = []
            continue

        # Same keyword guessing the tagging screen runs, just against
        # text alone, since there's no place row yet to run the full
        # suggest_for_place() against (no Google data, no coordinates).
        # Nothing here applies itself; see suggest.py's own rule. The
        # checkboxes ride along in the Add form below and only become
        # real tags once that form is submitted.
        row["suggested_tags"] = suggest.suggest_from_text(
            conn, name=row.get("resolved_name"), note=row.get("note"),
            list_hint=row["list_hint"],
        )
        # The WHOLE vocabulary, not just what the keyword guess found.
        # Guessing from a pasted link's text alone turns up two or three
        # tags on a good day, and offering only those meant every other
        # tag was out of reach until after the place was added. The
        # guessed ones stay marked (see grouped_tags_marked) so they are
        # still the ones your eye lands on, and "Check the suggestions"
        # still ticks exactly that set.
        row["tag_groups"] = tags.grouped_tags_marked(conn, row["suggested_tags"])

    for row in to_resave:
        # Read back the same way a Waiting row's is, so a save that named
        # several lists reads "under X, Y" rather than showing the packed
        # newlines raw
        row["list_hint"] = ", ".join(quick_saves.unpack_list_hints(row.get("list_hint")))

        # A real place row exists for these, fetched up front (not
        # gated on show_tag_suggestions below) since the chat role
        # needs it too, just for the address, not the tag guesses
        place_row = conn.execute(
            "SELECT * FROM places WHERE id = ?", (row["added_place_id"],)
        ).fetchone()

        # A real place, so the same business-info block a Waiting card
        # shows, just read straight off the row instead of fetched,
        # since Google already answered when the chatbot added this
        # (see resolver.py's own enrichment). None until that backfill
        # actually reaches this place, and the free coordinate-only
        # hint below still covers that gap.
        row["preview"] = quick_saves.preview_from_place(dict(place_row)) if place_row else None
        row["address"] = place_row["address"] if place_row else None
        row["location_hint"] = (
            None if row["address"] or not place_row
            else quick_saves.location_hint(place_row["lat"], place_row["lng"])
        )

        if not show_tag_suggestions:
            row["suggested_tags"] = []
            row["tag_groups"] = []
            continue

        # Google's own confirmed answers already landed as real tags
        # when this got added (see suggest.apply_google_confirmed_tags),
        # so what's left here is only ever a keyword guess still
        # waiting on a click
        row["suggested_tags"] = suggest.suggest_for_place(conn, dict(place_row)) if place_row else []

        # The whole vocabulary here too, for the same reason as above.
        # A real place row exists on these, so passing its id marks the
        # tags it already carries. The template renders those as read
        # only, since this form only ever adds (see apply_tags()) and a
        # checkbox you could clear but not actually remove would lie.
        row["tag_groups"] = (
            tags.grouped_tags_marked(conn, row["suggested_tags"], place_id=row["added_place_id"])
            if place_row else []
        )

    return render_template(
        "main/quick_add.html", to_file=to_file, to_resave=to_resave, lists=all_lists,
    )


@quick_add_bp.route("/manage/quick-add/<int:save_id>/add/", methods=["POST"])
def add(save_id):
    """
    Resolves one pending save and writes it into the library

    Args:
        save_id (int): Id of the pending quick save

    Returns:
        Response: Redirect back to Quick Add, carrying any error
    """
    conn = get_db()

    # One field per list, each matched or created by name. upsert_list()
    # already does the "does this list exist?" check, so there's no
    # separate picker-vs-new-name choice for the form to offer. The form
    # repeats the field rather than offering one, since a place often
    # belongs on more than one list (a sledding hill is both "NYC
    # Sledding" and "NYC for Kids") and filing it twice by hand meant
    # adding it, then going to find it again to put it on the second.
    #
    # Deduplicated case-insensitively before anything is created, so
    # naming the same list twice cannot make a second one.
    list_names = []
    seen = set()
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
    # The key is read here rather than inside the service so quick_saves
    # stays free of Flask, the same way every other service in here is
    result = quick_saves.add(
        conn, save_id, list_ids, note=request.form.get("note"),
        api_key=current_app.config.get("GOOGLE_MAPS_API_KEY"),
    )

    if result["status"] != "ok":
        return redirect(url_for("quick_add.quick_add", add_error=result["detail"]))

    # Whichever suggested chips were left checked. Unchecked ones (see
    # quick_add.html) are guesses nobody confirmed, so they're just
    # dropped rather than applied
    for slug in request.form.getlist("tags"):
        tags.apply_tag(conn, result["place_id"], slug)

    # The link matched a place already in the library, so the lists and
    # the note landed on the one already there and nothing new appeared.
    # Worth saying out loud: the row leaving the queue with no new
    # listing to show for it is exactly what "it didn't work" looks
    # like. The notice also says whether the listing's Google details
    # were refreshed from the link (see quick_saves.add), so pasting a
    # link to fix a stale listing visibly did its job.
    already_had_it = result.get("already_had_it")
    if already_had_it:
        refreshed = (result.get("enriched") or {}).get("details") == "saved"
        notice = ('Already in your library as "%s", so the list and note'
                  " went onto that one rather than adding a second copy."
                  % already_had_it)
        if refreshed:
            notice += (" Its pin and Google details were refreshed from"
                       " your link.")
        return redirect(url_for("quick_add.quick_add", add_notice=notice))

    # Google answered with the id of a place already in the library under
    # another name, so this is a second copy of it. Said out loud rather
    # than left to be found later. The add still stands, since deciding
    # which of the two to keep is a judgment call (the listing page's own
    # consolidate is where that gets made).
    duplicate_of = (result.get("enriched") or {}).get("duplicate_of")
    if duplicate_of:
        return redirect(url_for(
            "quick_add.quick_add",
            add_notice='Added. Heads up: Google matches this to "%s", which is'
                       ' already in your library, so you may now have it twice.'
                       % duplicate_of,
        ))

    # The plain success path, said out loud with what Google confirmed
    # about it, rather than a quiet redirect back to a screen that gives
    # no sign anything happened. This is the "it extracted the name, the
    # rating, and the review count" moment made visible, right after the
    # click that added it.
    return redirect(url_for(
        "quick_add.quick_add", add_notice=_added_notice(conn, result["place_id"]),
    ))


@quick_add_bp.route("/manage/quick-add/<int:save_id>/apply-tags/", methods=["POST"])
def apply_tags(save_id):
    """
    Applies whichever suggested tags got checked on an already-added row

    An already-added row has added_place_id set. This is the resave
    section's own equivalent of add()'s tag handling, split into its own route since those rows have
    no Add form of their own to ride along with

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

    if row and row["added_place_id"]:
        for slug in request.form.getlist("tags"):
            tags.apply_tag(conn, row["added_place_id"], slug)

    return redirect(url_for("quick_add.quick_add"))


@quick_add_bp.route("/manage/quick-add/<int:save_id>/discard/", methods=["POST"])
def discard(save_id):
    """
    Drops a pending save without adding it

    Args:
        save_id (int): Id of the pending quick save

    Returns:
        Response: Redirect back to Quick Add
    """
    quick_saves.discard(get_db(), save_id)
    return redirect(url_for("quick_add.quick_add"))
