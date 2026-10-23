# ========================================================================
#   About This File
# ========================================================================

"""
Asks Google which of your saved places have closed.

Only checks places already resolved to a Google place id, and skips
anything checked in the last 90 days, so re-running is cheap.

Usage:
    python3 scripts/check_closures.py --limit 50
    python3 scripts/check_closures.py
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
from services        import closures
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Checking for Closures
# ========================================================================

def main() -> int:
    """
    Runs a closure check and reports what it found

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    config = get_config()

    if not config.GOOGLE_MAPS_API_KEY:
        print("No GOOGLE_MAPS_API_KEY in .env.")
        return 1

    limit = None
    if "--limit" in sys.argv:
        try:
            limit = int(sys.argv[sys.argv.index("--limit") + 1])
        except (IndexError, ValueError):
            pass

    conn = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    todo = closures.pending_checks(conn, limit)
    print(f"Checking {len(todo)} places, one API call each\n")

    def progress(row: dict, result: dict) -> None:
        """
        Prints a line only for places that turn out to be closed, or that errored

        Args:
            row (dict): The place row that was checked
            result (dict): The lookup outcome, carrying status or error

        Returns:
            None
        """

        if result.get("error"):
            print(f"    error   {row['name'][:44]}: {result['error']}")
            return

        if result["status"] in closures.CLOSED_STATUSES:
            label = closures.LABELS[result["status"]]
            print(f"    {label:<20} {row['name'][:44]}")

    stats = closures.check_all(conn, config.GOOGLE_MAPS_API_KEY, limit,
                               on_progress=progress)

    print(f"\n  {stats['checked']} checked")
    print(f"  {stats['open']} still open")
    print(f"  {stats['closed_permanently']} permanently closed")
    print(f"  {stats['closed_temporarily']} temporarily closed")
    if stats["errors"]:
        print(f"  {stats['errors']} errored")

    total = closures.closed_count(conn)
    if total:
        print(f"\n  {total} closed places waiting for you at /closures/")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())