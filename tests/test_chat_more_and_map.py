# ========================================================================
#   About This File
# ========================================================================

"""
Coverage for the Map view / Distance sort / "10 more by distance" work
built on top of Near Me: services.search's exclude_ids, the lat/lng and
distance enrichment a presented answer gets, services.chatbot's
build_search_context, services.chat_tools.run_search_more_saved, and the
/api/chat/more/ route those feed.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services    import chat_tools, chatbot, search
from services.db import get_db

from tests.test_chat import ChatTestBase



# ========================================================================
#   search.search_places -- exclude_ids
# ========================================================================

class ExcludeIdsTest(ChatTestBase):

    def test_excluded_ids_are_left_out(self) -> None:
        """
        Checks that excluded ids are left out

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn    = get_db()
            rows    = search.search_places(conn, filters={"dish": "birria"})
            self.assertTrue(rows)
            excluded = search.search_places(
                conn, filters={"dish": "birria"}, exclude_ids=[self.place_id],
            )
            self.assertNotIn(self.place_id, [r["id"] for r in excluded])



# ========================================================================
#   chat_tools.enrich_with_location
# ========================================================================

class EnrichWithLocationTest(ChatTestBase):

    def setUp(self) -> None:
        """
        Gives the seeded place real coordinates to enrich

        Args:
            None

        Returns:
            None
        """

        super().setUp()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "UPDATE places SET lat = 40.7343, lng = -73.9915 WHERE id = ?",
                (self.place_id,),
            )
            conn.commit()

    def test_a_saved_result_gets_its_coordinates_filled_in(self) -> None:
        """
        Checks that a saved result gets its coordinates filled in

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn    = get_db()
            results = [{"source": "saved", "place_id": self.place_id, "name": "Birria-Landia"}]
            chat_tools.enrich_with_location(conn, results, None)
            self.assertEqual(results[0]["lat"], 40.7343)
            self.assertEqual(results[0]["lng"], -73.9915)

    def test_distance_is_added_only_when_a_point_resolves(self) -> None:
        """
        Checks that distance is added only when a point resolves

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()

            near_point = [{"source": "saved", "place_id": self.place_id, "name": "x"}]
            chat_tools.enrich_with_location(conn, near_point, "40.7359,-73.9911")
            self.assertIn("distance_miles", near_point[0])

            no_point = [{"source": "saved", "place_id": self.place_id, "name": "x"}]
            chat_tools.enrich_with_location(conn, no_point, "nyc")
            self.assertNotIn("distance_miles", no_point[0])

    def test_a_new_source_result_gets_distance_from_its_own_lat_lng(self) -> None:
        """
        Checks that a new source result gets distance from its own lat/lng

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn    = get_db()
            results = [{"source": "new", "name": "x", "lat": 40.7343, "lng": -73.9915}]
            chat_tools.enrich_with_location(conn, results, "40.7359,-73.9911")
            self.assertIn("distance_miles", results[0])



# ========================================================================
#   chatbot.build_search_context
# ========================================================================

class BuildSearchContextTest(unittest.TestCase):

    def test_none_without_a_saved_search_this_turn(self) -> None:
        """
        Checks that it is None without a saved search this turn

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(chatbot.build_search_context(None, "40.7,-74.0"))

    def test_none_without_a_resolved_point(self) -> None:
        """
        Checks that it is None without a resolved point

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(chatbot.build_search_context({"dish": "tacos"}, "nyc"))

    def test_built_when_both_are_present(self) -> None:
        """
        Checks that it is built when both are present

        Args:
            None

        Returns:
            None
        """

        context = chatbot.build_search_context({"dish": "tacos"}, "40.7,-74.0")
        self.assertEqual(context["filters"]["dish"], "tacos")
        self.assertEqual(context["location"], "40.7,-74.0")



# ========================================================================
#   chat_tools.run_search_more_saved
# ========================================================================

class RunSearchMoreSavedTest(ChatTestBase):

    def test_errors_without_a_resolved_point(self) -> None:
        """
        Checks that it errors without a resolved point

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn   = get_db()
            result = chat_tools.run_search_more_saved(conn, {}, None, "nyc")
            self.assertIn("error", result)

    def test_excludes_what_was_already_shown(self) -> None:
        """
        Checks that it excludes what was already shown

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn   = get_db()
            result = chat_tools.run_search_more_saved(
                conn, {}, None, "40.7343,-73.9915", exclude_place_ids=[self.place_id],
            )
            self.assertNotIn(self.place_id, [r["place_id"] for r in result["results"]])

    def test_each_row_carries_what_the_map_and_sort_need(self) -> None:
        """
        Checks that each row carries what the map and sort need

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn   = get_db()
            result = chat_tools.run_search_more_saved(conn, {}, None, "40.7343,-73.9915")
            row    = result["results"][0]
            for key in ("source", "lat", "lng", "distance_miles", "why_matched"):
                self.assertIn(key, row)
            self.assertEqual(row["source"], "saved")



# ========================================================================
#   /api/chat/more/
# ========================================================================

class ApiMoreRouteTest(ChatTestBase):

    def test_requires_login(self) -> None:
        """
        Checks that it requires login

        Args:
            None

        Returns:
            None
        """

        resp = self.client.post("/api/chat/more/", json={})
        self.assertEqual(resp.status_code, 401)

    def test_a_valid_call_returns_results(self) -> None:
        """
        Checks that a valid call returns results

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp = self.client.post("/api/chat/more/", json={
            "search_context":    {"filters": {}, "tag_slugs": None, "location": "40.7343,-73.9915"},
            "exclude_place_ids": [],
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn("results", resp.get_json())

    def test_a_location_that_does_not_resolve_is_a_400(self) -> None:
        """
        Checks that a location that does not resolve is a 400

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp = self.client.post("/api/chat/more/", json={
            "search_context": {"filters": {}, "tag_slugs": None, "location": "nyc"},
        })
        self.assertEqual(resp.status_code, 400)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()