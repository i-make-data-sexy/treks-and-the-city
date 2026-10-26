# ========================================================================
#   About This File
# ========================================================================

"""
Coverage for the Chat page's Near Me location: the "lat,lng" value
services/geo.py accepts in place of a named region, and the escalating
saved-library search in services/chat_tools.py that a resolved point
drives. Also checks that moving services/mapview.py's parse_near into
geo.py left its one outside caller (blueprints/main/tagging.py) working
unchanged.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import chat_tools, geo, mapview
from services.db     import get_db



# ========================================================================
#   A Resolved Point in Place of a Named Region
# ========================================================================

class NearValueTest(unittest.TestCase):
    """
    Pure functions over a "lat,lng" string, no app context needed
    """

    POINT = "40.7128,-74.0060"

    def test_a_resolved_point_passes_through_normalize_unchanged(self) -> None:
        """
        Checks that a resolved point passes through normalize unchanged

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(geo.normalize(self.POINT), self.POINT)

    def test_the_bare_menu_value_falls_back_before_coordinates_resolve(self) -> None:
        """
        Checks that the bare menu value falls back before coordinates resolve

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(geo.normalize("near"), geo.DEFAULT_LOCATION)

    def test_garbage_still_falls_back_to_the_default(self) -> None:
        """
        Checks that garbage still falls back to the default

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(geo.normalize("not-a-real-place"), geo.DEFAULT_LOCATION)

    def test_a_resolved_point_gets_a_box_built_fresh_around_it(self) -> None:
        """
        Checks that a resolved point gets a box built fresh around it

        Args:
            None

        Returns:
            None
        """

        south, west, north, east = geo.box_for(self.POINT)
        self.assertLess(south, 40.7128)
        self.assertLess(west, -74.0060)
        self.assertGreater(north, 40.7128)
        self.assertGreater(east, -74.0060)

    def test_a_resolved_point_carries_no_state_or_city_rule(self) -> None:
        """
        Checks that a resolved point carries no state or city rule

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(geo.states_for(self.POINT))
        self.assertIsNone(geo.cities_for(self.POINT))
        self.assertIsNone(geo.excluded_states_for(self.POINT))

    def test_a_resolved_point_gets_the_near_me_label_and_phrase(self) -> None:
        """
        Checks that a resolved point gets the Near Me label and phrase

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(geo.label_for(self.POINT), "Near me")
        self.assertEqual(geo.phrase_for(self.POINT), "near your current location")

    def test_a_resolved_point_builds_a_google_rectangle_restriction(self) -> None:
        """
        Checks that a resolved point builds a Google rectangle restriction

        Args:
            None

        Returns:
            None
        """

        restriction = geo.google_restriction(self.POINT)
        self.assertIn("rectangle", restriction)
        self.assertIn("low", restriction["rectangle"])
        self.assertIn("high", restriction["rectangle"])

    def test_the_named_regions_still_work_unchanged(self) -> None:
        """
        Checks that the named regions still work unchanged

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(geo.normalize("manhattan"), "manhattan")
        self.assertEqual(geo.box_for("manhattan"), geo.MANHATTAN_BOX)
        self.assertEqual(geo.states_for("manhattan"), ("NY",))


class ParseNearTest(unittest.TestCase):
    """
    The lat/lng parser itself, moved here from services/mapview.py
    """

    def test_a_real_pair_parses_to_floats(self) -> None:
        """
        Checks that a real pair parses to floats

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(geo.parse_near("40.7128,-74.0060"), (40.7128, -74.0060))

    def test_missing_or_malformed_input_returns_none(self) -> None:
        """
        Checks that missing or malformed input returns None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(geo.parse_near(None))
        self.assertIsNone(geo.parse_near(""))
        self.assertIsNone(geo.parse_near("not,coordinates"))
        self.assertIsNone(geo.parse_near("no-comma-here"))

    def test_out_of_range_coordinates_return_none(self) -> None:
        """
        Checks that out of range coordinates return None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(geo.parse_near("999,999"))

    def test_mapviews_own_caller_still_resolves_through_the_shared_copy(self) -> None:
        """
        Checks that mapview's own caller still resolves through the shared copy

        Args:
            None

        Returns:
            None
        """

        self.assertIs(mapview.parse_near, geo.parse_near)
        self.assertEqual(mapview.parse_near("40.7,-74.0"), (40.7, -74.0))



