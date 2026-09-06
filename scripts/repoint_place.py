"""
Points a listing at a different Google place.

A /maps/place/ link can name several things, and until 2026-09-06 the
app read the first rather than the one you picked (see
importers.last_in_data_blob). That filed a couple of listings under a
neighbouring entity: a Fairfield hotel under "325 W 33rd St", the
address it stands on, and Astoria Park under "South Hill", a hill
inside it. The parsing is fixed, but a row already written keeps the
wrong identity, and with it the wrong name, type and facts -- the hotel
had no rating or hours at all, because a street address has none.

This re-points one row. It replaces the Google identity, clears the
fields that described the old entity, and re-fetches, so the listing
ends up carrying the new place's own facts rather than a mixture.
Everything you added yourself -- the name you gave it, your note, its
lists, tags and visits -- is left alone.

The new place is named by its Google place id. Take it from that
place's own Maps link (the ChIJ... in the URL), or let --from-ftid
build it out of the hex pair in a /data= blob.

Usage:

    # what it would change, and who Google says the new id is
    python3 scripts/repoint_place.py 574 --to ChIJ8yCgBrJZwokRL09ISkkQwBs

    # the same, building the id from a data-blob ftid pair
    python3 scripts/repoint_place.py 574 --from-ftid 0x89c259b206a020f3:0x1bc010494a484f2f

    python3 scripts/repoint_place.py 574 --to ChIJ... --apply
    python3 scripts/repoint_place.py 574 --to ChIJ... --apply --remote
"""

import argparse
import base64
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REMOTE_DB = "/home/anniecushing/apps/shared/treks-and-the-city/places.db"

# What the old entity said about itself, as opposed to what you said.
# Cleared before the re-fetch, since save_place_details() COALESCEs and
# would otherwise keep "Building" over the hotel's "Hotel". The place's
# own name, note, slug, lists, tags and visits are yours and never
# appear here. address stays too: it is the one field both entities
# agree on, and a blank one helps nobody if the fetch comes back thin.
ENTITY_FIELDS = (
    "resolved_name", "original_name", "primary_type_label", "rating",
    "rating_count", "opening_hours", "website_url", "phone",
    "generative_summary", "review_summary", "price_level",
    "business_status", "details_fetched_at",
)


def place_id_from_ftid(pair):
    """
    Builds a Google place id out of a data blob's hex ftid pair.

    A place id is the two halves of the ftid, each as eight
    little-endian bytes with a 0x11 between them, behind the three-byte
    protobuf header every id shares (which is what spells the leading
    "ChIJ"). Verified by round-tripping known ids in both directions.

    Args:
        pair (str): The hex pair, e.g. "0x89c259b206a020f3:0x1bc010494a484f2f"

    Returns:
        str: The Google place id
    """
    first, second = pair.split(":")
    body = (int(first, 16).to_bytes(8, "little") + b"\x11"
            + int(second, 16).to_bytes(8, "little"))

    return base64.urlsafe_b64encode(b"\x0a\x12\x09" + body).decode().rstrip("=")


def cid_from_place_id(google_place_id):
    """
    Reads the legacy numeric cid back out of a Google place id.

    The app matches on cid as well as place id (see
    importers.find_existing_place), so re-pointing has to move both or
    the row would still dedupe against the entity it just left.

    Args:
        google_place_id (str): A Google place id

    Returns:
        str: The cid, or None when the id is not the decodable shape
    """
    try:
        raw = base64.urlsafe_b64decode(
            google_place_id[4:] + "=" * (-len(google_place_id[4:]) % 4)
        )
        return str(int.from_bytes(raw[-8:], "little"))
    except Exception:
        return None


def google_display_name(session, key, google_place_id, timeout=20):
    """
    Asks Google what it calls a place.

    Its own small call because fetch_place_details() does not carry a
    name -- it tops up a place already matched, where the name is
    settled. Re-pointing is the case where it is not, and the listing's
    "Google calls this" line should say the new place's name rather than
    the old one's or nothing at all.

    Args:
        session (requests.Session): Reused connection
        key (str): Google Maps API key
        google_place_id (str): The place's Google place id
        timeout (int): Seconds to wait

    Returns:
        str: The display name, or None
    """
    try:
        response = session.get(
            "https://places.googleapis.com/v1/places/" + google_place_id,
            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": "displayName"},
            timeout=timeout,
        )
        return ((response.json() or {}).get("displayName") or {}).get("text")
    except Exception:
        return None


def describe(conn, place_id):
    """
    Reads the columns this script talks about, for the before/after.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The local place row id

    Returns:
        sqlite3.Row: The row, or None
    """
    return conn.execute(
        "SELECT id, name, place_id, cid, resolved_name, primary_type_label,"
        "       rating, website_url, phone, address"
        "  FROM places WHERE id = ?", (place_id,)
    ).fetchone()


def show(label, row):
    """
    Prints one before/after block.

    Args:
        label (str): "before" or "after"
        row (sqlite3.Row): describe() output

    Returns:
        None
    """
    print("  %s:" % label)
    for key in row.keys():
        if key == "id":
            continue
        print("    %-20s %s" % (key, row[key]))


def main():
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

    from config import Config
    from services import resolver

    db_path = args.db or str(ROOT / "data" / "places.db")
    conn = sqlite3.connect(db_path)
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
    result = resolver.fetch_place_details(session, key, google_place_id)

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

    # Another row already holding this id means these two are the same
    # place, which is a merge rather than a re-point (see
    # resolver.merge_into) and not something to decide here.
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

    # The app's own writer, so every field lands exactly as it would on
    # any other fetch, including the tags Google's answer confirms.
    resolver.save_place_details(conn, args.place_id, result)

    # Set apart from the fetch above because the name is not one of
    # PLACE_DETAIL_FIELDS. original_name stays null: it records what YOU
    # saved a place as, and the old entity's name was never that.
    if display_name:
        conn.execute("UPDATE places SET resolved_name = ? WHERE id = ?",
                     (display_name, args.place_id))
    conn.commit()

    print()
    show("after", describe(conn, args.place_id))
    conn.close()
    return 0


def run_remote(args):
    """
    Runs the same re-point against the shared server database over ssh.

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
        # Both services share this one file, so neither should be writing
        # underneath the change. Started again whatever the outcome.
        command = (
            "sudo systemctl stop treks-and-the-city treks-and-the-city-staging;"
            " %s; status=$?;"
            " sudo systemctl start treks-and-the-city treks-and-the-city-staging;"
            " exit $status" % run
        )

    return subprocess.run(
        ["ssh", "-i", str(Path(SSH_KEY).expanduser()), SSH_HOST, command]
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
