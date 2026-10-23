# ========================================================================
#   About This File
# ========================================================================

"""
Applies your hand-reviewed corrections from the Link Sweep dashboard.

These aren't the Link Sweep's own mechanical [label](url) proposals.
They're specific notes you read on the review screen, rewrote by hand
(sometimes dropping a sentence, moving a URL, swapping in an updated
one, or writing the Markdown link yourself), and handed back verbatim.
This is a one-off record of exactly what you approved and where, run
once and kept in git as the audit trail for that batch.

Usage:
    python3 scripts/apply_reviewed_notes.py [--db PATH] [--dry-run]

Defaults to DATABASE_PATH from the environment/config, same as the app
itself, so running it with no arguments on the server applies it to
whichever database that environment actually points at.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import sqlite3
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.config import get_config
from services        import notes
from services.db     import get_db

REVIEWED_NOTES = {
    "6bc-botanical-garden": (
        "A beautiful botanical garden with a treehouse (website / reel).\n\n"
        "Website [here](https://www.6bcgarden.org/) and reel "
        "[here](https://www.instagram.com/p/C8ziXJwujOk/)."
    ),
    "alley-pond-adventure-course": (
        "Calling all thrillseekers: Did you know Queens has its own ropes course? "
        "Climb, jump, and zip through Alley Pond Park at 40 feet up, led by our "
        "expert facilitators! Join us for free public programs on Sundays "
        "(June 2 through October 27), or with a group during the week for a fee. \n\n"
        "Free programs are available for individuals aged 8 and older on a "
        "first-come, first-served basis on Sundays at 9:30 a.m. and 1:00 p.m., "
        "June 2, 2024 through October 27, 2024 (weather permitting). Morning "
        "program registration takes place from 9:30 a.m to 10:00 a.m and "
        "afternoon program registration takes place from 1:00 p.m to 1:30 p.m. "
        "Anyone arriving late may be turned away. \n\n"
        "Website [here](https://www.nycgovparks.org/programs/rangers/adventure-course) "
        "and reel [here](https://www.instagram.com/p/C7M9jZhPIu7/)."
    ),
    "ample-hills-creamery-chelsea": (
        "Voted best ice cream in Manhattan. Best flavors are supposed to be the "
        "Ooey Gooey and Snap Mallow Pop. "
        "[Flavors here](https://amplehills.com/pages/flavor)."
    ),
    "balloon-museum-nyc-daydream": (
        "Reels [here](https://www.facebook.com/share/v/1D19wPC3WZ/) and "
        "[here](https://www.facebook.com/share/v/19GZ3dUKSf/)."
    ),
    "arte-museum-new-york": (
        "It's a a massive 51,000-square-foot immersive digital art experience "
        "located at 61 Chelsea Piers. It uses state-of-the-art projection "
        "mapping, multi-channel soundscapes, and custom fragrances to blend "
        "nature's eternal beauty with cutting-edge technology.\n\n"
        "Video [here](https://www.facebook.com/elleryisalwayshere/videos/2008460603378540/). "
        "(Note: It's an ad but a good, quick tour.)"
    ),
    "attaboy": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "bathtub-gin": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "ayada": (
        "Reel [here](https://www.instagram.com/reel/DaQKieguL8r/) and "
        "[here](https://www.facebook.com/share/r/1EbWTXpvw6/)."
    ),
    "ayza-wine-chocolate-bar": (
        "NYer Amy Vernon gave this place a glowing review "
        "[on Twitter](https://twitter.com/AmyVernon/status/1445049879798194180): "
        "\"yessss @AyzaWineBarNYC is one of my all-time faves. Service is, hands "
        "down, the best, and prices are incredibly reasonable (particularly for "
        "the neighborhood) for fantastic food. Also: Chocolate martini; need I "
        "say more?\" \n\n"
        "No, you need not, Amy! This should do it. \U0001f481‍♀️"
    ),
    "beetle-house": (
        "Everyday is Halloween at this NYC Restaurant \U0001f383\n\n"
        "Welcome to one of the most strange and unusual dining experiences in "
        "the city! At Beetle House you can enjoy a three-course dinner, while "
        "being wowed at your table by the ever-changing dining room "
        "entertainment.\n\n"
        "Entertainment includes singers, sword swallowers, magicians, "
        "psychics, metalists, sideshow acts, contortionists, impersonators, "
        "and many more!  Many of the costumed characters will be straight "
        "from Halloween movies (with a strong emphasis on Tim Burton "
        "classics) such as Beetlejuice, Edward Scissorhands and more. All "
        "ages welcome!\n\n"
        "WHERE: \U0001f4cd308 East 6th Street New York, NY\n\n"
        "WHEN: ⏰ Not just for Halloween! The restaurant is open all year "
        "around and is permanent.\n\n"
        "RESERVATIONS: \U0001f4d5Reservations STRONGLY recommended (especially "
        "during spooky season!).\n\n"
        "PRICE: \U0001f39fAll ages! Guests 12 years and older are $55 and "
        "include a full three course meal and dining room entertainment. "
        "Ages 12 and under have a children’s menu for $20.\n\n"
        "Reel [here](https://www.instagram.com/p/Cxx0MByr2E2/)."
    ),
    "benfaremo-the-lemon-ice-king-of-corona": (
        "Listed in BI video [here](https://youtu.be/YvPqrwGDgnM?t=277) and "
        "reviewed [here](http://bit.ly/2ZqTHKd)."
    ),
    "better-read-than-dead-books": (
        "I can't confirm if it actually has a café from the reviews, but it "
        "was included in a Time Out list of best bookstore cafés in the city "
        "[here](https://bit.ly/3ZXoQEQ)."
    ),

    "book-club-bar": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "cafe-con-libros": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "yu-me-books": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "the-lit-bar": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "dear-friend-books": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "topos-bookstore-cafe": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "the-center-for-fiction": (
        "It was included in a Time Out list of best bookstore cafés in "
        "the city [here](https://bit.ly/3ZXoQEQ)."
    ),
    "bowtie-bar": (
        "Reel [here](https://www.instagram.com/reel/C9C6WjLtvj7/?igsh=MWh6aG9tZjhndjFwdw==)."
    ),
    "brennan-carr": (
        "Video of them making the roast beef sandwiches "
        "[here](https://www.facebook.com/share/r/1EtV3WynNs/). \U0001f924"
    ),
    "brooklyn-bridge": (
        "You can walk across it! Amazing views of the city! Destinee "
        "likes to go to Cafe Patoro and get PDQ bites and walk across "
        "the Brooklyn Bridge. Ian NYC has great tips on where to take "
        "the best pics on the bridge "
        "[here](https://www.facebook.com/watch/?v=1080149871045419)."
    ),
    "bryant-park": (
        "Free yoga every Wed at 6pm. Register "
        "[here](https://www.eventbrite.com/e/bryant-park-yoga-wednesday-evening-classes-2024-tickets-890586045837?aff=oddtdtcreator).\n\n"
        "Also, 40+ free games "
        "[here](https://www.instagram.com/p/C8RymhYOiKv/) (across from "
        "FedEx on 40th closer to 6th Ave)."
    ),
    "bubble-planet-an-immersive-experience-american-dream-mall": (
        "Reel [here](https://www.instagram.com/reel/C70CvjjPDlm/)."
    ),
    "camp-a-family-experience-store": (
        "A \"family experience store\" on Fifth Avenue with rotating "
        "immersive play worlds (like a Bluey experience) behind a magic "
        "door.\n\n"
        "Bluey‘s house is behind a magic door. \n\n"
        "Reel [here](https://www.facebook.com/share/r/1CmQUJU6d5/)."
    ),
    "astoria-park-hill": (
        "This hill was identified as Instagrammer "
        "@littlekidbigcity_newyork as good for sledding. "
        "Reel [here](https://www.instagram.com/p/C3RJ3ebrI-8/)."
    ),
    "charles-pan-fried-chicken": (
        "YouTube short about it "
        "[here](https://youtube.com/shorts/U058TnO4sA4?si=cnvPHIJDR6dhbXTB)."
    ),
    "complete-playground": (
        "NYC's largest indoor playground at 45,000 square feet across "
        "three levels, a neuro-inclusive nonprofit welcoming kids ages "
        "10 months to 12 years, with a multi-level play maze, "
        "trampolines, and a sensory room.\n\n"
        "$50 for a parent / child\n\n"
        "Reel [here](https://www.instagram.com/reel/C5mYcxiPuJX/)."
    ),
    "crif-dogs": (
        "Free hot dog in July 2024 on Mon and Wed \n\n"
        "Reel [here](https://www.instagram.com/p/C817ooKzs1e/)."
    ),
    "danny-coops-cheesesteaks": (
        "Looks like an amazing Philly cheesesteak! \n\n"
        "Reel [here](https://www.facebook.com/share/r/1FsgYnp7Qf/?mibextid=wwXIfr)."
    ),

    "untermyer-gardens-conservancy": (
        "Reel [here](https://www.instagram.com/p/C8IMwhJOzrH/) and "
        "[here](https://www.youtube.com/watch?v=X2XZ9I7Ccqg)."
    ),
    "gansevoort-peninsula": (
        "Reel [here](https://www.instagram.com/reel/C7chLLCPJOe/) and "
        "website [here](https://hudsonriverpark.org/locations/gansevoort-peninsula/)."
    ),
    "the-back-room": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc) "
        "and reel [here](https://www.facebook.com/share/r/164jzfW5UE/?mibextid=wwXIfr)."
    ),
    "economy-candy": (
        "Economy Candy is a NYC institution. Since 1937, the Cohen "
        "family has been serving up sweets and nostalgia from this "
        "Lower East Side shop. Visit to stock up on your favorite sweet "
        "treats from 2,000+ items in stock, including Halloween "
        "favorites like spiders, snakes, gummy brains, teeth and so "
        "much more - it’s the ultimate place for parents to shop "
        "for trick-or-treats and Halloween candy galore!\n\n"
        "Had too much sugar? There’s also a selection of magic & "
        "joke sets, tins, toys, and vintage trading card packs. It is "
        "SO FUN to explore! A must visit for all ages.\n\n"
        "Reel [here](https://www.instagram.com/p/Cyj2DcKLLzg/)."
    ),
    "dominique-ansel-bakery": (
        "Inventor of the famed cronut, which is a croissant-donut "
        "pastry. Blooming hot chocolate is also thick and rich...and "
        "very hot.\n\n"
        "The famed Dominique Ansel Bakery in Soho has a special "
        "chocolatey treat - a hot chocolate that actually blooms for "
        "you right at your seat.\n\n"
        "Reel [here](https://www.instagram.com/p/C2xHSXUrBx6/)."
    ),
    "terina": (
        "Reel [here](https://www.facebook.com/share/v/1AtWYjDp9U/)."
    ),
    "ford-foundation-center-for-social-justice": (
        "Is the warm weather giving you Spring fever? Here’s your "
        "reminder that It’s summer all year around at this lush "
        "green atrium, and it’s FREE!\n\n"
        "The Ford Foundation Garden boasts a 160-foot tall atrium that "
        "holds nearly 40 species of trees, vines, and vegetation. There "
        "is also a reflecting pool and a sensory garden with plant life "
        "you are encouraged to touch and smell.\n\n"
        "A calm and relaxing oasis in Midtown Manhattan! Free and open "
        "to the public.\n\n"
        "WHERE: \U0001f4cd320 East 43rd Street in New York City\n\n"
        "WHEN: ⏰Open Monday – Friday, 11am – 6pm. Saturday "
        "11am - 6pm when there is an exhibition on view.\n\n"
        "TICKETS: \U0001f39fFree! No tickets needed.\n\n"
        "FUN FACT: \U0001f4d5The Ford Foundation was completed in 1967 "
        "and designated a national landmark in 1997.\n\n"
        "Reel [here](https://www.instagram.com/p/C36VDNFLps6/)."
    ),
    "the-garret": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "nothing-really-matters": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "the-little-shop": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "saint-tuesday": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "little-branch": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),
    "please-dont-tell": (
        "Timeout listicle of best speakeasies "
        "[here](https://www.timeout.com/newyork/bars/the-best-speakeasies-in-nyc)."
    ),

    "hou-yi-hot-pot": (
        "YouTuber highly recommended it "
        "[here](https://youtu.be/3zbrbNCdn_U?t=926). One of the best hot "
        "pot places in NYC. Spicy and they give you a bunch of small "
        "drinks? (Didn't understand that part.)"
    ),
    "hudson-table-brooklyn": (
        "If Chopt were a restaurant. The only place in NYC where chefs "
        "face-off in a multi-course culinary battle. \n\n"
        "Reel [here](https://www.facebook.com/share/r/16FCiTzVmb/?mibextid=wwXIfr)."
    ),
    "ichiran-ramen-ny-times-square": (
        "Featured in this Reel "
        "[here](https://www.facebook.com/reel/3252789268383944?mibextid=0NULKw&fs=e&s=TIeQ9V)."
    ),
    "intrepid-museum": (
        "Free movies one Friday a month in summer. More info "
        "[here](https://www.instagram.com/reel/C7NYHBbvLQW/)."
    ),
    "japan-village": (
        "Looks amazing. \n\n"
        "Reel [here](https://www.facebook.com/share/r/15tMkhxKP2/?mibextid=wwXIfr)."
    ),
    "jefferson-market-library": (
        "This library looks like a castle.\n\n"
        "Reel [here](https://www.facebook.com/share/r/1Eeq1GERwH/?mibextid=wwXIfr)."
    ),
    "jhoanes-bakery-coffee": (
        "The pastries are wild!\n\n"
        "Reel [here](https://www.facebook.com/share/r/1NEmFXviaq/)."
    ),

    "katzs-delicatessen": (
        "One of NYC's original Jewish delis. Was in the movie Harry "
        "Meets Sally (orgasm scene). Meat is really tender. Charming "
        "guy had the pastrami on rye with deli mustard. It was huge. \n\n"
        "YouTube short [here](https://youtu.be/yygImdiCkYI?t=87)."
    ),
    "la-bella-ferrara": (
        "Recommended by Strictly Dumpling "
        "[here](https://youtu.be/3zbrbNCdn_U?t=618). It's supposed to "
        "be one of the most famous bakeries in NYC. He showed the "
        "lobster tail (which he said you can only get on the weekend). "
        "Looks amazing. He said the smaller version is crispier."
    ),

    "stavros-niarchos-foundation-library": (
        "Free rooftop on the 7th floor.\n\n"
        "YouTube short [here](https://www.youtube.com/watch?v=SepRZiBhX5M)."
    ),
    "steight-behind-kuniya-hair": (
        "Hidden behind a hair salon. \n\n"
        "Reel [here](https://www.facebook.com/share/r/1AtfmrF9DU/?mibextid=wwXIfr)."
    ),
    "sunshine-laundromat": (
        "The speakeasy is hidden in a laundromat and has arcade games! \n\n"
        "Reel [here](https://www.facebook.com/share/r/1C4YsG9CvD/)."
    ),
    "sylvias": (
        "Known for ribs and fried chicken and waffles. \n\n"
        "YouTube short [here](https://youtu.be/YvPqrwGDgnM?t=190)."
    ),
    "the-downtown-boathouse-at-pier-26": (
        "From May to Oct at pier 26, they offer free kayaking. Calendar "
        "with dates and times can be found on "
        "[their website](https://www.downtownboathouse.org/free-kayaking)."
    ),
    "the-halal-guys": (
        "Reportedly the best Halal Guys in the city. People wait for "
        "hours. Get the chicken and rice with white sauce and red "
        "sauce.\n\n"
        "YouTube short [here](https://youtu.be/yygImdiCkYI?t=525)."
    ),
    "the-ready-cantina": (
        "Crazy happy hour!\n$1 Tacos & $9 Margaritas Happy Hour\n"
        "Monday – Friday | 4pm–6pm\nSaturday – Sunday | "
        "12pm–3pm\n\n\n"
        "Hours of Operation\nMonday – Friday 4PM-11PM\nSaturday "
        "– Sunday 12PM-11PM\n\n"
        "Website [here](https://moxyeastvillage.com/the-ready-rooftop-bar/)."
    ),
    "tutto-apposto-cucina-italiana": (
        "Need to try the 4-cheese lobster risotto. And it’s "
        "gluten-free.\n\n"
        "Reel [here](https://www.facebook.com/share/r/151ENvmtCw/)."
    ),
    "vanessas-dumpling-house": (
        "The YouTube reviewer highly recommended the sesame pancake "
        "sandwich. He gets spicy, hot oil wontons and sesame pancake "
        "sandwich w/ beef. He puts dumpling sauce and sriracha on his. "
        "He complained they don't give you enough meat. Maybe order it "
        "w/ extra beef? He also dips pieces of the pancake into the hot "
        "sauce from the wontons.\n\n"
        "YouTube short [here](https://youtu.be/3zbrbNCdn_U?t=823)."
    ),
    "village-square-pizza": (
        "YouTuber said it was some of the best he's ever had. They got "
        "pepperoni pizza w/ honey (sweet and spicy honey). Looked like "
        "deep dish. \n\n"
        "YouTube video [here](https://youtu.be/yygImdiCkYI?t=325)."
    ),
    "vinnies": (
        "Internet-famous pizza! Known for their pizza-on-pizza. Also "
        "gluten-free options! \n\n"
        "YouTube video [here](https://youtu.be/yygImdiCkYI?t=882)."
    ),
    "wah-fung-fast-food": (
        "YouTube reviewer's fave place in NYC. Great deal on Amazing and "
        "CHEAP Chinese fast food. YouTube video "
        "[here](https://youtu.be/3zbrbNCdn_U?t=781). Reviews on Yelp are "
        "also over the top "
        "[here](https://www.yelp.com/biz/wah-fung-no-1-fast-food-new-york-3). "
        "Also in BI's video of top 31 places in NYC "
        "[here](https://youtu.be/YvPqrwGDgnM?t=210)."
    ),

    "lucali": (
        "NYT review [here](https://nyti.ms/2SsDW3W) and "
        "menu [here](https://www.lucalibrooklyn.com/brooklyn-menu/)."
    ),
    "282-knickerbocker-ave": (
        "The Mexican ice cream consists of 3 ingredients: fresh fruit, "
        "water, and sugar. They hand churn it for two hours. Fruit "
        "depends on the season.\n\n"
        "Reel [here](https://www.facebook.com/reel/1891714854879418)."
    ),

    "astoria-park": (
        "The South Hill between Shore Blvd and 19th St, closer to the "
        "bridge, was identified as a good sledding spot by "
        "@littlekidbigcity_newyork. "
        "Post [here](https://www.instagram.com/p/C3RJ3ebrI-8/)."
    ),

    "spyscape-spygames": (
        "A spy museum that turns visitors into secret agents through "
        "code-breaking, lie-detection, and a laser-tunnel challenge "
        "(SPYSCAPE from age 8, the active SPYGAMES from age 6)."
    ),
    "230-fifth-rooftop-bar": (
        "Happy Hour: M-F 2-7\n\n"
        "View of Empire State Building AND Chrysler Building\n\n"
        "Cool map of buildings [here](https://bit.ly/4eOZzD9)."
    ),
    "elevated-acre": (
        "This rooftop park is hidden between the office buildings in "
        "FiDi. \U0001f333\n\n"
        "Take two flights of escalators to Elevated Acre Park: You’ll "
        "find a large green field, flowers and greenery, great views "
        "and plenty of seating\n\n"
        "This rooftop park is free and open to the public 7AM to 10PM "
        "daily during the summer—and 8AM-8PM Oct - Apr.\n\n"
        "This spot is also accessible to persons with disabilities "
        "(enter through building lobby).\n\n"
        "It’s such a relaxing spot and would be great to grab a "
        "lunch with friends, bring a book, have a picnic or more.\n\n"
        "https://www.instagram.com/p/C8zS2xZuDw8/"
    ),
}



# ========================================================================
#   Applying Reviewed Notes
# ========================================================================

def apply_reviewed_notes(conn: sqlite3.Connection, dry_run: bool = False) -> tuple[int, list[str]]:
    """
    Writes every reviewed note, reporting what changed and what didn't

    Args:
        conn (sqlite3.Connection): Open database connection
        dry_run (bool): Report what would change without writing it

    Returns:
        tuple[int, list[str]]: How many notes were written, and the slugs that couldn't be found (so a typo doesn't silently do nothing)
    """

    changed = 0
    missing = []

    for slug, text in REVIEWED_NOTES.items():
        row = conn.execute(
            "SELECT id, note FROM places WHERE slug = ?", (slug,)
        ).fetchone()

        if not row:
            missing.append(slug)
            continue

        if row["note"] == text:
            print(f"  unchanged  {slug}")
            continue

        print(f"  {'would write' if dry_run else 'writing'}  {slug}")
        changed += 1
        if not dry_run:
            notes.save(conn, row["id"], text)

    return changed, missing


def main() -> None:
    """
    Parses arguments and runs the batch against the chosen database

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
        changed, missing = apply_reviewed_notes(conn, dry_run=args.dry_run)

    print(f"\n{'Would write' if args.dry_run else 'Wrote'} {changed} of {len(REVIEWED_NOTES)} notes.")
    if missing:
        print("No place found for these slugs (check for a rename or typo):")
        for slug in missing:
            print(f"  - {slug}")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()