# ========================================================================
#   About This File
# ========================================================================

"""
Tests the fix that makes a listing actually match the Google Maps
link attached to it.

Two halves. parse_maps_url() now converts a desktop URL's hex ftid pair
into the real Google place id, so a pasted link names its exact entity
instead of leaving the app to guess by name. And saving a map link on a
listing (tagging.edit_map_link) now re-points the listing at that entity
and re-fetches its details, rather than only adopting the pin, which
is what left Great Hill filed under a rating-less geographic feature no
matter how many corrected links got pasted in.

Follows tests/test_quick_add.py's pattern: temp database, blank Google
key by default, and the paid fetch stubbed rather than called.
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
from unittest.mock import patch



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import google_places, importers, place_maintenance
from services.db     import get_db

GREAT_HILL_URL = (
    "https://www.google.com/maps/place/Great+Hill/@40.7968924,-73.9615178,874m/"
    "data=!3m2!1e3!4b1!4m6!3m5!1s0x89c2f62206f96295:0x21ca26f79aadac77"
    "!8m2!3d40.7968924!4d-73.9589429!16s%2Fg%2F1v2kyc38"
)
GREAT_HILL_PLACE_ID = "ChIJlWL5BiL2wokRd6ytmvcmyiE"
GREAT_HILL_CID      = "2434801393441025143"

WRONG_PLACE_ID      = "ChIJc9lk6Rj2wokR0xEyHyhjF0c"

# The park's real listing
PARK_PID            = "ChIJT2vDkG5awokRcPYJdVIS_Sk"
PARK_RESULT         = {
    "status":             "ok",
    "place_id":           PARK_PID,
    "name":               "Sunset Park",
    "address":            "41st to 44th St, Brooklyn, NY 11232",
    "lat":                40.6539,
    "lng":                -74.0057,
    "rating":             4.7,
    "rating_count":       8100,
    "primary_type_label": "Park",
}



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None

    WTF_CSRF_ENABLED = False

    GOOGLE_MAPS_API_KEY = ""


def fake_details(**overrides: object) -> dict:
    """
    Builds a fetch_place_details() result shaped like the real park's answer

    Args:
        **overrides (dict): Fields that replace the defaults in the result

    Returns:
        dict: The fake details answer
    """

    result = {
        "status":             "ok",
        "name":               "Great Hill",
        "address":            "Central Park, New York, NY 10025, USA",
        "business_status":    "OPERATIONAL",
        "primary_type_label": "Park",
        "rating":             4.7,
        "rating_count":       673,
        "description":        "A grassy hilltop lawn in Central Park.",
    }
    result.update(overrides)
    return result


class RefreshTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Creates a throwaway database file and a test client for each test

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        """
        Removes the throwaway database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self, role: str = "admin") -> None:
        """
        Signs the test client in by setting a role in the session

        Args:
            role (str): The session role to set

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"] = role

    def _seed_great_hill(self, conn: sqlite3.Connection, **columns: object) -> int:
        """
        Inserts a row in the wrong-entity state the bug produced

        Args:
            conn (sqlite3.Connection): Open database connection
            **columns (dict): Column values that replace the defaults

        Returns:
            int: The new place row id
        """

        fields = {
            "name":               "Great Hill",
            "slug":               "great-hill",
            "place_id":           WRONG_PLACE_ID,
            "cid":                GREAT_HILL_CID,
            "details_fetched_at": "2026-08-30 04:44:39",
            "resolved_name":      "Great Hill",
            "address":            "Great Hill, New York, NY 10025, USA",
        }
        fields.update(columns)
        keys  = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        cur   = conn.execute(
            f"INSERT INTO places ({keys}) VALUES ({marks})",
            tuple(fields.values()),
        )
        conn.commit()
        return cur.lastrowid


def bare_geocode(**overrides: object) -> dict:
    """
    Builds a details answer with no listing substance

    Args:
        **overrides (dict): Fields that replace the defaults in the result

    Returns:
        dict: The fake bare details answer
    """

    result = {
        "status":             "ok",
        "name":               "Sunset Park",
        "address":            "Sunset Park, Brooklyn, NY, USA",
        "rating":             None,
        "primary_type_label": None,
        "opening_hours":      None,
        "website_url":        None,
        "phone":              None,
        "description":        None,
        "generative_summary": None,
    }
    result.update(overrides)
    return result



# ========================================================================
#   Parsing the Maps URL
# ========================================================================

class ParseFtidTest(unittest.TestCase):

    def test_desktop_url_yields_the_real_place_id(self) -> None:
        """
        Parses a desktop maps URL into the real place id, cid, and name

        Args:
            None

        Returns:
            None
        """

        parsed = importers.parse_maps_url(GREAT_HILL_URL)
        self.assertEqual(parsed["place_id"], GREAT_HILL_PLACE_ID)
        self.assertEqual(parsed["cid"], GREAT_HILL_CID)
        self.assertEqual(parsed["name"], "Great Hill")

    def test_explicit_query_place_id_still_wins(self) -> None:
        """
        Prefers an explicit query_place_id in the URL over other identity hints

        Args:
            None

        Returns:
            None
        """

        url    = ("https://www.google.com/maps/search/?api=1&query=Great+Hill"
                  "&query_place_id=" + GREAT_HILL_PLACE_ID)
        parsed = importers.parse_maps_url(url)
        self.assertEqual(parsed["place_id"], GREAT_HILL_PLACE_ID)

    def test_cid_round_trips_through_the_place_id(self) -> None:
        """
        Builds a place id from an ftid pair and recovers the same cid from it

        Args:
            None

        Returns:
            None
        """

        built = importers.place_id_from_ftid(
            "0x89c2f62206f96295:0x21ca26f79aadac77"
        )
        self.assertEqual(built, GREAT_HILL_PLACE_ID)
        self.assertEqual(importers.cid_from_place_id(built), GREAT_HILL_CID)

    def test_malformed_pair_returns_none(self) -> None:
        """
        Returns None for an ftid pair that is malformed

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(importers.place_id_from_ftid("not-a-pair"))
        self.assertIsNone(importers.place_id_from_ftid("0x1:0xzz"))

    def test_url_with_no_identity_still_parses(self) -> None:
        """
        Parses a maps URL that carries no place identity and reports no place id or cid

        Args:
            None

        Returns:
            None
        """

        parsed = importers.parse_maps_url(
            "https://www.google.com/maps/@40.79,-73.96,15z"
        )
        self.assertIsNone(parsed["place_id"])
        self.assertIsNone(parsed["cid"])



