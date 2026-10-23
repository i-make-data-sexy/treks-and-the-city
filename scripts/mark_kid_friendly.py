# ========================================================================
#   About This File
# ========================================================================

"""
Marks every library, park, and pool as good for children.

Same idea as mark_library_restrooms.py: Google's good_for_children field
is spotty for exactly these venue kinds, and they are safe defaults to
call kid friendly without checking each one by hand. Setting the raw
fact here is what makes the "kid friendly" tag chip show up as a
suggestion on the tagging screen (see suggest.py's
google_tag_overrides). It still takes a click to actually apply the
tag, same as any other suggestion. This script only ever touches the
underlying fact, never place_tags directly.

What counts as a library, park, or pool lives in services/place_kinds.py,
shared with mark_library_restrooms.py and mark_parks_free.py so the three
scripts can never drift on the same question.

Safe to re-run. Every matched row is set unconditionally to
good_for_children = 1, so a later library, park, or pool added to the
library just gets caught up the next time this runs.

Usage:
    python3 scripts/mark_kid_friendly.py               (apply)
    python3 scripts/mark_kid_friendly.py --dry-run      (list only)
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.config      import get_config
from services.db          import connect_standalone, init_schema
from services.place_kinds import find_libraries, find_parks, find_pools



# ========================================================================
#   Marking Kid-Friendly Venues
# ========================================================================

def main() -> int:
    """
    Sets good_for_children to yes on every library, park, and pool and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    seen = {}
    for row in find_libraries(conn) + find_parks(conn) + find_pools(conn):
        seen.setdefault(row["id"], row)
    matches = list(seen.values())

    already_yes = [row for row in matches if row["good_for_children"] == 1]
    to_change   = [row for row in matches if row["good_for_children"] != 1]

    print(f"{len(matches)} places count as a library, park, or pool "
          f"({len(already_yes)} already marked Yes, {len(to_change)} to update)\n")

    for row in sorted(to_change, key=lambda r: (r["kind"], r["name"])):
        was = {1: "Yes", 0: "No", None: "Unknown"}.get(row["good_for_children"], "Unknown")
        print(f"    ({row['kind']:<7}) {row['name'][:48]:<50}{was} -> Yes")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    if to_change:
        conn.executemany(
            "UPDATE places SET good_for_children = 1, updated_at = datetime('now')"
            " WHERE id = ?",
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