# ========================================================================
#   About This File
# ========================================================================

"""
Walking directions in services/walk_directions.py: filtering out the
blind indoor turns Google's walking route sometimes cuts through, and
the avoidIndoor request flag that tries to keep the route outside in
the first place.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import walk_directions



# ========================================================================
#   Fakes
# ========================================================================

def _fake_response(routes: list) -> mock.Mock:
    """
    Builds a fake requests.post() response carrying one routes payload

    Args:
        routes (list): The "routes" array a real Routes API reply would carry

    Returns:
        mock.Mock: A response stand-in with status_code and .json()
    """

    response             = mock.Mock()
    response.status_code = 200
    response.json        = lambda: {"routes": routes}
    return response


def _step(instruction: str, meters: int | None = 0) -> dict:
    """
    Builds one raw Routes API step

    Args:
        instruction (str): The navigationInstruction text
        meters (int | None): The step's own distanceMeters

    Returns:
        dict: A step shaped like Google's reply
    """

    step = {"navigationInstruction": {"instructions": instruction}}
    if meters is not None:
        step["distanceMeters"] = meters
    return step



# ========================================================================
#   Dropping the Blind Indoor Turns
# ========================================================================

class ParseStepsTests(unittest.TestCase):
    """
    _parse_steps() against a route that cuts through a building
    """

    def setUp(self) -> None:
        """
        Builds the Macy's-to-next-stop steps that surfaced this bug

        Args:
            None

        Returns:
            None
        """

        self.steps = [
            _step("Head southeast on W 35th St toward Broadway", 200),
            _step("Turn left onto 6th Ave/Ave of the Americas", 320),
            _step("Turn right onto W 40th St", 160),
            _step("Turn left\nTake the stairs", 0),
            _step("Turn right", 0),
            _step("Turn left", 0),
            _step("Turn right", 0),
            _step("Turn left\nTake the stairs", 0),
            _step("Turn right\nDestination will be on the left", 0),
        ]

    def test_drops_the_blind_indoor_turns(self) -> None:
        """
        The six unnamed, zero-distance turns in the middle are gone

        Args:
            None

        Returns:
            None
        """

        parsed = walk_directions._parse_steps(self.steps)
        self.assertEqual(
            [step["instruction"] for step in parsed],
            [
                "Head southeast on W 35th St toward Broadway",
                "Turn left onto 6th Ave/Ave of the Americas",
                "Turn right onto W 40th St",
                "Turn right\nDestination will be on the left",
            ],
        )

    def test_strips_the_stairs_line_even_from_a_kept_step(self) -> None:
        """
        A kept step still loses an indoor-only line like "Take the stairs"

        Args:
            None

        Returns:
            None
        """

        parsed = walk_directions._parse_steps([
            _step("Head northeast on Main St toward Elm St\nTake the stairs", 50),
        ])
        self.assertEqual(parsed[0]["instruction"], "Head northeast on Main St toward Elm St")

    def test_keeps_a_real_unnamed_turn_with_enough_distance(self) -> None:
        """
        An unnamed middle turn with real distance, like a park path, survives

        Args:
            None

        Returns:
            None
        """

        steps = [
            _step("Head north on the Mall", 100),
            _step("Turn left", 200),   # Rounds to 0.1 mi, over the floor
            _step("Arrive at your destination", 50),
        ]
        parsed = walk_directions._parse_steps(steps)
        self.assertEqual(
            [step["instruction"] for step in parsed],
            ["Head north on the Mall", "Turn left", "Arrive at your destination"],
        )

    def test_keeps_the_bookend_steps_even_with_no_name_or_distance(self) -> None:
        """
        The first and last step of a leg always survive

        Args:
            None

        Returns:
            None
        """

        parsed = walk_directions._parse_steps([
            _step("Turn left", 0),
            _step("Turn right", 0),
            _step("Turn left", 0),
        ])
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["instruction"], "Turn left")
        self.assertEqual(parsed[1]["instruction"], "Turn left")

    def test_a_step_with_no_instruction_is_skipped(self) -> None:
        """
        A step Google sent with no navigationInstruction at all is dropped

        Args:
            None

        Returns:
            None
        """

        parsed = walk_directions._parse_steps([
            {"distanceMeters": 50},
            _step("Head east on Main St", 50),
        ])
        self.assertEqual(len(parsed), 1)

    def test_an_empty_leg_parses_to_an_empty_list(self) -> None:
        """
        No steps in, no steps out, no crash

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(walk_directions._parse_steps([]), [])
        self.assertEqual(walk_directions._parse_steps(None), [])


class IsUsefulStepTests(unittest.TestCase):
    """
    _is_useful_step(), the rule the filtering above runs on
    """

    def test_named_street_is_always_useful(self) -> None:
        """
        A step naming the street it turns onto is kept

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(walk_directions._is_useful_step("Turn right onto 5th Ave", 0, False))

    def test_toward_phrase_is_always_useful(self) -> None:
        """
        A step saying where it's heading is kept

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(walk_directions._is_useful_step("Head east toward the park", 0, False))

    def test_destination_note_is_always_useful(self) -> None:
        """
        An arrival note is kept

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(walk_directions._is_useful_step("Destination will be on the right", 0, False))

    def test_bare_turn_with_no_distance_is_not_useful(self) -> None:
        """
        A bare middle turn with no distance at all is dropped

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(walk_directions._is_useful_step("Turn left", 0, False))

    def test_bare_turn_below_the_distance_floor_is_not_useful(self) -> None:
        """
        A bare middle turn under the distance floor is dropped

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(walk_directions._is_useful_step("Turn left", 0.03, False))

    def test_bare_turn_at_the_distance_floor_is_useful(self) -> None:
        """
        A bare middle turn at or over the distance floor is kept

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(walk_directions._is_useful_step("Turn left", 0.05, False))

    def test_bare_turn_is_useful_at_a_leg_s_edge(self) -> None:
        """
        A bare turn at the first or last step of a leg is kept regardless

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(walk_directions._is_useful_step("Turn left", 0, True))

    def test_empty_instruction_is_never_useful(self) -> None:
        """
        An empty instruction is dropped even at a leg's edge

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(walk_directions._is_useful_step("", 1.0, True))



# ========================================================================
#   Asking Google to Stay Outside in the First Place
# ========================================================================

class AvoidIndoorRequestTests(unittest.TestCase):
    """
    walking_route()'s request body, the first line of defense before the filtering above
    """

    def test_the_request_body_sets_avoid_indoor(self) -> None:
        """
        The POST body carries routeModifiers.avoidIndoor: true

        Args:
            None

        Returns:
            None
        """

        stops = [
            {"lat": 40.1, "lng": -74.1},
            {"lat": 40.2, "lng": -74.2},
        ]

        with mock.patch.object(walk_directions.requests, "post") as post:
            post.return_value = _fake_response([{
                "distanceMeters": 500,
                "duration":       "300s",
                "polyline":       {"encodedPolyline": ""},
                "legs":           [],
            }])
            walk_directions.walking_route("fake-key", stops, cache_key="avoid-indoor-test")

        self.assertTrue(post.called)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["routeModifiers"], {"avoidIndoor": True})



if __name__ == "__main__":
    unittest.main()