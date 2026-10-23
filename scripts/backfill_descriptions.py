# ========================================================================
#   About This File
# ========================================================================

"""
Fetches Google's full Place Details for places resolved before it covered
more than the "About" summary: description, rating, hours, website, phone,
accessibility, and every amenity flag (coffee, alcohol, kids, restroom,
seating, delivery, and the rest).

Safe to stop and re-run. A place already stamped details_fetched_at is
never looked up again, so an interrupted run picks up where it left off.
Each call costs the Enterprise + Atmosphere SKU rather than the cheaper Pro
tier resolving normally uses, so run this deliberately rather than as part
of every deploy.

Usage:
    python3 scripts/backfill_descriptions.py --limit 20     (a small trial)
    python3 scripts/backfill_descriptions.py --tagged-only  (only what you have tagged)
    python3 scripts/backfill_descriptions.py                (everything missing)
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

FIELD_LABELS = {
    "address":               "address",
    "primary_type_label":    "type / cuisine",
    "description":           "description (About)",
    "rating":                "rating",
    "rating_count":          "rating count",
    "opening_hours":         "opening hours",
    "website_url":           "website",
    "phone":                 "phone number",
    "wheelchair_accessible": "wheelchair accessible entrance",
    "serves_coffee":         "serves coffee",
    "serves_alcohol":        "serves alcohol",
    "good_for_children":     "good for children",
    "price_level":           "price level ($)",
    "generative_summary":    "AI-written summary",
    "review_summary":        "review summary",
    "restroom":              "restroom",
    "outdoor_seating":       "outdoor seating",
    "delivery":              "delivery",
    "takeout":               "takeout",
    "dine_in":               "dine-in",
    "reservable":            "reservable",
    "allows_dogs":           "allows dogs",
    "parking_options":       "parking options",
    "payment_options":       "payment options",
}



# ========================================================================
#   Command-Line Options
# ========================================================================

def parse_args(argv: list) -> dict:
    """
    Reads the command line into options

    Args:
        argv (list): Arguments after the script name

    Returns:
        dict: Keys limit (None for everything missing) and only_tagged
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



# ========================================================================
#   Running the Backfill
# ========================================================================

def main() -> int:
    """
    Runs a backfill pass and reports what happened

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

    count_sql = ("SELECT COUNT(*) FROM places"
                " WHERE place_id IS NOT NULL AND details_fetched_at IS NULL"
                "   AND excluded = 0")
    if options["only_tagged"]:
        count_sql += (" AND EXISTS (SELECT 1 FROM place_tags pt"
                      "              WHERE pt.place_id = places.id)")
    pending = conn.execute(count_sql).fetchone()[0]

    scope       = f"up to {options['limit']}" if options["limit"] else "every"
    tagged_note = ", tagged places only," if options["only_tagged"] else ""
    print(f"Backfilling Place Details for {scope} place still missing it{tagged_note}")
    print(f"  {pending} places qualify, one API call each, "
          f"at the Enterprise + Atmosphere rate (~$0.04/call)\n")

    def progress(row: dict, result: dict) -> None:
        """
        Prints one line per place as it is looked up

        Args:
            row (dict): The place row being looked up
            result (dict): Lookup outcome with status, and optionally detail and description

        Returns:
            None
        """

        if result["status"] != "ok":
            detail = result.get("detail", "")
            print(f"    {result['status']:<12} {row['name'][:36]:<38}{detail[:40]}")
            return

        found = result.get("description")
        label = found[:50] + "..." if found and len(found) > 50 else (found or "(no About text)")
        print(f"    {'ok':<12} {row['name'][:36]:<38}{label}")

    stats = resolver.backfill_place_details(
        conn, config.GOOGLE_MAPS_API_KEY, options["limit"],
        on_progress=progress, only_tagged=options["only_tagged"],
    )

    print(f"\n  {stats['calls']} API calls made")
    if stats["errors"]:
        print(f"  {stats['errors']} errored")

    if stats["calls"] - stats["errors"] > 0:
        answered = stats["calls"] - stats["errors"]
        print(f"\n  Field population across {answered} places answered:")
        for field, count in stats["field_counts"].items():
            label = FIELD_LABELS.get(field, field)
            pct   = round(100 * count / answered) if answered else 0
            print(f"    {count:>4} / {answered:<4} ({pct:>3}%)  {label}")

    conn.close()
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    raise SystemExit(main())