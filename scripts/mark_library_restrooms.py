# ========================================================================
#   About This File
# ========================================================================

"""
Marks every library in the library as having a restroom.

Public libraries in New York overwhelmingly have a public restroom, and
Google's own data on the point is spotty, since most library rows come back
with restroom left Unknown. Rather than confirming each one by hand
through the tagging screen's restroom editor (see
tagging.edit_restroom), this is a one-time sweep across every place
that actually is a library.

A place counts as a library when Google's own primary_type_label says
"Library", or the saved name reads as one and Google has not yet
labeled it as anything else. The second branch is what catches "New
York Public Library - Stephen A. Schwarzman Building" (Google has not
run a Place Details call on it yet, so primary_type_label is still
NULL) without also catching a place that has "library" in its name but
Google has already told us is something else, such as a museum or a gift
shop, not a library, which is exactly what NOT_ACTUALLY_FREE in
suggest.py already tracks for the same reason on the "free" tag, reused
here as one source of truth for the same exceptions.

Safe to re-run. Every matched row is set unconditionally to restroom =
1, restroom_source = 'user_confirmed', so running this again after a
new library gets added to the library just catches up the new one.

Usage:
    python3 scripts/mark_library_restrooms.py               (apply)
    python3 scripts/mark_library_restrooms.py --dry-run      (list only)
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config           import get_config
from services.db      import connect_standalone, init_schema
from services.suggest import NOT_ACTUALLY_FREE

CANDIDATE_SQL = """
    SELECT id, name, primary_type_label, restroom, restroom_source
      FROM places
     WHERE primary_type_label = 'Library'
        OR (primary_type_label IS NULL AND name LIKE '%library%' COLLATE NOCASE)
"""



# ========================================================================
#   Marking Libraries
# ========================================================================

def find_libraries(conn: sqlite3.Connection) -> list:
    """
    Returns every place that counts as a library, minus the named exceptions that only share the word in their name

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows as dicts (id, name, primary_type_label, restroom, restroom_source)
    """

    rows     = [dict(row) for row in conn.execute(CANDIDATE_SQL)]
    excluded = {ex.casefold() for ex in NOT_ACTUALLY_FREE}
    return [row for row in rows if row["name"].casefold() not in excluded]


def main() -> int:
    """
    Sets restroom to yes on every library and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    libraries   = find_libraries(conn)
    already_yes = [row for row in libraries if row["restroom"] == 1]
    to_change   = [row for row in libraries if row["restroom"] != 1]

    print(f"{len(libraries)} places count as a library "
          f"({len(already_yes)} already marked Yes, {len(to_change)} to update)\n")

    for row in to_change:
        was         = {1: "Yes", 0: "No", None: "Unknown"}.get(row["restroom"], "Unknown")
        source_note = f", was {row['restroom_source']}" if row["restroom_source"] else ""
        print(f"    {row['name'][:50]:<52}{was} -> Yes{source_note}")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    if to_change:
        conn.executemany(
            "UPDATE places SET restroom = 1, restroom_source = 'user_confirmed',"
            "                  updated_at = datetime('now') WHERE id = ?",
            [(row["id"],) for row in to_change],
        )

        from services.google_details import sync_place_search_text
        for row in to_change:
            sync_place_search_text(conn, row["id"])

        conn.commit()

    print(f"\n  {len(to_change)} places updated.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())