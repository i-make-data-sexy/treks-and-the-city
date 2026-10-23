# ========================================================================
#   About This File
# ========================================================================

"""
Builds a small, disposable library for the test suite to boot against.

Every name and address here is fictional. Individual tests mostly build
their own temporary databases for whatever they actually check (see
tests/test_tag_review_queue.py for the pattern); this file is what
app.py's module-level create_app() boots against the moment anything
first imports it (see tests/conftest.py), and what a browser test or a
screenshot harness can load real-looking pages against. Kept small on
purpose, both so it reads easily and so rebuilding it on every test run
costs nothing.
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

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from services       import db                     # noqa: E402
from services       import tags as tag_service    # noqa: E402
from services.slugs import base_slug              # noqa: E402

# Each list this fixture seeds, as (name, kind)
LISTS = [
    ("Fixture: Coffee Shops", "saved_list"),
    ("Fixture: Weekend Hikes", "saved_list"),
]

# Each place seeded; list_name must match LISTS
PLACES = [
    {
        "name":       "Fixture Brooklyn Roastery",
        "address":    "123 Fixture St, Brooklyn, NY 11201, USA",
        "lat":        40.6928,
        "lng":        -73.9903,
        "list_name":  "Fixture: Coffee Shops",
        "tagged":     True,
        "tag_source": "manual",
    },
    {
        "name":      "Fixture Queens Diner",
        "address":   "456 Fixture Ave, Woodhaven, NY 11421, USA",
        "lat":       40.7041875,
        "lng":       -73.8420625,
        "list_name": "Fixture: Coffee Shops",
    },
    {
        "name":      "Fixture Manhattan Bookshop",
        "address":   "350 Fixture Ave, New York, NY 10118, USA",
        "lat":       40.7484,
        "lng":       -73.9857,
        "list_name": "Fixture: Coffee Shops",
        "excluded":  True,
    },
    {
        "name":       "Fixture Hoboken Overlook",
        "address":    "789 Fixture Blvd, Hoboken, NJ 07030, USA",
        "lat":        40.7509,
        "lng":        -74.0286,
        "list_name":  "Fixture: Weekend Hikes",
        "tagged":     True,
        "tag_source": "google",
    },
    {
        "name":            "Fixture Shuttered Diner",
        "address":         "10 Fixture Loop, Queens, NY 11421, USA",
        "lat":             40.70,
        "lng":             -73.84,
        "list_name":       "Fixture: Weekend Hikes",
        "business_status": "CLOSED_PERMANENTLY",
    },
]



# ========================================================================
#   Building the Fixture
# ========================================================================

def _clear(target: Path) -> None:
    """
    Removes a database file and its WAL/SHM sidecars, if any are there

    Args:
        target (Path): The database file to clear away

    Returns:
        None
    """

    for suffix in ("", "-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)


def build_fixture_database(path: str) -> None:
    """
    Writes the fixture's schema, tags, lists, and places to a fresh file

    Args:
        path (str): Where to write the fixture database

    Returns:
        None
    """

    target = Path(path)
    _clear(target)

    conn = db.connect_standalone(str(target))
    db.init_schema(conn)
    tag_service.seed_tags(conn, REPO_ROOT / "data" / "taxonomy.json")

    first_tag_id = conn.execute(
        "SELECT id FROM tags ORDER BY sort_order, id LIMIT 1"
    ).fetchone()
    first_tag_id = first_tag_id["id"] if first_tag_id else None

    list_ids = {}
    for name, kind in LISTS:
        list_ids[name] = conn.execute(
            "INSERT INTO lists (name, slug, kind, decided) VALUES (?, ?, ?, 1)",
            (name, base_slug(name), kind),
        ).lastrowid

    for place in PLACES:
        place_id = conn.execute(
            "INSERT INTO places"
            " (name, slug, address, lat, lng, excluded, business_status, review_status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'accepted')",
            (
                place["name"],
                base_slug(place["name"]),
                place["address"],
                place["lat"],
                place["lng"],
                1 if place.get("excluded") else 0,
                place.get("business_status"),
            ),
        ).lastrowid

        conn.execute(
            "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
            (place_id, list_ids[place["list_name"]]),
        )

        if place.get("tagged") and first_tag_id is not None:
            conn.execute(
                "INSERT INTO place_tags (place_id, tag_id, source) VALUES (?, ?, ?)",
                (place_id, first_tag_id, place.get("tag_source", "manual")),
            )

    conn.commit()
    conn.close()



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    build_fixture_database(sys.argv[1])