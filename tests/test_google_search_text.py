"""
Tests for making Google Place Details content searchable.

Before this, places_fts only carried a place's name, your own note, and
the LLM enrichment summary. Everything the Google Maps API told us
(About, the AI overview, the review summary, the type, hours, confirmed
amenities, and the rest) was rendered on the detail page but invisible
to search. google_search_text() flattens that content into one blob,
sync_place_search_text() writes it into places_fts, and
migrate_places_fts() brings an existing database's index up to the new
four-column shape. These tests cover all three, plus the two real write
paths (a fresh Place Details fetch, an AI-researched restroom answer)
that populate it end to end.

Also covers mapview._google_fact_preview(): a search matching only
through an amenity, hours, parking, or payment label (real content once
this shipped, invisible before) had nowhere to show a "why did this
match" excerpt, since match_preview()'s own PREVIEW_FIELDS only scans
note/description/review_summary/generative_summary, none of which
hold an amenity label. A wheelchair or parking search returned real
results with no preview to show for them.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import mapview, resolver, search
from services.db import connect_standalone, init_schema
from services.google_details import google_search_text, sync_place_search_text


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None

    # search.parse_query() calls the live Anthropic API when a key is
    # configured, and Config.ANTHROPIC_API_KEY otherwise inherits
    # whatever real key is in this app's own .env. Left alone, the
    # SearchRouteFindsGoogleContentTest below is genuinely flaky: the
    # LLM parse of a query like "cash-only" is non-deterministic, and
    # occasionally classifies it as a vibe word rather than search
    # text (vibes don't filter, see search.py's own comment on that),
    # so the "search" would silently return everything. An empty key
    # here forces parse_query()'s deterministic keyword-only fallback.
    ANTHROPIC_API_KEY = ""


def _app(path):
    """
    Builds a Flask test app that points at the given database file

    Args:
        path (str): Filesystem path for the test database

    Returns:
        Flask: The configured test app
    """
    config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
    app = create_app(config)
    app.config["TESTING"] = True
    return app


class GoogleSearchTextTest(unittest.TestCase):
    """Tests google_search_text(), a pure function that needs no database."""

    def test_empty_place_returns_empty_string(self):
        """
        Checks that an empty place yields an empty search text

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(google_search_text({}), "")

    def test_about_is_included(self):
        """
        Checks that the about description is included in the search text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({
            "description": "Popular, cash-only venue for serious Italian dining.",
            "description_source": "google",
        })
        self.assertIn("cash-only", text)

    def test_an_ai_guess_is_included_the_same_as_about(self):
        # About and ai_guess share the description column, split by
        # description_source, and either way it should be searchable
        """
        Checks that an AI-inferred description is searchable the same way as an about description

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({
            "description": "A quiet reading room with couches.",
            "description_source": "ai_inferred",
        })
        self.assertIn("reading room", text)

    def test_generative_summary_and_review_summary_are_included(self):
        """
        Checks that the generative summary and review summary both appear in the search text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({
            "generative_summary": "Handmade pasta and a strong wine list.",
            "review_summary": "Diners love the seafood and tender meats.",
        })
        self.assertIn("Handmade pasta", text)
        self.assertIn("tender meats", text)

    def test_type_label_is_included(self):
        """
        Checks that the primary type label appears in the search text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({"primary_type_label": "Italian Restaurant"})
        self.assertIn("Italian Restaurant", text)

    def test_closed_status_is_included(self):
        """
        Checks that a closed business status appears as readable text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({"business_status": "CLOSED_TEMPORARILY"})
        self.assertIn("Temporarily closed", text)

    def test_operational_status_contributes_nothing(self):
        # display_fields() only surfaces the closed states, since operational
        # is the expected default and would just be noise here too
        """
        Checks that an operational status adds nothing to the search text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({"business_status": "OPERATIONAL"})
        self.assertEqual(text, "")

    def test_hours_are_flattened_into_day_and_time(self):
        """
        Checks that opening hours are flattened into day and time text

        Args:
            None

        Returns:
            None
        """
        import json
        text = google_search_text({
            "opening_hours": json.dumps(["Monday: 7:00 AM - 5:00 PM"]),
        })
        self.assertIn("Mon", text)
        self.assertIn("7:00 AM - 5:00 PM", text)

    def test_only_true_amenities_are_included(self):
        """
        Checks that only amenities marked true appear in the search text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({
            "details_fetched_at": "2026-09-18",
            "serves_coffee": 1,
            "delivery": 0,
        })
        self.assertIn("Serves coffee", text)
        self.assertNotIn("Delivery", text)

    def test_a_hand_confirmed_restroom_is_included(self):
        # No details_fetched_at at all, but a restroom answered by hand
        # before Google was ever asked still counts, same rule
        # display_fields() itself follows
        """
        Checks that a restroom confirmed by hand is searchable without Google details

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({"restroom": 1, "restroom_source": "user_confirmed"})
        self.assertIn("Restroom", text)

    def test_true_parking_options_are_included(self):
        """
        Checks that parking options marked true appear in the search text

        Args:
            None

        Returns:
            None
        """
        import json
        text = google_search_text({
            "parking_options": json.dumps({"freeParkingLot": True}),
        })
        self.assertIn("Free lot parking", text)

    def test_payment_sentence_is_included(self):
        """
        Checks that the payment options sentence appears in the search text

        Args:
            None

        Returns:
            None
        """
        import json
        text = google_search_text({
            "payment_options": json.dumps({"acceptsCashOnly": True}),
        })
        self.assertIn("Cash only", text)

    def test_rating_and_price_are_deliberately_excluded(self):
        # Numbers, not content anyone remembers and searches for by
        # word, and both already have their own real filters
        # (price_max, sort_by=rating) elsewhere in search.py
        """
        Checks that rating and price are left out of the search text

        Args:
            None

        Returns:
            None
        """
        text = google_search_text({
            "rating": 4.7, "rating_count": 235, "price_level": 2,
        })
        self.assertEqual(text, "")


