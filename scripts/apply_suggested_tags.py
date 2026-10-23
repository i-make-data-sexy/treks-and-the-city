# ========================================================================
#   About This File
# ========================================================================

"""
Applies the tag suggestions across the library, in one pass.

The tagging screen offers these one place at a time. This is the same
suggestions, applied in bulk, for the pass where you have already decided
you trust them.

Written to be run against a copy first:

    python3 scripts/apply_suggested_tags.py data/places.db            # dry run
    python3 scripts/apply_suggested_tags.py data/places.db --commit   # for real

Rows land with source='suggested', which is what makes the run
reversible: nothing else in place_tags uses that source, so

    DELETE FROM place_tags WHERE source = 'suggested';

undoes exactly this and leaves every manual and earlier bulk tag alone.
Implied tags ride along under source='implied' as they always do.

SKIP_TAGS is the escape hatch for a suggestion that is not trustworthy
enough to apply unseen. Seasonal is there because its suggestions read a
keyword out of a name or a note, and a Christmas market and a place that
merely mentions summer come through it the same way, so it still shows as
an ordinary suggested chip on the tagging screen, to be judged by hand
one place at a time rather than applied across the library sight unseen.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys
from collections import Counter
from pathlib     import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlite3  # noqa: E402

from services import suggest, tags  # noqa: E402

SKIP_TAGS = {"seasonal"}



# ========================================================================
#   Applying Suggestions
# ========================================================================

def tag_counts(conn: sqlite3.Connection) -> dict:
    """
    Counts how many places carry each tag

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Tag slug to the number of places carrying it
    """

    return {
        row["slug"]: row["n"]
        for row in conn.execute(
            "SELECT t.slug, COUNT(*) n FROM place_tags pt"
            "  JOIN tags t ON t.id = pt.tag_id GROUP BY 1"
        )
    }


def main() -> int:
    """
    Applies every suggestion outside SKIP_TAGS, and reports what changed

    Args:
        None

    Returns:
        int: Process exit code, 0 on success, 1 when no database path was given
    """

    if len(sys.argv) < 2:
        print(__doc__)
        return 1

    db_path = sys.argv[1]
    commit  = "--commit" in sys.argv

    conn             = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    before = tag_counts(conn)

    places  = conn.execute("SELECT * FROM places WHERE excluded = 0").fetchall()
    skipped = Counter()
    touched = set()

    for row in places:
        place = dict(row)

        for item in suggest.suggest_for_place(conn, place) or []:
            slug = item["slug"]

            if slug in SKIP_TAGS:
                skipped[slug] += 1
                continue

            if tags.apply_tag(conn, place["id"], slug, source="suggested"):
                touched.add(place["id"])

    after = tag_counts(conn)
    delta = {
        slug: after.get(slug, 0) - before.get(slug, 0)
        for slug in set(before) | set(after)
    }
    delta = {slug: n for slug, n in delta.items() if n}

    if commit:
        conn.commit()
        print(f"COMMITTED to {db_path}")
    else:
        conn.rollback()
        print(f"DRY RUN (rolled back): {db_path}")

    print(f"places touched: {len(touched)} of {len(places)}")
    print(f"new rows      : {sum(delta.values())} across {len(delta)} tags")

    if skipped:
        print(f"skipped       : {dict(skipped)} (see SKIP_TAGS)")

    print("\nper tag:")
    for slug, n in sorted(delta.items(), key=lambda kv: -kv[1]):
        print(f"  +{n:5}  {slug:24} (had {before.get(slug, 0)})")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())