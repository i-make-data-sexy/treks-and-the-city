"""
Regression guard for the map view's marker set.

2026-08-31: a change that plotted removed places on the map too (grey,
so the polygon-select tool could catch and restore them) shipped and
broke a live demo within hours. A place is often removed BECAUSE its
pin is bad -- a wrong-city geocode, a closed location -- so putting it
back on the map, even greyed, both looked like the delete had silently
undone itself and dragged the map's auto-zoom out to fit a bad
coordinate states away from everything else. This test pins down the
one invariant that matters: a removed place must never appear in the
map's marker set by default. Run it before changing render_map()'s
handling of `excluded` again.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import db


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.

    A fresh temp file rather than the real data/places.db -- this suite
    must never touch the app's actual library.
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs


def _seed_place(conn, name, lat, lng, excluded, list_id):
    """
    Inserts one trusted, listed place for the test to look for.

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): Place name
        lat (float): Latitude
        lng (float): Longitude
        excluded (bool): Whether this place has been removed
        list_id (int): The list row to attach it to, so it clears the
            "on at least one non-archived list" clause every place
            needs to be considered for the map at all

    Returns:
        int: The new place's id
    """
    # The card template builds a detail-page link from place.slug, so a
    # place with none crashes render_map() entirely rather than just
    # missing from the marker set -- give every seeded place one.
    slug = name.lower().replace(" ", "-")
    cur = conn.execute(
        """
        INSERT INTO places (name, lat, lng, excluded, review_status, slug)
        VALUES (?, ?, ?, ?, 'accepted', ?)
        """,
        (name, lat, lng, int(excluded), slug),
    )
    place_id = cur.lastrowid
    conn.execute(
        "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
        (place_id, list_id),
    )
    conn.commit()
    return place_id


class RenderMapMarkersTest(unittest.TestCase):
    """
    Asserts what the map's marker payload does and doesn't include.
    """

    def setUp(self):
        # A fresh temp file per test -- create_app() runs the schema
        # and default seeding against it on boot, same as a real clone.
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # let sqlite create it fresh
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            )
            self.list_id = cur.lastrowid
            conn.commit()

            self.kept_id = _seed_place(
                conn, "Kept Diner", 40.73, -73.99, excluded=False,
                list_id=self.list_id,
            )
            self.removed_id = _seed_place(
                conn, "Removed Outlier", 39.95, -75.16, excluded=True,
                list_id=self.list_id,
            )
            conn.close()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _markers(self):
        # ?all=1 skips the cold-start default-list/default-exclusion
        # behavior, so the response reflects only what was seeded above.
        resp = self.client.get("/?all=1")
        self.assertEqual(resp.status_code, 200)
        return resp.get_data(as_text=True)

    def test_removed_place_has_no_marker_by_default(self):
        html = self._markers()
        self.assertIn("Kept Diner", html)
        self.assertNotIn("Removed Outlier", html)

    def test_removed_place_gets_a_marker_when_reviewing_removed(self):
        # show_removed=1 is the one view where a removed place is
        # supposed to be visible again, on the map as well as the card
        # list -- that's the "Review N removed" toggle.
        resp = self.client.get("/?all=1&show_removed=1")
        html = resp.get_data(as_text=True)
        self.assertIn("Kept Diner", html)
        self.assertIn("Removed Outlier", html)


if __name__ == "__main__":
    unittest.main()
