# ========================================================================
#   About This File
# ========================================================================

"""
Applies the "exercise" tag to every park.

Same mechanism as mark_parks_free.py: there is no raw fact column for
this, so it writes to place_tags directly via tags.apply_tag() (the same
function a manual chip click goes through), tagged source="bulk". Unlike
the free tag, there is no exclusion here, since an amusement park, a water
park, and a quiet city park are all still somewhere you walk around, so
every park found by services/place_kinds.find_parks() gets it.

Safe to re-run. A park that already carries the tag is simply skipped
(apply_tag's own INSERT OR IGNORE makes this a no-op anyway), so running
this again after a new park gets added to the library just catches it up.

Usage:
    python3 scripts/mark_parks_exercise.py               (apply)
    python3 scripts/mark_parks_exercise.py --dry-run      (list only)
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
from services             import tags
from services.db          import connect_standalone, init_schema
from services.place_kinds import find_parks



# ========================================================================
#   Applying the Tag
# ========================================================================

def main() -> int:
    """
    Applies the exercise tag to every park and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if not conn.execute("SELECT id FROM tags WHERE slug = 'exercise'").fetchone():
        print("No 'exercise' tag in the vocabulary -- check taxonomy.json.")
        conn.close()
        return 1

    parks = find_parks(conn)

    already_tagged = {
        row["id"] for row in conn.execute(
            "SELECT p.id FROM places p"
            " JOIN place_tags pt ON pt.place_id = p.id"
            " JOIN tags t ON t.id = pt.tag_id"
            " WHERE t.slug = 'exercise'"
        )
    }
    to_tag = [row for row in parks if row["id"] not in already_tagged]

    print(f"{len(parks)} places count as a park "
          f"({len(parks) - len(to_tag)} already tagged exercise, {len(to_tag)} to tag)\n")

    for row in sorted(to_tag, key=lambda r: r["name"]):
        print(f"    {row['name'][:60]:<62}-> exercise")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    for row in to_tag:
        tags.apply_tag(conn, row["id"], "exercise", source="bulk")

    print(f"\n  {len(to_tag)} places tagged exercise.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())