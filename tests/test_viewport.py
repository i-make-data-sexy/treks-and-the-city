# ========================================================================
#   About This File
# ========================================================================

"""
Covers "Update" (search this area) and "near me", the map's two
box-narrowed views.

mapview.viewport_matches() anchors to whatever box the map's own
current bounds describe; mapview.near_me_matches() below builds a box
of its own around the device, widening it until something's inside.
Neither one caps or pages a real box match. Zooming the map, or how far
near me's own search radius reaches, is what controls how much comes
back. Pure functions over plain dicts, so no app context or database is
needed to pin them down.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import map_nearby



# ========================================================================
#   Parsing Query Values
# ========================================================================

class ParseViewportTest(unittest.TestCase):
    """
    Exercises parse_viewport() reading the "south,west,north,east" query value.
    """

    def test_parses_a_real_box(self) -> None:
        """
        Confirms a well-formed south,west,north,east string parses into a tuple of four floats

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            map_nearby.parse_viewport("40.70,-74.02,40.78,-73.94"),
            (40.70, -74.02, 40.78, -73.94),
        )

    def test_missing_value_is_none(self) -> None:
        """
        Confirms a missing or empty viewport value parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_viewport(None))
        self.assertIsNone(map_nearby.parse_viewport(""))

    def test_wrong_number_of_parts_is_none(self) -> None:
        """
        Confirms a viewport string without exactly four parts parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_viewport("40.70,-74.02,40.78"))

    def test_unparseable_number_is_none(self) -> None:
        """
        Confirms a viewport string with non-numeric parts parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_viewport("a,b,c,d"))

    def test_out_of_range_coordinate_is_none(self) -> None:
        """
        Confirms a viewport with a latitude or longitude outside the valid range parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_viewport("200,-74.02,40.78,-73.94"))

    def test_upside_down_box_is_none(self) -> None:
        """
        Confirms a viewport whose south edge sits above its north edge parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_viewport("40.78,-74.02,40.70,-73.94"))


class ParseMapViewTest(unittest.TestCase):
    """
    parse_map_view() reads the view query value
    """

    def test_parses_a_real_camera(self) -> None:
        """
        Confirms a well-formed lat,lng,zoom string parses into a tuple of two floats and an integer zoom

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            map_nearby.parse_map_view("40.751000,-73.981000,14"),
            (40.751, -73.981, 14),
        )

    def test_rounds_a_fractional_zoom(self) -> None:
        """
        Confirms a fractional zoom level rounds to the nearest whole level instead of failing the parse

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            map_nearby.parse_map_view("40.75,-73.98,14.6"),
            (40.75, -73.98, 15),
        )

    def test_missing_value_is_none(self) -> None:
        """
        Confirms a missing or empty map view value parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_map_view(None))
        self.assertIsNone(map_nearby.parse_map_view(""))

    def test_wrong_number_of_parts_is_none(self) -> None:
        """
        Confirms a map view string without exactly three parts parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_map_view("40.75,-73.98"))
        self.assertIsNone(map_nearby.parse_map_view("40.75,-73.98,14,1"))

    def test_unparseable_number_is_none(self) -> None:
        """
        Confirms a map view string with non-numeric parts parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_map_view("a,b,c"))

    def test_out_of_range_coordinate_is_none(self) -> None:
        """
        Confirms a map view with a latitude outside the valid range parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_map_view("200,-73.98,14"))

    def test_out_of_range_zoom_is_none(self) -> None:
        """
        Confirms a map view with a zoom level below 0 or above the maximum parses to None

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(map_nearby.parse_map_view("40.75,-73.98,-1"))
        self.assertIsNone(map_nearby.parse_map_view("40.75,-73.98,25"))



# ========================================================================
#   Matching Within a Box
# ========================================================================

