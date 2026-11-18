# ========================================================================
#   About This File
# ========================================================================

"""
Covers Quick Add's search by name: the Google search endpoint, the
library and waiting marks on each match, and logging one or several
picked matches as pending saves. Google is faked throughout.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, unquote_plus, urlparse



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services        import google_places, place_picker
from services.config import Config
from services.db     import get_db

JOES_ASTOR = "ChIJ_joes_astor_place_0001"
JOES_CARMN = "ChIJ_joes_carmine_st_0002"
JOES_BKLYN = "ChIJ_joes_williamsburg_0003"

FAKE_HITS = [
    {"place_id": JOES_ASTOR, "name": "Joe's Pizza", "address": "1435 Broadway, New York",
     "primary_type_label": "Pizza restaurant", "rating": 4.6, "rating_count": 21034,
     "business_status": "OPERATIONAL"},
    {"place_id": JOES_CARMN, "name": "Joe's Pizza", "address": "7 Carmine St, New York",
     "primary_type_label": "Pizza restaurant", "rating": 4.5, "rating_count": 9876,
     "business_status": "OPERATIONAL"},
    {"place_id": JOES_BKLYN, "name": "Joe's Pizza", "address": "216 Bedford Ave, Brooklyn",
     "primary_type_label": "Pizza restaurant", "rating": 4.4, "rating_count": 3210,
     "business_status": "CLOSED_PERMANENTLY"},
]



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None

    WTF_CSRF_ENABLED = False

    GOOGLE_MAPS_API_KEY = ""


def fake_preview(maps_url: str, api_key: str, session: object = None) -> dict:
    """
    Stands in for quick_saves.fetch_preview, answering from FAKE_HITS

    Args:
        maps_url (str): The link place_picker built for the pick
        api_key (str): Ignored
        session (object): Ignored

    Returns:
        dict: An "ok" preview for a known place id, "not_found" otherwise
    """

    place_id = parse_qs(urlparse(maps_url).query)["query_place_id"][0]
    for hit in FAKE_HITS:
        if hit["place_id"] == place_id:
            return {"status": "ok", "lat": 40.73, "lng": -74.0, **hit}
    return {"status": "not_found", "place_id": place_id}


class SearchTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database file and a logged-in test client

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
        self.client = self.app.test_client()

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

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

    def _query(self, sql: str, args: tuple = ()) -> list:
        """
        Runs one statement against the test database and commits it

        Args:
            sql (str): The SQL to run
            args (tuple): Its parameters

        Returns:
            list: Any rows it returned, as dicts
        """

        with self.app.app_context():
            conn = get_db()
            rows = [dict(row) for row in conn.execute(sql, args).fetchall()]
            conn.commit()
            return rows



# ========================================================================
#   Searching by Name
# ========================================================================

class SearchEndpointTest(SearchTestBase):

    def test_search_needs_a_login(self) -> None:
        """
        Redirects the search endpoint to the login screen when logged out

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess.clear()

        resp = self.client.get("/manage/quick-add/search/?q=joes")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_short_query_is_refused_before_google(self) -> None:
        """
        Refuses a one-letter search without calling Google

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        with mock.patch.object(google_places, "text_search_candidates") as search:
            body = self.client.get("/manage/quick-add/search/?q=j").get_json()
        self.assertEqual(body["status"], "too_short")
        search.assert_not_called()

    def test_no_key_says_so(self) -> None:
        """
        Reports a missing Google key rather than an empty result

        Args:
            None

        Returns:
            None
        """

        body = self.client.get("/manage/quick-add/search/?q=joes pizza").get_json()
        self.assertEqual(body["status"], "no_key")

    def test_returns_every_location_with_library_and_waiting_marks(self) -> None:
        """
        Returns all of a chain's locations, marking ones already saved or waiting

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        self.client.get("/manage/quick-add/")
        self._query("INSERT INTO places (place_id, slug, name) VALUES (?, ?, ?)",
                    (JOES_ASTOR, "joes-pizza-broadway", "Joe's Pizza"))
        self._query("INSERT INTO quick_saves (maps_url, preview_json) VALUES (?, ?)",
                    ("https://maps.app.goo.gl/xyz", json.dumps({"place_id": JOES_CARMN})))

        with mock.patch.object(google_places, "text_search_candidates",
                               return_value={"status": "ok", "candidates": FAKE_HITS}) as search:
            body = self.client.get("/manage/quick-add/search/?q=joe's pizza").get_json()

        self.assertEqual(search.call_args.kwargs["field_mask"], google_places.PICKER_FIELD_MASK)
        self.assertEqual(body["status"], "ok")
        self.assertEqual([c["place_id"] for c in body["candidates"]],
                         [JOES_ASTOR, JOES_CARMN, JOES_BKLYN])

        astor, carmine, brooklyn = body["candidates"]
        self.assertTrue(astor["in_library"]["url"].endswith("/listing/joes-pizza-broadway/edit"))
        self.assertFalse(astor["waiting"])
        self.assertIsNone(carmine["in_library"])
        self.assertTrue(carmine["waiting"])
        self.assertEqual(brooklyn["closed"], "Permanently closed")
        self.assertEqual(astor["rating_count"], 21034)

    def test_the_chat_role_gets_the_listing_itself_not_the_edit_page(self) -> None:
        """
        Links a library match to its listing for the chat role, since the edit page is admin-only

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        with self.client.session_transaction() as sess:
            sess["role"] = "chat"
        self.client.get("/manage/quick-add/")
        self._query("INSERT INTO places (place_id, slug, name) VALUES (?, ?, ?)",
                    (JOES_ASTOR, "joes-pizza-broadway", "Joe's Pizza"))

        with mock.patch.object(google_places, "text_search_candidates",
                               return_value={"status": "ok", "candidates": FAKE_HITS}):
            body = self.client.get("/manage/quick-add/search/?q=joe's pizza").get_json()

        self.assertTrue(body["candidates"][0]["in_library"]["url"].endswith(
            "/listing/joes-pizza-broadway/"))

    def test_google_failure_comes_back_as_a_status(self) -> None:
        """
        Passes a Google error back as a status rather than crashing

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        with mock.patch.object(google_places, "text_search_candidates",
                               return_value={"status": "error", "detail": "HTTP 500"}):
            body = self.client.get("/manage/quick-add/search/?q=joes pizza").get_json()
        self.assertEqual(body["status"], "error")



