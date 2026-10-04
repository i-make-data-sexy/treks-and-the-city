"""
Finds and applies the one-time cleanup of every bare address in a note.

Before the note editor's Ctrl-K shortcut existed, a saved link was just
pasted in plain, which linkify() already turns into a clickable address
at display time -- but the address itself still shows as the link text
("Reel: facebook.com/reel/..."), where a [label](url) link reads far
better ("Reel here"). This is the admin screen that proposes the
rewrite for every note that still has one, so Annie can review each
before/after side by side and only apply the ones that read right. See
services/link_text.py's propose_link_sweep() for the rewrite itself.
"""

from services import notes
from services.link_text import propose_link_sweep


def find_sweep_candidates(conn):
    """
    Finds every place whose note still has a bare address to link

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list[dict]: One row per place needing a rewrite, each holding
            id, slug, name, before, after, and urls, ordered by name
    """
    # The LIKE is a cheap pre-filter, not the real check -- most notes
    # have no address at all, and this skips running the regex over
    # every single one of them. propose_link_sweep() is what actually
    # decides whether a given note changes.
    rows = conn.execute(
        "SELECT id, slug, name, note FROM places"
        " WHERE note IS NOT NULL AND note LIKE '%http%'"
        " ORDER BY name COLLATE NOCASE"
    ).fetchall()

    candidates = []
    for row in rows:
        after, changed, urls = propose_link_sweep(row["note"])
        if not changed:
            continue
        candidates.append({
            "id": row["id"],
            "slug": row["slug"],
            "name": row["name"],
            "before": row["note"],
            "after": after,
            "urls": urls,
        })
    return candidates


def apply_link_sweep(conn, place_ids):
    """
    Writes the proposed rewrite for each selected place's note

    Recomputes the rewrite from each place's CURRENT note rather than
    trusting text round-tripped through the review form, so a note
    edited between loading the dashboard and submitting it is rewritten
    from what it actually says now, not from a stale copy. Goes through
    notes.save() so the search index stays in step, the same as every
    other note-writer in the app.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list[int]): The place ids that were checked on the
            review screen

    Returns:
        int: How many notes were actually rewritten
    """
    updated = 0

    for place_id in place_ids:
        row = conn.execute(
            "SELECT note FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        if not row or not row["note"]:
            continue

        after, changed, _ = propose_link_sweep(row["note"])
        if changed:
            notes.save(conn, place_id, after)
            updated += 1

    return updated
