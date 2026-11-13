# ========================================================================
#   About This File
# ========================================================================

"""
Exports saved places to a JSON bundle, to be merged into another copy of
the library.

The three databases (local, staging, and production) are separate files
that drift apart, because each is a real library someone has been using.
data/places.db is gitignored, so a deploy moves code and never data, and
copying one file over another would destroy whatever the target had that
the source did not (production is carrying visits that exist nowhere
else). So moving places between them is a MERGE, and this is its first
half: pull out what you want to move, as data.

The second half is scripts/import_places.py, which writes the bundle
through the same importer every Takeout file goes through, so a place
the target already has is recognised and skipped rather than duplicated.

Usage:

    # Everything saved since a date
    python3 scripts/export_places.py --since 2026-09-01 -o finds.json

    # One list by name
    python3 scripts/export_places.py --list "NYC Bridges" -o bridges.json

    # Look before you leap
    python3 scripts/export_places.py --since 2026-09-01 --dry-run
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib  import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.config   import get_config
from services.db       import connect_standalone
from services.resolver import PLACE_DETAIL_FIELDS

_DETAIL_COLUMNS = tuple(f for f in PLACE_DETAIL_FIELDS if f != "address") + (
    "details_fetched_at", "business_status",
)



# ========================================================================
#   Exporting Places
# ========================================================================

def fetch_places(
    conn:      sqlite3.Connection,
    since:     str | None = None,
    list_name: str | None = None,
) -> list:
    """
    Reads the places to export, with everything needed to rebuild them

    Args:
        conn (sqlite3.Connection): Open connection to the source database
        since (str | None): Only places created on or after this date, or None
        list_name (str | None): Only places on this list, or None

    Returns:
        list: Place dicts ready to serialize
    """

    clauses = ["p.excluded = 0", "p.duplicate_of IS NULL"]
    params  = []

    if since:
        clauses.append("date(p.created_at) >= date(?)")
        params.append(since)

    if list_name:
        clauses.append(
            "p.id IN (SELECT pl.place_id FROM place_lists pl"
            "          JOIN lists l ON l.id = pl.list_id"
            "         WHERE l.name = ? COLLATE NOCASE)"
        )
        params.append(list_name)

    detail_columns = ", ".join(f"p.{col}" for col in _DETAIL_COLUMNS)

    rows = conn.execute(
        f"""
        SELECT p.id, p.place_id, p.cid, p.name, p.note, p.address,
               p.lat, p.lng, p.maps_url, p.saved_at, p.created_at,
               -- Carried because the map hides a place until one of them
               -- vouches for it (see services/mapview.py: accepted, or a
               -- match score of 0.6+). Leave them behind and every merged
               -- place lands off the map and in the review queue instead,
               -- waiting to be re-confirmed by hand -- work that was
               -- already done once, in the library it came from.
               p.review_status, p.match_score, p.resolved_name,
               -- Google's own answers, so a backfill run on one
               -- environment reaches the others on the next sync
               -- instead of staying stranded where it ran.
               {detail_columns}
          FROM places p
         WHERE {' AND '.join(clauses)}
         ORDER BY p.created_at, p.id
        """,
        params,
    ).fetchall()

    places = []
    for row in rows:
        place    = dict(row)
        place_id = place.pop("id")

        place["lists"] = [
            r["name"] for r in conn.execute(
                "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
                " WHERE pl.place_id = ? ORDER BY l.name",
                (place_id,),
            )
        ]
        place["tags"] = [
            r["slug"] for r in conn.execute(
                "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ? ORDER BY t.slug",
                (place_id,),
            )
        ]
        places.append(place)

    return places


def summarize(places: list) -> None:
    """
    Prints what a bundle holds, so it can be read before it is moved

    Args:
        places (list): The places about to be exported

    Returns:
        None
    """

    identified = sum(1 for p in places if p["place_id"])
    lists      = sorted({name for p in places for name in p["lists"]})
    tags       = sorted({slug for p in places for slug in p["tags"]})

    print(f"  {len(places)} places")
    print(f"      {identified} carry a Google place id (the key the merge dedups on)")
    if len(places) - identified:
        print(f"      {len(places) - identified} do not, and will be matched by name")
    print(f"      across {len(lists)} list(s): {', '.join(lists) if lists else '(none)'}")
    print(f"      with {len(tags)} distinct tag(s)")
    for place in places[:8]:
        print(f"        - {place['name']}")
    if len(places) > 8:
        print(f"        ... and {len(places) - 8} more")


def main() -> None:
    """
    Parses the arguments and writes the bundle

    Args:
        None

    Returns:
        None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="Only places created on or after this date (YYYY-MM-DD)")
    parser.add_argument("--list", dest="list_name", help="Only places on this list")
    parser.add_argument("--all", action="store_true",
                        help="The whole library. What scripts/sync_library.py uses, "
                             "since a union needs to see everything to know what is missing")
    parser.add_argument("-o", "--out", help="Where to write the bundle")
    parser.add_argument("--database", help="Source database, defaults to this app's own")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print what would be exported and write nothing")
    args = parser.parse_args()

    if not args.since and not args.list_name and not args.all:
        parser.error("give --since, --list, or --all -- exporting the whole library "
                     "is easy to do by accident, so it has to be asked for by name")

    config = get_config()
    path   = args.database or config.DATABASE_PATH
    conn   = connect_standalone(path)

    print(f"Reading {path}")
    places = fetch_places(conn, since=args.since, list_name=args.list_name)

    from services      import tombstones, walk_sync
    from services.db   import migrate_schema
    from services.walks import init_walk_schema

    tombstones.heal(conn)
    tombstones.reconcile(conn)
    stones = tombstones.all_tombstones(conn)

    # An older database may lack walks' newer columns
    init_walk_schema(conn)
    migrate_schema(conn)
    walk_sync.backfill_walk_uids(conn)
    walk_sync.backfill_walk_edited_at(conn)
    walks        = walk_sync.walks_for_export(conn) if args.all else []
    walk_stones  = walk_sync.all_walk_tombstones(conn) if args.all else []

    if not places and not stones and not walks and not walk_stones:
        print("  nothing matched -- nothing to export")
        return

    if places:
        summarize(places)
    else:
        print(f"  no places matched, but {len(stones)} deletions to carry")

    if walks:
        print(f"  {len(walks)} walk(s)")

    if args.dry_run:
        print("\n(dry run, nothing written)")
        return

    if not args.out:
        parser.error("give -o/--out to say where the bundle should go")

    bundle = {
        "exported_at":   datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "source":        str(path),
        "filters":       {"since": args.since, "list": args.list_name},
        "places":        places,
        "deleted":       stones,
        "walks":         walks,
        "deleted_walks": walk_stones,
    }

    Path(args.out).write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n")
    print(f"\nWrote {args.out}" + (f" ({len(stones)} recorded deletions)" if stones else ""))



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()