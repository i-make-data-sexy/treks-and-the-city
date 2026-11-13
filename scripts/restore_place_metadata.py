# ========================================================================
#   About This File
# ========================================================================

"""
Restores one place's tags, list memberships, and enrichment row from a
backup onto a different, current place row.

Built for The Plaza Hotel: the row carrying its real Google identity
(place_id, rating, hours) was deleted by The Plaza Food Hall's
tombstone on 2026-11-12 and had to be re-added from scratch, which
left its 10 tags, its 2 list memberships, and its enrichment row
behind on the old, now-gone row. This finds them in a backup taken
before the deletion and copies them onto the new row.

It is additive only. A tag or list membership the new row already has
is left alone; only what is missing gets added. An enrichment row is
copied across ONLY when the new row has none at all -- it is never
used to overwrite one.

Nothing is written without a backup of the target database first.

Usage:

    python3 scripts/restore_place_metadata.py \\
        --from-db data/backups/places-20261112-204024-pre-plaza-fix.db \\
        --from-id 409 --to-id 1381 --dry-run

    python3 scripts/restore_place_metadata.py \\
        --from-db data/backups/places-20261112-204024-pre-plaza-fix.db \\
        --from-id 409 --to-id 1381
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib  import Path



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))



# ========================================================================
#   Reading the Source
# ========================================================================

def read_source(source_db: Path, source_id: int) -> dict:
    """
    Reads one place's tags, lists, and enrichment out of a backup

    Args:
        source_db (Path): The backup database
        source_id (int): The place row id inside it

    Returns:
        dict: {"tags", "lists", "enrichment"}, each possibly empty
    """

    conn = sqlite3.connect(f"file:{source_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    tags = [
        dict(row) for row in conn.execute(
            "SELECT t.slug, pt.source, pt.created_at"
            "  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
            " WHERE pt.place_id = ? ORDER BY t.slug",
            (source_id,),
        )
    ]
    lists = [
        row["name"] for row in conn.execute(
            "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
            " WHERE pl.place_id = ?",
            (source_id,),
        )
    ]
    enrichment = conn.execute(
        "SELECT * FROM enrichment WHERE place_id = ?", (source_id,)
    ).fetchone()

    conn.close()
    return {"tags": tags, "lists": lists,
            "enrichment": dict(enrichment) if enrichment else None}



# ========================================================================
#   Planning the Restore
# ========================================================================

def plan(conn: sqlite3.Connection, target_id: int, source: dict) -> dict:
    """
    Works out what is missing on the target and would be added

    Args:
        conn (sqlite3.Connection): Open connection to the target database
        target_id (int): The target place row id
        source (dict): read_source() output

    Returns:
        dict: {"tags", "lists", "enrichment"} -- what would be added
    """

    have_tags = {
        row[0] for row in conn.execute(
            "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
            " WHERE pt.place_id = ?",
            (target_id,),
        )
    }
    have_lists = {
        row[0] for row in conn.execute(
            "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
            " WHERE pl.place_id = ?",
            (target_id,),
        )
    }
    has_enrichment = conn.execute(
        "SELECT 1 FROM enrichment WHERE place_id = ?", (target_id,)
    ).fetchone() is not None

    return {
        "tags":       [t for t in source["tags"] if t["slug"] not in have_tags],
        "lists":      [n for n in source["lists"] if n not in have_lists],
        "enrichment": source["enrichment"] if not has_enrichment else None,
    }



# ========================================================================
#   Applying and Verifying
# ========================================================================

def backup(database_path: Path) -> Path:
    """
    Copies the target database aside before anything is written

    Args:
        database_path (Path): The live database file

    Returns:
        Path: Where the copy was written
    """

    folder = database_path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)

    stamp  = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / f"places-{stamp}-pre-plaza-restore.db"
    shutil.copy2(database_path, target)
    return target


def apply_plan(conn: sqlite3.Connection, target_id: int, missing: dict) -> None:
    """
    Writes the missing tags, lists, and enrichment, committing only if the target then has all of them

    Args:
        conn (sqlite3.Connection): Open connection to the target database
        target_id (int): The target place row id
        missing (dict): plan() output

    Returns:
        None

    Raises:
        RuntimeError: When a post-write check finds something still missing
    """

    from services.importers import upsert_list

    conn.execute("BEGIN IMMEDIATE")
    try:
        for tag in missing["tags"]:
            tag_id = conn.execute(
                "SELECT id FROM tags WHERE slug = ?", (tag["slug"],)
            ).fetchone()
            if not tag_id:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO place_tags"
                " (place_id, tag_id, source, created_at)"
                " VALUES (?, ?, ?, ?)",
                (target_id, tag_id[0], tag["source"], tag["created_at"]),
            )

        for name in missing["lists"]:
            list_id = upsert_list(conn, name, "saved_list", "restore")
            conn.execute(
                "INSERT OR IGNORE INTO place_lists (place_id, list_id)"
                " VALUES (?, ?)",
                (target_id, list_id),
            )

        if missing["enrichment"]:
            fields = {k: v for k, v in missing["enrichment"].items()
                      if k != "place_id"}
            columns = ", ".join(["place_id"] + list(fields))
            marks   = ", ".join(["?"] * (len(fields) + 1))
            conn.execute(
                f"INSERT OR IGNORE INTO enrichment ({columns}) VALUES ({marks})",
                (target_id, *fields.values()),
            )

        plan_after = plan(conn, target_id, {
            "tags": missing["tags"], "lists": missing["lists"],
            "enrichment": missing["enrichment"],
        })
        if any(plan_after.values()):
            conn.rollback()
            raise RuntimeError(
                "aborted, nothing written: the target still lacks something"
                f" after writing it: {plan_after}"
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise



# ========================================================================
#   Reporting
# ========================================================================

def report(missing: dict) -> None:
    """
    Prints what would be added

    Args:
        missing (dict): plan() output

    Returns:
        None
    """

    print(f"Tags to add: {len(missing['tags'])}")
    for tag in missing["tags"]:
        print(f"  {tag['slug']} (source={tag['source']}, {tag['created_at']})")

    print(f"\nLists to add: {len(missing['lists'])}")
    for name in missing["lists"]:
        print(f"  {name}")

    print(f"\nEnrichment row to add: {'yes' if missing['enrichment'] else 'no'}")
    if missing["enrichment"]:
        print(f"  {missing['enrichment']}")



# ========================================================================
#   Command Line
# ========================================================================

def main() -> int:
    """
    Parses the command line, then reports on and optionally applies the restore

    Args:
        None

    Returns:
        int: The process exit status
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-db", required=True, help="the backup database")
    parser.add_argument("--from-id", required=True, type=int,
                        help="the place row id inside the backup")
    parser.add_argument("--to-db", help="the live database, defaults to this app's own")
    parser.add_argument("--to-id", required=True, type=int,
                        help="the current place row id to restore onto")
    parser.add_argument("--dry-run", action="store_true",
                        help="report without changing anything")
    args = parser.parse_args()

    to_db  = Path(args.to_db or str(ROOT / "data" / "places.db"))
    source = read_source(Path(args.from_db), args.from_id)

    conn = sqlite3.connect(str(to_db))
    conn.row_factory = sqlite3.Row

    missing = plan(conn, args.to_id, source)

    print(f"From: {args.from_db} (id={args.from_id})")
    print(f"To:   {to_db} (id={args.to_id})\n")
    report(missing)

    if not any(missing.values()):
        print("\nNothing to restore.")
    elif args.dry_run:
        print("\nDry run, nothing written.")
    else:
        saved = backup(to_db)
        print(f"\nBacked up to {saved}")
        apply_plan(conn, args.to_id, missing)
        print("Restored.")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    sys.exit(main())