class NearMeMatchesTest(unittest.TestCase):
    """
    near_me_matches() searches a real radius around a point
    """

    CENTER = (40.751, -73.981)

    def _place(self, name: str, lat_offset_mi: float = 0, lng_offset_mi: float = 0) -> dict:
        """
        Builds a place dict offset from the test center by a number of miles

        Args:
            name (str): Name to give the place
            lat_offset_mi (float): Miles north of the center
            lng_offset_mi (float): Raw longitude offset added to the center longitude

        Returns:
            dict: A place with name, lat, and lng keys
        """

        lat = self.CENTER[0] + lat_offset_mi / map_nearby.MILES_PER_LAT_DEGREE
        return {"name": name, "lat": lat, "lng": self.CENTER[1] + lng_offset_mi}

    def test_finds_everything_within_the_starting_radius_uncapped(self) -> None:
        """
        Confirms every place inside the starting radius comes back with no headcount cap

        Args:
            None

        Returns:
            None
        """

        places = [
            self._place("Place %d" % i, lat_offset_mi=0.3)
            for i in range(15)
        ]

        result = map_nearby.near_me_matches(places, *self.CENTER)

        self.assertEqual(result["total"], 15)
        self.assertEqual(len(result["places"]), 15)

    def test_drops_whats_outside_the_radius_it_settles_on(self) -> None:
        """
        Confirms places beyond the radius the search settles on are dropped rather than falling back to everything

        Args:
            None

        Returns:
            None
        """

        close  = self._place("Close", lat_offset_mi=0.3)
        far    = self._place("Far", lat_offset_mi=8)
        result = map_nearby.near_me_matches([close, far], *self.CENTER)

        self.assertEqual([p["name"] for p in result["places"]], ["Close"])

    def test_widens_the_radius_when_nothing_is_close(self) -> None:
        """
        Confirms the search widens its radius until it reaches a place that is not close

        Args:
            None

        Returns:
            None
        """

        place = self._place("A mile and change out", lat_offset_mi=1.3)

        result = map_nearby.near_me_matches([place], *self.CENTER)

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["places"][0]["name"], "A mile and change out")

    def test_falls_back_to_closest_beyond_the_max_radius(self) -> None:
        """
        Confirms the closest places are returned when nothing sits within the maximum radius

        Args:
            None

        Returns:
            None
        """

        place = self._place("Fifteen miles out", lat_offset_mi=15)

        result = map_nearby.near_me_matches([place], *self.CENTER)

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["places"][0]["name"], "Fifteen miles out")

    def test_fallback_still_caps_at_near_me_fallback_count(self) -> None:
        """
        Confirms the fallback path still caps its results at the fallback count

        Args:
            None

        Returns:
            None
        """

        places = [
            self._place("Place %d" % i, lat_offset_mi=15 + i)
            for i in range(15)
        ]

        result = map_nearby.near_me_matches(places, *self.CENTER)

        self.assertEqual(result["total"], map_nearby.NEAR_ME_FALLBACK_COUNT)

    def test_drops_places_with_no_confirmed_location(self) -> None:
        """
        Confirms places with no confirmed coordinates are left out of the results

        Args:
            None

        Returns:
            None
        """

        placed   = self._place("Placed", lat_offset_mi=0.3)
        unplaced = {"name": "Unplaced", "lat": None, "lng": None}

        result = map_nearby.near_me_matches([placed, unplaced], *self.CENTER)

        self.assertEqual([p["name"] for p in result["places"]], ["Placed"])

    def test_keep_order_preserves_an_explicit_sort_within_the_radius(self) -> None:
        """
        Confirms keep_order leaves an incoming sort alone instead of ranking by distance

        Args:
            None

        Returns:
            None
        """

        farther = self._place("Farther but first", lat_offset_mi=0.5)
        closer  = self._place("Closer but second", lat_offset_mi=0.2)

        result = map_nearby.near_me_matches(
            [farther, closer], *self.CENTER, keep_order=True
        )

        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Farther but first", "Closer but second"],
        )
        self.assertIsNotNone(result["places"][0]["distance_mi"])

    def test_keep_order_still_falls_back_to_distance_past_the_max_radius(self) -> None:
        """
        Confirms the beyond-max-radius fallback always ranks by distance, keep_order or not

        Args:
            None

        Returns:
            None
        """

        farther = self._place("Farther but first", lat_offset_mi=20)
        closer  = self._place("Closer but second", lat_offset_mi=15)

        result = map_nearby.near_me_matches(
            [farther, closer], *self.CENTER, keep_order=True
        )

        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Closer but second", "Farther but first"],
        )


class WithinBoundsTest(unittest.TestCase):
    """
    Exercises within_bounds() keeping only what sits inside the box.
    """

    def setUp(self) -> None:
        """
        Builds a small set of places inside, outside, and without coordinates for the bounds tests

        Args:
            None

        Returns:
            None
        """

        self.places = [
            {"name": "Inside", "lat": 40.75, "lng": -73.98},
            {"name": "North of the box", "lat": 40.90, "lng": -73.98},
            {"name": "West of the box", "lat": 40.75, "lng": -74.20},
            {"name": "No confirmed location", "lat": None, "lng": None},
        ]

    def test_keeps_only_placeable_places_inside_the_box(self) -> None:
        """
        Confirms only places with coordinates inside the box are kept

        Args:
            None

        Returns:
            None
        """

        kept = map_nearby.within_bounds(self.places, 40.70, -74.02, 40.78, -73.94)
        self.assertEqual([p["name"] for p in kept], ["Inside"])


class ViewportMatchesTest(unittest.TestCase):
    """
    Exercises viewport_matches() narrowing and sorting, with no cap on the result.
    """

    def test_sorts_from_the_box_center_and_drops_whats_outside_it(self) -> None:
        """
        Confirms viewport matches sort by distance from the box center and drop places outside the box

        Args:
            None

        Returns:
            None
        """

        places = [
            {"name": "Near the center", "lat": 40.751, "lng": -73.981},
            {"name": "Near an edge", "lat": 40.77, "lng": -73.98},
            {"name": "Outside the box", "lat": 41.50, "lng": -73.98},
        ]

        result = map_nearby.viewport_matches(
            places, (40.70, -74.02, 40.80, -73.94)
        )

        self.assertEqual(result["total"], 2)
        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Near the center", "Near an edge"],
        )

    def test_returns_every_match_with_no_cap(self) -> None:
        """
        Confirms every match in the viewport comes back on one call with no paging cap

        Args:
            None

        Returns:
            None
        """

        places = [
            {"name": "Place %d" % i, "lat": 40.75, "lng": -73.98 + i * 0.001}
            for i in range(15)
        ]

        result = map_nearby.viewport_matches(
            places, (40.70, -74.02, 40.80, -73.94)
        )

        self.assertEqual(result["total"], 15)
        self.assertEqual(len(result["places"]), 15)

    def test_keep_order_preserves_an_explicit_sort_inside_the_box(self) -> None:
        """
        Confirms keep_order leaves an incoming sort alone instead of ranking by distance to the center

        Args:
            None

        Returns:
            None
        """

        places = [
            {"name": "Near an edge", "lat": 40.77, "lng": -73.98},
            {"name": "Near the center", "lat": 40.751, "lng": -73.981},
        ]

        result = map_nearby.viewport_matches(
            places, (40.70, -74.02, 40.80, -73.94), keep_order=True
        )

        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Near an edge", "Near the center"],
        )
        self.assertIsNotNone(result["places"][0]["distance_mi"])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()