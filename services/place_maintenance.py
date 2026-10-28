# ========================================================================
#   About This File
# ========================================================================

"""
Fixes a saved place after the fact. Adopts a pin or details from a Google
Maps link, refreshes Google's details, and deletes or merges duplicates.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import logging
import sqlite3

# Third party
import requests

# Local
from services import google_places, resolver



# ========================================================================
#   Global Variables
# ========================================================================

logger = logging.getLogger(__name__)

# The fields a Google-details refresh clears first
ENTITY_FIELDS = (
    "resolved_name", "original_name", "primary_type_label", "rating",
    "rating_count", "opening_hours", "website_url", "phone",
    "generative_summary", "review_summary", "price_level",
    "business_status", "details_fetched_at",
)



# ========================================================================
#   Google Maps Links
# ========================================================================

def resolve_maps_url(url: str | None, timeout: int = 8) -> tuple:
    """
    Parses whatever identifiers a Google Maps link carries

    Args:
        url (str | None): A Google Maps URL, or None
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        tuple: (parsed, resolved_url), parse_maps_url()'s shape for the identifiers, all None when the URL is empty or nothing could be resolved, and the final URL a short link expanded to, unchanged when it was not a short link or expansion failed
    """

    from urllib.parse import urlparse

    from services.importers import parse_maps_url

    if not url:
        return parse_maps_url(None), url

    parsed       = parse_maps_url(url)
    resolved_url = url

    if parsed["lat"] is None:
        host = (urlparse(url).netloc or "").lower()
        if host.endswith("goo.gl") or host == "g.co":
            try:
                response     = requests.get(url, allow_redirects=True,
                                            timeout=timeout)
                resolved_url = response.url
                parsed       = parse_maps_url(resolved_url)
            except Exception:
                logger.warning("Could not expand short Maps link %s", url,
                                exc_info=True)

    return parsed, resolved_url


def adopt_pin_from_maps_url(
    conn:     sqlite3.Connection,
    place_id: int,
    url:      str | None,
    timeout:  int = 8,
) -> bool:
    """
    Adopts a hand-pasted Google Maps link as this place's confirmed pin

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        url (str | None): The pasted Google Maps URL, or None
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        bool: True when a pin was adopted
    """

    if not url:
        return False

    parsed, _ = resolve_maps_url(url, timeout)

    if parsed["lat"] is None or parsed["lng"] is None:
        return False

    google_id = parsed["place_id"]
    if google_id and conn.execute(
        "SELECT 1 FROM places WHERE place_id = ? AND id != ?",
        (google_id, place_id),
    ).fetchone():
        google_id = None

    conn.execute(
        """
        UPDATE places SET
            lat = ?,
            lng = ?,
            place_id = COALESCE(place_id, ?),
            review_status = 'accepted',
            updated_at = datetime('now')
         WHERE id = ?
        """,
        (parsed["lat"], parsed["lng"], google_id, place_id),
    )
    conn.commit()

    return True


def refresh_google_details(
    conn:            sqlite3.Connection,
    place_id:        int,
    google_place_id: str,
    api_key:         str,
    session:         requests.Session | None = None,
    result:          dict | None             = None,
) -> dict:
    """
    Points a listing at a Google entity and re-fetches everything about it

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id
        google_place_id (str): The Google entity to fetch and adopt
        api_key (str): Google Maps API key
        session (requests.Session | None): Reused connection, or None to make one
        result (dict | None): An answer already fetched for this id (see fetch_richest_details), so the caller's call is not repeated, None fetches here

    Returns:
        dict: {"details": "saved", "shared_with": str|None} on success, where shared_with names the listing that owns the Google id when this one is riding along on it, or {"details": <status>} describing why not
    """

    if not api_key or not google_place_id:
        return {"details": "no_key" if not api_key else "no_id"}

    clash = conn.execute(
        "SELECT name FROM places WHERE place_id = ? AND id != ?",
        (google_place_id, place_id),
    ).fetchone()

    if result is None:
        if session is None:
            session = requests.Session()

        result = google_places.fetch_place_details(session, api_key, google_place_id)

    if not result or result.get("status") != "ok":
        return {"details": (result or {}).get("status") or "error"}

    from services.importers import cid_from_place_id

    blanks = ", ".join("%s = NULL" % field for field in ENTITY_FIELDS)
    if clash:
        conn.execute(
            f"UPDATE places SET {blanks} WHERE id = ?", (place_id,)
        )
    else:
        conn.execute(
            f"UPDATE places SET place_id = ?, cid = COALESCE(cid, ?), {blanks}"
            "  WHERE id = ?",
            (google_place_id, cid_from_place_id(google_place_id), place_id),
        )

    resolver.save_place_details(conn, place_id, result)

    if result.get("name"):
        conn.execute(
            "UPDATE places SET resolved_name = ? WHERE id = ?",
            (result["name"], place_id),
        )
    conn.commit()

    return {"details": "saved",
            "shared_with": clash["name"] if clash else None}


def refresh_from_maps_url(
    conn:     sqlite3.Connection,
    place_id: int,
    url:      str,
    api_key:  str | None              = None,
    session:  requests.Session | None = None,
    timeout:  int                     = 8,
) -> dict:
    """
    Makes a listing match the Google Maps link just attached to it

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local places row id
        url (str): The pasted Google Maps URL
        api_key (str | None): Google Maps API key, or None to stop after the free pin adoption
        session (requests.Session | None): Reused connection, or None to make one
        timeout (int): Seconds to wait when expanding a short link

    Returns:
        dict: {"pinned": bool, "details": str, "shared_with": str|None} with the same details vocabulary refresh_google_details uses
    """

    pinned = adopt_pin_from_maps_url(conn, place_id, url, timeout)

    outcome = {"pinned": pinned, "details": "no_id", "shared_with": None}

    if not api_key:
        outcome["details"] = "no_key"
        return outcome

    parsed, _ = resolve_maps_url(url, timeout)
    google_id = parsed["place_id"]

    row = conn.execute(
        "SELECT place_id, name, lat, lng FROM places WHERE id = ?",
        (place_id,),
    ).fetchone()

    if not google_id:
        google_id = row["place_id"] if row else None

    if not google_id:
        return outcome

    if session is None:
        session = requests.Session()

    name = parsed["name"] or (row["name"] if row else None)
    lat  = parsed["lat"] if parsed["lat"] is not None else (row["lat"] if row else None)
    lng  = parsed["lng"] if parsed["lng"] is not None else (row["lng"] if row else None)

    result, final_id = google_places.fetch_richest_details(
        session, api_key, google_id, name=name, lat=lat, lng=lng
    )

    outcome.update(refresh_google_details(
        conn, place_id, final_id, api_key, session=session, result=result
    ))
    return outcome



# ========================================================================
#   Deleting and Merging
# ========================================================================

def delete_place(conn: sqlite3.Connection, place_id: int, tombstone: bool = True) -> None:
    """
    Removes a place from the library for good

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tombstone (bool): Whether to record the deletion for the sync. False when the sync itself is the one deleting, since it is already carrying the tombstone that sent it here.

    Returns:
        None
    """

    if tombstone:
        from services           import tombstones
        from services.importers import parse_maps_url

        row = conn.execute(
            "SELECT place_id, cid, name, lat, lng, maps_url,"
            "       maps_url_override FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        if row:
            google_id, cid = row["place_id"], row["cid"]
            if not google_id and not cid:
                for url in (row["maps_url_override"], row["maps_url"]):
                    parsed    = parse_maps_url(url)
                    google_id = google_id or parsed["place_id"]
                    cid       = cid or parsed["cid"]
                    if google_id or cid:
                        break

            tombstones.record(conn, google_id, cid=cid, name=row["name"],
                              lat=row["lat"], lng=row["lng"])

    conn.execute("DELETE FROM quick_saves WHERE added_place_id = ?", (place_id,))

    # Deleting the row cascades to related tables
    conn.execute("DELETE FROM places WHERE id = ?", (place_id,))
    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))
    conn.commit()


def consolidate(
    conn:     sqlite3.Connection,
    place_id: int,
    note:     str | None = None,
    name:     str | None = None,
) -> dict:
    """
    Folds a flagged duplicate into the place it duplicates

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The duplicate row id, the one with duplicate_of set
        note (str | None): The note to keep, when you had to pick one. None leaves it to whichever row already had one.
        name (str | None): The name the surviving row should carry. None leaves it exactly as it already was.

    Returns:
        dict: {"error": ...}, or {"kept": primary id, "removed": place_id}
    """

    dup = conn.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()

    if not dup or not dup["duplicate_of"]:
        return {"error": "Not a flagged duplicate"}

    primary_id = dup["duplicate_of"]

    conn.execute(
        "INSERT OR IGNORE INTO place_lists (place_id, list_id)"
        " SELECT ?, list_id FROM place_lists WHERE place_id = ?",
        (primary_id, place_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO place_tags (place_id, tag_id, source, created_at)"
        " SELECT ?, tag_id, source, created_at FROM place_tags WHERE place_id = ?",
        (primary_id, place_id),
    )

    # No uniqueness collision to avoid
    conn.execute(
        "UPDATE visits SET place_id = ? WHERE place_id = ?",
        (primary_id, place_id),
    )

    conn.execute(
        """
        UPDATE dishes SET mention_count = mention_count + (
            SELECT mention_count FROM dishes AS d
             WHERE d.place_id = ? AND d.dish = dishes.dish
        )
        WHERE place_id = ? AND dish IN (
            SELECT dish FROM dishes WHERE place_id = ?
        )
        """,
        (place_id, primary_id, place_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO dishes (place_id, dish, mention_count)"
        " SELECT ?, dish, mention_count FROM dishes WHERE place_id = ?",
        (primary_id, place_id),
    )

    if name and name.strip():
        new_name = name.strip()
        current  = conn.execute(
            "SELECT name, original_name FROM places WHERE id = ?", (primary_id,)
        ).fetchone()

        if current and current["name"] != new_name:
            original = current["original_name"] or current["name"]
            conn.execute(
                "UPDATE places SET name = ?, original_name = ?,"
                "                  updated_at = datetime('now') WHERE id = ?",
                (new_name, original, primary_id),
            )

    explicit_note = (note.strip() or None) if note is not None else None

    conn.execute(
        """
        UPDATE places SET
            note       = COALESCE(?, NULLIF(note, ''), NULLIF(?, '')),
            maps_url   = COALESCE(maps_url, ?),
            media_url  = COALESCE(media_url, ?),
            media_kind = COALESCE(media_kind, ?),
            updated_at = datetime('now')
         WHERE id = ?
        """,
        (explicit_note, dup["note"],
         dup["maps_url"], dup["media_url"], dup["media_kind"], primary_id),
    )

    from services           import tombstones
    from services.importers import cid_from_place_id

    keeper = conn.execute(
        "SELECT place_id, cid FROM places WHERE id = ?", (primary_id,)
    ).fetchone()
    keeper_keys = {keeper["place_id"], keeper["cid"],
                   cid_from_place_id(keeper["place_id"]) if keeper["place_id"] else None}

    dead_id  = dup["place_id"] if dup["place_id"] not in keeper_keys else None
    dead_cid = dup["cid"] if dup["cid"] not in keeper_keys else None
    if dead_id and not dead_cid:
        derived = cid_from_place_id(dead_id)
        if derived in keeper_keys:
            dead_id = None
        else:
            dead_cid = derived

    if dead_id or dead_cid:
        tombstones.record(conn, dead_id, cid=dead_cid, name=dup["name"],
                          derive_cid=False)

    conn.execute("DELETE FROM places WHERE id = ?", (place_id,))
    conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, primary_id)

    conn.commit()
    return {"kept": primary_id, "removed": place_id}


def consolidate_many(
    conn:          sqlite3.Connection,
    duplicate_ids: list,
    note:          str | None = None,
    name:          str | None = None,
) -> list:
    """
    Consolidates every duplicate of one place in a single submit

    Args:
        conn (sqlite3.Connection): Open database connection
        duplicate_ids (list): The duplicate row ids to fold in
        note (str | None): The note to keep, or None to let each merge decide on its own
        name (str | None): The name the surviving row should carry, or None to leave it exactly as it already was

    Returns:
        list: The result dict from each consolidate() call, in order
    """

    return [
        consolidate(conn, dup_id, note=note, name=name)
        for dup_id in duplicate_ids
    ]