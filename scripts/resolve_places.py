# ========================================================================
#   About This File
# ========================================================================

"""
Resolves saved places to real coordinates using Places API (New).

Safe to stop and re-run. A place that already has coordinates is never
looked up again, so an interrupted run picks up where it left off.

Usage:
    python3 scripts/resolve_places.py --list "Hiking Trails"
    python3 scripts/resolve_places.py --limit 50
    python3 scripts/resolve_places.py            (everything still missing)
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
from services        import resolver
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Resolving Places
# ========================================================================

def parse_args(argv: list) -> dict:
    """
    Reads the command line into options

    Args:
        argv (list): Arguments after the script name

    Returns:
        dict: Keys list_name and limit, either of which may be None
    """

    options = {"list_name": None, "limit": None}

    for index, arg in enumerate(argv):
        if arg == "--list" and index + 1 < len(argv):
            options["list_name"] = argv[index + 1]
        elif arg == "--limit" and index + 1 < len(argv):
            try:
                options["limit"] = int(argv[index + 1])
            except ValueError:
                pass

    return options


def main() -> int:
    """
    Runs a resolve pass and reports what happened

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    config = get_config()

    if not config.GOOGLE_MAPS_API_KEY:
        print("No GOOGLE_MAPS_API_KEY in .env. Run scripts/check_api_key.py first.")
        return 1

    options = parse_args(sys.argv[1:])
    conn    = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    list_id = None
    if options["list_name"]:
        row = conn.execute(
            "SELECT id, name FROM lists WHERE name = ? COLLATE NOCASE",
            (options["list_name"],),
        ).fetchone()

        if not row:
            print(f"No list called {options['list_name']!r}")
            return 1

        list_id = row["id"]
        print(f"Resolving places on {row['name']!r}\n")
    else:
        scope = f"up to {options['limit']}" if options["limit"] else "every"
        print(f"Resolving {scope} place still missing coordinates\n")

    pending = resolver.pending_places(conn, list_id, options["limit"])
    print(f"  {len(pending)} to look up, one API call each\n")

    def progress(row: dict, result: dict, confidence: float) -> None:
        """
        Prints one line per place as it is resolved

        Args:
            row (dict): The place row that was looked up
            result (dict): The lookup outcome, carrying a status
            confidence (float): How confident the match is

        Returns:
            None
        """

        if result["status"] == "from_name":
            print(f"    coords  {row['name'][:36]:<38}read from the name")
            return

        if result["status"] != "ok":
            detail = result.get("detail", "")
            print(f"    {result['status']:<8} {row['name'][:36]:<38}{detail[:40]}")
            return

        flag = "" if confidence >= 0.6 else "   <- check"
        print(f"    {confidence:>4.2f}    {row['name'][:36]:<38}"
              f"{(result['name'] or '')[:30]}{flag}")

    stats = resolver.resolve(conn, config.GOOGLE_MAPS_API_KEY, list_id,
                             options["limit"], on_progress=progress)

    print(f"\n  {stats['resolved']} resolved confidently")
    if stats["from_name"]:
        print(f"  {stats['from_name']} read straight from a coordinate name, no call")
    if stats["duplicates"]:
        print(f"  {stats['duplicates']} were duplicates of a place already here")
    if stats["needs_review"]:
        print(f"  {stats['needs_review']} matched a different name, worth checking")
    if stats["not_found"]:
        print(f"  {stats['not_found']} returned no result")
    if stats["errors"]:
        print(f"  {stats['errors']} errored")
    print(f"  {stats['calls']} API calls made")

    remaining = len(resolver.pending_places(conn))
    print(f"  {remaining} places still without coordinates")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())