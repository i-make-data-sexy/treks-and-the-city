# ========================================================================
#   About This File
# ========================================================================

"""
Regression guard for the No Pin screen's "confirmed location" rule.

A place with no numbered street address at all (a trailhead, an
overlook, a spot only ever described by its cross streets) can never
get a Google name match or coordinates, so saving any non-blank
address there marks the place review_status accepted, the same way
resolver.mark_okay does for the Review screen, and
no_pin_view()/no_pin_count() honor that status even with no lat/lng to
draw a pin from.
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
from services        import db, mapview



# ========================================================================
#   No Pin Graduation Rule
# ========================================================================

class TestingConfig(Config):
    """
    Provides config for an isolated, throwaway database per test run.
    """

    TESTING = True

    WTF_CSRF_ENABLED = False
    DATABASE_PATH    = None    # Set per-test, before create_app() runs


class NoPinTest(unittest.TestCase):
    """
    Asserts what actually graduates a place off the No Pin screen.
    """

    def setUp(self) -> None:
        """
        Creates a fresh temp database, a logged-in test client, and a test list for each test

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

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur  = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            )
            self.list_id = cur.lastrowid
            conn.commit()
            conn.close()

    def tearDown(self) -> None:
        """
        Removes the temp database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _seed(
        self,
        name:          str,
        lat:           float | None = None,
        review_status: str | None   = None,
        address:       str | None   = None,
        match_score:   float | None = None,
    ) -> int:
        """
        Inserts one place attached to the test list

        Args:
            name (str): Place name
            lat (float | None): Confirmed coordinate, or None to leave unpinned
            review_status (str | None): "accepted" or "rejected", or None for a place nobody has looked at yet
            address (str | None): A saved address (full or cross-street), or None to leave it blank
            match_score (float | None): The resolver's confidence, or None

        Returns:
            int: The new place's id
        """

        conn = db.connect_standalone(self.db_path)
        slug = name.lower().replace(" ", "-")
        cur  = conn.execute(
            """
            INSERT INTO places (name, slug, lat, review_status, address, match_score)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, slug, lat, review_status, address, match_score),
        )
        place_id = cur.lastrowid
        conn.execute(
            "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
            (place_id, self.list_id),
        )
        conn.commit()
        conn.close()
        return place_id

    def _place_row(self, place_id: int) -> sqlite3.Row:
        """
        Reads one place row straight from the test database

        Args:
            place_id (int): The place row id

        Returns:
            sqlite3.Row: The full place row
        """

        conn = db.connect_standalone(self.db_path)
        row  = conn.execute(
            "SELECT * FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        conn.close()
        return row

    def _no_pin_count(self) -> int:
        """
        Counts the places the No Pin screen would list

        Args:
            None

        Returns:
            int: How many places still need a confirmed location
        """

        with self.app.app_context():
            conn  = db.connect_standalone(self.db_path)
            count = mapview.no_pin_count(conn)
            conn.close()
        return count


    # ===============================
    #   Baseline
    # ===============================

    # Which places show up at all

    def test_unreviewed_place_with_no_pin_appears(self) -> None:
        """
        Lists an unreviewed place with no pin on the No Pin screen and counts it

        Args:
            None

        Returns:
            None
        """

        self._seed("Unreviewed Overlook")

        resp = self.client.get("/admin/no-pin/")

        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Unreviewed Overlook", resp.data)
        self.assertEqual(self._no_pin_count(), 1)

    def test_place_with_a_real_pin_and_high_score_does_not_appear(self) -> None:
        """
        Keeps a confidently matched place with a real pin off the No Pin screen

        Args:
            None

        Returns:
            None
        """

        self._seed("Confidently Matched", lat=40.7, match_score=0.9)

        resp = self.client.get("/admin/no-pin/")

        self.assertNotIn(b"Confidently Matched", resp.data)
        self.assertEqual(self._no_pin_count(), 0)


    # ===============================
    #   The actual fix
    # ===============================

    # An address alone (no pin needed) confirms it

    def test_saving_a_cross_street_address_drops_the_place_off_no_pin(self) -> None:
        """
        Confirms a place and drops it off No Pin when a cross-street address is saved, even though it still has no literal pin

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Trailhead Junction")
        self.assertEqual(self._no_pin_count(), 1)

        resp = self.client.post(
            f"/places/{place_id}/address/",
            data={"address": "5th Ave & Main St"},
        )
        self.assertEqual(resp.status_code, 302)

        row = self._place_row(place_id)
        self.assertEqual(row["address"], "5th Ave & Main St")
        self.assertEqual(row["review_status"], "accepted")
        self.assertIsNone(row["lat"])  # Still no literal pin

        listing = self.client.get("/admin/no-pin/")
        self.assertNotIn(b"Trailhead Junction", listing.data)
        self.assertEqual(self._no_pin_count(), 0)

    def test_saving_a_full_street_address_also_confirms_it(self) -> None:
        """
        Confirms a place when any non-blank address is saved, not just cross streets

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Ordinary Cafe")

        self.client.post(
            f"/places/{place_id}/address/",
            data={"address": "123 Main St, Springfield, IL"},
        )

        row = self._place_row(place_id)
        self.assertEqual(row["review_status"], "accepted")
        self.assertEqual(self._no_pin_count(), 0)

    def test_saving_a_blank_address_does_not_confirm_it(self) -> None:
        """
        Leaves a place unconfirmed when the address form is submitted with nothing typed

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Still Unknown")

        self.client.post(f"/places/{place_id}/address/", data={"address": "  "})

        row = self._place_row(place_id)
        self.assertIsNone(row["address"])
        self.assertIsNone(row["review_status"])
        self.assertEqual(self._no_pin_count(), 1)

    def test_clearing_an_address_does_not_unconfirm_an_accepted_place(self) -> None:
        """
        Keeps an accepted place confirmed after its address is blanked, since clearing it later is a correction and not a request to nag again

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Already Confirmed", address="Corner of 5th & Main")
        self.client.post(
            f"/places/{place_id}/address/",
            data={"address": "Corner of 5th & Main"},
        )
        self.assertEqual(self._place_row(place_id)["review_status"], "accepted")

        self.client.post(f"/places/{place_id}/address/", data={"address": ""})

        row = self._place_row(place_id)
        self.assertIsNone(row["address"])
        self.assertEqual(row["review_status"], "accepted")
        self.assertEqual(self._no_pin_count(), 0)

    def test_mark_okay_on_the_review_screen_also_drops_it_off_no_pin(self) -> None:
        """
        Drops a place off No Pin when the Review screen's mark okay confirms it

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Reviewed Elsewhere")
        self.assertEqual(self._no_pin_count(), 1)

        resp = self.client.post(
            f"/review/{place_id}/mark_okay/",
            data={"name": "The Overlook Behind the Visitor Center",
                  "address": "Behind the visitor center"},
        )
        self.assertEqual(resp.status_code, 302)

        self.assertEqual(self._place_row(place_id)["review_status"], "accepted")
        self.assertEqual(self._no_pin_count(), 0)

    def test_mark_okay_without_a_label_does_not_confirm_the_place(self) -> None:
        """
        Refuses to confirm a place on mark okay when no label is given

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Unlisted")

        resp = self.client.post(
            f"/review/{place_id}/mark_okay/",
            data={"address": "Behind the visitor center"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("label_error", resp.headers["Location"])

        row = self._place_row(place_id)
        self.assertIsNone(row["review_status"])
        self.assertEqual(row["name"], "Unlisted")

        # Still on the No Pin screen
        self.assertEqual(self._no_pin_count(), 1)

    def test_mark_okay_applies_the_new_label_and_keeps_search_working(self) -> None:
        """
        Replaces the weak name with the new label on mark okay and moves the search index with it

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Unlisted")

        self.client.post(
            f"/review/{place_id}/mark_okay/",
            data={"name": "Riverside Overlook"},
        )

        row = self._place_row(place_id)
        self.assertEqual(row["review_status"], "accepted")
        self.assertEqual(row["name"], "Riverside Overlook")
        self.assertEqual(row["original_name"], "Unlisted")

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            hit  = conn.execute(
                "SELECT rowid FROM places_fts WHERE places_fts MATCH ?",
                ("Riverside",),
            ).fetchone()
            conn.close()
        self.assertIsNotNone(hit)

    def test_no_pin_count_matches_what_the_screen_actually_lists(self) -> None:
        """
        Keeps the No Pin count in agreement with what the screen actually lists

        Args:
            None

        Returns:
            None
        """

        self._seed("Needs Attention")
        confirmed_id = self._seed("Address Only")
        self._seed("Trusted And Drawn", lat=40.7, review_status="accepted")

        self.client.post(
            f"/places/{confirmed_id}/address/", data={"address": "Somewhere"}
        )

        listing = self.client.get("/admin/no-pin/")
        self.assertIn(b"Needs Attention", listing.data)
        self.assertNotIn(b"Address Only", listing.data)
        self.assertNotIn(b"Trusted And Drawn", listing.data)
        self.assertEqual(self._no_pin_count(), 1)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()