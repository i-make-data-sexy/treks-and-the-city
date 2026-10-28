# ========================================================================
#   About This File
# ========================================================================

"""
Tests for the options menu's Sort switch: Alphabetical/Date added/Rating
paired with Asc/Desc.

The map screen sorts by sort_by ("name", "date", or "rating") and
sort_dir ("asc" or "desc") query params, exposed as a collapsible
By/Order pair behind a Sort switch that defaults off. Off means the
plain A-to-Z default; sort_by with no matching sort_dir (or vice versa)
falls back to that same default rather than guessing. "date" orders
by created_at, the closest thing to a save date this data has (see
services/db.py; there is no saved_at from Google Takeout to lean on
instead), and "rating" orders by Google's own rating, with unrated
places always sorted last regardless of direction.

The three test places are built so every sort key produces a genuinely
different order from every other one (name order, date order, and
rating order are three different permutations), so a test that passes
could only be exercising the mechanism it claims to.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import re
import sys
import tempfile
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import db, map_nearby, mapview



# ========================================================================
#   Sort Options
# ========================================================================

class TestingConfig(Config):
    """Config for an isolated, throwaway database per test run."""

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs


class SortOptionsTest(unittest.TestCase):
    """
    Every sort option against three places whose orders all disagree
    """

    def setUp(self) -> None:
        """
        Builds a throwaway app with three lists and three mismatched places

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
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)

            list_ids = [
                conn.execute(
                    "INSERT INTO lists (name, kind) VALUES (?, 'saved_list')",
                    (name,),
                ).lastrowid
                for name in ("List 1", "List 2", "List 3")
            ]

            seeds = {
                "Apple": {
                    "slug": "apple", "created_at": "2026-09-01 00:00:00",
                    "lists": list_ids[:2], "rating": 4.2,
                },
                "Banana": {
                    "slug": "banana", "created_at": "2026-01-01 00:00:00",
                    "lists": list_ids[:3], "rating": 3.5,
                },
                "Cherry": {
                    "slug": "cherry", "created_at": "2026-06-01 00:00:00",
                    "lists": list_ids[:1], "rating": 4.8,
                },
            }

            for name, seed in seeds.items():
                place_id = conn.execute(
                    """
                    INSERT INTO places
                        (name, lat, lng, excluded, review_status, slug, created_at, rating)
                    VALUES (?, 40.73, -73.99, 0, 'accepted', ?, ?, ?)
                    """,
                    (name, seed["slug"], seed["created_at"], seed["rating"]),
                ).lastrowid

                for list_id in seed["lists"]:
                    conn.execute(
                        "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                        (place_id, list_id),
                    )

            conn.commit()
            conn.close()

    def tearDown(self) -> None:
        """
        Deletes the throwaway database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _card_order(self, query_string: str = "") -> list:
        """
        Reads the place names off the map screen in card order

        Args:
            query_string (str): Appended to "/", e.g. "?sort-by=date&sort-dir=desc"

        Returns:
            list: Place names in card order
        """

        response = self.client.get("/" + query_string)
        html     = response.get_data(as_text=True)
        return re.findall(r'data-place-name="([^"]*)"', html)


    # ===============================
    #   Route-level Ordering
    # ===============================

    def test_default_order_is_alphabetical(self) -> None:
        """
        Checks that a plain visit, with no sort params at all, is A to Z

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._card_order(), ["Apple", "Banana", "Cherry"])

    def test_sort_name_asc(self) -> None:
        """
        Checks By=Alphabetical, Order=Asc, same order as the default

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=name&sort-dir=asc"),
            ["Apple", "Banana", "Cherry"],
        )

    def test_sort_name_desc(self) -> None:
        """
        Checks By=Alphabetical, Order=Desc flips the default to Z to A

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=name&sort-dir=desc"),
            ["Cherry", "Banana", "Apple"],
        )

    def test_sort_date_desc_is_newest_first(self) -> None:
        """
        Checks By=Date added, Order=Desc puts the newest created_at first

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=date&sort-dir=desc"),
            ["Apple", "Cherry", "Banana"],
        )

    def test_sort_date_asc_is_oldest_first(self) -> None:
        """
        Checks By=Date added, Order=Asc puts the oldest created_at first

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=date&sort-dir=asc"),
            ["Banana", "Cherry", "Apple"],
        )

    def test_sort_rating_desc_is_highest_first(self) -> None:
        """
        Checks By=Rating, Order=Desc puts the highest-rated place first

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=rating&sort-dir=desc"),
            ["Cherry", "Apple", "Banana"],
        )

    def test_sort_rating_asc_is_lowest_first(self) -> None:
        """
        Checks By=Rating, Order=Asc puts the lowest-rated place first

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=rating&sort-dir=asc"),
            ["Banana", "Apple", "Cherry"],
        )

    def test_sort_rating_unrated_places_sort_last_in_either_direction(self) -> None:
        """
        An unrated place never jumps the queue just because direction flipped

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn     = db.connect_standalone(self.db_path)
            place_id = conn.execute(
                """
                INSERT INTO places
                    (name, lat, lng, excluded, review_status, slug, created_at, rating)
                VALUES ('Date', 40.73, -73.99, 0, 'accepted', 'date-fruit',
                        '2026-03-01 00:00:00', NULL)
                """
            ).lastrowid
            list_id = conn.execute("SELECT id FROM lists LIMIT 1").fetchone()[0]
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            conn.commit()
            conn.close()

        self.assertEqual(
            self._card_order("?sort-by=rating&sort-dir=desc")[-1], "Date",
        )
        self.assertEqual(
            self._card_order("?sort-by=rating&sort-dir=asc")[-1], "Date",
        )


    # ===============================
    #   Falling Back to the Default
    # ===============================

    def test_sort_by_without_sort_dir_falls_back_to_default(self) -> None:
        """
        A sort_by with no sort_dir means sort is off

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._card_order("?sort-by=date"), ["Apple", "Banana", "Cherry"])

    def test_sort_dir_without_sort_by_falls_back_to_default(self) -> None:
        """
        Checks the same, the other way around

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self._card_order("?sort-dir=desc"), ["Apple", "Banana", "Cherry"])

    def test_unrecognized_sort_by_falls_back_to_default(self) -> None:
        """
        A nonsense sort_by means no sort, not an error

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self._card_order("?sort-by=bogus&sort-dir=desc"),
            ["Apple", "Banana", "Cherry"],
        )


    # ===============================
    #   The Switch and Selects
    # ===============================

    def test_switch_and_selects_reflect_the_url(self) -> None:
        """
        The Sort switch and selects reflect a valid sort in the URL

        Args:
            None

        Returns:
            None
        """

        html = self.client.get("/?sort-by=date&sort-dir=asc").get_data(as_text=True)

        enable    = re.search(r"<input[^>]*data-sort-enable[^>]*>", html).group(0)
        fields    = re.search(r'<div class="sort-fields"[^>]*>', html).group(0)
        by_select = re.search(
            r'<select id="sort-by-select".*?</select>', html, re.DOTALL
        ).group(0)
        dir_select = re.search(
            r'<select id="sort-dir-select".*?</select>', html, re.DOTALL
        ).group(0)

        self.assertIn("checked", enable)
        self.assertNotIn("hidden", fields)
        self.assertNotIn("disabled", by_select)
        self.assertNotIn("disabled", dir_select)
        self.assertIn('value="date" selected', by_select)
        self.assertIn('value="asc" selected', dir_select)

    def test_switch_and_selects_default_state_when_off(self) -> None:
        """
        A plain visit leaves the Sort switch off and its selects disabled

        Args:
            None

        Returns:
            None
        """

        html = self.client.get("/").get_data(as_text=True)

        enable    = re.search(r"<input[^>]*data-sort-enable[^>]*>", html).group(0)
        fields    = re.search(r'<div class="sort-fields"[^>]*>', html).group(0)
        by_select = re.search(
            r'<select id="sort-by-select".*?</select>', html, re.DOTALL
        ).group(0)
        dir_select = re.search(
            r'<select id="sort-dir-select".*?</select>', html, re.DOTALL
        ).group(0)

        self.assertNotIn("checked", enable)
        self.assertIn("hidden", fields)
        self.assertIn("disabled", by_select)
        self.assertIn("disabled", dir_select)
        self.assertIn('value="name" selected', by_select)
        self.assertIn('value="desc" selected', dir_select)

    def test_sort_switch_is_exempt_from_the_filter_count(self) -> None:
        """
        The Sort switch is left out of the filter-count badges

        Args:
            None

        Returns:
            None
        """

        html   = self.client.get("/?sort-by=rating&sort-dir=desc").get_data(as_text=True)
        enable = re.search(r"<input[^>]*data-sort-enable[^>]*>", html).group(0)

        self.assertIn("data-chip-no-count", enable)

    def test_chip_label_puts_direction_in_parentheses(self) -> None:
        """
        The sort chip puts the direction in parentheses

        Args:
            None

        Returns:
            None
        """

        html   = self.client.get("/?sort-by=date&sort-dir=asc").get_data(as_text=True)
        enable = re.search(r"<input[^>]*data-sort-enable[^>]*>", html).group(0)

        self.assertIn('data-chip-label="sorted by date added (asc)"', enable)


    # ===============================
    #   filtered_places() Directly
    # ===============================

    def test_filtered_places_sort_arguments_directly(self) -> None:
        """
        filtered_places() sorts correctly when called directly

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)

            def order(**kwargs: object) -> list:
                """
                Returns the filtered places' names, in the order they come back

                Args:
                    **kwargs: Passed straight through to filtered_places()

                Returns:
                    list: The place names, in result order
                """

                return [p["name"] for p in mapview.filtered_places(conn, **kwargs)]

            default        = order()
            by_rating_desc = order(sort_by="rating", sort_dir="desc")
            by_date_asc    = order(sort_by="date", sort_dir="asc")

            conn.close()

        self.assertEqual(default, ["Apple", "Banana", "Cherry"])
        self.assertEqual(by_rating_desc, ["Cherry", "Apple", "Banana"])
        self.assertEqual(by_date_asc, ["Banana", "Cherry", "Apple"])



# ========================================================================
#   Sort Options Inside "Near me"
# ========================================================================

class NearMeSortTest(unittest.TestCase):
    """
    Near me narrows to a radius; an explicit sort should still hold inside it
    """

    CENTER = (40.70, -74.00)

    def setUp(self) -> None:
        """
        Builds three places at different distances and ratings from CENTER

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
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)

            list_id = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Nearby Places', 'saved_list')"
            ).lastrowid

            seeds = {
                "Close But Low":     {"offset_mi": 0.1, "rating": 3.0},
                "Mid Distance High": {"offset_mi": 0.3, "rating": 4.9},
                "Far But Highest":   {"offset_mi": 0.5, "rating": 5.0},
            }

            for name, seed in seeds.items():
                lat      = self.CENTER[0] + seed["offset_mi"] / map_nearby.MILES_PER_LAT_DEGREE
                place_id = conn.execute(
                    """
                    INSERT INTO places
                        (name, lat, lng, excluded, review_status, slug, rating)
                    VALUES (?, ?, ?, 0, 'accepted', ?, ?)
                    """,
                    (name, lat, self.CENTER[1],
                     name.lower().replace(" ", "-"), seed["rating"]),
                ).lastrowid
                conn.execute(
                    "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                    (place_id, list_id),
                )

            conn.commit()
            conn.close()

    def tearDown(self) -> None:
        """
        Deletes the throwaway database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _card_order(self, query_string: str) -> list:
        """
        Reads the place names off the map screen in card order

        Args:
            query_string (str): Appended to "/", e.g. "?near=40.7,-74"

        Returns:
            list: Place names in card order
        """

        response = self.client.get("/" + query_string)
        html     = response.get_data(as_text=True)
        return re.findall(r'data-place-name="([^"]*)"', html)

    def test_an_explicit_sort_holds_inside_the_near_me_radius(self) -> None:
        """
        A chosen sort survives being narrowed by near me, instead of reverting to distance

        Args:
            None

        Returns:
            None
        """

        near = "%s,%s" % self.CENTER

        self.assertEqual(
            self._card_order(f"?near={near}&sort-by=rating&sort-dir=desc"),
            ["Far But Highest", "Mid Distance High", "Close But Low"],
        )

    def test_with_no_explicit_sort_near_me_still_ranks_by_distance(self) -> None:
        """
        Near me's own nearest-first order is untouched when no sort is chosen

        Args:
            None

        Returns:
            None
        """

        near = "%s,%s" % self.CENTER

        self.assertEqual(
            self._card_order(f"?near={near}"),
            ["Close But Low", "Mid Distance High", "Far But Highest"],
        )



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()