# ========================================================================
#   Refreshing From a Pasted Link
# ========================================================================

class RefreshFromMapsUrlTest(RefreshTestBase):

    def test_repoints_to_the_urls_entity_and_saves_fresh_details(self) -> None:
        """
        Repoints a stale row to the entity the URL names and saves fresh Google details

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            pid  = self._seed_great_hill(conn)

            with patch.object(google_places, "fetch_place_details",
                              return_value=fake_details()) as fetch:
                outcome = place_maintenance.refresh_from_maps_url(
                    conn, pid, GREAT_HILL_URL, api_key="test-key"
                )

            # Asked about the entity the URL names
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

    def test_failed_fetch_leaves_the_row_untouched(self) -> None:
        """
        Leaves the row untouched when the details fetch fails

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            pid  = self._seed_great_hill(conn)

            with patch.object(google_places, "fetch_place_details",
                              return_value={"status": "error", "detail": "boom"}):
                outcome = place_maintenance.refresh_from_maps_url(
                    conn, pid, GREAT_HILL_URL, api_key="test-key"
                )

            self.assertEqual(outcome["details"], "error")
            row = conn.execute(
                "SELECT place_id, resolved_name, details_fetched_at"
                "  FROM places WHERE id = ?", (pid,)
            ).fetchone()
            self.assertEqual(row["place_id"], WRONG_PLACE_ID)
            self.assertEqual(row["resolved_name"], "Great Hill")
            self.assertEqual(row["details_fetched_at"], "2026-08-30 04:44:39")

    def test_shared_entity_still_gets_details_without_stealing_the_id(self) -> None:
        """
        Saves details for a listing whose URL names an entity another row owns, without taking that Google id

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            other = self._seed_great_hill(
                conn, name="The Park Itself", slug="the-park-itself",
                place_id=GREAT_HILL_PLACE_ID, cid=None,
            )
            pid = self._seed_great_hill(conn)

            with patch.object(google_places, "fetch_place_details",
                              return_value=fake_details()):
                outcome = place_maintenance.refresh_from_maps_url(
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

    def test_no_key_stops_after_the_free_pin(self) -> None:
        """
        Stops after adopting the free pin from the link when no API key is set

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            pid  = self._seed_great_hill(conn, lat=None, lng=None)

            outcome = place_maintenance.refresh_from_maps_url(
                conn, pid, GREAT_HILL_URL, api_key=None
            )

            self.assertTrue(outcome["pinned"])
            self.assertEqual(outcome["details"], "no_key")
            row = conn.execute(
                "SELECT lat FROM places WHERE id = ?", (pid,)
            ).fetchone()
            self.assertAlmostEqual(row["lat"], 40.7968924)