class SyncPlaceSearchTextTest(unittest.TestCase):
    """Tests sync_place_search_text(), the write path, and that it is findable."""

    def setUp(self):
        """
        Creates a temporary database file and app before each test

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path
        self.app = _app(path)

        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            self.place_id = conn.execute(
                "INSERT INTO places (name, slug, description, description_source)"
                " VALUES ('Gennaro Restaurant', 'gennaro-restaurant',"
                "         'Popular, cash-only venue for serious Italian dining.',"
                "         'google')"
            ).lastrowid
            conn.commit()

    def tearDown(self):
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _match(self, conn, term):
        # Quoted the same way search.py itself quotes every term before
        # it reaches FTS5 MATCH. An unquoted hyphen (as in "cash-only")
        # is query syntax, not a literal character, and raises rather
        # than just failing to match
        """
        Returns the row ids in the full-text index that match a quoted term

        Args:
            conn (sqlite3.Connection): Open database connection
            term (str): Word or phrase to look up

        Returns:
            list: Matching row ids
        """
        return [r["rowid"] for r in conn.execute(
            "SELECT rowid FROM places_fts WHERE places_fts MATCH ?", (f'"{term}"',)
        )]

    def test_google_content_becomes_searchable(self):
        """
        Checks that syncing a place makes its Google description searchable

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            sync_place_search_text(conn, self.place_id)
            conn.commit()

            self.assertEqual(self._match(conn, "cash-only"), [self.place_id])

    def test_a_word_only_in_the_name_still_matches(self):
        # A real regression risk with any rewrite of this write path:
        # losing the ordinary name search that already worked
        """
        Checks that a word found only in the place name still matches after syncing

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            sync_place_search_text(conn, self.place_id)
            conn.commit()

            self.assertEqual(self._match(conn, "Gennaro"), [self.place_id])

    def test_a_missing_place_is_a_silent_no_op(self):
        """
        Checks that syncing a place id that does not exist does nothing and does not raise

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            sync_place_search_text(conn, 999999)  # Does not raise
            conn.commit()

    def test_the_llm_enrichment_summary_survives_a_resync(self):
        # The bug this closed: several call sites used to DELETE + plain
        # re-INSERT into places_fts, which reset summary to '' unless
        # each one carefully carried it forward by hand. sync_place_
        # search_text() reads it from the enrichment table instead, so
        # it can't be lost this way again.
        """
        Checks that the enrichment summary stays searchable after the search text is resynced

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            conn.execute(
                "INSERT INTO enrichment (place_id, summary) VALUES (?, ?)",
                (self.place_id, "a cozy neighborhood trattoria"),
            )
            conn.commit()

            sync_place_search_text(conn, self.place_id)
            conn.commit()

            self.assertEqual(self._match(conn, "trattoria"), [self.place_id])


class SavePlaceDetailsSearchTest(unittest.TestCase):
    """The real, live write path: a fresh Place Details fetch."""

    def setUp(self):
        """
        Creates a temporary database with one place on a list before each test

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path
        self.app = _app(path)

        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            self.place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Ramp Cafe', 'ramp-cafe')"
            ).lastrowid

            # search_places() only surfaces a place that's on a real,
            # non-archived list (see its own WHERE EXISTS clause),
            # so this end-to-end check needs one, unlike the raw MATCH
            # queries in SyncPlaceSearchTextTest above
            list_id = conn.execute(
                "INSERT INTO lists (name, slug) VALUES ('NYC Cafes', 'nyc-cafes')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (self.place_id, list_id),
            )
            conn.commit()

    def tearDown(self):
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_a_fetched_description_is_searchable_right_after_saving(self):
        # The real, user-facing path end to end: fetch details, then run
        # the same search_places() the search box itself calls
        """
        Checks that a description saved from fetched details is searchable immediately

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            resolver.save_place_details(conn, self.place_id, {
                "status": "ok",
                "description": "A tucked-away spot with excellent oat milk lattes.",
            })
            conn.commit()

            results = search.search_places(
                conn, filters={"text": "oat milk"}
            )

        self.assertEqual([r["id"] for r in results], [self.place_id])

    def test_an_ai_researched_restroom_answer_is_searchable(self):
        """
        Checks that an AI-researched restroom answer is searchable immediately

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            from services.db import get_db
            conn = get_db()
            resolver.save_ai_inference(conn, self.place_id, restroom=True)

            results = search.search_places(
                conn, filters={"text": "restroom"}
            )

        self.assertEqual([r["id"] for r in results], [self.place_id])


