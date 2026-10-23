# ========================================================================
#   About This File
# ========================================================================

"""
Repairs the pins and search rows left wrong by two faults in how Quick
Add parses Google Maps links and writes search rows.

Both faults are fixed at the source (see importers.parse_maps_url and
importers.write_records), but neither undoes itself on rows already
written:

1.  A Google Maps place link carries two coordinate pairs, and the pin
    was read from the wrong one. @lat,lng,zoom is where the map viewport
    happened to be centred when the link was copied; !3d/!4d, inside the
    data blob, is where the place actually is. Adding Forest Park from a
    link copied while zoomed out to the whole city put its pin 14 km
    away, in Manhattan.

2.  Re-adding a place the library already held rewrote its search index
    row from the incoming record rather than from the place. A bare
    ?cid= link parses to no name at all, so the row kept its real name
    and yet went missing from search under it.

A pin is only moved when it provably came from a viewport reading: the
stored coordinates have to sit on an @ pair from one of that place's own
links, and one of those links has to carry a real !3d/!4d pair to move
it to. Anything else is left alone.

Usage:

    python3 scripts/repair_viewport_pins.py --dry-run    # what would change
    python3 scripts/repair_viewport_pins.py              # change it

    # the shared staging/production database, over ssh
    python3 scripts/repair_viewport_pins.py --remote --dry-run
    python3 scripts/repair_viewport_pins.py --remote
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import math
import sqlite3
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.importers import (AT_COORDS_RE, BANG_COORDS_RE, HEX_FTID_RE,
                                last_in_data_blob)

REMOTE_DB      = "/home/anniecushing/apps/shared/treks-and-the-city/places.db"

SAME_POINT_M   = 1.0

WORTH_MOVING_M = 50.0



# ========================================================================
#   Distance
# ========================================================================

def metres_between(lat_a: float, lng_a: float, lat_b: float, lng_b: float) -> float:
    """
    Computes the approximate ground distance between two coordinates

    Args:
        lat_a (float): First latitude
        lng_a (float): First longitude
        lat_b (float): Second latitude
        lng_b (float): Second longitude

    Returns:
        float: Distance in metres
    """

    return math.hypot(
        (lat_a - lat_b) * 111320,
        (lng_a - lng_b) * 111320 * math.cos(math.radians(lat_a)),
    )



# ========================================================================
#   Finding What Needs Repair
# ========================================================================

def links_for(
    conn:               sqlite3.Connection,
    place_id:           int,
    maps_url:           str | None,
    maps_url_override:  str | None,
) -> list:
    """
    Gathers every Google Maps link this place has been written from

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        maps_url (str | None): The place's maps_url column, or None
        maps_url_override (str | None): Its maps_url_override column, or None

    Returns:
        list: The URLs, without blanks
    """

    urls = [maps_url_override, maps_url]

    try:
        urls += [row[0] for row in conn.execute(
            "SELECT maps_url FROM quick_saves WHERE added_place_id = ?", (place_id,)
        )]
    except sqlite3.OperationalError:
        # A clone old enough to predate the Quick Add queue
        pass

    return [url for url in urls if url]


def find_repairs(conn: sqlite3.Connection) -> list:
    """
    Collects every pin sitting on a map viewport instead of its place

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, from (lat, lng), to (lat, lng), and metres
    """

    repairs = []

    rows = conn.execute(
        "SELECT id, name, lat, lng, maps_url, maps_url_override FROM places"
        " WHERE lat IS NOT NULL AND lng IS NOT NULL"
    ).fetchall()

    for row in rows:
        urls = links_for(conn, row["id"], row["maps_url"], row["maps_url_override"])

        exact = next(
            (m for m in (last_in_data_blob(BANG_COORDS_RE, u) for u in urls) if m),
            None,
        )
        viewports = [m for m in (AT_COORDS_RE.search(u) for u in urls) if m]

        if not exact or not viewports:
            continue

        target = (float(exact.group(1)), float(exact.group(2)))

        on_a_viewport = any(
            metres_between(row["lat"], row["lng"],
                           float(m.group(1)), float(m.group(2))) < SAME_POINT_M
            for m in viewports
        )
        if not on_a_viewport:
            continue

        moved = metres_between(row["lat"], row["lng"], target[0], target[1])
        if moved < WORTH_MOVING_M:
            continue

        repairs.append({
            "id": row["id"], "name": row["name"],
            "from": (row["lat"], row["lng"]), "to": target, "metres": moved,
        })

    return repairs


def find_wrong_identities(conn: sqlite3.Connection) -> list:
    """
    Collects every place filed under a cid its own link disagrees with

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, stored, and per_link
    """

    wrong = []

    for row in conn.execute(
        "SELECT id, name, cid, maps_url, maps_url_override FROM places"
        " WHERE cid IS NOT NULL"
    ):
        per_link = set()
        for url in links_for(conn, row["id"], row["maps_url"], row["maps_url_override"]):
            match = last_in_data_blob(HEX_FTID_RE, url)
            if not match:
                continue

            try:
                per_link.add(str(int(match.group(2), 16)))
            except ValueError:
                pass

        if per_link and row["cid"] not in per_link:
            wrong.append({"id": row["id"], "name": row["name"],
                          "stored": row["cid"], "per_link": sorted(per_link)})

    return wrong


def find_stale_index_rows(conn: sqlite3.Connection) -> list:
    """
    Collects every search row whose name no longer matches its place

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, and indexed_as
    """

    return [
        {"id": row["id"], "name": row["name"], "indexed_as": row["indexed_as"]}
        for row in conn.execute(
            "SELECT p.id, p.name, f.name AS indexed_as"
            "  FROM places p JOIN places_fts f ON f.rowid = p.id"
            " WHERE p.name <> f.name"
        )
    ]



# ========================================================================
#   Applying and Reporting
# ========================================================================

def apply_repairs(conn: sqlite3.Connection, repairs: list, stale: list) -> None:
    """
    Writes the corrections back

    Args:
        conn (sqlite3.Connection): Open database connection
        repairs (list): find_repairs() output
        stale (list): find_stale_index_rows() output

    Returns:
        None
    """

    for repair in repairs:
        conn.execute(
            "UPDATE places SET lat = ?, lng = ?, updated_at = datetime('now')"
            " WHERE id = ?",
            (repair["to"][0], repair["to"][1], repair["id"]),
        )

    if stale:
        from services.google_details import sync_place_search_text

        for row in stale:
            sync_place_search_text(conn, row["id"])

    conn.commit()


def report(repairs: list, stale: list, wrong: list) -> None:
    """
    Prints what was found

    Args:
        repairs (list): find_repairs() output
        stale (list): find_stale_index_rows() output
        wrong (list): find_wrong_identities() output

    Returns:
        None
    """

    print("Pins reading a map viewport instead of their place: %d" % len(repairs))
    for repair in repairs:
        print("  %-34s %8.2f km off  %.6f,%.6f -> %.6f,%.6f" % (
            repair["name"][:34], repair["metres"] / 1000,
            repair["from"][0], repair["from"][1],
            repair["to"][0], repair["to"][1],
        ))

    print("\nSearch rows no longer matching their place: %d" % len(stale))
    for row in stale:
        print("  %-34s indexed as %r" % (row["name"][:34], row["indexed_as"]))

    print("\nPlaces filed under a cid their own link disagrees with: %d"
          " (reported only, not changed)" % len(wrong))
    for row in wrong:
        print("  id=%-5s %-34s stored %s, links say %s" % (
            row["id"], row["name"][:34], row["stored"], ", ".join(row["per_link"])))



# ========================================================================
#   Command Line
# ========================================================================

def main() -> int:
    """
    Parses the command line, then reports on and optionally repairs the pins and search index

    Args:
        None

    Returns:
        int: The process exit status
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="report without changing anything")
    parser.add_argument("--pins-only", action="store_true",
                        help="repair pins, leave the search index alone")
    parser.add_argument("--remote", action="store_true",
                        help="run against the shared staging/production database")
    parser.add_argument("--db", help="path to a places.db, for a one-off check")
    args = parser.parse_args()

    if args.remote:
        return run_remote(args.dry_run)

    db_path = args.db or str(ROOT / "data" / "places.db")
    conn    = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    repairs = find_repairs(conn)
    stale   = find_stale_index_rows(conn)
    wrong   = find_wrong_identities(conn)

    print("Database: %s\n" % db_path)
    report(repairs, stale, wrong)

    reindex = [] if args.pins_only else stale

    if args.dry_run:
        print("\nDry run, nothing written.")
    elif repairs or reindex:
        apply_repairs(conn, repairs, reindex)
        print("\nRepaired %d pin(s) and %d search row(s)%s." % (
            len(repairs), len(reindex),
            ", leaving %d search row(s) alone" % len(stale) if args.pins_only and stale else "",
        ))
    else:
        print("\nNothing to repair.")

    conn.close()
    return 0


def run_remote(dry_run: bool) -> int:
    """
    Runs the same pass against the shared server database over ssh

    Args:
        dry_run (bool): Report without changing anything

    Returns:
        int: The remote exit status
    """

    import subprocess

    from services.library_sync import SSH_HOST, SSH_KEY

    run = ("cd ~/apps/staging/treks-and-the-city"
           " && venv/bin/python scripts/repair_viewport_pins.py --db %s %s"
           % (REMOTE_DB, "--dry-run" if dry_run else ""))

    if dry_run:
        # Reads only, so the app can stay up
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