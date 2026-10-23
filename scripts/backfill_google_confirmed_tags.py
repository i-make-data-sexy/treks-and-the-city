# ========================================================================
#   About This File
# ========================================================================

"""
Applies every tag Google has already confirmed for a place, wherever
that confirmation is sitting on the row unapplied.

resolver.save_place_details() calls suggest.apply_google_confirmed_
tags() itself the moment Google detail data is written, because a
confirmed Google fact is never a suggestion and so should never wait to
be shown as a chip on the tagging screen. That only covers the
NEXT Place Details fetch going forward. A place whose details were
saved by an earlier resolver.backfill_place_details() run, before that
call existed, has the confirmed field sitting right there on the row
(wheelchair_accessible, outdoor_seating, and the rest of
suggest.google_tag_overrides()) with no tag to show for it, so it still
surfaces as an unconfirmed suggestion on the tagging screen even though
Google already answered. This is that one-time catch-up.

Reads every place with details_fetched_at set (the marker that a Place
Details call was actually made for it) and applies whatever
google_tag_overrides() finds, via suggest.apply_google_confirmed_tags,
the exact same function save_place_details() calls, so a place
caught up here is indistinguishable from one applied through that
path from the start.

Safe to re-run. apply_tag()'s INSERT OR IGNORE means a tag already
applied is simply skipped, so running this again after another
backfill_place_details() run just catches up whatever's new.

Usage:
    python3 scripts/backfill_google_confirmed_tags.py               (apply)
    python3 scripts/backfill_google_confirmed_tags.py --dry-run      (list only)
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
from services        import suggest
from services.db     import connect_standalone, init_schema



# ========================================================================
#   Backfilling Tags
# ========================================================================

def main() -> int:
    """
    Applies every unapplied Google-confirmed tag across the library and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn   = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    rows = conn.execute(
        "SELECT * FROM places WHERE details_fetched_at IS NOT NULL"
    ).fetchall()

    total_places = 0
    total_tags   = 0

    for row in rows:
        place = dict(row)
        overrides, _suppressed = suggest.google_tag_overrides(place)

        if not overrides:
            continue

        applied_slugs = {
            r["slug"] for r in conn.execute(
                "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ?", (place["id"],)
            )
        }
        missing = [slug for slug in overrides if slug not in applied_slugs]

        if not missing:
            continue

        total_places += 1
        total_tags += len(missing)
        print(f"    {place['name'][:50]:<52}-> {', '.join(missing)}")

        if not dry_run:
            suggest.apply_google_confirmed_tags(conn, place["id"], place)

    print(f"\n{total_places} places had a Google-confirmed tag sitting unapplied "
          f"({total_tags} tags total)\n")

    if dry_run:
        print("  --dry-run: nothing written.")
        conn.close()
        return 0

    print(f"  {total_tags} tags applied across {total_places} places.")
    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())