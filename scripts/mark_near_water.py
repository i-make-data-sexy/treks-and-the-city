# ========================================================================
#   About This File
# ========================================================================

"""
Applies the "near water" tag to every place within THRESHOLD_METERS of
one of the hand-plotted waterways in services/waterways.py.

Only evaluated for places within LOCAL_RADIUS_MILES of NYC (reusing
resolver.distance_from_nyc, the same "is this place local" measure the
resolver already uses to decide whether to bias a lookup toward NYC).
The plotted waterways only cover the NYC metro area and the immediate
New Jersey waterfront, so a place upstate, in Connecticut, in the
Poconos, or overseas gets no geometric read here at all, so it keeps
relying on the existing name/note/description/AI-summary keyword match
instead (see suggest.py's "near water" entry), which is not restricted
by geography.

THRESHOLD_METERS defaults to 480m (~0.3 miles): close enough to read as
genuinely on or immediately alongside the water, not just a few blocks
from it. Adjust and re-run if that reads too loose or too tight once you
see the list.

Safe to re-run. A place that already carries the tag is simply skipped
(apply_tag's own INSERT OR IGNORE makes this a no-op anyway), so running
this again after new places resolve just catches them up.

Usage:
    python3 scripts/mark_near_water.py                (apply)
    python3 scripts/mark_near_water.py --dry-run       (list only)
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

from config             import get_config
from services           import tags
from services.db        import connect_standalone, init_schema
from services.resolver  import distance_from_nyc
from services.waterways import distance_to_water_meters

THRESHOLD_METERS   = 480
LOCAL_RADIUS_MILES = 50



# ========================================================================
#   Marking Places Near Water
# ========================================================================

def main() -> int:
    """
    Applies the "near water" tag to every qualifying place, and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if not conn.execute("SELECT id FROM tags WHERE slug = 'near-water'").fetchone():
        print("No 'near-water' tag in the vocabulary -- check taxonomy.json.")
        conn.close()
        return 1

    rows = [
        dict(row) for row in conn.execute(
            "SELECT id, name, lat, lng FROM places WHERE lat IS NOT NULL"
        )
    ]

    already_tagged = {
        row["id"] for row in conn.execute(
            "SELECT p.id FROM places p"
            " JOIN place_tags pt ON pt.place_id = p.id"
            " JOIN tags t ON t.id = pt.tag_id"
            " WHERE t.slug = 'near-water'"
        )
    }

    candidates = []
    for row in rows:
        miles = distance_from_nyc(row["lat"], row["lng"])
        if miles is None or miles > LOCAL_RADIUS_MILES:
            continue

        meters = distance_to_water_meters(row["lat"], row["lng"])
        if meters is not None and meters <= THRESHOLD_METERS:
            row["meters"] = meters
            candidates.append(row)

    to_tag = [row for row in candidates if row["id"] not in already_tagged]

    print(f"{len(candidates)} places are within {THRESHOLD_METERS}m of a plotted "
          f"waterway ({len(candidates) - len(to_tag)} already tagged, "
          f"{len(to_tag)} to tag)\n")

    for row in sorted(to_tag, key=lambda r: r["meters"]):
        print(f"    {row['name'][:50]:<52}{row['meters']:>5.0f}m -> near water")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    for row in to_tag:
        tags.apply_tag(conn, row["id"], "near-water", source="bulk")

    print(f"\n  {len(to_tag)} places tagged near water.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())