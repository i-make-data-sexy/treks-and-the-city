# ========================================================================
#   About This File
# ========================================================================

"""
Coverage for the location filters, which read a place's formatted
address before its coordinates.

The address is the better witness where the two disagree: Hoboken and
Brooklyn sit at nearly the same longitude with a river between them, so
a bounding box calls Hoboken New York and the address never does.

The catch is that the address only settles it one way. Google writes
Manhattan, Brooklyn, the Bronx and Staten Island as their borough, but
Queens as its neighbourhood, of which there are around a hundred. A
finite list of names can confirm a place is in the city; it cannot
establish that one is outside it, and treating an unrecognized name as
a No read Forest Park, in Woodhaven, as outside New York City. Pure
functions over plain dicts, so no app context or database is needed.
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

from services import address_geography



# ========================================================================
#   In New York City
# ========================================================================

class InNycTest(unittest.TestCase):

    def test_a_borough_named_in_the_address_is_enough(self) -> None:
        """
        Checks that a borough named in the address is enough to count as New York City

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(address_geography.in_nyc({
            "address": "123 Fake St, Brooklyn, NY 11201, USA",
            "lat": 40.6928, "lng": -73.9903,
        }))

    def test_new_jersey_is_out_on_the_address_alone(self) -> None:
        """
        Checks that a New Jersey address is outside the city even when its coordinates fall in a naive bounding box

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(address_geography.in_nyc({
            "address": "210 14th St, Hoboken, NJ 07030, USA",
            "lat": 40.7509, "lng": -74.0286,
        }))

    def test_a_queens_neighbourhood_the_list_never_heard_of_is_still_nyc(self) -> None:
        """
        Checks that a Queens neighbourhood missing from the locality list still counts as New York City

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(address_geography.in_nyc({
            "address": "P535+M5, Woodhaven, NY 11421, USA",
            "lat": 40.7041875, "lng": -73.8420625,
        }))

    def test_more_queens_neighbourhoods_off_the_list(self) -> None:
        """
        Checks that several more Queens neighbourhoods off the locality list count as New York City

        Args:
            None

        Returns:
            None
        """

        for address, lat, lng in [
            ("Myrtle Av, Freedom Dr, Richmond Hill, NY 11418, USA", 40.7023875, -73.8507008),
            ("Douglaston Pkwy, Little Neck, NY 11362, USA", 40.7626, -73.7326),
            ("69-70 Grand Ave, Maspeth, NY 11378, USA", 40.7204, -73.8934),
        ]:
            with self.subTest(address=address):
                self.assertTrue(address_geography.in_nyc(
                    {"address": address, "lat": lat, "lng": lng}
                ))

    def test_new_york_state_outside_the_city_is_still_out(self) -> None:
        """
        Checks that a New York State address outside the city is not in New York City

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(address_geography.in_nyc({
            "address": "1 Larkin Plaza, Yonkers, NY 10701, USA",
            "lat": 40.9312, "lng": -73.8988,
        }))

    def test_no_address_falls_back_to_the_outline(self) -> None:
        """
        Checks that a place with no address falls back to the city outline by coordinates

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(address_geography.in_nyc(
            {"address": None, "lat": 40.7041875, "lng": -73.8420625}
        ))

    def test_nothing_to_go_on_is_unknown_not_no(self) -> None:
        """
        Checks that a place with no address and no coordinates gives an unknown answer rather than no

        Args:
            None

        Returns:
            None
        """

        self.assertIsNone(address_geography.in_nyc(
            {"address": None, "lat": None, "lng": None}
        ))



# ========================================================================
#   In Manhattan
# ========================================================================

class InManhattanTest(unittest.TestCase):
    """
    Manhattan keeps the stricter address rule
    """

    def test_manhattan_reads_as_new_york(self) -> None:
        """
        Checks that a Manhattan address counts as Manhattan

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(address_geography.in_manhattan({
            "address": "350 5th Ave, New York, NY 10118, USA",
            "lat": 40.7484, "lng": -73.9857,
        }))

    def test_another_borough_in_the_address_is_a_no(self) -> None:
        """
        Checks that an address in another borough is not Manhattan

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(address_geography.in_manhattan({
            "address": "1 Brooklyn Way, Brooklyn, NY 11201, USA",
            "lat": 40.6928, "lng": -73.9903,
        }))



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()