class MigratePlacesFtsTest(unittest.TestCase):
    """Tests migrate_places_fts(), which brings an existing database up to date."""

    def setUp(self):
        """
        Reserves a temporary database path before each test

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db_path = path

    def tearDown(self):
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _old_shape_db(self):
        """
        Builds a database whose full-text index has the old three-column shape

        Args:
            None

        Returns:
            int: Id of the place inserted
        """
        conn = connect_standalone(self.db_path)
        init_schema(conn)

        place_id = conn.execute(
            "INSERT INTO places (name, slug, description, description_source)"
            " VALUES ('Gennaro Restaurant', 'gennaro-restaurant',"
            "         'Popular, cash-only venue for serious Italian dining.',"
            "         'google')"
        ).lastrowid

        conn.execute("DROP TABLE places_fts")
        conn.execute("CREATE VIRTUAL TABLE places_fts USING fts5(name, note, summary)")
        conn.execute(
            "INSERT INTO places_fts (rowid, name, note, summary)"
            " VALUES (?, 'Gennaro Restaurant', '', '')",
            (place_id,),
        )
        conn.commit()
        conn.close()
        return place_id

    def test_an_old_three_column_index_gains_google_text_and_is_searchable(self):
        """
        Checks that migrating an old three-column index adds the Google text column and keeps places searchable

        Args:
            None

        Returns:
            None
        """
        place_id = self._old_shape_db()

        # init_schema() runs the real migration path this app boots
        # through. CREATE VIRTUAL TABLE IF NOT EXISTS is a no-op
        # against the old table, so migrate_places_fts() is what has to
        # do the actual upgrade
        conn = connect_standalone(self.db_path)
        init_schema(conn)

        columns = {row[1] for row in conn.execute("PRAGMA table_info(places_fts)")}
        self.assertIn("google_text", columns)

        # Quoted, same reason as SyncPlaceSearchTextTest._match() above.
        # An unquoted hyphen is FTS5 query syntax, not a literal character
        hits = [r[0] for r in conn.execute(
            """SELECT rowid FROM places_fts WHERE places_fts MATCH '"cash-only"' """
        )]
        self.assertIn(place_id, hits)

        # The ordinary name search a real user relies on every day has
        # to survive the rebuild too
        hits = [r[0] for r in conn.execute(
            "SELECT rowid FROM places_fts WHERE places_fts MATCH 'Gennaro'"
        )]
        self.assertIn(place_id, hits)

    def test_running_it_twice_is_a_no_op_the_second_time(self):
        """
        Checks that running the index migration a second time changes nothing

        Args:
            None

        Returns:
            None
        """
        self._old_shape_db()

        conn = connect_standalone(self.db_path)
        init_schema(conn)
        first_count = conn.execute("SELECT COUNT(*) FROM places_fts").fetchone()[0]

        from services.db import migrate_places_fts
        ran_again = migrate_places_fts(conn)
        second_count = conn.execute("SELECT COUNT(*) FROM places_fts").fetchone()[0]

        self.assertFalse(ran_again)
        self.assertEqual(first_count, second_count)


class SearchRouteFindsGoogleContentTest(unittest.TestCase):
    """
    The real, user-facing path: an HTTP request to the search box's own
    route (main.index), not just the underlying service functions.
    """

    def setUp(self):
        """
        Creates a temporary database with two listed places before each test

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path
        self.app = _app(path)

        with self.app.app_context():
            from services.db import get_db
            conn = get_db()

            self.gennaro_id = conn.execute(
                "INSERT INTO places (name, slug, description, description_source)"
                " VALUES ('Gennaro Restaurant', 'gennaro-restaurant',"
                "         'Popular, cash-only venue for serious Italian dining.',"
                "         'google')"
            ).lastrowid

            # A second, unrelated place, so a query that (bug) fell through
            # to "show everything" would be caught by its presence too
            self.park_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Random Park', 'random-park')"
            ).lastrowid

            list_id = conn.execute(
                "INSERT INTO lists (name, slug) VALUES ('NYC Spots', 'nyc-spots')"
            ).lastrowid
            for place_id in (self.gennaro_id, self.park_id):
                conn.execute(
                    "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                    (place_id, list_id),
                )
                sync_place_search_text(conn, place_id)
            conn.commit()

    def tearDown(self):
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_a_search_for_google_content_returns_only_the_matching_place(self):
        """
        Checks that a search for Google content returns only the matching place

        Args:
            None

        Returns:
            None
        """
        client = self.app.test_client()
        resp = client.get("/?q=cash-only")

        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("gennaro-restaurant", html)
        self.assertNotIn("random-park", html)


