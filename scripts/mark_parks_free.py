# ========================================================================
#   About This File
# ========================================================================

"""
Applies the "free" tag to every park, except amusement parks.

Unlike mark_kid_friendly.py and mark_library_restrooms.py, there is no
raw Google fact column for "is this place free to enter". Free is
itself one of the five cost tags (free, price-1 through price-4), so
this script writes to place_tags directly via tags.apply_tag(), the
same function a manual chip click goes through, tagged source="bulk"
so it is never confused with something you clicked yourself.

What counts as a park lives in services/place_kinds.py, shared with the
other two bulk scripts. An amusement park is excluded when its
primary_type_label == "Amusement Park" (Google's own type, trusted
first), or, for a park Google has not typed yet, a name that literally
contains the phrase "amusement park" (see place_kinds.is_amusement_park).
A public park (or a state/city park) is free to enter; an amusement park
charges admission, so it does not get the tag.

Safe to re-run. A park that already carries the tag is simply skipped
(apply_tag's own INSERT OR IGNORE makes this a no-op anyway), so running
this again after a new park gets added to the library just catches it up.

Usage:
    python3 scripts/mark_parks_free.py               (apply)
    python3 scripts/mark_parks_free.py --dry-run      (list only)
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
from services.place_kinds import find_parks, is_amusement_park

PAID_TAG_SLUGS = ("price-1", "price-2", "price-3", "price-4")



# ========================================================================
#   Marking Free Parks
# ========================================================================

def main() -> int:
    """
    Applies the "free" tag to every non-amusement park and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success and 1 when the free tag is missing
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if not conn.execute("SELECT id FROM tags WHERE slug = 'free'").fetchone():
        print("No 'free' tag in the vocabulary -- check taxonomy.json.")
        conn.close()
        return 1

    all_parks = find_parks(conn)
    amusement = [row for row in all_parks if is_amusement_park(row)]
    parks     = [row for row in all_parks if not is_amusement_park(row)]

    already_free = {
        row["id"] for row in conn.execute(
            "SELECT p.id FROM places p"
            " JOIN place_tags pt ON pt.place_id = p.id"
            " JOIN tags t ON t.id = pt.tag_id"
            " WHERE t.slug = 'free'"
        )
    }
    conflicts = {
        row["id"]: row["slug"] for row in conn.execute(
            f"SELECT p.id, t.slug FROM places p"
            f" JOIN place_tags pt ON pt.place_id = p.id"
            f" JOIN tags t ON t.id = pt.tag_id"
            f" WHERE t.slug IN ({','.join('?' for _ in PAID_TAG_SLUGS)})",
            PAID_TAG_SLUGS,
        )
    }

    to_tag = [row for row in parks if row["id"] not in already_free]

    print(f"{len(all_parks)} places count as a park "
          f"({len(amusement)} amusement, excluded)\n")
    print(f"{len(parks)} non-amusement parks "
          f"({len(parks) - len(to_tag)} already tagged free, {len(to_tag)} to tag)\n")

    for row in sorted(to_tag, key=lambda r: r["name"]):
        flag = f"  [CONFLICT: already {conflicts[row['id']]}]" if row["id"] in conflicts else ""
        print(f"    {row['name'][:60]:<62}-> free{flag}")

    if amusement:
        print("\n  Excluded as amusement parks:")
        for row in sorted(amusement, key=lambda r: r["name"]):
            print(f"    {row['name']}")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    for row in to_tag:
        tags.apply_tag(conn, row["id"], "free", source="bulk")

    print(f"\n  {len(to_tag)} places tagged free.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())