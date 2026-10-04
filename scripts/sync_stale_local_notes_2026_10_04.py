"""
One-time catch-up: pulls Annie's own live-UI edits on the shared
database down to local.

Found while scanning for places like astoria-park-hill (see
apply_reviewed_notes.py) -- the shared staging/production database
has a richer name and/or note than local for these places, because
Annie edited them directly through the app on staging (including,
in a couple of cases, testing the Ctrl-K link shortcut itself) and
the place-level library sync only fills in places local is missing
entirely, never content on a place both sides already have. Local
was simply never caught up.

Three places needed Annie's own call rather than an automated
overwrite, since local wasn't simply stale for these -- resolved
2026-10-04, now included in AUTHORITATIVE below like everything else:

- mercer-labs: local's note had a closing "10% off coupon" line the
  server's didn't. "It's old" -- dropped, matching the server.
- high-line-north-entrance and high-line-south-entrance-2: local had
  a long essay-style note on the south entrance only; the server had
  the same essay on the north entrance only, with the other side
  blank. "Both!" -- same essay text on both entrances now, each
  keeping its own entrance's emoji in the name (the north entrance
  takes the server's "walking man" emoji, the south entrance keeps
  local's "walking woman" one, rather than the apparent swap between
  the two sides).

Four of the remaining eleven notes (prospect-park-hill,
national-museum-of-mathematics, rockaway-beach, golden-diner) still had
a bare or label-only address even on the shared database, so
propose_link_sweep() (services/link_text.py) was run on those server
values too -- they land in local already converted, not needing yet
another pass later.

Usage:
    python3 scripts/sync_stale_local_notes_2026_10_04.py [--db PATH] [--dry-run]
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import get_config
from services.db import get_db


# slug -> (name, note) as they stand on the shared staging/production
# database (two entries hand-corrected -- see the module docstring).
# Local gets overwritten to match exactly.
AUTHORITATIVE = {
    'brooklyn-flea': (
        'Brooklyn Flea Market',
        None,
    ),
    'fairfield-hotel': (
        'Fairfield by Marriott Inn & Suites New York Midtown Manhattan/Penn Station',
        "The views of Manhattan from the 33rd floor are incredible, especially at night. And you don't need to stay there to enjoy. The Blu33 NYC Rooftop Bar is also at this location if you're feeling thirsty. 🍷\r\n\r\nPress R in the elevator to get there. \r\n\r\nIt's reportedly only open from 3pm to 12am, April to November. \r\n\r\nNote: Both reels are in Spanish but no translation needed. 🏙️\r\n\r\nReel [here](https://www.facebook.com/reel/856475994161677) and [here](https://www.facebook.com/share/r/1TNADkE7fK).",
    ),
    'prospect-park-hill': (
        'Prospect Park',
        'This hill was identified as Instagrammer @littlekidbigcity_newyork as good for sledding. Post [here](https://www.instagram.com/p/C3RJ3ebrI-8/).\r\n\r\nThe hill is reportedly between the Tennis House and 9th Stree. Pin to the Tennis House [here](https://maps.app.goo.gl/bdykGPuC37x8JBf39).',
    ),
    'sunshine-laundromat': (
        'Sunshine Laundromat (and Speakeasy) 🧺🍷🍻🥃',
        'The speakeasy is hidden in a laundromat and has arcade games! \n\nReel [here](https://www.facebook.com/share/r/1C4YsG9CvD/).',
    ),
    'bridle-path': (
        'Bridle Path',
        'This is a really beautiful trail in Central Park that hugs the Jacqueline Kennedy Onassis Reservoir.',
    ),
    'area-53-adventure-park': (
        'Area 53 - Adventure Park',
        'It has arcade games, a rollerskating rink, and an obstacle course suspended above ground. And every Thursday they have happy hour and a DJ. \r\n\r\nReel [here](https://www.facebook.com/reel/27776524621983882) and [here](https://www.facebook.com/share/r/196DgSFLUm/).',
    ),
    'national-museum-of-mathematics': (
        'National Museum of Mathematics',
        'A surprisingly fun, fully interactive math museum that moved to a 34,363-square-foot Chelsea space with 60+ exhibits in February 2026, famous for its square-wheeled tricycle you can actually ride.\r\n\r\nReel [here](https://www.instagram.com/reel/DdkYEdysIwH/).',
    ),
    'rockaway-beach': (
        'Rockaway Beach',
        'The ferry ride from the city is half the experience. Instructions [here](https://www.instagram.com/reel/C7WjHQ2A5kh/).\r\n\r\nFrom its Google Maps listing:\r\nA vast, sandy beach and 5.5-mile boardwalk draw throngs of families to Rockaway Beach in summer for swimming, sunbathing, and sports like volleyball and skateboarding. Seasonal vendors sell pizza, arepas, and Italian ice, and bars have lively patios. Surfers catch year-round breaks all along the coast. Pastel condos and houses, many rebuilt since 2012’s Hurricane Sandy, line the streets, as do 1960s apartment towers.',
    ),
    'golden-diner': (
        'Golden Diner',
        "Apparently they have the best pancakes in the country? \r\n\r\nI can confirm these are incredible. Highly recommend it with the fruit compote. Their Arnold Palmer was also the best I've ever had!\r\n\r\nReel [here](https://www.facebook.com/share/r/1Ngw3L25Fb/?mibextid=wwXIfr).",
    ),
    'the-morgan-library-museum': (
        'The Morgan Library & Museum',
        'Amazingly ornate library and museum. Reel [here](https://www.facebook.com/share/r/1BVALaitp8/).',
    ),
    'partea-nyc-union-square': (
        'PARTEA NYC - Union Square',
        'There’s a new game stop in Manhattan! Inspired by Taiwanese night markets, Partea is a sleek new destination filled with arcade games and Taiwanese street food.\r\n\r\nEnjoy menu favorites such as bubble tea and fried chicken while trying your luck winning some fun plush toys from the claw machines that take tokens.\r\n\r\nVisit today, August 18th, to celebrate its Grand Opening, and to grab your free raffle ticket. Tickets will be given to every customer through the whole day, and prizes include free Partea meals for a year, $100 in tokens, $100 meal voucher, and more.\r\n\r\nWHERE: 📍220 East 14th Street\r\n\r\nWHEN: ⏰Open daily! Friday 11am - 10pm, Sat 11am- 12am, Sun - Thurs 11am - 11pm\r\n\r\nReel [here](https://www.instagram.com/p/CwF1uD_stsj/).',
    ),
    'mercer-labs': (
        'Mercer Labs',
        'Reel [here](https://www.instagram.com/reel/C7428OuvqZv/).\n\nWelcome to Mercer Labs - NYC’s first Museum of Art and Technology, currently in previews.\n\nThe inaugural exhibition, “LIMITLESS” invites you to explore a realm where technology and art collide. Led by artist and founder Roy Nachum, the experimental institution stands at a massive 45,000 square ft (!) and intertwines art with technology in unprecedented ways, all redefining your perception of art.\n\nThe pieces are not just to be seen, but experienced – challenging your senses, and inviting interaction and introspection. Experiences include immersive digital projection rooms, mirrored spaces, robot installations, ball pits, life-size game sets, and heavy fog. It is unlike anything you seen, and beyond words.',
    ),
    'high-line-north-entrance': (
        'High Line north entrance 🚶🏽\u200d♂️',
        "Walking the High Line is my fave thing to do in the city. It's a totally different experience at night. I asked Claude (my fave AI tool atm) to write a summary, and it understood the assignment:\r\n\r\nWalk the High Line at noon and you're weaving through drifts of native grasses and perennials, planted in the wild, unruly style that made this park famous. It takes a team of professional horticulturists and hundreds of volunteers—who show up every March for the Spring Cutback alone—to pull this off. \r\n\r\nCome back after dark and the whole thing transforms. Low bollard lighting keeps the plantings glowing without washing out the skyline views, and the crowds thin out into something closer to a quiet, elevated stroll above the city. Same 1.45 miles, two completely different parks.\r\n\r\nThe High Line Plinth—located on the High Line at West 30th Street and 10th Ave—is a dedicated space that showcases a rotating series of monumental contemporary art commissions.\r\n\r\nI walked this for years during the day. Then I went later in the day, and the sun set early into my walk. Wow, what a transformation.\r\n\r\nThe story behind the High Line is very cool. There's a [documentary about it](https://www.youtube.com/watch?v=7CgTlg_L_Sw) that's close to an hour long. It's a fascinating story.\r\n\r\nNote: Dogs are not allowed on the High Line.",
    ),
    'high-line-south-entrance-2': (
        'High Line south entrance 🚶\u200d♀️',
        "Walking the High Line is my fave thing to do in the city. It's a totally different experience at night. I asked Claude (my fave AI tool atm) to write a summary, and it understood the assignment:\r\n\r\nWalk the High Line at noon and you're weaving through drifts of native grasses and perennials, planted in the wild, unruly style that made this park famous. It takes a team of professional horticulturists and hundreds of volunteers—who show up every March for the Spring Cutback alone—to pull this off. \r\n\r\nCome back after dark and the whole thing transforms. Low bollard lighting keeps the plantings glowing without washing out the skyline views, and the crowds thin out into something closer to a quiet, elevated stroll above the city. Same 1.45 miles, two completely different parks.\r\n\r\nThe High Line Plinth—located on the High Line at West 30th Street and 10th Ave—is a dedicated space that showcases a rotating series of monumental contemporary art commissions.\r\n\r\nI walked this for years during the day. Then I went later in the day, and the sun set early into my walk. Wow, what a transformation.\r\n\r\nThe story behind the High Line is very cool. There's a [documentary about it](https://www.youtube.com/watch?v=7CgTlg_L_Sw) that's close to an hour long. It's a fascinating story.\r\n\r\nNote: Dogs are not allowed on the High Line.",
    ),
}


def sync_stale_local_notes(conn, dry_run=False):
    """
    Overwrites each place's name and note to match the shared database

    Args:
        conn (sqlite3.Connection): Open database connection
        dry_run (bool): Report what would change without writing it

    Returns:
        tuple[int, list[str]]: How many places were written, and the
            slugs that couldn't be found
    """
    changed = 0
    missing = []

    for slug, (name, note) in AUTHORITATIVE.items():
        row = conn.execute(
            "SELECT id, name, note FROM places WHERE slug = ?", (slug,)
        ).fetchone()

        if not row:
            missing.append(slug)
            continue

        if row["name"] == name and row["note"] == note:
            print(f"  unchanged  {slug}")
            continue

        print(f"  {'would write' if dry_run else 'writing'}  {slug}")
        changed += 1
        if not dry_run:
            conn.execute(
                "UPDATE places SET name = ?, note = ?, updated_at = datetime('now') WHERE id = ?",
                (name, note, row["id"]),
            )

            # Keeps the full-text search index in step with the note,
            # the same reason services/notes.py's save() does this
            from services.google_details import sync_place_search_text
            sync_place_search_text(conn, row["id"])

    if not dry_run:
        conn.commit()

    return changed, missing


def main():
    """
    Parses arguments and runs the catch-up against the chosen database

    Args:
        None

    Returns:
        None
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="Database path (defaults to the app's own config)")
    parser.add_argument("--dry-run", action="store_true", help="Report changes without writing them")
    args = parser.parse_args()

    from app import create_app

    config_class = get_config()
    if args.db:
        config_class = type("C", (config_class,), {"DATABASE_PATH": args.db})

    app = create_app(config_class)
    with app.app_context():
        conn = get_db()
        changed, missing = sync_stale_local_notes(conn, dry_run=args.dry_run)

    print(f"\n{'Would write' if args.dry_run else 'Wrote'} {changed} of {len(AUTHORITATIVE)} places.")
    if missing:
        print("No place found for these slugs (check for a rename or typo):")
        for slug in missing:
            print(f"  - {slug}")


if __name__ == "__main__":
    main()