class GoogleFactPreviewTest(unittest.TestCase):
    """
    Tests mapview.match_preview()'s fallback for a match sourced from an
    amenity, hours, parking, or payment label rather than a paragraph.
    These are pure functions, so no database is needed.
    """

    def test_a_wheelchair_match_previews_the_amenity_label(self):
        """
        Checks that a wheelchair match previews the amenity label

        Args:
            None

        Returns:
            None
        """
        place = {"details_fetched_at": "2026-09-18", "wheelchair_accessible": 1}
        preview = mapview.match_preview(place, ["wheelchair"])
        self.assertEqual(preview, "Wheelchair accessible entrance")

    def test_a_false_amenity_is_never_shown_as_a_match(self):
        # The same rule google_search_text() follows: a place explicitly
        # marked without an amenity should never read as a match for it
        """
        Checks that an amenity marked false never previews as a match

        Args:
            None

        Returns:
            None
        """
        place = {"details_fetched_at": "2026-09-18", "wheelchair_accessible": 0}
        preview = mapview.match_preview(place, ["wheelchair"])
        self.assertEqual(preview, "")

    def test_a_parking_match_previews_the_parking_label(self):
        """
        Checks that a parking match previews the parking label

        Args:
            None

        Returns:
            None
        """
        import json
        place = {"parking_options": json.dumps({"freeParkingLot": True})}
        preview = mapview.match_preview(place, ["parking"])
        self.assertEqual(preview, "Free lot parking")

    def test_a_type_match_previews_the_type_label(self):
        """
        Checks that a type match previews the type label

        Args:
            None

        Returns:
            None
        """
        place = {"primary_type_label": "Italian Restaurant"}
        preview = mapview.match_preview(place, ["Italian"])
        self.assertEqual(preview, "Italian Restaurant")

    def test_prose_still_wins_over_a_google_fact_when_both_match(self):
        # match_preview()'s existing PREVIEW_FIELDS loop runs first, and
        # this fallback only ever fires when nothing there matched
        """
        Checks that matching prose is previewed ahead of a Google fact

        Args:
            None

        Returns:
            None
        """
        place = {
            "description": "A cozy wheelchair-friendly cafe on the corner.",
            "description_source": "google",
            "details_fetched_at": "2026-09-18",
            "wheelchair_accessible": 1,
        }
        preview = mapview.match_preview(place, ["wheelchair"])
        self.assertIn("cozy wheelchair-friendly cafe", preview)

    def test_no_terms_and_no_google_facts_still_returns_empty(self):
        """
        Checks that no terms and no Google facts give an empty preview

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(mapview.match_preview({}, []), "")

    def test_a_name_only_match_has_no_preview_from_either_source(self):
        # A place that matched purely on its own name (no note, no
        # Google content at all) genuinely has nothing to preview.
        # This stays "", it doesn't error
        """
        Checks that a match on the name alone gives an empty preview

        Args:
            None

        Returns:
            None
        """
        place = {"name": "Wheelchair Repair Shop"}
        preview = mapview.match_preview(place, ["wheelchair"])
        self.assertEqual(preview, "")


class HyphenatedTermFallbackTest(unittest.TestCase):
    """
    Covers the gap around a hyphenated query term like "cash-only". It
    stays one unsplit term in search_terms() (so a real compound word
    highlights as one excerpt, not two unrelated fragments), but FTS5 and search.py's own query
    splitting both treat the hyphen as a word boundary. That gap meant a
    place matched correctly by the search (because its text said "Cash
    only", a space) could still come back with no preview at all,
    because the excerpt code was still looking for the literal,
    unsplit "cash-only" substring. Confirmed live: Cheong Fun Cart
    matches "cash-only" only through its payment label ("Cash only"),
    2026-09-18.
    """

    def test_a_hyphenated_term_matches_text_with_a_space_instead(self):
        """
        Checks that a hyphenated term matches text that uses a space

        Args:
            None

        Returns:
            None
        """
        place = {"description": "Small counter spot. Cash only, no cards.",
                 "description_source": "google"}
        preview = mapview.match_preview(place, ["cash-only"])
        self.assertIn("Cash only", preview)

    def test_a_hyphenated_term_still_matches_the_literal_phrase_first(self):
        # The exact phrase is still tried before falling back to pieces
        """
        Checks that a hyphenated term still matches its literal phrase first

        Args:
            None

        Returns:
            None
        """
        place = {
            "description": "A tucked-away, cash-only noodle spot.",
            "description_source": "google",
        }
        preview = mapview.match_preview(place, ["cash-only"])
        self.assertIn("cash-only", preview)

    def test_a_hyphenated_term_matches_a_google_fact_with_a_space(self):
        """
        Checks that a hyphenated term matches a Google fact written with a space

        Args:
            None

        Returns:
            None
        """
        import json
        place = {"payment_options": json.dumps({"acceptsCashOnly": True})}
        preview = mapview.match_preview(place, ["cash-only"])
        self.assertEqual(preview, "Cash only")

    def test_only_one_half_of_the_hyphenated_term_is_not_enough(self):
        # Both pieces have to appear, since text that mentions "cash" with
        # no "only" anywhere should not read as a cash-only match
        """
        Checks that text containing only one half of a hyphenated term does not match

        Args:
            None

        Returns:
            None
        """
        place = {"description": "Cash accepted at the register.",
                 "description_source": "google"}
        preview = mapview.match_preview(place, ["cash-only"])
        self.assertEqual(preview, "")
