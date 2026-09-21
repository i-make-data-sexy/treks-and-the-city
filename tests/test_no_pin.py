"""
Regression guard for the No Pin screen's "confirmed location" rule.

2026-09-04: a place with no numbered street address at all -- a
trailhead, an overlook, a spot only ever described by its cross streets
-- can never get a Google name match or coordinates, so the No Pin
screen kept nagging about it forever even after Annie told the app
exactly where it is. Saving any non-blank address there now marks the
place review_status accepted, the same way resolver.mark_okay already
does for the Review screen, and no_pin_view()/no_pin_count() honor that
status even with no lat/lng to draw a pin from. This pins the fix down
so a future change can't quietly require a literal pin again.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import db, mapview


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.

    A fresh temp file rather than the real data/places.db -- this suite
    must never touch the app's actual library.
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs


class NoPinTest(unittest.TestCase):
    """
    Asserts what actually graduates a place off the No Pin screen.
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

        # Every route this suite exercises sits behind the one account
        # (see services/auth.py). Setting the session key directly is
        # the standard Flask-testing shortcut for "already logged in".
        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            )
            self.list_id = cur.lastrowid
            conn.commit()
            conn.close()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _seed(self, name, lat=None, review_status=None, address=None,
              match_score=None):
        """
        Inserts one place attached to the test list.

        Args:
            name (str): Place name
            lat (float): Confirmed coordinate, or None to leave unpinned
            review_status (str): "accepted"/"rejected", or None for a
                place nobody has looked at yet
            address (str): A saved address (full or cross-street), or
                None to leave it blank
            match_score (float): The resolver's confidence, or None

        Returns:
            int: The new place's id
        """
        conn = db.connect_standalone(self.db_path)
        slug = name.lower().replace(" ", "-")
        cur = conn.execute(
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

    def _place_row(self, place_id):
        conn = db.connect_standalone(self.db_path)
        row = conn.execute(
            "SELECT * FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        conn.close()
        return row

    def _no_pin_count(self):
        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            count = mapview.no_pin_count(conn)
            conn.close()
        return count

    # ===============================
    #   Baseline: which places show up at all
    # ===============================

    def test_unreviewed_place_with_no_pin_appears(self):
        self._seed("Unreviewed Overlook")

        resp = self.client.get("/admin/no-pin/")

        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Unreviewed Overlook", resp.data)
        self.assertEqual(self._no_pin_count(), 1)

    def test_place_with_a_real_pin_and_high_score_does_not_appear(self):
        self._seed("Confidently Matched", lat=40.7, match_score=0.9)

        resp = self.client.get("/admin/no-pin/")

        self.assertNotIn(b"Confidently Matched", resp.data)
        self.assertEqual(self._no_pin_count(), 0)

    # ===============================
    #   The actual fix: an address alone (no pin needed) confirms it
    # ===============================

    def test_saving_a_cross_street_address_drops_the_place_off_no_pin(self):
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
        self.assertIsNone(row["lat"])  # still no literal pin

        listing = self.client.get("/admin/no-pin/")
        self.assertNotIn(b"Trailhead Junction", listing.data)
        self.assertEqual(self._no_pin_count(), 0)

    def test_saving_a_full_street_address_also_confirms_it(self):
        # Not just cross streets -- any non-blank address counts.
        place_id = self._seed("Ordinary Cafe")

        self.client.post(
            f"/places/{place_id}/address/",
            data={"address": "123 Main St, Springfield, IL"},
        )

        row = self._place_row(place_id)
        self.assertEqual(row["review_status"], "accepted")
        self.assertEqual(self._no_pin_count(), 0)

    def test_saving_a_blank_address_does_not_confirm_it(self):
        # Submitting the form with nothing typed is not a confirmation --
        # it should behave exactly as it always has.
        place_id = self._seed("Still Unknown")

        self.client.post(f"/places/{place_id}/address/", data={"address": "  "})

        row = self._place_row(place_id)
        self.assertIsNone(row["address"])
        self.assertIsNone(row["review_status"])
        self.assertEqual(self._no_pin_count(), 1)

    def test_clearing_an_address_does_not_unconfirm_an_accepted_place(self):
        # Once confirmed, blanking the field later is a correction, not
        # a request to start nagging about it again.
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

    def test_mark_okay_on_the_review_screen_also_drops_it_off_no_pin(self):
        # resolver.mark_okay is the Review screen's version of the same
        # promise -- confirm it actually reaches No Pin too, not just
        # the address editor added here. A label is required (2026-09-07)
        # so this now provides one, same as the real form does.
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

    def test_mark_okay_without_a_label_does_not_confirm_the_place(self):
        """
        2026-09-07: a blank label used to leave whatever weak name the
        place was saved under untouched, findable afterward only by
        searching its note -- the exact complaint this closes. Refusing
        to confirm without one is what makes the review screen the
        place this gets asked, not a rename hunted down later.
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
        # Still on the No Pin screen -- nothing was confirmed
        self.assertEqual(self._no_pin_count(), 1)

    def test_mark_okay_applies_the_new_label_and_keeps_search_working(self):
        """
        The whole point: a real label replaces the weak name, and the
        search index moves with it, so the place is findable by its own
        name afterward instead of by a keyword in its note.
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
            hit = conn.execute(
                "SELECT rowid FROM places_fts WHERE places_fts MATCH ?",
                ("Riverside",),
            ).fetchone()
            conn.close()
        self.assertIsNotNone(hit)

    def test_no_pin_count_matches_what_the_screen_actually_lists(self):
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


if __name__ == "__main__":
    unittest.main()
