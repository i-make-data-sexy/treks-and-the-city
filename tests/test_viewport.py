"""
Coverage for the "Update" (search this area) narrowing.

mapview.viewport_matches() is the map-side twin of nearest_matches():
instead of anchoring to the device's own location it anchors to
whatever box the map's own current bounds describe, and unlike
nearest_matches() it also drops anything the box doesn't cover.
Neither one caps or pages the result any more (Annie's call,
2026-09-02) -- zooming the map is what controls how much comes back.
Pure functions over plain dicts, so no app context or database is
needed to pin them down.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import mapview


class ParseViewportTest(unittest.TestCase):
    """
    parse_viewport() reading the "south,west,north,east" query value.
    """

    def test_parses_a_real_box(self):
        self.assertEqual(
            mapview.parse_viewport("40.70,-74.02,40.78,-73.94"),
            (40.70, -74.02, 40.78, -73.94),
        )

    def test_missing_value_is_none(self):
        self.assertIsNone(mapview.parse_viewport(None))
        self.assertIsNone(mapview.parse_viewport(""))

    def test_wrong_number_of_parts_is_none(self):
        self.assertIsNone(mapview.parse_viewport("40.70,-74.02,40.78"))

    def test_unparseable_number_is_none(self):
        self.assertIsNone(mapview.parse_viewport("a,b,c,d"))

    def test_out_of_range_coordinate_is_none(self):
        self.assertIsNone(mapview.parse_viewport("200,-74.02,40.78,-73.94"))

    def test_upside_down_box_is_none(self):
        # south above north can't happen from a real Leaflet
        # getBounds() call, but a hand-edited URL could send one --
        # treated as absent rather than fed to within_bounds(), which
        # would otherwise silently match nothing and read as a bug.
        self.assertIsNone(mapview.parse_viewport("40.78,-74.02,40.70,-73.94"))


class ParseMapViewTest(unittest.TestCase):
    """
    parse_map_view() reading the "view" query value -- the exact camera
    Update was tapped from, distinct from parse_viewport()'s box.
    """

    def test_parses_a_real_camera(self):
        self.assertEqual(
            mapview.parse_map_view("40.751000,-73.981000,14"),
            (40.751, -73.981, 14),
        )

    def test_rounds_a_fractional_zoom(self):
        # Leaflet's own zoomSnap keeps zoom on whole numbers by
        # default, but a hand-edited URL or a future zoomSnap change
        # shouldn't crash the parse -- it should just land on the
        # nearest whole level.
        self.assertEqual(
            mapview.parse_map_view("40.75,-73.98,14.6"),
            (40.75, -73.98, 15),
        )

    def test_missing_value_is_none(self):
        self.assertIsNone(mapview.parse_map_view(None))
        self.assertIsNone(mapview.parse_map_view(""))

    def test_wrong_number_of_parts_is_none(self):
        self.assertIsNone(mapview.parse_map_view("40.75,-73.98"))
        self.assertIsNone(mapview.parse_map_view("40.75,-73.98,14,1"))

    def test_unparseable_number_is_none(self):
        self.assertIsNone(mapview.parse_map_view("a,b,c"))

    def test_out_of_range_coordinate_is_none(self):
        self.assertIsNone(mapview.parse_map_view("200,-73.98,14"))

    def test_out_of_range_zoom_is_none(self):
        self.assertIsNone(mapview.parse_map_view("40.75,-73.98,-1"))
        self.assertIsNone(mapview.parse_map_view("40.75,-73.98,25"))


class WithinBoundsTest(unittest.TestCase):
    """
    within_bounds() keeping only what sits inside the box.
    """

    def setUp(self):
        self.places = [
            {"name": "Inside", "lat": 40.75, "lng": -73.98},
            {"name": "North of the box", "lat": 40.90, "lng": -73.98},
            {"name": "West of the box", "lat": 40.75, "lng": -74.20},
            {"name": "No confirmed location", "lat": None, "lng": None},
        ]

    def test_keeps_only_placeable_places_inside_the_box(self):
        kept = mapview.within_bounds(self.places, 40.70, -74.02, 40.78, -73.94)
        self.assertEqual([p["name"] for p in kept], ["Inside"])


class ViewportMatchesTest(unittest.TestCase):
    """
    viewport_matches() narrowing and sorting, with no cap on the result.
    """

    def test_sorts_from_the_box_center_and_drops_whats_outside_it(self):
        # A tight box around (40.75, -73.98) -- its own center. "Near
        # the center" sits closer than "still inside, but toward an
        # edge"; "outside the box" is dropped entirely, the one thing
        # nearest_matches() alone would never do.
        places = [
            {"name": "Near the center", "lat": 40.751, "lng": -73.981},
            {"name": "Near an edge", "lat": 40.77, "lng": -73.98},
            {"name": "Outside the box", "lat": 41.50, "lng": -73.98},
        ]

        result = mapview.viewport_matches(
            places, (40.70, -74.02, 40.80, -73.94)
        )

        self.assertEqual(result["total"], 2)
        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Near the center", "Near an edge"],
        )

    def test_returns_every_match_with_no_cap(self):
        # Used to page at 10 a time; now the whole set comes back on
        # the one call, whatever its size.
        places = [
            {"name": "Place %d" % i, "lat": 40.75, "lng": -73.98 + i * 0.001}
            for i in range(15)
        ]

        result = mapview.viewport_matches(
            places, (40.70, -74.02, 40.80, -73.94)
        )

        self.assertEqual(result["total"], 15)
        self.assertEqual(len(result["places"]), 15)


if __name__ == "__main__":
    unittest.main()
