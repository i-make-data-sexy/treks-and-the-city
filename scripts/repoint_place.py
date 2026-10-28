# ========================================================================
#   About This File
# ========================================================================

"""
Points a listing at a different Google place.

A /maps/place/ link can name several things, so a row can end up saved
under the wrong one, such as a hotel filed under the street address it
stands on, or a park filed under a hill inside it. A row with the
wrong identity carries the wrong name, type and facts, or none at all
(a street address has no rating or hours).

This re-points one row. It replaces the Google identity, clears the
fields that described the old entity, and re-fetches, so the listing
ends up carrying the new place's own facts rather than a mixture.
Everything you added yourself (the name you gave it, your note, its
lists, tags and visits) is left alone.

The new place is named by its Google place id. Take it from that
place's own Maps link (the ChIJ... in the URL), or let --from-ftid
build it out of the hex pair in a /data= blob.

Usage:

    # Dry run, by place id
    python3 scripts/repoint_place.py 574 --to ChIJ8yCgBrJZwokRL09ISkkQwBs

    # Dry run, by ftid pair
    python3 scripts/repoint_place.py 574 --from-ftid 0x89c259b206a020f3:0x1bc010494a484f2f

    python3 scripts/repoint_place.py 574 --to ChIJ... --apply
    python3 scripts/repoint_place.py 574 --to ChIJ... --apply --remote
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import sqlite3
import sys
from pathlib import Path

# Third party
import requests



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.importers import cid_from_place_id, place_id_from_ftid    # noqa: E402
from services.place_maintenance  import ENTITY_FIELDS                            # noqa: E402

REMOTE_DB = "/home/anniecushing/apps/shared/treks-and-the-city/places.db"



# ========================================================================
#   Looking Up Google
# ========================================================================

def google_display_name(
    session:         requests.Session,
    key:             str,
    google_place_id: str,
    timeout:         int = 20,
) -> str | None:
    """
    Asks Google what it calls a place

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        google_place_id (str): The place's Google place id
        timeout (int): Seconds to wait

    Returns:
        str | None: The display name, or None
    """

    try:
        response = session.get(
            "https://places.googleapis.com/v1/places/" + google_place_id,
            headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": "displayName"},
            timeout = timeout,
        )
        return ((response.json() or {}).get("displayName") or {}).get("text")
    except Exception:
        return None



# ========================================================================
#   Reading the Row
# ========================================================================

def describe(conn: sqlite3.Connection, place_id: int) -> sqlite3.Row | None:
    """
    Reads the columns this script talks about, for the before and after views

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id

    Returns:
        sqlite3.Row | None: The row, or None
    """

    return conn.execute(
        "SELECT id, name, place_id, cid, resolved_name, primary_type_label,"
        "       rating, website_url, phone, address"
        "  FROM places WHERE id = ?", (place_id,)
    ).fetchone()


def show(label: str, row: sqlite3.Row) -> None:
    """
    Prints one before or after block

    Args:
        label (str): "before" or "after"
        row (sqlite3.Row): The row returned by describe()

    Returns:
        None
    """

    print("  %s:" % label)
    for key in row.keys():
        if key == "id":
            continue
        print("    %-20s %s" % (key, row[key]))



# ========================================================================
#   Re-Pointing
# ========================================================================

def main() -> int:
    """
    Re-points a local place at a different Google place id, previewing unless --apply is given

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("place_id", type=int, help="the local places.id to re-point")
    parser.add_argument("--to", help="the Google place id to point it at")
    parser.add_argument("--from-ftid",
                        help="build --to from a data-blob hex pair instead")
    parser.add_argument("--apply", action="store_true",
                        help="write the change (otherwise reports only)")
    parser.add_argument("--remote", action="store_true",
                        help="run against the shared staging/production database")
    parser.add_argument("--db", help="path to a places.db")
    args = parser.parse_args()

    if args.remote:
        return run_remote(args)

    google_place_id = args.to or (
        place_id_from_ftid(args.from_ftid) if args.from_ftid else None
    )
    if not google_place_id:
        parser.error("give either --to or --from-ftid")

    import requests

    from config   import Config
    from services import google_places, resolver

    db_path = args.db or str(ROOT / "data" / "places.db")
    conn    = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    before = describe(conn, args.place_id)
    if not before:
        print("No place with id %s in %s" % (args.place_id, db_path))
        return 1

    key = Config.GOOGLE_MAPS_API_KEY
    if not key:
        print("No GOOGLE_MAPS_API_KEY configured, so the new place cannot be"
              " confirmed or fetched.")
        return 1

    session = requests.Session()
    result  = google_places.fetch_place_details(session, key, google_place_id)

    if not result or result.get("status") != "ok":
        print("Google would not answer for %s (%s)"
              % (google_place_id, (result or {}).get("status")))
        return 1

    display_name = google_display_name(session, key, google_place_id)

    print("Database: %s\n" % db_path)
    print("Google says %s is:" % google_place_id)
    print("    %s -- %s, %s\n" % (display_name,
                                  result.get("primary_type_label"),
                                  result.get("address")))
    show("before", before)

    clash = conn.execute(
        "SELECT id, name FROM places WHERE place_id = ? AND id != ?",
        (google_place_id, args.place_id),
    ).fetchone()
    if clash:
        print("\n  STOP: %s (id %s) already holds that Google id. That makes"
              " these the same place, which is a merge, not a re-point."
              % (clash["name"], clash["id"]))
        return 1

    if not args.apply:
        print("\nReport only. Re-run with --apply to write it.")
        return 0

    blanks = ", ".join("%s = NULL" % field for field in ENTITY_FIELDS)
    conn.execute(
        "UPDATE places SET place_id = ?, cid = ?, %s WHERE id = ?" % blanks,
        (google_place_id, cid_from_place_id(google_place_id), args.place_id),
    )
    conn.commit()

    resolver.save_place_details(conn, args.place_id, result)

    if display_name:
        conn.execute("UPDATE places SET resolved_name = ? WHERE id = ?",
                     (display_name, args.place_id))
    conn.commit()

    print()
    show("after", describe(conn, args.place_id))
    conn.close()
    return 0



# ========================================================================
#   Running Remotely
# ========================================================================

def run_remote(args: argparse.Namespace) -> int:
    """
    Runs the same re-point against the shared server database over ssh

    Args:
        args (argparse.Namespace): The parsed arguments

    Returns:
        int: The remote exit status
    """

    import subprocess

    from services.library_sync import SSH_HOST, SSH_KEY

    flags = ["--db", REMOTE_DB]
    if args.to:
        flags += ["--to", args.to]
    if args.from_ftid:
        flags += ["--from-ftid", args.from_ftid]
    if args.apply:
        flags.append("--apply")

    run = ("cd ~/apps/staging/treks-and-the-city"
           " && venv/bin/python scripts/repoint_place.py %s %s"
           % (args.place_id, " ".join(flags)))

    if not args.apply:
        command = run
    else:
        command = (
            "sudo systemctl stop treks-and-the-city treks-and-the-city-staging;"
            " %s; status=$?;"
            " sudo systemctl start treks-and-the-city treks-and-the-city-staging;"
            " exit $status" % run
        )

    return subprocess.run(
        ["ssh", "-i", str(Path(SSH_KEY).expanduser()), SSH_HOST, command]
    ).returncode



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    sys.exit(main())