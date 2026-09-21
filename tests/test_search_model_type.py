"""
Guards the place type the language model hands back from the search box.

2026-09-19: searching "subway" found nothing for a listing about the
Subway Map artwork embedded in a SoHo sidewalk, though the listing was
in the search index and matched the word exactly. The model read
"subway" as the sandwich chain and returned place_type "restaurant",
and a place type is a hard filter, so the listing (not a restaurant) was
filtered out. The type now only stands when the search names one.

The model is stubbed, so nothing here calls the live Anthropic API.
"""

import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import search


def _parse_as_model(query, reply):
    """
    Runs the model-backed query parse with the Anthropic client stubbed to return a fixed reply

    Args:
        query (str): The search box text
        reply (dict): The JSON the fake model answers with

    Returns:
        dict: The filters parse_query settles on
    """
    block = types.SimpleNamespace(type="text", text=json.dumps(reply))
    response = types.SimpleNamespace(content=[block])
    client = mock.Mock()
    client.messages.create.return_value = response
    fake = types.SimpleNamespace(Anthropic=lambda api_key: client)

    with mock.patch.dict(sys.modules, {"anthropic": fake}):
        return search.parse_query(query, anthropic_key="test-key")


class ModelPlaceTypeTest(unittest.TestCase):
    def test_a_bare_business_name_does_not_become_a_type(self) -> None:
        """
        Confirms a bare business name in the query does not end up as a place type even when the model guesses one

        Args:
            None

        Returns:
            None
        """
        parsed = _parse_as_model("subway", {
            "text": "subway", "place_type": "restaurant", "price_max": None,
            "vibes": [], "dish": None,
        })

        self.assertIsNone(parsed["place_type"])
        self.assertEqual(parsed["text"], "subway")

    def test_a_type_word_in_the_query_keeps_the_type(self) -> None:
        """
        Confirms a place type the query actually names is kept

        Args:
            None

        Returns:
            None
        """
        parsed = _parse_as_model("museums", {
            "text": "", "place_type": "museum", "price_max": None,
            "vibes": [], "dish": None,
        })

        self.assertEqual(parsed["place_type"], "museum")

    def test_a_named_dish_keeps_the_restaurant_type(self) -> None:
        """
        Confirms a query naming a dish keeps the restaurant type from the model

        Args:
            None

        Returns:
            None
        """
        parsed = _parse_as_model("bone marrow", {
            "text": "bone marrow", "place_type": "restaurant",
            "price_max": None, "vibes": [], "dish": "bone marrow",
        })

        self.assertEqual(parsed["place_type"], "restaurant")

    def test_no_type_from_the_model_stays_none(self) -> None:
        """
        Confirms the place type stays None when the model returns none

        Args:
            None

        Returns:
            None
        """
        parsed = _parse_as_model("lingonberry", {
            "text": "lingonberry", "place_type": None, "price_max": None,
            "vibes": [], "dish": None,
        })

        self.assertIsNone(parsed["place_type"])


if __name__ == "__main__":
    unittest.main()
