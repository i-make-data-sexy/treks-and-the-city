"""
Adds the outer-borough and Governors Island sledding spots from
@littlekidbigcity_newyork's Instagram post to the "NYC Sledding" list.

The same post already seeded four Manhattan hills (Carl Schurz Park,
Riverside Park hill, Great Hill, Pilgrim Hill). This script rounds the list
out with the Brooklyn, Bronx, Queens, and Governors Island spots from the
same post: https://www.instagram.com/p/C3RJ3ebrI-8/

Each location is resolved through the same Places API (New) text search
resolver.lookup() uses, searching on the post's own cross streets rather
than the bare park name, so the pin lands on the actual hill rather than
the park's centroid. Coordinates and place ids below were captured from
that search ahead of time (see the module docstring's "How these were
found" note) rather than re-queried on every run, so this script has no
network dependency and is safe to read end to end.

How these were found: each row's place_id/address/lat/lng came from
resolver.lookup(session, key, "<cross streets>, <borough>, NY") -- e.g.
"Colonial Rd & 68th St, Brooklyn, NY" for Owl's Head Park. Two of the
searches (Lower Highland Playground, Slide Hill Playground) returned
real, distinctly named Google POIs that matched the post's location
exactly, so those names were kept instead of falling back to
"<park> hill". Slide Hill Playground was already saved in the database
(on NYC Attractions / NYC for Kids) and is only linked here, not
re-created. Governors Island's Grassy Hill and
Discovery Hill have no Google pin of their own; their coordinates are
interpolated along the line between the two neighboring hills Google does
know (Outlook Hill and Slide Hill Playground), using the Governors
Island visitor map to confirm the west-to-east order (Outlook, Discovery,
Grassy, Slide) -- flagged NEEDS_REVIEW below so Annie can nudge the pin
if she knows the exact spot.

Safe to re-run. Each row is matched by place_id where there is one, or by
slug where there is not (the two Governors Island hills with no place_id),
so re-running only fills in a missing list link or tag rather than
creating a duplicate.

Usage:
    python3 scripts/add_sledding_hills_2026.py                (apply)
    python3 scripts/add_sledding_hills_2026.py --dry-run       (list only)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import get_config
from services import tags
from services.db import connect_standalone, init_schema
from services.slugs import ensure_slug

LIST_NAME = "NYC Sledding"

NOTE = (
    "This hill was identified as Instagrammer @littlekidbigcity_newyork "
    "as good for sledding. Post: https://www.instagram.com/p/C3RJ3ebrI-8/"
)
MEDIA_URL = "https://www.instagram.com/p/C3RJ3ebrI-8/?img_index=1"
MEDIA_KIND = "instagram"

# Places already in the database, matched by their existing place_id.
# Only the list link (and the sledding-hill tag) is new for these.
EXISTING_PLACE_IDS = {
    # Slide Hill Playground -- already saved (on NYC Attractions / NYC for
    # Kids) with a note that already documents all three GI sledding
    # hills and a link to the visitor map. Its note is untouched here.
    "slide-hill-playground": "ChIJWzfEUi1bwokRf5gcLn_WFU0",
}

# New rows to create. tag_slugs beyond "sledding-hill" reflect only
# undisputed geography (nyc / outside-manhattan), not the subjective
# amenity tags (free, kid-friendly, dog-friendly, etc.) the tagging
# dashboard's bulk-apply is the right tool for.
NEW_PLACES = [
    {
        # 113 St & 122 St and Morningside Ave -- the range's midpoint
        "name": "Morningside Park hill",
        "address": "Morningside Ave & W 116th St, New York, NY 10026, USA",
        "lat": 40.8056042,
        "lng": -73.9581597,
        "place_id": (
            "EjVNb3JuaW5nc2lkZSBBdmUgJiBXIDExNnRoIFN0LCBOZXcgWW9yaywgTlkg"
            "MTAwMjYsIFVTQSJmImQKFAoSCbfkggsW9sKJEe6wkmI61k_gEhQKEgm35IIL"
            "FvbCiRHusJJiOtZP4BoUChIJdR5EWBT2wokRMBd4PhaWypsaFAoSCQ_RM4kW"
            "9sKJEfiFKMf_d4PBIgoN6nBSGBVj4erT"
        ),
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # Colonial Road & 68 St
        "name": "Owl's Head Park hill",
        "address": "Colonial Rd & 68th St, Brooklyn, NY 11220, USA",
        "lat": 40.6382877,
        "lng": -74.0308993,
        "place_id": (
            "Ei5Db2xvbmlhbCBSZCAmIDY4dGggU3QsIEJyb29rbHluLCBOWSAxMTIyMCwg"
            "VVNBImYiZAoUChIJfwMvTf9PwokRwUPB2Is4VD8SFAoSCX8DL03_T8KJEcFD"
            "wdiLOFQ_GhQKEglVuMn69k_CiREwNXNAZioleBoUChIJ1bXqoThFwokRj3oP"
            "mn3-xcwiCg0d6TgYFf_H39M"
        ),
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # Next to Tennis House & 9th St -- the historic Tennis House
        # (a NYC landmark near the Picnic House / Long Meadow) sits at
        # the park's north end by this entrance, not the newer Tennis
        # Center down at Parkside Ave, which is why the cross street
        # (not the "tennis" name) is what was searched.
        "name": "Prospect Park hill",
        "address": "Prospect Park W & 9th St, Brooklyn, NY 11215, USA",
        "lat": 40.6646355,
        "lng": -73.9768391,
        "place_id": (
            "EjFQcm9zcGVjdCBQYXJrIFcgJiA5dGggU3QsIEJyb29rbHluLCBOWSAxMTIx"
            "NSwgVVNBImYiZAoUChIJe6TZWRtbwokR2H8OlXuYT3cSFAoSCXuk2VkbW8KJ"
            "Edh_DpV7mE93GhQKEgklE0dWG1vCiRHhtBSYA-b9ehoUChIJR-8MXfxawokR"
            "7mlImYf-84QiCg1T7jwYFbkH6NM"
        ),
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # In park between 42nd & 43rd St
        "name": "Sunset Park hill",
        "address": "5th Ave & 42nd St, Brooklyn, NY 11232, USA",
        "lat": 40.649596,
        "lng": -74.0056621,
        "place_id": (
            "Eio1dGggQXZlICYgNDJuZCBTdCwgQnJvb2tseW4sIE5ZIDExMjMyLCBVU0Ei"
            "ZiJkChQKEgmnTZHix1rCiRFtyxisILPiuRIUChIJp02R4sdawokRbcsYrCCz"
            "4rkaFAoSCVu-yyzGWsKJETuXsLDUSbIvGhQKEgl1MiBmzlrCiRH_bU-ht1IQ"
            "jSIKDdiiOhgV06Hj0w"
        ),
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # 172nd St between Teller Ave & Clay Ave
        "name": "Claremont Park hill",
        "address": "Teller Ave & E 172nd St, Bronx, NY 10456, USA",
        "lat": 40.839849,
        "lng": -73.9090484,
        "place_id": (
            "Ei1UZWxsZXIgQXZlICYgRSAxNzJuZCBTdCwgQnJvbngsIE5ZIDEwNDU2LCBV"
            "U0EiZiJkChQKEgn_Z94bQfTCiRGIZGBwPE32kRIUChIJ_2feG0H0wokRiGRg"
            "cDxN9pEaFAoSCbu_wwJI9MKJER4CSaeE1tayGhQKEglHs0OQ8fTCiRFPFo8i"
            "lIhd6CIKDZqqVxgVzF_y0w"
        ),
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # Behind ballfield #3 at Fulton Ave -- anchored on "Baseball
        # Field 3" itself (a real, distinctly numbered Google POI), the
        # concrete landmark the post describes the hill as being behind.
        "name": "Crotona Park hill",
        "address": "Crotona Park, Bronx, NY 10457, USA",
        "lat": 40.8416957,
        "lng": -73.8967071,
        "place_id": "ChIJ7W4pY2f0wokR72O-kEqvJK0",
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # Anywhere between 220th and 230th streets along Bronx Boulevard
        # -- no single cross street was given, so this anchors on the
        # range's midpoint (E 225th St).
        "name": "Shoelace Park hill",
        "address": "E 225th St, Bronx, NY 10466, USA",
        "lat": 40.8857173,
        "lng": -73.85388,
        "place_id": "ChIJN01wWSXzwokRf55_Xoa-NwM",
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # 19 St between Shore Blvd off Ditmars Blvd -- Astoria Park's
        # own Google listing gives its address as this exact street
        # segment, so the park's own place_id was kept rather than a
        # separate intersection lookup.
        "name": "Astoria Park hill",
        "address": (
            "19th St bet. Astoria Park S. and Ditmars Blvd, "
            "Astoria, NY 11105, USA"
        ),
        "lat": 40.7785364,
        "lng": -73.9228336,
        "place_id": "ChIJhTKnW1pfwokRybwkvof4QWs",
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # Playground at 79th St & Park Lane South
        "name": "Forest Park hill",
        "address": "Park Ln S & 79th St, Queens, NY 11421, USA",
        "lat": 40.6955223,
        "lng": -73.8645512,
        "place_id": (
            "EipQYXJrIExuIFMgJiA3OXRoIFN0LCBRdWVlbnMsIE5ZIDExNDIxLCBVU0Ei"
            "ZiJkChQKEgnHKkaQ4F3CiREje3e0stCJdxIUChIJxypGkOBdwokRI3t3tLLQ"
            "iXcaFAoSCV0TJc4FXsKJEXKrXwCVqq2TGhQKEgm7iFu2Z17CiRHUqYiy9lPA"
            "-yIKDdekQRgV-Cn50w"
        ),
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # Jamaica Avenue & Elton Street -- "Lower Highland Playground" is
        # a real, distinctly named Google POI at exactly this
        # intersection, so its own name and place_id are used as-is.
        "name": "Lower Highland Playground",
        "address": "Jamaica Avenue &, Elton St, Brooklyn, NY 11208, USA",
        "lat": 40.68377650000001,
        "lng": -73.8860101,
        "place_id": "ChIJlfXg98pdwokRrJ3eoo07tBE",
        "tags": ["sledding-hill", "outside-manhattan"],
    },
    {
        # NEEDS_REVIEW: no Google pin of its own. Interpolated between
        # Outlook Hill (40.686768, -74.0245573) and Slide Hill Playground
        # (40.6861107, -74.0235021) at 2/3 of the way east, matching its
        # position on the Governors Island visitor map (west to east:
        # Outlook, Discovery, Grassy, Slide).
        "name": "Governors Island Grassy Hill",
        "address": None,
        "lat": 40.6863298,
        "lng": -74.0238538,
        "place_id": None,
        "maps_url_override": "https://www.google.com/maps/@40.6863298,-74.0238538,19z",
        "tags": ["sledding-hill", "nyc"],
    },
    {
        # NEEDS_REVIEW: no Google pin of its own. Interpolated at 1/3 of
        # the way from Outlook Hill toward Slide Hill Playground, per
        # the same visitor-map ordering as Grassy Hill above.
        "name": "Governors Island Discovery Hill",
        "address": None,
        "lat": 40.6865489,
        "lng": -74.0242056,
        "place_id": None,
        "maps_url_override": "https://www.google.com/maps/@40.6865489,-74.0242056,19z",
        "tags": ["sledding-hill", "nyc"],
    },
]


def build_maps_url(name, place_id):
    """
    Builds a working Google Maps link from a place id, matching the
    format the app's own maps_link() template helper generates.

    Args:
        name (str): The place's display name
        place_id (str): A Google place id

    Returns:
        str: A Google Maps search URL that opens the real listing
    """
    from urllib.parse import quote

    return (
        "https://www.google.com/maps/search/?api=1&query="
        + quote(name) + "&query_place_id=" + quote(place_id)
    )


def get_or_create_list(conn, name, dry_run):
    """
    Finds the target list, creating it if this is somehow the first
    place ever added to it.

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The list's display name
        dry_run (bool): When true, never writes

    Returns:
        int: The list's row id, or None in a dry run with no existing list
    """
    row = conn.execute("SELECT id FROM lists WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]

    if dry_run:
        print(f"  Would create list {name!r} (does not exist yet)")
        return None

    cursor = conn.execute(
        "INSERT INTO lists (name, kind, decided) VALUES (?, 'saved_list', 1)",
        (name,),
    )
    conn.commit()
    return cursor.lastrowid


def link_to_list(conn, place_id, list_id, dry_run):
    """
    Adds a place to a list if it is not already on it.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        list_id (int): The list row id
        dry_run (bool): When true, never writes

    Returns:
        bool: True when a new link was created
    """
    if dry_run:
        return True

    cursor = conn.execute(
        "INSERT OR IGNORE INTO place_lists (place_id, list_id) VALUES (?, ?)",
        (place_id, list_id),
    )
    conn.commit()
    return bool(cursor.rowcount)


def apply_tags(conn, place_id, tag_slugs, dry_run):
    """
    Applies every tag in tag_slugs to a place, skipping ones it already
    carries.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tag_slugs (list): Tag slugs to apply
        dry_run (bool): When true, never writes

    Returns:
        None
    """
    if dry_run:
        return

    for slug in tag_slugs:
        tags.apply_tag(conn, place_id, slug, source="manual")


def main():
    """
    Adds every location in NEW_PLACES and EXISTING_PLACE_IDS to the NYC
    Sledding list, creating new place rows only where one does not
    already exist.

    Returns:
        int: Process exit code, 0 on success
    """
    dry_run = "--dry-run" in sys.argv[1:]

    config = get_config()
    conn = connect_standalone(config.DATABASE_PATH)
    init_schema(conn)

    list_id = get_or_create_list(conn, LIST_NAME, dry_run)

    created, linked, tagged = 0, 0, 0

    # Places that already exist -- link and tag only, note untouched
    for slug_hint, place_id_value in EXISTING_PLACE_IDS.items():
        row = conn.execute(
            "SELECT id, name FROM places WHERE place_id = ?", (place_id_value,)
        ).fetchone()

        if not row:
            print(f"SKIP: expected existing place not found (place_id={place_id_value})")
            continue

        print(f"Existing: {row['name']!r} (id={row['id']})")

        if list_id and link_to_list(conn, row["id"], list_id, dry_run):
            linked += 1
            print("  -> linked to NYC Sledding")
        else:
            print("  -> already on NYC Sledding" if list_id else "  -> would link")

        apply_tags(conn, row["id"], ["sledding-hill"], dry_run)
        tagged += 1

    # New rows, matched by slug so a second run does not duplicate them
    for entry in NEW_PLACES:
        from services.slugs import base_slug

        stem = base_slug(entry["name"])
        existing = conn.execute(
            "SELECT id FROM places WHERE slug = ? OR (place_id IS NOT NULL AND place_id = ?)",
            (stem, entry["place_id"]),
        ).fetchone()

        if existing:
            place_row_id = existing["id"]
            print(f"Already added: {entry['name']!r} (id={place_row_id})")
        else:
            print(f"New: {entry['name']!r}")
            if dry_run:
                print(f"  address: {entry['address']}")
                print(f"  lat/lng: {entry['lat']}, {entry['lng']}")
                created += 1
                continue

            maps_url = (
                build_maps_url(entry["name"], entry["place_id"])
                if entry["place_id"] else None
            )

            cursor = conn.execute(
                """
                INSERT INTO places
                    (place_id, name, note, maps_url, maps_url_override,
                     media_url, media_kind, address, lat, lng)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["place_id"], entry["name"], NOTE, maps_url,
                    entry.get("maps_url_override"), MEDIA_URL, MEDIA_KIND,
                    entry["address"], entry["lat"], entry["lng"],
                ),
            )
            place_row_id = cursor.lastrowid
            conn.commit()
            ensure_slug(conn, place_row_id, entry["name"])
            created += 1

        if list_id and link_to_list(conn, place_row_id, list_id, dry_run):
            linked += 1
            print("  -> linked to NYC Sledding")

        apply_tags(conn, place_row_id, entry["tags"], dry_run)
        tagged += 1

    conn.close()

    verb = "Would create" if dry_run else "Created"
    print(f"\n{verb} {created} new place(s), linked {linked}, tagged {tagged}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