# ========================================================================
#   Upgrading to the Richest Listing
# ========================================================================

class RichestDetailsTest(unittest.TestCase):
    """
    A neighborhood or address link upgrades to the listing beside it
    """

    SHELL_PID = "ChIJfWVm5LNawokRMvYNqC6zPgg"

    def _run(self, direct: dict, candidate: dict) -> tuple:
        """
        Runs fetch_richest_details() with a stubbed direct answer and search candidate

        Args:
            direct (dict): What the direct details fetch returns
            candidate (dict): What the name lookup returns

        Returns:
            tuple: The details result and the final place id
        """

        with patch.object(google_places, "fetch_place_details",
                          return_value=direct), \
             patch.object(google_places, "lookup", return_value=candidate):
            return google_places.fetch_richest_details(
                None, "test-key", self.SHELL_PID,
                name="Sunset Park, Brooklyn, NY",
                lat=40.6526345, lng=-74.0091872,
            )

    def test_a_bare_geocode_upgrades_to_the_real_listing_beside_it(self) -> None:
        """
        Upgrades a bare geocode to the real listing found beside it

        Args:
            None

        Returns:
            None
        """

        result, final_id = self._run(bare_geocode(), dict(PARK_RESULT))
        self.assertEqual(final_id, PARK_PID)
        self.assertEqual(result["rating"], 4.7)

    def test_an_entity_with_substance_is_never_swapped(self) -> None:
        """
        Keeps an entity that already has substance and never searches for a swap

        Args:
            None

        Returns:
            None
        """

        direct = bare_geocode(rating=4.2, primary_type_label="Park")
        with patch.object(google_places, "fetch_place_details",
                          return_value=direct), \
             patch.object(google_places, "lookup") as search:
            result, final_id = google_places.fetch_richest_details(
                None, "test-key", self.SHELL_PID,
                name="Sunset Park", lat=40.65, lng=-74.0,
            )
        search.assert_not_called()
        self.assertEqual(final_id, self.SHELL_PID)
        self.assertEqual(result["rating"], 4.2)

    def test_a_far_away_candidate_cannot_hijack_the_listing(self) -> None:
        """
        Keeps the shell when a same-named candidate sits miles away

        Args:
            None

        Returns:
            None
        """

        far = dict(PARK_RESULT, lat=40.85, lng=-73.85)
        result, final_id = self._run(bare_geocode(), far)
        self.assertEqual(final_id, self.SHELL_PID)
        self.assertIsNone(result["rating"])

    def test_a_name_mismatch_cannot_hijack_the_listing(self) -> None:
        """
        Keeps the shell when the candidate has a different name

        Args:
            None

        Returns:
            None
        """

        wrong = dict(PARK_RESULT, name="Industry City",
                     address="220 36th St, Brooklyn, NY")
        result, final_id = self._run(bare_geocode(), wrong)
        self.assertEqual(final_id, self.SHELL_PID)

    def test_a_bare_candidate_is_no_upgrade(self) -> None:
        """
        Keeps the shell when the candidate is just as bare

        Args:
            None

        Returns:
            None
        """

        result, final_id = self._run(
            bare_geocode(),
            dict(PARK_RESULT, rating=None, rating_count=None,
                 primary_type_label=None),
        )
        self.assertEqual(final_id, self.SHELL_PID)

    def test_the_nearby_search_rescues_a_collapsed_name_search(self) -> None:
        """
        Upgrades through the nearby search when the text search collapses back to the neighborhood

        Args:
            None

        Returns:
            None
        """

        park_candidate = {k: v for k, v in PARK_RESULT.items()
                          if k != "status"}
        hotel          = dict(park_candidate, place_id="ChIJhotel",
                              name="Wyndham Garden Brooklyn Sunset Park",
                              rating=4.1, primary_type_label="Hotel")
        with patch.object(google_places, "fetch_place_details",
                          return_value=bare_geocode()), \
             patch.object(google_places, "lookup",
                          return_value=dict(bare_geocode(),
                                            place_id=self.SHELL_PID)), \
             patch.object(google_places, "search_nearby_candidates",
                          return_value={"status": "ok",
                                        "candidates": [hotel, park_candidate]}):
            result, final_id = google_places.fetch_richest_details(
                None, "test-key", self.SHELL_PID,
                name="Sunset Park, Brooklyn, NY",
                lat=40.6526345, lng=-74.0091872,
            )
        self.assertEqual(final_id, PARK_PID)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["rating"], 4.7)

    def test_no_anchor_coordinates_means_no_swap(self) -> None:
        """
        Skips the swap search when there are no anchor coordinates

        Args:
            None

        Returns:
            None
        """

        with patch.object(google_places, "fetch_place_details",
                          return_value=bare_geocode()), \
             patch.object(google_places, "lookup") as search:
            result, final_id = google_places.fetch_richest_details(
                None, "test-key", self.SHELL_PID, name="Sunset Park",
            )
        search.assert_not_called()
        self.assertEqual(final_id, self.SHELL_PID)



