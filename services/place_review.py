# ========================================================================
#   About This File
# ========================================================================

"""
The review queue: places whose lookup came back doubtful or far from the
city, and accepting, renaming, rejecting, or okaying them.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3

# Local
from services import geo



# ========================================================================
#   Review
# ========================================================================

def needs_review(conn: sqlite3.Connection) -> dict:
    """
    Returns everything the resolver was not confident about

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Lists keyed weak, duplicates, and unresolved
    """

    def rows(sql: str) -> list:
        """
        Runs a query and returns every row as a dict

        Args:
            sql (str): The SELECT to run

        Returns:
            list: One dict per row
        """

        return [dict(row) for row in conn.execute(sql)]

    weak = rows("""
        SELECT p.*, (SELECT GROUP_CONCAT(l.name, ', ')
                       FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                      WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
                     (SELECT GROUP_CONCAT(l.name, ', ')
                        FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                       WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names,
                     (SELECT GROUP_CONCAT(t.name, ', ')
                        FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                       WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names
          FROM places p
         WHERE p.match_score IS NOT NULL AND p.match_score < 0.6
           AND p.review_status IS NULL
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.match_score, p.name COLLATE NOCASE
    """)

    duplicates = rows("""
        SELECT p.*, o.name AS other_name, o.note AS other_note,
               o.resolved_name AS other_resolved_name,
               (SELECT GROUP_CONCAT(l.name, ', ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
               (SELECT GROUP_CONCAT(l.name, ', ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names,
               (SELECT GROUP_CONCAT(t.name, ', ')
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names
          FROM places p JOIN places o ON o.id = p.duplicate_of
         WHERE p.review_status IS NULL
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.name COLLATE NOCASE
    """)

    unresolved = rows("""
        SELECT p.*, (SELECT GROUP_CONCAT(l.name, ', ')
                       FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                      WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
                     (SELECT GROUP_CONCAT(l.name, ', ')
                        FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                       WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names
          FROM places p
         WHERE p.lat IS NULL AND p.review_status IS NULL
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
         ORDER BY p.name COLLATE NOCASE
         LIMIT 100
    """)

    for row in weak + duplicates + unresolved:
        row["miles_from_nyc"] = geo.distance_from_nyc(row.get("lat"), row.get("lng"))
        row["tags"]           = [t for t in (row.get("tag_names") or "").split(", ") if t]
        row["hidden_lists"]   = [
            n for n in (row.get("hidden_list_names") or "").split(", ") if n
        ]

    for row in weak:
        saved    = (row.get("name") or "").strip().casefold()
        returned = (row.get("resolved_name") or "").strip().casefold()
        row["name_matches"] = bool(saved) and saved == returned

    groups_by_primary = {}
    group_order       = []

    for row in duplicates:
        key = row["duplicate_of"]

        if key not in groups_by_primary:
            groups_by_primary[key] = {
                "primary_id":   key,
                "primary_name": row["other_name"],
                "primary_note": row["other_note"],
                "primary_resolved_name": row["other_resolved_name"],
                "address":      row.get("address"),
                "rows":         [],
            }
            group_order.append(key)

        groups_by_primary[key]["rows"].append(row)

    duplicate_groups = []

    for key in group_order:
        group = groups_by_primary[key]

        notes = []
        seen  = set()

        primary_note = (group["primary_note"] or "").strip()
        if primary_note:
            notes.append(primary_note)
            seen.add(primary_note)

        for dup_row in group["rows"]:
            text = (dup_row.get("note") or "").strip()
            if text and text not in seen:
                notes.append(text)
                seen.add(text)

        group["notes"]         = notes
        group["note_conflict"] = len(notes) > 1
        group["merge_default"] = "\n\n".join(notes)
        group["ids"]           = ",".join(str(dup_row["id"]) for dup_row in group["rows"])

        names      = []
        seen_names = set()

        def add_name(value: str) -> None:
            """
            Adds one name to the picker list unless it is blank or already present, ignoring case

            Args:
                value (str): A candidate name

            Returns:
                None
            """

            value = (value or "").strip()
            key   = value.casefold()
            if value and key not in seen_names:
                names.append(value)
                seen_names.add(key)

        add_name(group["primary_name"])
        add_name(group["primary_resolved_name"])
        for dup_row in group["rows"]:
            add_name(dup_row.get("name"))
            add_name(dup_row.get("resolved_name"))

        group["name_options"] = names
        duplicate_groups.append(group)

    return {
        "weak":             weak,
        "duplicates":       duplicates,
        "duplicate_groups": duplicate_groups,
        "unresolved":       unresolved,
    }


def accept(conn: sqlite3.Connection, place_id: int) -> None:
    """
    Marks a flagged match as correct, so it stops being flagged

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        None
    """

    conn.execute(
        "UPDATE places SET review_status = 'accepted', match_score = 1.0,"
        "                  updated_at = datetime('now') WHERE id = ?",
        (place_id,),
    )
    conn.commit()


def rename_to_match(conn: sqlite3.Connection, place_id: int) -> dict:
    """
    Adopts the name the lookup returned, keeping the one you saved

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        dict: The old and new names, or an error
    """

    row = conn.execute(
        "SELECT name, resolved_name, original_name, note"
        "  FROM places WHERE id = ?", (place_id,)
    ).fetchone()

    if not row:
        return {"error": "No such place"}

    if not row["resolved_name"]:
        return {"error": "There is no returned name to adopt"}

    original = row["original_name"] or row["name"]

    conn.execute(
        """
        UPDATE places SET
            name          = ?,
            original_name = ?,
            review_status = 'accepted',
            match_score   = 1.0,
            updated_at    = datetime('now')
         WHERE id = ?
        """,
        (row["resolved_name"], original, place_id),
    )

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)
    conn.commit()

    return {"was": original, "now": row["resolved_name"]}


def reject(conn: sqlite3.Connection, place_id: int) -> None:
    """
    Throws away a wrong match, leaving the place unmapped rather than wrong

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        None
    """

    conn.execute(
        """
        UPDATE places SET
            lat = NULL, lng = NULL, place_id = NULL, address = NULL,
            resolved_name = NULL, match_score = NULL, duplicate_of = NULL,
            review_status = 'rejected', updated_at = datetime('now')
         WHERE id = ?
        """,
        (place_id,),
    )
    conn.commit()


def mark_okay(
    conn:     sqlite3.Connection,
    place_id: int,
    name:     str | None = None,
    address:  str | None = None,
) -> dict:
    """
    Confirms an unresolved place is real and stops flagging it

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        name (str | None): The label to confirm it under. Required, see above
        address (str | None): The address you confirmed, or None to leave it as is

    Returns:
        dict: {"error": "..."} when there was nothing to confirm or no label was given, {"ok": True} once the place is confirmed
    """

    clean_name = (name or "").strip()
    if not clean_name:
        return {"error": "Add a label before confirming"}

    row = conn.execute(
        "SELECT name, original_name, note FROM places WHERE id = ?",
        (place_id,),
    ).fetchone()
    if not row:
        return {"error": "No such place"}

    clean_address = address.strip() if address else None

    original = row["original_name"] or row["name"]

    conn.execute(
        """
        UPDATE places SET
            name          = ?,
            original_name = ?,
            review_status = 'accepted',
            address       = COALESCE(?, address),
            updated_at    = datetime('now')
         WHERE id = ?
        """,
        (clean_name, original, clean_address, place_id),
    )

    from services.google_details import sync_place_search_text
    sync_place_search_text(conn, place_id)
    conn.commit()
    return {"ok": True}


def review_count(conn: sqlite3.Connection) -> int:
    """
    Counts everything the review screen would show

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: Total places awaiting review, across all three groups
    """

    in_scope = (
        "EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "         WHERE pl.place_id = p.id AND l.archived = 0)"
    )

    return conn.execute(
        f"""
        SELECT COUNT(*) FROM places p
         WHERE p.review_status IS NULL
           AND {in_scope}
           AND (p.match_score < 0.6
                OR p.duplicate_of IS NOT NULL
                OR p.lat IS NULL)
        """
    ).fetchone()[0]