# ========================================================================
#   The Escalating Saved-Library Search
# ========================================================================

class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.
    """

    TESTING             = True
    DATABASE_PATH       = None    # Set per-test, before create_app() runs
    ANTHROPIC_API_KEY   = "sk-test-not-a-real-key"
    GOOGLE_MAPS_API_KEY = "test-not-a-real-key"

    WTF_CSRF_ENABLED = False


class NearMeSavedSearchTest(unittest.TestCase):
    """
    A few saved places at known distances from Union Square, 40.7359,-73.9911
    """

    UNION_SQUARE = (40.7359, -73.9911)

    def setUp(self) -> None:
        """
        Builds a throwaway database with places near and far from Union Square

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config   = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Everywhere', 'everywhere', 'saved_list')"
            )
            list_id = conn.execute("SELECT id FROM lists WHERE slug = 'everywhere'").fetchone()["id"]

            # A block from Union Square
            self._insert_place(conn, list_id, "Union Square Cafe", "union-square-cafe", 40.7343, -73.9915)
            # A few miles out, for the ordinary search tests
            self._insert_place(conn, list_id, "Brooklyn Spot", "brooklyn-spot", 40.6782, -73.9442)
            # The far side of the country, for the final test
            self._insert_place(conn, list_id, "LA Taco Truck", "la-taco-truck", 34.0522, -118.2437)

            conn.commit()

    def _insert_place(
        self, conn, list_id: int, name: str, slug: str, lat: float, lng: float,
    ) -> None:
        """
        Inserts one saved, listed place at a given point

        Args:
            conn: Open database connection
            list_id (int): The list to put it on
            name (str): The place's name
            slug (str): The place's slug
            lat (float): Latitude
            lng (float): Longitude

        Returns:
            None
        """

        conn.execute(
            "INSERT INTO places (name, slug, lat, lng, place_id) VALUES (?, ?, ?, ?, ?)",
            (name, slug, lat, lng, f"gplace-{slug}"),
        )
        place_id = conn.execute("SELECT id FROM places WHERE slug = ?", (slug,)).fetchone()["id"]
        conn.execute(
            "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)", (place_id, list_id),
        )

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

    def test_near_me_finds_the_closest_place_first(self) -> None:
        """
        Checks that Near Me finds the closest place first

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            lat, lng = self.UNION_SQUARE
            result = chat_tools.run_search_saved_places(
                get_db(), {}, location=f"{lat},{lng}",
            )
            names = [r["name"] for r in result["results"]]

            self.assertIn("Union Square Cafe", names)
            self.assertEqual(names[0], "Union Square Cafe")
            # Still well short of a cross-country fallback
            self.assertNotIn("LA Taco Truck", names)

    def test_near_me_widens_until_something_turns_up(self) -> None:
        """
        Checks that Near Me widens the radius until something turns up

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            # Nothing saved within the map's own 12-mile ceiling
            result = chat_tools.run_search_saved_places(
                get_db(), {}, location="40.0,-75.5",
            )
            names = [r["name"] for r in result["results"]]

            self.assertTrue(names)
            # Nearest anywhere, not the literal LA truck
            self.assertNotEqual(names[0], "LA Taco Truck")

    def test_an_unresolved_near_value_falls_back_to_the_ordinary_search(self) -> None:
        """
        Checks that an unresolved Near Me value falls back to the ordinary search

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            result = chat_tools.run_search_saved_places(get_db(), {}, location="near")
            names  = [r["name"] for r in result["results"]]

            # normalize("near") collapses to "nyc" here
            self.assertIn("Union Square Cafe", names)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()