# ========================================================================
#   Quick Add Refresh
# ========================================================================

class QuickAddRefreshTest(RefreshTestBase):
    """
    Re-pasting a known listing's link refreshes it from Google
    """

    SHELL_PID = "ChIJfWVm5LNawokRMvYNqC6zPgg"
    SHELL_CID = "594109213828838962"
    SHELL_URL = (
        "https://www.google.com/maps/place/Sunset+Park,+Brooklyn,+NY/"
        "@40.6514951,-74.0280174,4946m/data=!3m2!1e3!4b1!4m6!3m5"
        "!1s0x89c25ab3e466657d:0x83eb32ea80df632"
        "!8m2!3d40.6526345!4d-74.0091872!16zL20vMDJubmxo"
    )

    def test_re_adding_an_existing_listing_refreshes_it(self) -> None:
        """
        Refreshes an existing listing with the real park's facts when it is quick added again

        Args:
            None

        Returns:
            None
        """

        from services import importers, quick_saves

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"

        with self.app.app_context():
            conn = get_db()
            pid  = self._seed_great_hill(
                conn, name="Sunset Park", slug="sunset-park",
                place_id=self.SHELL_PID, cid=self.SHELL_CID,
                resolved_name=None, address="Sunset Park, Brooklyn, NY",
            )
            list_id = importers.upsert_list(conn, "NYC Sledding",
                                            "saved_list", "test")
            save_id = quick_saves.log_save(conn, self.SHELL_URL)

            with patch.object(google_places, "fetch_place_details",
                              return_value=bare_geocode()), \
                 patch.object(google_places, "lookup",
                              return_value=dict(PARK_RESULT)):
                result = quick_saves.add(conn, save_id, [list_id],
                                         api_key="test-key")

            self.assertEqual(result["already_had_it"], "Sunset Park")
            self.assertEqual(result["enriched"]["details"], "saved")

            row = conn.execute(
                "SELECT * FROM places WHERE id = ?", (pid,)
            ).fetchone()
            # Upgraded to the park's listing, wearing its facts
            self.assertEqual(row["place_id"], PARK_PID)
            self.assertEqual(row["rating"], 4.7)
            self.assertEqual(row["primary_type_label"], "Park")
            self.assertEqual(row["resolved_name"], "Sunset Park")
            self.assertEqual(row["cid"], self.SHELL_CID)

            # No second copy appeared
            count = conn.execute(
                "SELECT COUNT(*) FROM places WHERE name = 'Sunset Park'"
            ).fetchone()[0]
            self.assertEqual(count, 1)



# ========================================================================
#   Editing the Map Link Route
# ========================================================================

class EditMapLinkRouteTest(RefreshTestBase):

    def test_saving_a_link_refetches_google_details(self) -> None:
        """
        Refetches Google details when a map link is saved

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"

        with self.app.app_context():
            conn = get_db()
            pid  = self._seed_great_hill(conn)

        with patch.object(google_places, "fetch_place_details",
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

    def test_clearing_the_link_makes_no_fetch(self) -> None:
        """
        Makes no Google fetch when the map link is cleared

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"

        with self.app.app_context():
            conn = get_db()
            pid  = self._seed_great_hill(
                conn, maps_url_override=GREAT_HILL_URL
            )

        with patch.object(google_places, "fetch_place_details") as fetch:
            resp = self.client.post(
                f"/places/{pid}/map-link/", data={"clear": "1"},
            )
        self.assertEqual(resp.status_code, 302)
        fetch.assert_not_called()



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()