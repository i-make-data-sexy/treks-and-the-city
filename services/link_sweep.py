# ========================================================================
#   About This File
# ========================================================================

"""
Finds and applies the one-time cleanup of every bare address in a note.

linkify() turns a bare address into a clickable link at display time,
but the address itself still shows as the link text
("Reel: facebook.com/reel/..."), where a [label](url) link reads far
better ("Reel here"). This is the admin screen that proposes the
rewrite for every note that still has a bare address, for review
before/after side by side, applying only the ones that read right. See
services/link_text.py's propose_link_sweep() for the rewrite itself.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Local
from services           import notes
from services.link_text import propose_link_sweep



# ========================================================================
#   Finding and Applying the Sweep
# ========================================================================

def find_sweep_candidates(conn: sqlite3.Connection) -> list[dict]:
    """
    Finds every place whose note still has a bare address to link

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list[dict]: One row per place needing a rewrite, each holding id, slug, name, before, after, and urls, ordered by name
    """

    rows = conn.execute(
        "SELECT id, slug, name, note FROM places"
        " WHERE note IS NOT NULL AND note LIKE '%http%'"
        " AND link_qa_at IS NULL"
        " ORDER BY name COLLATE NOCASE"
    ).fetchall()

    candidates = []
    for row in rows:
        after, changed, urls = propose_link_sweep(row["note"])
        if not changed:
            continue
        candidates.append({
            "id":     row["id"],
            "slug":   row["slug"],
            "name":   row["name"],
            "before": row["note"],
            "after":  after,
            "urls":   urls,
        })
    return candidates


def apply_link_sweep(conn: sqlite3.Connection, place_ids: list[int]) -> int:
    """
    Writes the proposed rewrite for each selected place's note

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list[int]): The place ids that were checked on the review screen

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
            conn.execute(
                "UPDATE places SET link_sweep_before = ?"
                " WHERE id = ? AND link_sweep_before IS NULL",
                (row["note"], place_id),
            )
            notes.save(conn, place_id, after)
            updated += 1

    return updated



# ========================================================================
#   Reviewing and Verifying
# ========================================================================

def find_applied_for_qa(conn: sqlite3.Connection) -> list[dict]:
    """
    Finds every note the sweep already rewrote that isn't verified yet

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list[dict]: One row per place, each holding id, slug, name, before (the note before the sweep), and after (the note as it reads now), ordered by name
    """

    rows = conn.execute(
        "SELECT id, slug, name, note, link_sweep_before FROM places"
        " WHERE link_sweep_before IS NOT NULL AND link_qa_at IS NULL"
        " ORDER BY name COLLATE NOCASE"
    ).fetchall()

    return [
        {
            "id":     r["id"],
            "slug":   r["slug"],
            "name":   r["name"],
            "before": r["link_sweep_before"],
            "after":  r["note"] or "",
        }
        for r in rows
    ]


def count_verified(conn: sqlite3.Connection) -> int:
    """
    Counts the notes checked off as verified, and so hidden from the screen

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many places have been marked verified
    """

    return conn.execute(
        "SELECT COUNT(*) FROM places WHERE link_qa_at IS NOT NULL"
    ).fetchone()[0]


def mark_verified(conn: sqlite3.Connection, place_id: int) -> bool:
    """
    Marks one place's swept note as verified, which hides it from the screen

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        bool: Whether a place was found to mark
    """

    cur = conn.execute(
        "UPDATE places SET link_qa_at = datetime('now') WHERE id = ?",
        (place_id,),
    )
    conn.commit()
    return cur.rowcount > 0


def unhide_all(conn: sqlite3.Connection) -> int:
    """
    Clears every verified mark, bringing all hidden rows back on the screen

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many places were unhidden
    """

    cur = conn.execute(
        "UPDATE places SET link_qa_at = NULL WHERE link_qa_at IS NOT NULL"
    )
    conn.commit()
    return cur.rowcount