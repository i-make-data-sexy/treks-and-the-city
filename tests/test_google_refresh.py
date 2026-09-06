"""
Tests for the fix that makes a listing actually match the Google Maps
link attached to it.

Two halves. parse_maps_url() now converts a desktop URL's hex ftid pair
into the real Google place id, so a pasted link names its exact entity
instead of leaving the app to guess by name. And saving a map link on a
listing (tagging.edit_map_link) now re-points the listing at that entity
and re-fetches its details, rather than only adopting the pin -- which
is what left Great Hill filed under a rating-less geographic feature no
matter how many corrected links got pasted in.

Follows tests/test_quick_add.py's pattern: temp database, blank Google
key by default, and the paid fetch stubbed rather than called.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import importers, resolver
from services.db import get_db

# Great Hill's real identifiers, the case that surfaced the bug. The URL
# is the shape a desktop copy of the address bar has: name, viewport,
# and the hex ftid pair -- no ChIJ id anywhere in the text.
GREAT_HILL_URL = (
    "https://www.google.com/maps/place/Great+Hill/@40.7968924,-73.9615178,874m/"
    "data=!3m2!1e3!4b1!4m6!3m5!1s0x89c2f62206f96295:0x21ca26f79aadac77"
    "!8m2!3d40.7968924!4d-73.9589429!16s%2Fg%2F1v2kyc38"
)
GREAT_HILL_PLACE_ID = "ChIJlWL5BiL2wokRd6ytmvcmyiE"
GREAT_HILL_CID = "2434801393441025143"

# The entity the row was wrongly filed under -- a geographic feature
# with no rating, which is why the listing page showed nothing.
WRONG_PLACE_ID = "ChIJc9lk6Rj2wokR0xEyHyhjF0c"


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None

    # Blank so no test can spend real Google quota; tests that exercise
    # the fetch stub resolver.fetch_place_details instead.
    GOOGLE_MAPS_API_KEY = ""


def fake_details(**overrides):
    """
    A fetch_place_details() result shaped like the real park's answer.
    """
    result = {
        "status": "ok",
        "name": "Great Hill",
        "address": "Central Park, New York, NY 10025, USA",
        "business_status": "OPERATIONAL",
        "primary_type_label": "Park",
        "rating": 4.7,
        "rating_count": 673,
        "description": "A grassy hilltop lawn in Central Park.",
    }
    result.update(overrides)
    return result


class ParseFtidTest(unittest.TestCase):

    def test_desktop_url_yields_the_real_place_id(self):
        parsed = importers.parse_maps_url(GREAT_HILL_URL)
        self.assertEqual(parsed["place_id"], GREAT_HILL_PLACE_ID)
        self.assertEqual(parsed["cid"], GREAT_HILL_CID)
        self.assertEqual(parsed["name"], "Great Hill")

    def test_explicit_query_place_id_still_wins(self):
        url = ("https://www.google.com/maps/search/?api=1&query=Great+Hill"
               "&query_place_id=" + GREAT_HILL_PLACE_ID)
        parsed = importers.parse_maps_url(url)
        self.assertEqual(parsed["place_id"], GREAT_HILL_PLACE_ID)

    def test_cid_round_trips_through_the_place_id(self):
        built = importers.place_id_from_ftid(
            "0x89c2f62206f96295:0x21ca26f79aadac77"
        )
        self.assertEqual(built, GREAT_HILL_PLACE_ID)
        self.assertEqual(importers.cid_from_place_id(built), GREAT_HILL_CID)

    def test_malformed_pair_returns_none(self):
        self.assertIsNone(importers.place_id_from_ftid("not-a-pair"))
        self.assertIsNone(importers.place_id_from_ftid("0x1:0xzz"))

    def test_url_with_no_identity_still_parses(self):
        parsed = importers.parse_maps_url(
            "https://www.google.com/maps/@40.79,-73.96,15z"
        )
        self.assertIsNone(parsed["place_id"])
        self.assertIsNone(parsed["cid"])


class RefreshTestBase(unittest.TestCase):

    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self, role="admin"):
        with self.client.session_transaction() as sess:
            sess["role"] = role

    def _seed_great_hill(self, conn, **columns):
        """
        A row in the wrong-entity state the bug produced: a stale place
        id, a stamped details_fetched_at, and none of Google's facts.
        """
        fields = {
            "name": "Great Hill",
            "slug": "great-hill",
            "place_id": WRONG_PLACE_ID,
            "cid": GREAT_HILL_CID,
            "details_fetched_at": "2026-08-30 04:44:39",
            "resolved_name": "Great Hill",
            "address": "Great Hill, New York, NY 10025, USA",
        }
        fields.update(columns)
        keys = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        cur = conn.execute(
            f"INSERT INTO places ({keys}) VALUES ({marks})",
            tuple(fields.values()),
        )
        conn.commit()
        return cur.lastrowid


class RefreshFromMapsUrlTest(RefreshTestBase):

    def test_repoints_to_the_urls_entity_and_saves_fresh_details(self):
        with self.app.app_context():
            conn = get_db()
            pid = self._seed_great_hill(conn)

            with patch.object(resolver, "fetch_place_details",
                              return_value=fake_details()) as fetch:
                outcome = resolver.refresh_from_maps_url(
                    conn, pid, GREAT_HILL_URL, api_key="test-key"
                )

            # Asked about the entity the URL names, not the stale one
            self.assertEqual(fetch.call_args[0][2], GREAT_HILL_PLACE_ID)
            self.assertEqual(outcome["details"], "saved")

            row = conn.execute(
                "SELECT * FROM places WHERE id = ?", (pid,)
            ).fetchone()
            self.assertEqual(row["place_id"], GREAT_HILL_PLACE_ID)
            self.assertEqual(row["rating"], 4.7)
            self.assertEqual(row["rating_count"], 673)
            self.assertEqual(row["primary_type_label"], "Park")
            self.assertEqual(row["resolved_name"], "Great Hill")
            self.assertIsNotNone(row["details_fetched_at"])
            # The pin came from the link's own !3d/!4d pair
            self.assertAlmostEqual(row["lat"], 40.7968924)
            self.assertEqual(row["review_status"], "accepted")

    def test_failed_fetch_leaves_the_row_untouched(self):
        with self.app.app_context():
            conn = get_db()
            pid = self._seed_great_hill(conn)

            with patch.object(resolver, "fetch_place_details",
                              return_value={"status": "error", "detail": "boom"}):
                outcome = resolver.refresh_from_maps_url(
                    conn, pid, GREAT_HILL_URL, api_key="test-key"
                )

            self.assertEqual(outcome["details"], "error")
            row = conn.execute(
                "SELECT place_id, resolved_name, details_fetched_at"
                "  FROM places WHERE id = ?", (pid,)
            ).fetchone()
            # Nothing cleared, nothing re-pointed -- a flaky call can
            # never strip a listing of what it already had
            self.assertEqual(row["place_id"], WRONG_PLACE_ID)
            self.assertEqual(row["resolved_name"], "Great Hill")
            self.assertEqual(row["details_fetched_at"], "2026-08-30 04:44:39")

    def test_shared_entity_still_gets_details_without_stealing_the_id(self):
        # The curated-sub-spot case: "Riverside Park hill" is its own
        # listing, but the only link that exists for it names the park's
        # Google entity, which the Riverside Park row already owns. The
        # details must land anyway -- refusing here is what read as the
        # app flat out refusing a link update -- while the Google id
        # stays with the listing that holds it (the column is UNIQUE,
        # and dedupe should keep matching that link to the park).
        with self.app.app_context():
            conn = get_db()
            other = self._seed_great_hill(
                conn, name="The Park Itself", slug="the-park-itself",
                place_id=GREAT_HILL_PLACE_ID, cid=None,
            )
            pid = self._seed_great_hill(conn)

            with patch.object(resolver, "fetch_place_details",
                              return_value=fake_details()):
                outcome = resolver.refresh_from_maps_url(
                    conn, pid, GREAT_HILL_URL, api_key="test-key"
                )

            self.assertEqual(outcome["details"], "saved")
            self.assertEqual(outcome["shared_with"], "The Park Itself")

            row = conn.execute(
                "SELECT place_id, rating, rating_count, resolved_name"
                "  FROM places WHERE id = ?", (pid,)
            ).fetchone()
            # The park's own facts, without the park's own id
            self.assertEqual(row["place_id"], WRONG_PLACE_ID)
            self.assertEqual(row["rating"], 4.7)
            self.assertEqual(row["rating_count"], 673)
            self.assertEqual(row["resolved_name"], "Great Hill")

            owner = conn.execute(
                "SELECT place_id FROM places WHERE id = ?", (other,)
            ).fetchone()
            self.assertEqual(owner["place_id"], GREAT_HILL_PLACE_ID)

    def test_no_key_stops_after_the_free_pin(self):
        with self.app.app_context():
            conn = get_db()
            pid = self._seed_great_hill(conn, lat=None, lng=None)

            outcome = resolver.refresh_from_maps_url(
                conn, pid, GREAT_HILL_URL, api_key=None
            )

            self.assertTrue(outcome["pinned"])
            self.assertEqual(outcome["details"], "no_key")
            row = conn.execute(
                "SELECT lat FROM places WHERE id = ?", (pid,)
            ).fetchone()
            self.assertAlmostEqual(row["lat"], 40.7968924)


class EditMapLinkRouteTest(RefreshTestBase):

    def test_saving_a_link_refetches_google_details(self):
        self._login()
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"

        with self.app.app_context():
            conn = get_db()
            pid = self._seed_great_hill(conn)

        with patch.object(resolver, "fetch_place_details",
                          return_value=fake_details()):
            resp = self.client.post(
                f"/places/{pid}/map-link/",
                data={"maps_url_override": GREAT_HILL_URL},
            )
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            row = get_db().execute(
                "SELECT place_id, rating, maps_url_override"
                "  FROM places WHERE id = ?", (pid,)
            ).fetchone()
        self.assertEqual(row["place_id"], GREAT_HILL_PLACE_ID)
        self.assertEqual(row["rating"], 4.7)
        self.assertEqual(row["maps_url_override"], GREAT_HILL_URL)

    def test_clearing_the_link_makes_no_fetch(self):
        self._login()
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"

        with self.app.app_context():
            conn = get_db()
            pid = self._seed_great_hill(
                conn, maps_url_override=GREAT_HILL_URL
            )

        with patch.object(resolver, "fetch_place_details") as fetch:
            resp = self.client.post(
                f"/places/{pid}/map-link/", data={"clear": "1"},
            )
        self.assertEqual(resp.status_code, 302)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
