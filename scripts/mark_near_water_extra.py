# ========================================================================
#   About This File
# ========================================================================

"""
Applies the "near water" tag using three signals the distance check misses

These are the signals mark_near_water.py's plotted-waterway distance check
does not cover: a lake mentioned in the place's own text, and simply being
on Governors Island or Roosevelt Island (both entirely surrounded by water,
so nothing on either needs a distance check at all).

Lake mentions: name, note, description, and generative_summary (the
same four fields the keyword-suggestion haystack already scans, per
suggest.py's "near water" entry, which now includes "lake"), matched on
a whole word via suggest.py's own matches_keyword so "lake" does not
also fire on some unrelated word that happens to contain it.

Governors Island: no reliable name or address match exists in the data
(Google's own formattedAddress for the one resolved entry there points
at the Manhattan ferry terminal, not the island), so this is a small,
hand-checked coordinate box instead, verified against every place
Google has resolved on the island so far.

Roosevelt Island: address (and, as a fallback, name) containing
"Roosevelt Island" is reliable here, since Roosevelt Island carries its
own distinct ZIP code and neighborhood name in Google's formatted
address rather than being folded into Manhattan or Queens.

Safe to re-run. A place that already carries the tag is simply skipped
(apply_tag's own INSERT OR IGNORE makes this a no-op anyway).

Usage:
    python3 scripts/mark_near_water_extra.py               (apply)
    python3 scripts/mark_near_water_extra.py --dry-run      (list only)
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
from services         import tags
from services.db      import connect_standalone, init_schema
from services.suggest import matches_keyword

GOVERNORS_ISLAND_BOX = {"min_lat": 40.686, "max_lat": 40.698,
                        "min_lng": -74.022, "max_lng": -74.010}

TEXT_FIELDS          = ("name", "note", "description", "generative_summary")



# ========================================================================
#   Finding Water-Adjacent Places
# ========================================================================

def find_lake_mentions(conn: sqlite3.Connection) -> list:
    """
    Finds every place whose name, note, description, or AI summary mentions a lake as a whole word

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows, each tagged reason="mentions a lake"
    """

    rows = [
        dict(row) for row in conn.execute(
            "SELECT id, name, note, description, generative_summary FROM places"
            " WHERE " + " OR ".join(
                f"{f} LIKE '%lake%' COLLATE NOCASE" for f in TEXT_FIELDS
            )
        )
    ]

    matches = []
    for row in rows:
        blob = " ".join((row[f] or "") for f in TEXT_FIELDS).lower()
        if matches_keyword(blob, "lake"):
            row["reason"] = "mentions a lake"
            matches.append(row)

    return matches


def find_governors_island(conn: sqlite3.Connection) -> list:
    """
    Finds every place inside the hand-checked Governors Island box

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows, each tagged reason="on Governors Island"
    """

    box  = GOVERNORS_ISLAND_BOX
    rows = [
        dict(row) for row in conn.execute(
            "SELECT id, name FROM places"
            " WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
            (box["min_lat"], box["max_lat"], box["min_lng"], box["max_lng"]),
        )
    ]
    for row in rows:
        row["reason"] = "on Governors Island"
    return rows


def find_roosevelt_island(conn: sqlite3.Connection) -> list:
    """
    Finds every place whose address (or, failing that, name) says Roosevelt Island

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows, each tagged reason="on Roosevelt Island"
    """

    rows = [
        dict(row) for row in conn.execute(
            "SELECT id, name FROM places WHERE"
            " address LIKE '%Roosevelt Island%' COLLATE NOCASE"
            " OR name LIKE '%Roosevelt Island%' COLLATE NOCASE"
        )
    ]
    for row in rows:
        row["reason"] = "on Roosevelt Island"
    return rows


def main() -> int:
    """
    Applies "near water" for the three signals above, and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success, 1 when the near-water tag is missing
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    if not conn.execute("SELECT id FROM tags WHERE slug = 'near-water'").fetchone():
        print("No 'near-water' tag in the vocabulary -- check taxonomy.json.")
        conn.close()
        return 1

    seen = {}
    for row in (find_lake_mentions(conn) + find_governors_island(conn)
                + find_roosevelt_island(conn)):
        seen.setdefault(row["id"], row)
    matches = list(seen.values())

    already_tagged = {
        row["id"] for row in conn.execute(
            "SELECT p.id FROM places p"
            " JOIN place_tags pt ON pt.place_id = p.id"
            " JOIN tags t ON t.id = pt.tag_id"
            " WHERE t.slug = 'near-water'"
        )
    }
    to_tag = [row for row in matches if row["id"] not in already_tagged]

    print(f"{len(matches)} places match a lake mention, Governors Island, or "
          f"Roosevelt Island ({len(matches) - len(to_tag)} already tagged, "
          f"{len(to_tag)} to tag)\n")

    for row in sorted(to_tag, key=lambda r: (r["reason"], r["name"])):
        print(f"    {row['name'][:50]:<52}({row['reason']}) -> near water")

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