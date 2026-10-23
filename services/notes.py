# ========================================================================
#   About This File
# ========================================================================

"""
The one place a note is joined to another and written.

A note is the only thing in the library written entirely by hand, so it
is the one thing an automatic write must never quietly destroy. Writing
a note by filling a blank and discarding anything else
(COALESCE(NULLIF(note, ''), ?), as services/importers.py does) is safe,
since nothing already written is lost, but it loses the other half: add
a place you already have, type a note while doing it, and the note goes
nowhere with nothing said about it.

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



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

SEPARATOR = "\n\n"



# ========================================================================
#   Merging Notes
# ========================================================================

def merge(existing: str | None, incoming: str | None) -> tuple:
    """
    Joins a new note to whatever is already on the place

    Args:
        existing (str | None): The note already stored, which may be None
        incoming (str | None): The note just written, which may be None

    Returns:
        tuple: (text, appended), the note to store and whether the two were actually joined, where appended is False for a blank either side and for a repeat, which tells the caller whether there is anything worth offering to edit
    """

    existing = (existing or "").strip()
    incoming = (incoming or "").strip()

    if not incoming:
        return existing, False
    if not existing:
        return incoming, False

    if incoming in existing:
        return existing, False

    return existing + SEPARATOR + incoming, True


def save(conn: sqlite3.Connection, place_id: int, text: str) -> bool:
    """
    Writes a note and keeps the search index in step with it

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