# ========================================================================
#   About This File
# ========================================================================

"""
Guards the Directions link on a place card: it always points at Google's
own driving/walking/transit picker for the place, and it picks up the
active near-search point as its origin when one is set.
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

# Local
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import db



# ========================================================================
#   Global Variables
# ========================================================================

class TestingConfig(Config):
    """
    Configures an isolated, throwaway database per test run.
    """

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs



# ========================================================================
#   Directions Link
# ========================================================================

def _seed_place(
    conn:     sqlite3.Connection,
    name:     str,
    lat:      float,
    lng:      float,
    place_id: str,
    list_id:  int,
) -> int:
    """
    Inserts one trusted, listed place for the test to look for

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): Place name
        lat (float): Latitude
        lng (float): Longitude
        place_id (str): Google's own place id for this place
        list_id (int): The list row to attach it to, so it clears the "on at least one non-archived list" clause every place needs to be considered for the map at all

    Returns:
        int: The new place's id
    """

    slug = name.lower().replace(" ", "-")
    cur  = conn.execute(
        """
        INSERT INTO places (name, lat, lng, place_id, excluded, review_status, slug)
        VALUES (?, ?, ?, ?, 0, 'accepted', ?)
        """,
        (name, lat, lng, place_id, slug),
    )
    new_id = cur.lastrowid
    conn.execute(
        "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
        (new_id, list_id),
    )
    conn.commit()
    return new_id


class DirectionsLinkTest(unittest.TestCase):
    """
    Asserts what the Directions link does and doesn't carry.
    """

    def setUp(self) -> None:
        """
        Builds a temporary app and database seeded with one place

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

            self.place_id = _seed_place(
                conn, "Fixture Diner", 40.73, -73.99,
                place_id="ChIJfakeplaceid", list_id=self.list_id,
            )
            self.slug = "fixture-diner"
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

    def test_no_near_point_omits_origin(self) -> None:
        """
        Links to the place with no origin when no near search is active

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/?all=1")
        html = resp.get_data(as_text=True)

        self.assertIn("maps/dir/?api=1&amp;destination=40.73,-73.99", html)
        self.assertIn("destination_place_id=ChIJfakeplaceid", html)
        self.assertNotIn("&amp;origin=", html)

    def test_active_near_point_becomes_the_origin(self) -> None:
        """
        Carries the active near-search point into the link as its origin

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/?all=1&near=40.7484,-73.9855")
        html = resp.get_data(as_text=True)

        self.assertIn("origin=40.7484,-73.9855", html)
        self.assertIn("destination=40.73,-73.99", html)

    def test_place_page_links_directions_too(self) -> None:
        """
        Offers the same Directions link on the place's own standalone page

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get(f"/listing/{self.slug}/")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn("maps/dir/?api=1&amp;destination=40.73,-73.99", html)

    def test_near_point_survives_the_click_through_to_the_listing_page(self) -> None:
        """
        Carries a near search onto the listing page so Directions still has an origin there

        Args:
            None

        Returns:
            None
        """

        card_html = self.client.get("/?all=1&near=40.7484,-73.9855").get_data(as_text=True)

        self.assertIn(f"/listing/{self.slug}/?near=40.7484,-73.9855", card_html)

        listing_html = self.client.get(
            f"/listing/{self.slug}/?near=40.7484,-73.9855"
        ).get_data(as_text=True)

        self.assertIn("origin=40.7484,-73.9855", listing_html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()