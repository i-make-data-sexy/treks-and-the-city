# ========================================================================
#   About This File
# ========================================================================

"""
Covers the card gallery's pagination.

mapview.paginate_places() only ever narrows the CARD list. The map's
own marker set is built from the full, unpaginated `places` list in
render_map() (blueprints/main/tagging.py), so every pin that matches
the current filters stays on the map no matter which page of cards is
showing. This file only pins down the
pagination itself; the "the map never pages" half of that promise is a
template/route wiring concern, not something a pure function over a
plain list can assert. Pure function over a plain list, so no app
context or database is needed to pin it down.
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

from services import mapview



# ========================================================================
#   Pagination
# ========================================================================

class PaginatePlacesTest(unittest.TestCase):
    """
    paginate_places() slicing, clamping, and reporting page counts.
    """

    def _places(self, count: int) -> list:
        """
        Builds a list of dummy place dicts

        Args:
            count (int): How many places to build

        Returns:
            list: Place dicts named Place 0 onward
        """

        return [{"name": "Place %d" % i} for i in range(count)]

    def test_defaults_to_the_first_page(self) -> None:
        """
        Checks that pagination defaults to the first page

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(25))

        self.assertEqual(result["page"], 1)
        self.assertEqual(len(result["places"]), mapview.CARD_PAGE_SIZE)
        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Place %d" % i for i in range(mapview.CARD_PAGE_SIZE)],
        )

    def test_second_page_picks_up_where_the_first_left_off(self) -> None:
        """
        Checks that the second page continues where the first page ends

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(25), page=2)

        self.assertEqual(result["page"], 2)
        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Place %d" % i for i in range(10, 20)],
        )

    def test_last_page_is_a_short_page(self) -> None:
        """
        Checks that the last page holds only the leftover places

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(25), page=3)

        self.assertEqual(len(result["places"]), 5)
        self.assertEqual(
            [p["name"] for p in result["places"]],
            ["Place %d" % i for i in range(20, 25)],
        )

    def test_total_pages_and_total_reflect_the_whole_set_not_one_page(self) -> None:
        """
        Checks that the total and total pages describe the whole set rather than one page

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(25), page=1)

        self.assertEqual(result["total"], 25)
        self.assertEqual(result["total_pages"], 3)

    def test_a_page_past_the_end_clamps_to_the_last_page(self) -> None:
        """
        Checks that a page number past the end clamps to the last page

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(12), page=99)

        self.assertEqual(result["page"], 2)
        self.assertEqual(len(result["places"]), 2)

    def test_a_page_below_one_clamps_to_page_one(self) -> None:
        """
        Checks that a page number below one clamps to page one

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(12), page=0)
        self.assertEqual(result["page"], 1)

        result = mapview.paginate_places(self._places(12), page=-3)
        self.assertEqual(result["page"], 1)

    def test_a_set_no_larger_than_one_page_is_a_single_page(self) -> None:
        """
        Checks that a set no larger than one page yields a single page

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(7))

        self.assertEqual(result["total_pages"], 1)
        self.assertEqual(len(result["places"]), 7)

    def test_an_empty_set_is_still_a_single_empty_page(self) -> None:
        """
        Checks that an empty set still yields one empty page

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places([])

        self.assertEqual(result["places"], [])
        self.assertEqual(result["page"], 1)
        self.assertEqual(result["total_pages"], 1)
        self.assertEqual(result["total"], 0)

    def test_exactly_one_full_page_has_no_second_page(self) -> None:
        """
        Checks that exactly one full page of places has no second page

        Args:
            None

        Returns:
            None
        """

        result = mapview.paginate_places(self._places(mapview.CARD_PAGE_SIZE))
        self.assertEqual(result["total_pages"], 1)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()