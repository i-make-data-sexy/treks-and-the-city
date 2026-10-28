# ========================================================================
#   About This File
# ========================================================================

"""
Tests for the search box's keyword search.

With no switch on, every word typed has to appear somewhere in a place's
text, matched partially and without regard to case. Whole-word matching
belongs to the ab switch alone.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest

# Third party
from flask import Flask



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app                     import create_app
from services.config         import Config
from services                import map_keywords
from services.google_details import sync_place_search_text



# ========================================================================
#   Test Helpers
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None

    ANTHROPIC_API_KEY = ""


def _app(path: str) -> Flask:
    """
    Builds a Flask test app that points at the given database file

    Args:
        path (str): Filesystem path for the test database

    Returns:
        Flask: The configured test app
    """

    config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
    app    = create_app(config)
    app.config["TESTING"] = True
    return app



# ========================================================================
#   Keyword Terms
# ========================================================================

class KeywordTermsTest(unittest.TestCase):
    """Tests mapview.keyword_terms(), a pure function that needs no database."""

    def test_splits_on_spaces_only(self) -> None:
        """
        Checks that the box splits on spaces and keeps hyphens and short words

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            sorted(map_keywords.keyword_terms("bone  marrow cash-only a")),
            ["a", "bone", "cash-only", "marrow"],
        )

    def test_no_word_is_dropped_as_a_vibe_or_stopword(self) -> None:
        """
        Checks that words the old parser swallowed are kept as keywords

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(map_keywords.keyword_terms("tech"), ["tech"])
        self.assertEqual(
            sorted(map_keywords.keyword_terms("creative museums under $20")),
            ["$20", "creative", "museums", "under"],
        )

    def test_duplicates_are_dropped_case_insensitively(self) -> None:
        """
        Checks that a repeated word is searched and highlighted once

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(map_keywords.keyword_terms("Tech tech TECH"), ["Tech"])

    def test_empty_box_has_no_terms(self) -> None:
        """
        Checks that a blank box yields no terms

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(map_keywords.keyword_terms("   "), [])
        self.assertEqual(map_keywords.keyword_terms(None), [])



# ========================================================================
#   Keyword Search
# ========================================================================

class KeywordSearchTest(unittest.TestCase):
    """
    keyword_match_ids() and the search route on a throwaway database
    """

    def setUp(self) -> None:
        """
        Creates a temporary database with a handful of listed places

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path
        self.app     = _app(path)

        with self.app.app_context():
            from services.db import get_db
            conn = get_db()

            def add(name: str, slug: str, **fields: object) -> int:
                """
                Inserts one place and returns its id

                Args:
                    name (str): Place name
                    slug (str): Place slug
                    **fields: Any other places columns to set

                Returns:
                    int: The new place id
                """

                columns = ["name", "slug"] + list(fields)
                marks   = ",".join("?" for _ in columns)
                return conn.execute(
                    f"INSERT INTO places ({', '.join(columns)}) VALUES ({marks})",
                    [name, slug] + list(fields.values()),
                ).lastrowid

            self.ids = {
                "techno": add("Basement", "basement",
                              note="Techno club under the Kosciuszko Bridge."),
                "technical": add("Nerd Museum", "nerd-museum",
                                 description="A technical history of computing."),
                "tech_name":     add("Tech Hub Cafe", "tech-hub-cafe"),
                "subway":        add("Subway Map Floating on a NYC Sidewalk",
                                     "subway-map"),
                "marrow":        add("Bone Marrow Bar", "bone-marrow-bar",
                                     note="Get the bone marrow."),
                "bone_only":     add("Bone Broth Spot", "bone-broth-spot",
                                     note="Bone broth all day."),
                "cash":          add("Gennaro", "gennaro",
                                     description        = "Popular, cash-only Italian place.",
                                     description_source = "google"),
                "dish":          add("Noodle Shop", "noodle-shop"),
                "summary":       add("Quiet Garden", "quiet-garden"),
                "creative_note": add("Studio", "studio",
                                     note="A creative little workshop."),
                "park":          add("Random Park", "random-park"),
            }

            conn.execute("INSERT INTO dishes (place_id, dish) VALUES (?, ?)",
                         (self.ids["dish"], "Dan dan noodles"))
            conn.execute("INSERT INTO enrichment (place_id, summary) VALUES (?, ?)",
                         (self.ids["summary"], "A hidden technology-free retreat."))

            list_id = conn.execute(
                "INSERT INTO lists (name, slug) VALUES ('NYC Spots', 'nyc-spots')"
            ).lastrowid

            for place_id in self.ids.values():
                conn.execute(
                    "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                    (place_id, list_id),
                )
                sync_place_search_text(conn, place_id)

            conn.commit()

    def tearDown(self) -> None:
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _match(self, query: str) -> set:
        """
        Runs keyword_match_ids() and maps the ids back to their fixture keys

        Args:
            query (str): The search box text

        Returns:
            set: Fixture keys of the places that matched
        """

        with self.app.app_context():
            from services.db import get_db
            ids = set(map_keywords.keyword_match_ids(get_db(), query))

        return {key for key, place_id in self.ids.items() if place_id in ids}

    def test_tech_matches_partially_and_case_insensitively(self) -> None:
        """
        Checks that "tech" finds techno, technical, technology, and Tech

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._match("tech"),
            {"techno", "technical", "tech_name", "summary"},
        )

    def test_a_word_that_matches_nothing_returns_nothing(self) -> None:
        """
        Checks that an unmatched word returns no places, never the whole library

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._match("zzzqqq"), set())

    def test_every_word_has_to_appear(self) -> None:
        """
        Checks that "bone marrow" skips a place that only mentions bone

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._match("bone marrow"), {"marrow"})

    def test_subway_matches_the_subway_map_listing(self) -> None:
        """
        Checks that "subway" finds the Subway Map listing by its name

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._match("subway"), {"subway"})

    def test_a_former_vibe_word_is_searched_as_text(self) -> None:
        """
        Checks that "creative" filters by the word instead of returning everything

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._match("creative"), {"creative_note"})

    def test_dishes_and_google_text_are_searched(self) -> None:
        """
        Checks that a dish and a Google description both count as text

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._match("noodles"), {"dish"})
        self.assertEqual(self._match("cash-only"), {"cash"})

    def test_the_search_route_returns_only_matches_and_highlights_the_keyword(self) -> None:
        """
        Checks that /?q=tech lists only matching places and passes "tech" to the highlighter

        Args:
            None

        Returns:
            None
        """

        client = self.app.test_client()
        resp   = client.get("/?q=tech")

        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        for slug in ("basement", "nerd-museum", "tech-hub-cafe", "quiet-garden"):
            self.assertIn(slug, html)

        for slug in ("random-park", "bone-marrow-bar", "studio", "gennaro"):
            self.assertNotIn(slug, html)

        self.assertIn('data-search-terms="tech"', html)
        self.assertIn('data-mark-word=""', html)

    def test_whole_word_stays_behind_its_switch(self) -> None:
        """
        Checks that ab=on narrows "tech" to the whole word only

        Args:
            None

        Returns:
            None
        """

        client = self.app.test_client()
        html   = client.get("/?q=tech&word=1").get_data(as_text=True)

        self.assertIn("tech-hub-cafe", html)
        self.assertNotIn("nerd-museum", html)
        self.assertNotIn("basement", html)
        self.assertIn('data-mark-word="1"', html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()