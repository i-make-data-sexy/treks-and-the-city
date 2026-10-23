# ========================================================================
#   About This File
# ========================================================================

"""
Applies the "visited" tag to every place with a logged visit that lacks it.

log_visit() (see blueprints/main/routes.py) now applies the "visited" tag
alongside every new visit it logs, so a place's badge row picks up a
"visited" chip the moment it's marked visited (see the fix that added
this). That fix only runs on the NEXT visit logged, though; a place
already carrying a row in visits from before the fix existed has no
"visited" tag and never will unless something applies it after the fact.
This is that something: a one-time catch-up for the places the fix
landed too late for.

Writes to place_tags directly via tags.apply_tag(), the same function a
manual chip click goes through, tagged source="bulk" so it's never
confused with something clicked by hand.

Safe to re-run. A place that already carries the tag is simply skipped
(apply_tag's own INSERT OR IGNORE makes this a no-op anyway), so running
this again after another pre-fix visit turns up just catches it up too.

Usage:
    python3 scripts/backfill_visited_tag.py               (apply)
    python3 scripts/backfill_visited_tag.py --dry-run      (list only)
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

from services.config import get_config
from services        import tags
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Backfilling the Visited Tag
# ========================================================================

def main() -> int:
    """
    Applies the "visited" tag to every visited-but-untagged place, and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if not conn.execute("SELECT id FROM tags WHERE slug = 'visited'").fetchone():
        print("No 'visited' tag in the vocabulary -- check taxonomy.json.")
        conn.close()
        return 1

    to_tag = conn.execute(
        "SELECT DISTINCT p.id, p.name FROM places p"
        " JOIN visits v ON v.place_id = p.id"
        " WHERE NOT EXISTS ("
        "   SELECT 1 FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
        "   WHERE pt.place_id = p.id AND t.slug = 'visited'"
        " )"
    ).fetchall()

    print(f"{len(to_tag)} visited places are missing the 'visited' tag\n")

    for row in sorted(to_tag, key=lambda r: r["name"]):
        print(f"    {row['name'][:60]:<62}-> visited")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    for row in to_tag:
        tags.apply_tag(conn, row["id"], "visited", source="bulk")

    print(f"\n  {len(to_tag)} places tagged visited.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())