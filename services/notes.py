"""
The one place a note is joined to another and written.

A note is the only thing in the library written entirely by hand, so it
is the one thing an automatic write must never quietly destroy. Every
note-writer used to fill a blank and discard anything else
(COALESCE(NULLIF(note, ''), ?)), which is safe -- nothing already
written is lost -- but it loses the other half: add a place you already
have, type a note while doing it, and the note went nowhere with nothing
said about it.

So a second note is appended rather than dropped. Two rules keep that
from turning notes into a pile:

  * A note already present is not appended again. Re-adding the same
    place with the same note is a repeat, not a second thought, and a
    sync that replays an old bundle is not a new note at all.

  * The joined text is a starting point, never a finished note. Two
    notes stapled together rarely read as one, so whoever appended is
    handed the merged text to edit (the note modal in chat.js). Nothing
    here writes prose; it only makes sure both halves survive long
    enough for a person to.
"""

# Notes render through .note.clamp-text, which sets white-space:
# pre-line -- so a blank line between the two halves is a real paragraph
# break on the page, not a run-on that only looks separated in the box
# you typed it in.
SEPARATOR = "\n\n"


def merge(existing, incoming):
    """
    Joins a new note to whatever is already on the place.

    Args:
        existing (str): The note already stored, which may be None
        incoming (str): The note just written, which may be None

    Returns:
        tuple: (text, appended) -- the note to store, and whether the
            two were actually joined. Appended is False for a blank
            either side and for a repeat, which is what tells the caller
            whether there is anything worth offering to edit.
    """
    existing = (existing or "").strip()
    incoming = (incoming or "").strip()

    if not incoming:
        return existing, False
    if not existing:
        return incoming, False

    # Already said. Comparing on the stripped text catches the ordinary
    # case (the same add run twice); it will not catch a rewording, and
    # is not meant to -- a reworded note is a new thought.
    if incoming in existing:
        return existing, False

    return existing + SEPARATOR + incoming, True


def save(conn, place_id, text):
    """
    Writes a note and keeps the search index in step with it.

    Notes are searchable, so the text has to move in two places at once.
    Forgetting the second is the kind of thing that goes unnoticed for
    months, which is why every writer goes through here rather than
    running its own UPDATE. Rebuilds the whole index row (via
    google_details.sync_place_search_text) rather than patching just the
    note, so the LLM enrichment summary and any Google/AI text already
    on the place survive an edit instead of getting reset to blank --
    which is what a plain DELETE + re-INSERT here used to do.

    An emptied note clears rather than storing an empty string, so
    "has a note" stays a meaningful thing to ask about.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        text (str): The note to store, or blank to clear it

    Returns:
        bool: Whether the place existed to be written to
    """
    text = (text or "").strip() or None

    row = conn.execute("SELECT name FROM places WHERE id = ?", (place_id,)).fetchone()
    if not row:
        return False

    conn.execute(
        "UPDATE places SET note = ?, updated_at = datetime('now') WHERE id = ?",
        (text, place_id),
    )

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)

    conn.commit()
    return True
