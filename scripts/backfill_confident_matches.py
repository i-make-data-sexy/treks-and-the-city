# ========================================================================
#   About This File
# ========================================================================

"""
Marks every unreviewed place with an unambiguous Google identity as reviewed

The point is that such a place then draws a pin.

A place ends up with review_status and match_score both NULL in two very
different ways, and this script only means to fix one of them. The
review screen's own "weak" bucket (see resolver.needs_review()) is a
match_score that came back low from a NAME search Google had to guess
at, and that one stays flagged on purpose. The bucket this script targets
never went through name-guessing at all: it has a real place_id AND real
coordinates, meaning the identity came from an unambiguous source (a
live Google Place Details lookup by id, or a Maps link that already
carried one) with nothing to score in the first place. A place like
that is exactly as confirmed as one where someone clicked Accept on the
review screen by hand, so it should read that way.

blueprints/chat/routes.py's api_add() now calls resolver.accept() on
every new chat-added place for the same reason, going forward. This is
the one-time catch-up for everything added before that fix landed.
"Taco Vida" (place_id, lat/lng, and a 5-star rating all on file, added
hours before the fix shipped) is the case that surfaced it.

Writes via resolver.accept(), the same function the Review screen's own
Accept button calls, so a place backfilled here is indistinguishable
from one reviewed by hand.

Safe to re-run. The WHERE clause only ever matches a row that still has
both review_status and match_score unset, so a place accept() already
touched (this run or a real review) is never revisited.

Usage:
    python3 scripts/backfill_confident_matches.py               (apply)
    python3 scripts/backfill_confident_matches.py --dry-run      (list only)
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
from services        import place_review
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Backfilling Confident Matches
# ========================================================================

def main() -> int:
    """
    Marks every unambiguously identified, never-reviewed place as reviewed and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    to_accept = conn.execute(
        "SELECT id, name, address FROM places"
        " WHERE place_id IS NOT NULL AND lat IS NOT NULL"
        "   AND review_status IS NULL AND match_score IS NULL"
    ).fetchall()

    print(f"{len(to_accept)} places have a confirmed Google identity but were never reviewed\n")

    for row in sorted(to_accept, key=lambda r: r["name"]):
        where = f" ({row['address']})" if row["address"] else ""
        print(f"    {row['name'][:60]:<62}{where}")

    if dry_run:
        print("\n  --dry-run: nothing written.")
        conn.close()
        return 0

    for row in to_accept:
        place_review.accept(conn, row["id"])

    print(f"\n  {len(to_accept)} places marked reviewed -- they'll draw a pin now.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())