# ========================================================================
#   Logging Picked Places
# ========================================================================

class LogPicksTest(SearchTestBase):

    def test_picks_log_one_save_each_with_its_own_maps_link(self) -> None:
        """
        Logs each checked place as its own save, with no list or note yet

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        with mock.patch("services.quick_saves.fetch_preview", side_effect=fake_preview):
            resp = self.client.post("/manage/quick-add/", data={
                "maps_url": "joe's pizza",
                "pick":     [JOES_ASTOR, JOES_CARMN, "not a place id!", JOES_ASTOR],
            })

        self.assertEqual(resp.status_code, 302)
        rows = self._query("SELECT * FROM quick_saves ORDER BY id")
        self.assertEqual(len(rows), 2)

        for row, place_id in zip(rows, [JOES_ASTOR, JOES_CARMN]):
            query = parse_qs(urlparse(row["maps_url"]).query)
            self.assertEqual(query["query_place_id"], [place_id])
            self.assertEqual(query["query"], ["Joe's Pizza"])
            self.assertIsNone(row["note"])
            self.assertIsNone(row["list_hint"])
            self.assertEqual(row["resolved_name"], "Joe's Pizza")

        location = unquote_plus(resp.headers["Location"])
        self.assertIn("added=%d,%d" % (rows[0]["id"], rows[1]["id"]), location)
        self.assertIn("Looked up 2 places", location)

    def test_a_logged_pick_is_pinned_and_accepted_once_added(self) -> None:
        """
        Carries a pick's confirmed coordinates through to the library, trusted outright

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        with mock.patch("services.quick_saves.fetch_preview", side_effect=fake_preview):
            self.client.post("/manage/quick-add/", data={
                "maps_url": "joe's pizza", "pick": [JOES_ASTOR],
            })
        save_id = self._query("SELECT id FROM quick_saves")[0]["id"]

        self.client.post("/manage/quick-add/%d/add/" % save_id,
                         data={"list_name": "Pizza"})

        place = self._query("SELECT lat, lng, review_status FROM places")[0]
        self.assertEqual(place["lat"], 40.73)
        self.assertEqual(place["lng"], -74.0)
        self.assertEqual(place["review_status"], "accepted")

    def test_a_pick_google_cannot_find_is_reported_not_logged(self) -> None:
        """
        Skips a pick whose lookup fails and says so

        Args:
            None

        Returns:
            None
        """

        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-key"
        with mock.patch("services.quick_saves.fetch_preview", side_effect=fake_preview):
            resp = self.client.post("/manage/quick-add/", data={
                "maps_url": "joe's pizza", "pick": [JOES_ASTOR, "ChIJ_unknown_place_9999"],
            })

        self.assertEqual(len(self._query("SELECT id FROM quick_saves")), 1)
        self.assertIn("1 more could not be looked up", unquote_plus(resp.headers["Location"]))

    def test_all_picks_failing_logs_nothing(self) -> None:
        """
        Logs nothing and shows an error when no pick can be looked up

        Args:
            None

        Returns:
            None
        """

        with mock.patch("services.quick_saves.fetch_preview", side_effect=fake_preview):
            resp = self.client.post("/manage/quick-add/", data={
                "maps_url": "nowhere", "pick": ["ChIJ_unknown_place_9999"],
            })

        self.assertEqual(self._query("SELECT id FROM quick_saves"), [])
        self.assertIn("add_error=", resp.headers["Location"])

    def test_plain_name_without_a_pick_is_not_logged(self) -> None:
        """
        Refuses to log a typed name nobody picked a match for

        Args:
            None

        Returns:
            None
        """

        resp = self.client.post("/manage/quick-add/", data={"maps_url": "joe's pizza"})
        self.assertEqual(self._query("SELECT id FROM quick_saves"), [])
        self.assertIn("add_error=", resp.headers["Location"])

    def test_a_pasted_link_still_logs_straight_away(self) -> None:
        """
        Keeps the paste-a-link path working exactly as before

        Args:
            None

        Returns:
            None
        """

        link = "https://www.google.com/maps/place/Forest+Park/@40.70,-73.84,15z"
        resp = self.client.post("/manage/quick-add/", data={"maps_url": link})
        rows = self._query("SELECT maps_url FROM quick_saves")
        self.assertEqual(rows, [{"maps_url": link}])
        self.assertNotIn("add_error=", resp.headers["Location"])



