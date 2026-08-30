"""
Fetches Google's "About" summary for places resolved before it existed.

Safe to stop and re-run. A place that already has a description is never
looked up again, so an interrupted run picks up where it left off. Each
call costs the Enterprise + Atmosphere SKU rather than the cheaper Pro
tier resolving normally uses, so run this deliberately rather than as
part of every deploy.

Usage:
    python3 scripts/backfill_descriptions.py --limit 20     (a small trial)
    python3 scripts/backfill_descriptions.py --tagged-only  (only what you have tagged)
    python3 scripts/backfill_descriptions.py                (everything missing)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import get_config
from services import resolver
from services.db import connect_standalone, init_schema


def parse_args(argv):
    """
    Reads the command line into options.

    Args:
        argv (list): Arguments after the script name

    Returns:
        dict: Key limit, or None for everything missing
    """
    options = {"limit": None, "only_tagged": False}

    for index, arg in enumerate(argv):
        if arg == "--limit" and index + 1 < len(argv):
            try:
                options["limit"] = int(argv[index + 1])
            except ValueError:
                pass
        elif arg == "--tagged-only":
            options["only_tagged"] = True

    return options


def main():
    """
    Runs a backfill pass and reports what happened.

    Returns:
        int: Process exit code, 0 on success
    """
    config = get_config()

    if not config.GOOGLE_MAPS_API_KEY:
        print("No GOOGLE_MAPS_API_KEY in .env. Run scripts/check_api_key.py first.")
        return 1

    options = parse_args(sys.argv[1:])
    conn = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    count_sql = "SELECT COUNT(*) FROM places WHERE place_id IS NOT NULL AND description IS NULL"
    if options["only_tagged"]:
        count_sql += (" AND EXISTS (SELECT 1 FROM place_tags pt"
                      "              WHERE pt.place_id = places.id)")
    pending = conn.execute(count_sql).fetchone()[0]

    scope = f"up to {options['limit']}" if options["limit"] else "every"
    tagged_note = ", tagged places only," if options["only_tagged"] else ""
    print(f"Backfilling descriptions for {scope} place still missing one{tagged_note}")
    print(f"  {pending} places qualify, one API call each, "
          f"at the Enterprise + Atmosphere rate\n")

    def progress(row, result):
        """
        Prints one line per place as it is looked up.
        """
        if result["status"] != "ok":
            detail = result.get("detail", "")
            print(f"    {result['status']:<12} {row['name'][:36]:<38}{detail[:40]}")
            return

        found = result.get("description")
        label = found[:50] + "..." if found and len(found) > 50 else (found or "(none on file)")
        print(f"    {'found' if found else 'empty':<12} {row['name'][:36]:<38}{label}")

    stats = resolver.backfill_descriptions(conn, config.GOOGLE_MAPS_API_KEY,
                                           options["limit"], on_progress=progress,
                                           only_tagged=options["only_tagged"])

    print(f"\n  {stats['found']} descriptions found and saved")
    print(f"  {stats['empty']} places had nothing on file")
    if stats["errors"]:
        print(f"  {stats['errors']} errored")
    print(f"  {stats['calls']} API calls made")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
