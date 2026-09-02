"""
Coverage for "Update" (search this area) and "near me", the map's two
box-narrowed views.

mapview.viewport_matches() anchors to whatever box the map's own
current bounds describe; mapview.near_me_matches() below builds a box
of its own around the device instead, widening it until something's
inside, rather than anchoring to a fixed headcount of the closest
matches regardless of distance the way it used to (Annie's call,
2026-09-01). Neither one caps or pages a real box match (Annie's call,
2026-09-02) -- zooming the map, or how far near me's own search
radius reaches, is what controls how much comes back. Pure functions
over plain dicts, so no app context or database is needed to pin them
down.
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


class NearMeMatchesTest(unittest.TestCase):
    """
    near_me_matches() searching an actual radius around a point instead
    of just taking the closest handful of however far away they are.
    """

    CENTER = (40.751, -73.981)

    def _place(self, name, lat_offset_mi=0, lng_offset_mi=0):
        # A place lat_offset_mi/lng_offset_mi miles off self.CENTER,
        # using mapview's own mile-to-degree conversion so a test's
        # idea of "half a mile away" matches the function under test's.
        lat = self.CENTER[0] + lat_offset_mi / mapview.MILES_PER_LAT_DEGREE
        return {"name": name, "lat": lat, "lng": self.CENTER[1] + lng_offset_mi}

    def test_finds_everything_within_the_starting_radius_uncapped(self):
        # 15 places, all comfortably inside NEAR_ME_START_RADIUS_MI --
        # the exact scenario a fixed "closest 10" cap used to truncate
        # even though every one of them sits in the same tight cluster.
        places = [
            self._place("Place %d" % i, lat_offset_mi=0.3)
            for i in range(15)
        ]

        result = mapview.near_me_matches(places, *self.CENTER)

        self.assertEqual(result["total"], 15)
        self.assertEqual(len(result["places"]), 15)

    def test_drops_whats_outside_the_radius_it_settles_on(self):
        close = self._place("Close", lat_offset_mi=0.3)
        far = self._place("Far", lat_offset_mi=8)  # outside the 0.75mi
        # starting radius, but well inside where the search would stop
        # widening once Close is already found at the first radius --
        # confirms this doesn't fall back to "everything, sorted" once
        # a real box has a match.
        result = mapview.near_me_matches([close, far], *self.CENTER)

        self.assertEqual([p["name"] for p in result["places"]], ["Close"])

    def test_widens_the_radius_when_nothing_is_close(self):
        # Nothing inside 0.75mi; the next widening (1.5mi) reaches it.
        place = self._place("A mile and change out", lat_offset_mi=1.3)

        result = mapview.near_me_matches([place], *self.CENTER)

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["places"][0]["name"], "A mile and change out")

    def test_falls_back_to_closest_beyond_the_max_radius(self):
        # Nothing within NEAR_ME_MAX_RADIUS_MI at all -- the widening
        # loop exhausts, so this only comes back via the fallback path.
        place = self._place("Fifteen miles out", lat_offset_mi=15)

        result = mapview.near_me_matches([place], *self.CENTER)

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["places"][0]["name"], "Fifteen miles out")

    def test_fallback_still_caps_at_near_me_fallback_count(self):
        # Once there's truly nothing nearby at all, this is the one
        # path left with no real box to bound it -- still capped, same
        # as a fixed-headcount near me always was.
        places = [
            self._place("Place %d" % i, lat_offset_mi=15 + i)
            for i in range(15)
        ]

        result = mapview.near_me_matches(places, *self.CENTER)

        self.assertEqual(result["total"], mapview.NEAR_ME_FALLBACK_COUNT)

    def test_drops_places_with_no_confirmed_location(self):
        placed = self._place("Placed", lat_offset_mi=0.3)
        unplaced = {"name": "Unplaced", "lat": None, "lng": None}

        result = mapview.near_me_matches([placed, unplaced], *self.CENTER)

        self.assertEqual([p["name"] for p in result["places"]], ["Placed"])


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