# ========================================================================
#   Place Details' Own Coordinates
# ========================================================================

class FetchPlaceDetailsLocationTest(unittest.TestCase):

    def test_place_details_carries_its_own_coordinates(self) -> None:
        """
        Reads lat/lng straight out of a Place Details reply, not only a text search

        Args:
            None

        Returns:
            None
        """

        class FakeResponse:
            status_code = 200

            def json(self) -> dict:
                return {
                    "displayName":      {"text": "Joe's Pizza Broadway"},
                    "formattedAddress": "1435 Broadway, New York, NY 10018",
                    "location":         {"latitude": 40.7547, "longitude": -73.987},
                }

        class FakeSession:
            def get(self, url: str, headers: dict = None, timeout: int = None) -> FakeResponse:
                return FakeResponse()

        result = google_places.fetch_place_details(FakeSession(), "key", JOES_ASTOR)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["lat"], 40.7547)
        self.assertEqual(result["lng"], -73.987)



# ========================================================================
#   Pick Cleaning and the Page
# ========================================================================

class PickCleaningTest(unittest.TestCase):

    def test_drops_bad_ids_and_duplicates_and_caps_the_count(self) -> None:
        """
        Keeps only valid, distinct place ids, in order, up to the cap

        Args:
            None

        Returns:
            None
        """

        many  = ["ChIJ_place_%04d" % n for n in range(30)]
        picks = place_picker.clean_picks(["", "x", "<script>", many[0]] + many)
        self.assertEqual(picks, many[:place_picker.MAX_PICKS])


class PageTest(SearchTestBase):

    def test_box_accepts_a_name_and_has_a_results_area(self) -> None:
        """
        Renders a text box that takes a name, plus the empty results area

        Args:
            None

        Returns:
            None
        """

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn('type="text" name="maps_url"', html)
        self.assertIn("data-place-search-results", html)
        self.assertIn("/manage/quick-add/search/", html)
        self.assertIn("quick-add-search.js", html)


if __name__ == "__main__":
    unittest.main()