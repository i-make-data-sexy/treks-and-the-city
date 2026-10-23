# ========================================================================
#   About This File
# ========================================================================

"""
Turns every Google-confirmed amenity fact into a real, filterable tag.

suggest.py's google_tag_overrides() already suggests these on the
tagging screen (a chip you still have to click), but a suggestion never
shows up in a tag filter until someone clicks it, and most of them
never get clicked. This is the bulk-apply half: for every place where
Google's own field is confirmed true, it writes the matching tag
directly via tags.apply_tag(), the same function a manual chip click
goes through, tagged source="bulk".

AMENITY_TAG_MAP is the single map both this script and
google_tag_overrides() describe in their own words. Keep the two in
step by hand when either changes, since they read from different files
for good reason (one is suggestion logic, one is a one-time-per-place
backfill).

Safe to re-run. A place that already carries the tag is simply skipped
(apply_tag's own INSERT OR IGNORE makes this a no-op anyway), so running
this again after new places get resolved or enriched just catches them
up. Run it any time after a resolve/backfill pass.

Usage:
    python3 scripts/mark_amenity_tags.py               (apply)
    python3 scripts/mark_amenity_tags.py --dry-run      (list only)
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

# Maps column -> (tag slug, label for the report)
AMENITY_TAG_MAP = {
    "serves_coffee":         ("caffeine", "serves coffee"),
    "serves_alcohol":        ("alcohol", "serves alcohol"),
    "good_for_children":     ("kid-friendly", "good for children"),
    "restroom":              ("has-restrooms", "has a restroom"),
    "outdoor_seating":       ("outdoor-seating", "outdoor seating"),
    "delivery":              ("delivery", "delivery"),
    "takeout":               ("takeout", "takeout"),
    "dine_in":               ("dine-in", "dine-in"),
    "reservable":            ("reservations", "reservations"),
    "allows_dogs":           ("dog-friendly", "allows dogs"),
    "wheelchair_accessible": ("wheelchair-accessible", "wheelchair accessible entrance"),
}



# ========================================================================
#   Applying the Tags
# ========================================================================

def main() -> int:
    """
    Applies every amenity tag to every place Google confirms it for and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    missing_tags = [
        slug for slug, _ in AMENITY_TAG_MAP.values()
        if not conn.execute("SELECT id FROM tags WHERE slug = ?", (slug,)).fetchone()
    ]
    if missing_tags:
        print(f"Missing from the vocabulary, check taxonomy.json: {missing_tags}")
        conn.close()
        return 1

    total_to_tag = 0

    for column, (slug, label) in AMENITY_TAG_MAP.items():
        rows = [
            dict(row) for row in conn.execute(
                f"SELECT id, name FROM places WHERE {column} = 1 ORDER BY name"
            )
        ]
        already = {
            row["id"] for row in conn.execute(
                "SELECT p.id FROM places p"
                " JOIN place_tags pt ON pt.place_id = p.id"
                " JOIN tags t ON t.id = pt.tag_id"
                " WHERE t.slug = ?", (slug,),
            )
        }
        to_tag = [row for row in rows if row["id"] not in already]
        total_to_tag += len(to_tag)

        print(f"{slug:<24} ({label}): {len(rows)} confirmed, "
              f"{len(rows) - len(to_tag)} already tagged, {len(to_tag)} to tag")

        if not dry_run:
            for row in to_tag:
                tags.apply_tag(conn, row["id"], slug, source="bulk")

    if dry_run:
        print(f"\n  --dry-run: {total_to_tag} places would be newly tagged, nothing written.")
    else:
        print(f"\n  {total_to_tag} places newly tagged across every amenity.")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())