# ========================================================================
#   About This File
# ========================================================================

"""
Merges a bundle from scripts/export_places.py into this app's database.

The second half of moving places between the local, staging and
production libraries. See export_places.py for why this is a merge
rather than a copy.

Nothing here is destructive. Every place goes through
importers.write_records, the same writer every Takeout import uses, which
recognises a place the target already has by its Google place id and
fills in blanks on it rather than overwriting what is there. Lists are
upserted by name, tags applied by slug. So running it twice changes
nothing the second time, and a place that already exists in the target
keeps its own notes, visits and tags.

Google enrichment (ratings, hours, descriptions, and the rest of
resolver.PLACE_DETAIL_FIELDS) travels too, filled in the same blanks-only
way as everything else here. A place already enriched on one environment
has no blanks for resolver.backfill_place_details() to skip on another,
so merging the details here is the only way they reach it; re-fetching
them per environment instead is a paid Enterprise + Atmosphere call for
data already on file. A place still missing details everywhere is
untouched by this and picked up normally by the next backfill run.

Usage:

    # Always look first
    python3 scripts/import_places.py finds.json --dry-run

    # Then merge
    python3 scripts/import_places.py finds.json
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import json
import sqlite3
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.config   import get_config
from services          import importers, tags, tombstones, walk_sync
from services.db       import connect_standalone, init_schema
from services.resolver import PLACE_DETAIL_FIELDS

DETAIL_FIELDS = tuple(f for f in PLACE_DETAIL_FIELDS if f != "address")



# ========================================================================
#   Merging a Bundle
# ========================================================================

def plan(conn: sqlite3.Connection, places: list) -> dict:
    """
    Works out what the merge would do, without doing any of it

    Args:
        conn (sqlite3.Connection): Open connection to the target database
        places (list): The bundle's places

    Returns:
        dict: {"new": [...], "existing": [...], "missing_lists": [...], "missing_tags": [...]}
    """

    new, existing = [], []

    for place in places:
        record = _record_for(place)
        if importers.find_existing_place(conn, record):
            existing.append(place)
        else:
            new.append(place)

    have_lists = {
        row["name"].lower() for row in conn.execute("SELECT name FROM lists")
    }
    want_lists    = {name for p in places for name in p.get("lists") or []}
    missing_lists = sorted(n for n in want_lists if n.lower() not in have_lists)

    have_tags    = {row["slug"] for row in conn.execute("SELECT slug FROM tags")}
    want_tags    = {slug for p in places for slug in p.get("tags") or []}
    missing_tags = sorted(want_tags - have_tags)

    return {"new": new, "existing": existing,
            "missing_lists": missing_lists, "missing_tags": missing_tags}


def _record_for(place: dict) -> dict:
    """
    Turns one bundled place into a normalized importer record

    Args:
        place (dict): One place from the bundle

    Returns:
        dict: A record importers.write_records understands
    """

    record = importers.build_record(
        name     = place.get("name") or "Untitled place",
        note     = place.get("note") or "",
        maps_url = place.get("maps_url") or "",
        address  = place.get("address") or "",
        lat      = place.get("lat"),
        lng      = place.get("lng"),
        saved_at = place.get("saved_at"),
    )

    record["place_id"] = place.get("place_id") or record["place_id"]
    record["cid"]      = place.get("cid") or record["cid"]
    return record


def merge(conn: sqlite3.Connection, places: list) -> dict:
    """
    Writes the bundle into the target database

    Args:
        conn (sqlite3.Connection): Open connection to the target database
        places (list): The bundle's places

    Returns:
        dict: Counts of what happened
    """

    counts = {"created": 0, "updated": 0, "linked": 0, "tagged": 0,
              "lists_made": 0, "vouched": 0, "details_filled": 0}

    by_list = {}
    for place in places:
        for name in place.get("lists") or ["Chat finds"]:
            by_list.setdefault(name, []).append(place)

    existing_lists = {
        row["name"].lower() for row in conn.execute("SELECT name FROM lists")
    }

    for list_name, members in sorted(by_list.items()):
        members = [p for p in members if not tombstones.blocks(conn, p)]
        if not members:
            continue

        if list_name.lower() not in existing_lists:
            counts["lists_made"] += 1

        list_id = importers.upsert_list(conn, list_name, "saved_list", "merge")
        stats   = importers.write_records(
            conn, [_record_for(p) for p in members], list_id,
        )
        counts["created"] += stats["created"]
        counts["updated"] += stats["updated"]
        counts["linked"] += stats["linked"]

    for place in places:
        row_id = importers.find_existing_place(conn, _record_for(place))
        if not row_id or not place.get("review_status"):
            continue

        conn.execute(
            """
            UPDATE places SET
                review_status = COALESCE(review_status, ?),
                match_score   = COALESCE(match_score, ?),
                resolved_name = COALESCE(resolved_name, ?)
            WHERE id = ?
            """,
            (place.get("review_status"), place.get("match_score"),
             place.get("resolved_name"), row_id),
        )
        counts["vouched"] += 1

    for place in places:
        if not place.get("details_fetched_at"):
            continue

        row_id = importers.find_existing_place(conn, _record_for(place))
        if not row_id:
            continue

        already_had = conn.execute(
            "SELECT details_fetched_at FROM places WHERE id = ?", (row_id,)
        ).fetchone()["details_fetched_at"]

        assignments = ", ".join(
            f"{field} = COALESCE({field}, ?)" for field in DETAIL_FIELDS
        )
        conn.execute(
            f"""
            UPDATE places SET
                {assignments},
                details_fetched_at = COALESCE(details_fetched_at, ?),
                business_status = COALESCE(business_status, ?)
            WHERE id = ?
            """,
            (*[place.get(field) for field in DETAIL_FIELDS],
             place.get("details_fetched_at"), place.get("business_status"),
             row_id),
        )
        if not already_had:
            counts["details_filled"] += 1

    # Tags after the places exist
    for place in places:
        slugs = place.get("tags") or []
        if not slugs:
            continue

        place_row_id = importers.find_existing_place(conn, _record_for(place))
        if not place_row_id:
            continue

        for slug in slugs:
            tags.apply_tag(conn, place_row_id, slug)
            counts["tagged"] += 1

    conn.commit()
    return counts


def main() -> None:
    """
    Parses the arguments and runs the merge

    Args:
        None

    Returns:
        None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", help="The JSON file scripts/export_places.py wrote")
    parser.add_argument("--database", help="Target database, defaults to this app's own")
    parser.add_argument("--dry-run", action="store_true",
                        help="Report what would happen and write nothing")
    args = parser.parse_args()

    data        = json.loads(Path(args.bundle).read_text())
    places      = data.get("places") or []
    stones      = data.get("deleted") or []
    walks       = data.get("walks") or []
    walk_stones = data.get("deleted_walks") or []
    if not places and not stones and not walks and not walk_stones:
        print("Bundle holds nothing -- nothing to do")
        return

    config = get_config()
    path   = args.database or config.DATABASE_PATH
    conn   = connect_standalone(path)
    init_schema(conn)

    print(f"Bundle : {args.bundle} ({len(places)} places, exported {data.get('exported_at')})")
    print(f"Target : {path}\n")

    if stones and not args.dry_run:
        applied = tombstones.apply(conn, stones)
        print(f"  deletions: {applied['filed']} new here,"
              f" {applied['removed']} places removed,"
              f" {applied['outranked']} undone by a later re-save")
    elif stones:
        unseen = [
            s for s in stones
            if not tombstones.is_deleted(conn, s.get("place_id"), s.get("cid"),
                                         name=s.get("name"),
                                         lat=s.get("lat"), lng=s.get("lng"))
        ]
        print(f"  {len(unseen)} deletions this library has not seen yet")

    report = plan(conn, places)
    print(f"  {len(report['new'])} would be added")
    print(f"  {len(report['existing'])} already there, and would be left alone")

    if report["missing_lists"]:
        print(f"  lists that would be created: {', '.join(report['missing_lists'])}")
    unvouched = [p for p in places if not p.get("review_status")]
    if unvouched:
        print(f"  {len(unvouched)} carry no confirmed match, so they will land in the"
              f" review queue rather than on the map")
    if report["missing_tags"]:
        print(f"  tags this database does not know, which will be skipped: "
              f"{', '.join(report['missing_tags'])}")

    for place in report["new"][:10]:
        print(f"      + {place['name']}")
    if len(report["new"]) > 10:
        print(f"      ... and {len(report['new']) - 10} more")

    if walks:
        print(f"\n  {len(walks)} walk(s) in the bundle")
    if walk_stones:
        print(f"  {len(walk_stones)} walk deletion(s) in the bundle")

    if args.dry_run:
        print("\n(dry run, nothing written)")
        return

    counts = merge(conn, places)
    print(f"\nDone. created {counts['created']}, filled in {counts['updated']},"
          f" list links {counts['linked']}, tags applied {counts['tagged']},"
          f" lists created {counts['lists_made']},"
          f" map-ready {counts['vouched']},"
          f" Google details filled {counts['details_filled']}")
    print("\nA place still missing Google details (rating, hours, and the rest)"
          " after this -- because no environment had fetched them yet -- is"
          " picked up normally by scripts/resolve_places.py or the backfill.")

    if walk_stones:
        applied = walk_sync.apply_walk_tombstones(conn, walk_stones)
        print(f"\nWalk deletions: {applied['filed']} new here,"
              f" {applied['removed']} walks removed,"
              f" {applied['outranked']} undone by a later edit")

    if walks:
        statuses      = {}
        skipped_stops = 0
        for walk in walks:
            result = walk_sync.merge_incoming_walk(conn, walk)
            statuses[result["status"]] = statuses.get(result["status"], 0) + 1
            skipped_stops += result["skipped_stops"]
        print(f"\nWalks: {statuses.get('new', 0)} new, {statuses.get('updated', 0)} updated,"
              f" {statuses.get('outranked', 0)} left alone (this copy is newer),"
              f" {statuses.get('blocked', 0)} blocked by a tombstone")
        if skipped_stops:
            print(f"  {skipped_stops} stop(s) skipped for now (their place has not"
                  f" arrived here yet)")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()