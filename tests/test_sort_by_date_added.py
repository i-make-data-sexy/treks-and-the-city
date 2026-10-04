"""
Tests for the Sort by date added toggle in the options menu.

2026-10-04: the map screen had exactly one order, A to Z, with no way
to see what you just saved without hunting for it. This adds a second
order, newest created_at first, wired to a plain checkbox (name="sort",
value="date") in the options menu rather than a brand-new control, the
same way Match case/whole word/regex already work. There is no saved_at
from Google Takeout to lean on for "date added" (see services/db.py),
so created_at, when the row actually entered this database, is what the
toggle orders by.
"""

import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import db, mapview


class TestingConfig(Config):
    """Config for an isolated, throwaway database per test run."""

    TESTING = True
    DATABASE_PATH = None  # Set per-test, before create_app() runs


class SortByDateAddedTest(unittest.TestCase):
    """
    Seeds three places with distinct created_at values, far enough
    apart that name order and date order disagree, then checks both
    the default (A to Z) and ?sort=date orderings.
    """

    def setUp(self):
        """
        Builds a test app on a throwaway database with three places on
        one list: Alpha (oldest), Middle, and Zeta (newest)

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            list_id = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            ).lastrowid

            # Inserted oldest to newest, but named so alphabetical order
            # (Alpha, Middle, Zeta) and date order (Zeta, Middle, Alpha)
            # fully disagree, the only way a test can tell the two
            # orderings apart rather than passing by coincidence.
            seeds = [
                ("Alpha", "alpha", "2026-01-01 00:00:00"),
                ("Middle", "middle", "2026-06-01 00:00:00"),
                ("Zeta", "zeta", "2026-09-01 00:00:00"),
            ]

            for name, slug, created_at in seeds:
                place_id = conn.execute(
                    """
                    INSERT INTO places
                        (name, lat, lng, excluded, review_status, slug, created_at)
                    VALUES (?, 40.73, -73.99, 0, 'accepted', ?, ?)
                    """,
                    (name, slug, created_at),
                ).lastrowid
                conn.execute(
                    "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                    (place_id, list_id),
                )

            conn.commit()
            conn.close()

    def tearDown(self):
        """
        Deletes the throwaway database file

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _card_order(self, query_string=""):
        """
        Reads the place names back off the rendered map screen, in the
        order their cards appear

        Args:
            query_string (str): Appended to "/", e.g. "?sort=date"

        Returns:
            list: Place names in card order
        """
        response = self.client.get("/" + query_string)
        html = response.get_data(as_text=True)
        return re.findall(r'data-place-name="([^"]*)"', html)

    def test_default_order_is_alphabetical(self):
        """
        Checks that a plain visit, with no sort param, is still A to Z

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self._card_order(), ["Alpha", "Middle", "Zeta"])

    def test_sort_date_orders_newest_first(self):
        """
        Checks that ?sort=date flips the card order to newest created_at first

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self._card_order("?sort=date"), ["Zeta", "Middle", "Alpha"])

    def test_sort_toggle_checked_state_matches_the_url(self):
        """
        Checks that the checkbox reflects ?sort=date when present, and
        is unchecked otherwise, so a reload doesn't silently lose track
        of which order is showing

        Args:
            None

        Returns:
            None
        """
        off_html = self.client.get("/").get_data(as_text=True)
        on_html = self.client.get("/?sort=date").get_data(as_text=True)

        off_input = re.search(r'<input[^>]*data-sort-toggle[^>]*>', off_html).group(0)
        on_input = re.search(r'<input[^>]*data-sort-toggle[^>]*>', on_html).group(0)

        self.assertNotIn("checked", off_input)
        self.assertIn("checked", on_input)

    def test_unrecognized_sort_value_falls_back_to_default(self):
        """
        Checks that a hand-edited, nonsense ?sort= value is treated as
        no sort at all rather than erroring or doing something undefined

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self._card_order("?sort=bogus"), ["Alpha", "Middle", "Zeta"])

    def test_filtered_places_sort_date_argument_directly(self):
        """
        Exercises mapview.filtered_places() itself, independent of the
        route, so the ordering logic has a test that doesn't also
        depend on the template rendering correctly

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)

            default_order = [p["name"] for p in mapview.filtered_places(conn)]
            date_order = [p["name"] for p in mapview.filtered_places(conn, sort="date")]

            conn.close()

        self.assertEqual(default_order, ["Alpha", "Middle", "Zeta"])
        self.assertEqual(date_order, ["Zeta", "Middle", "Alpha"])


if __name__ == "__main__":
    unittest.main()
