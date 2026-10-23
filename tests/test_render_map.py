# ========================================================================
#   About This File
# ========================================================================

"""
Guards against regressions in the map view's marker set.

A place is often removed BECAUSE its pin is bad (a wrong-city geocode,
a closed location), so plotting it on the map at all, even greyed out
for a restore tool, both looks like the delete silently undid itself
and drags the map's auto-zoom out to fit a bad coordinate states away
from everything else. This test pins down the one invariant that
matters: a removed place must never appear in the map's marker set by
default. Run it before changing render_map()'s handling of `excluded`
again.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sqlite3
import sys
import tempfile
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import db



# ========================================================================
#   Map Marker Visibility
# ========================================================================

class TestingConfig(Config):
    """
    Configures an isolated, throwaway database per test run.
    """

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs


def _seed_place(
    conn:     sqlite3.Connection,
    name:     str,
    lat:      float,
    lng:      float,
    excluded: bool,
    list_id:  int,
) -> int:
    """
    Inserts one trusted, listed place for the test to look for

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): Place name
        lat (float): Latitude
        lng (float): Longitude
        excluded (bool): Whether this place has been removed
        list_id (int): The list row to attach it to, so it clears the "on at least one non-archived list" clause every place needs to be considered for the map at all

    Returns:
        int: The new place's id
    """

    slug = name.lower().replace(" ", "-")
    cur  = conn.execute(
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

    def setUp(self) -> None:
        """
        Builds a temporary app and database seeded with one kept and one removed place

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # Let sqlite create it fresh
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur  = conn.execute(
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

    def tearDown(self) -> None:
        """
        Removes the temporary database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _markers(self) -> str:
        """
        Fetches the home page with every filter off and returns its HTML

        Args:
            None

        Returns:
            str: The rendered page HTML
        """

        resp = self.client.get("/?all=1")
        self.assertEqual(resp.status_code, 200)
        return resp.get_data(as_text=True)

    def test_removed_place_has_no_marker_by_default(self) -> None:
        """
        Leaves a removed place off the map by default

        Args:
            None

        Returns:
            None
        """

        html = self._markers()
        self.assertIn("Kept Diner", html)
        self.assertNotIn("Removed Outlier", html)

    def test_removed_place_gets_a_marker_when_reviewing_removed(self) -> None:
        """
        Shows a removed place on the map when reviewing removed places

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/?all=1&show_removed=1")
        html = resp.get_data(as_text=True)
        self.assertIn("Kept Diner", html)
        self.assertIn("Removed Outlier", html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()