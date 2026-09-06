"""
Repairs the pins and search rows that Quick Add damaged before 2026-09-06.

Two faults, both fixed at the source (see importers.parse_maps_url and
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

import argparse
import math
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.importers import (AT_COORDS_RE, BANG_COORDS_RE, HEX_FTID_RE,
                                last_in_data_blob)

REMOTE_DB = "/home/anniecushing/apps/shared/treks-and-the-city/places.db"

# How close the stored pin has to sit to a link's @ pair before we call
# it a viewport reading rather than a coincidence. Coordinates are
# copied straight out of the URL, so a real match is exact; this is only
# slack for float round-tripping.
SAME_POINT_M = 1.0

# How far the two pairs have to disagree before moving the pin is worth
# it. A zoomed-in link centres the viewport within a few metres of the
# place, and nudging those adds churn without fixing anything.
WORTH_MOVING_M = 50.0


def metres_between(lat_a, lng_a, lat_b, lng_b):
    """
    Approximate ground distance between two coordinates.

    Equirectangular rather than haversine: everything here is within one
    city, where the two agree to well under a metre.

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


def links_for(conn, place_id, maps_url, maps_url_override):
    """
    Every Google Maps link this place has been written from.

    The place's own two URL columns, plus any Quick Add paste that
    resolved to it -- the pasted link is often the only one carrying
    coordinates at all, since write_records() keeps whichever maps_url
    the place already had.

    A hand-pasted override comes first, because it is the one that was
    chosen deliberately and the app already treats it as winning for the
    link. Some rows carry two links naming two different things: "2nd
    STREET Chelsea" was imported as Angel Street Thrift Shop and later
    corrected by an override, and it is the correction that says where
    the pin belongs.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        maps_url (str): The place's maps_url column, or None
        maps_url_override (str): Its maps_url_override column, or None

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


def find_repairs(conn):
    """
    Collects every pin sitting on a map viewport instead of its place.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, from (lat, lng), to (lat, lng), metres
    """
    repairs = []

    rows = conn.execute(
        "SELECT id, name, lat, lng, maps_url, maps_url_override FROM places"
        " WHERE lat IS NOT NULL AND lng IS NOT NULL"
    ).fetchall()

    for row in rows:
        urls = links_for(conn, row["id"], row["maps_url"], row["maps_url_override"])

        # Where the place really is, per any link that says so, and every
        # viewport centre those same links were copied at. Read from the
        # LAST entity in each blob, since that is the one that was picked
        # -- Astoria Park's link names a hill inside the park first.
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


def find_wrong_identities(conn):
    """
    Collects every place filed under a cid its own link disagrees with.

    Reported, never rewritten. A cid is what find_existing_place() matches
    on, so changing one decides which rows count as the same place, and
    that is Annie's call rather than a repair script's. The two known
    cases are a park filed under a hill inside it and a hotel filed under
    its street address.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, stored, per_link
    """
    wrong = []

    for row in conn.execute(
        "SELECT id, name, cid, maps_url, maps_url_override FROM places"
        " WHERE cid IS NOT NULL"
    ):
        # Every link, not just the first that parses. One of a place's
        # links agreeing with the stored cid does not clear the others:
        # the Fairfield hotel's short maps_url and its pasted override
        # name two different things, and only the override says which of
        # them was actually picked.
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


def find_stale_index_rows(conn):
    """
    Collects every search row whose name no longer matches its place.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, indexed_as
    """
    return [
        {"id": row["id"], "name": row["name"], "indexed_as": row["indexed_as"]}
        for row in conn.execute(
            "SELECT p.id, p.name, f.name AS indexed_as"
            "  FROM places p JOIN places_fts f ON f.rowid = p.id"
            " WHERE p.name <> f.name"
        )
    ]


def apply_repairs(conn, repairs, stale):
    """
    Writes the corrections back.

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

    for row in stale:
        # The summary is carried forward -- enrich.py writes it into this
        # table and nowhere else, so a plain reindex would lose it.
        place = conn.execute(
            "SELECT name, note FROM places WHERE id = ?", (row["id"],)
        ).fetchone()
        summary = conn.execute(
            "SELECT summary FROM places_fts WHERE rowid = ?", (row["id"],)
        ).fetchone()

        conn.execute("DELETE FROM places_fts WHERE rowid = ?", (row["id"],))
        conn.execute(
            "INSERT INTO places_fts (rowid, name, note, summary) VALUES (?, ?, ?, ?)",
            (row["id"], place["name"], place["note"] or "",
             summary["summary"] if summary else ""),
        )

    conn.commit()


def report(repairs, stale, wrong):
    """
    Prints what was found.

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

    # Two different things land here. A row indexed as "Untitled place"
    # is the damage this script exists for; a row indexed as a name the
    # place used to have is just a rename that never reached the index.
    # Reindexing is right either way, but the second costs you the old
    # name as a search term, so --pins-only leaves them for a person to
    # look at first.
    print("\nSearch rows no longer matching their place: %d" % len(stale))
    for row in stale:
        print("  %-34s indexed as %r" % (row["name"][:34], row["indexed_as"]))

    print("\nPlaces filed under a cid their own link disagrees with: %d"
          " (reported only, not changed)" % len(wrong))
    for row in wrong:
        print("  id=%-5s %-34s stored %s, links say %s" % (
            row["id"], row["name"][:34], row["stored"], ", ".join(row["per_link"])))


def main():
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
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    repairs = find_repairs(conn)
    stale = find_stale_index_rows(conn)
    wrong = find_wrong_identities(conn)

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


def run_remote(dry_run):
    """
    Runs the same pass against the shared server database over ssh.

    Staging and production are one file (see services/library_sync.py),
    so this is one run, not two.

    It runs the copy deployed on staging rather than piping this file
    over, both because the pass imports the app's own URL parsing (the
    same reading of a link the fix corrected) and because that keeps the
    repair and the running code in step -- deploy the branch first.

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
        # Reads only, so the app can stay up.
        command = run
    else:
        # Both services are stopped first, since they share this one file
        # and nothing should be writing underneath a repair. Started
        # again whatever the outcome.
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
