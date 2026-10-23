# ========================================================================
#   About This File
# ========================================================================

"""
Applies the "eat" tag to every place on the food lists.

Same mechanism as mark_parks_exercise.py: writes to place_tags through
tags.apply_tag() (the same function a manual chip click goes through),
tagged source="bulk". The lists are the food and drink lists, since
anywhere saved for food or drink is somewhere you go to eat.

List names are matched without regard to accents or case, since
"NYC Bookstores with Cafés" is stored with a decomposed accent (an e
followed by a combining mark), which a plain string comparison against
a typed "Cafes" or "Cafés" never matches.

Safe to re-run. A place that already carries the tag is simply skipped,
so running this again after new places land on these lists just catches
them up.

Usage:
    python3 scripts/mark_food_lists_eat.py               (apply)
    python3 scripts/mark_food_lists_eat.py --dry-run      (list only)
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys
import unicodedata
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.config import get_config
from services        import tags
from services.db     import connect_standalone, init_schema

TAG_SLUG   = "eat"

LIST_NAMES = [
    "NYC Restaurants",
    "NYC Coffee Shops",
    "NYC Rooftop Bars",
    "NYC Treats",
    "NYC Bookstores with Cafes",
    "NYC Food Courts",
    "NJ Restaurants",
    "NYC Food Carts",
    "NYC Picnic Areas",
]



# ========================================================================
#   Tagging the Food Lists
# ========================================================================

def fold(name: str) -> str:
    """
    Reduces a list name to a form that ignores accents and case

    Args:
        name (str): A list name as typed or as stored

    Returns:
        str: The name with accents stripped, casefolded, and trimmed
    """

    decomposed = unicodedata.normalize("NFKD", name or "")
    bare       = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return bare.casefold().strip()


def main() -> int:
    """
    Tags every place on the food lists eat and reports the changes

    Args:
        None

    Returns:
        int: Process exit code, 0 on success, 1 when the tag or a list is missing
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    print(f"Database: {config.DATABASE_PATH}\n")

    if not conn.execute("SELECT id FROM tags WHERE slug = ?", (TAG_SLUG,)).fetchone():
        print(f"No '{TAG_SLUG}' tag in the vocabulary -- restart the app so "
              "taxonomy.json seeds it, then re-run.")
        conn.close()
        return 1

    by_fold = {fold(row["name"]): row for row in conn.execute("SELECT id, name FROM lists")}
    wanted  = [fold(name) for name in LIST_NAMES]
    missing = [name for name, key in zip(LIST_NAMES, wanted) if key not in by_fold]

    if missing:
        print("These lists were not found, so nothing was written:")
        for name in missing:
            print(f"    {name}")
        conn.close()
        return 1

    list_ids     = [by_fold[key]["id"] for key in wanted]
    placeholders = ",".join("?" for _ in list_ids)

    places = conn.execute(
        "SELECT DISTINCT p.id, p.name FROM places p"
        " JOIN place_lists pl ON pl.place_id = p.id"
        f" WHERE pl.list_id IN ({placeholders})",
        list_ids,
    ).fetchall()

    already_tagged = {
        row["place_id"] for row in conn.execute(
            "SELECT pt.place_id FROM place_tags pt"
            " JOIN tags t ON t.id = pt.tag_id WHERE t.slug = ?",
            (TAG_SLUG,),
        )
    }
    to_tag = [row for row in places if row["id"] not in already_tagged]

    for key in wanted:
        row   = by_fold[key]
        count = conn.execute(
            "SELECT COUNT(*) FROM place_lists WHERE list_id = ?", (row["id"],)
        ).fetchone()[0]
        print(f"    {row['name']:<34}{count:>4} places")

    print(f"\n{len(places)} distinct places across these lists "
          f"({len(places) - len(to_tag)} already tagged {TAG_SLUG}, "
          f"{len(to_tag)} to tag)")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    for row in to_tag:
        tags.apply_tag(conn, row["id"], TAG_SLUG, source="bulk")

    print(f"\n  {len(to_tag)} places tagged {TAG_SLUG}.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())