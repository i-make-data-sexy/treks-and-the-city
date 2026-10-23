# ========================================================================
#   About This File
# ========================================================================

"""
Tests for the options menu beside the search button.

The search switches (Aa, ab, .*), the Near me pin, and the Include and
Exclude filters live behind one sliders button. The page renders the
menu's starting state server-side: which filter side shows, whether the
menu comes back open after a tick, the dot that marks a search switch as
on, and whether Use my location is on.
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

from tests.test_keyword_search import _app



# ========================================================================
#   Options Menu
# ========================================================================

class OptionsMenuTest(unittest.TestCase):
    """Renders the search screen against a throwaway, empty database."""

    def setUp(self) -> None:
        """
        Creates a temporary database and a test client before each test

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path
        self.client  = _app(path).test_client()

    def tearDown(self) -> None:
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _html(self, query_string: str) -> str:
        """
        Fetches the search screen and returns its HTML

        Args:
            query_string (str): Everything after the "?"

        Returns:
            str: The rendered page
        """

        resp = self.client.get("/?" + query_string)
        self.assertEqual(resp.status_code, 200)
        return resp.get_data(as_text=True)

    def test_the_old_in_field_switches_and_pin_button_are_gone(self) -> None:
        """
        Checks that the switches and Near me live only in the options menu

        Args:
            None

        Returns:
            None
        """

        html = self._html("all=1")

        self.assertIn("data-options-menu", html)
        self.assertNotIn("search-modes", html)
        self.assertNotIn("data-near-me-btn", html)
        self.assertEqual(html.count('name="case"'), 1)

    def test_include_shows_by_default(self) -> None:
        """
        Checks that a fresh page shows the Include dropdown and hides Exclude

        Args:
            None

        Returns:
            None
        """

        html = self._html("all=1")

        self.assertRegex(html, r'data-side="in"\s+\n?\s*>')
        self.assertRegex(html, r'data-side="out"\s+hidden')
        self.assertNotRegex(html, r'<details class="options-menu"[^>]*\bopen\b')

    def test_a_tick_on_the_exclude_side_reopens_there(self) -> None:
        """
        Checks that ?open=out reopens the menu on the Exclude side

        Args:
            None

        Returns:
            None
        """

        html = self._html("all=1&open=out")

        self.assertRegex(html, r'data-side="in"\s+hidden')
        self.assertRegex(html, r'<details class="options-menu"[^>]*\bopen\b')
        self.assertIn('data-filter-side="out" aria-pressed="true"', html)

    def test_a_search_switch_reopens_the_menu_and_shows_the_dot(self) -> None:
        """
        Checks that ?open=opts reopens the menu and a switch that is on earns the dot

        Args:
            None

        Returns:
            None
        """

        html = self._html("q=tech&case=1&open=opts")

        self.assertRegex(html, r'<details class="options-menu"[^>]*\bopen\b')
        self.assertIn('class="options-dot"', html)

        self.assertNotIn('class="options-dot"', self._html("q=tech"))

    def test_use_my_location_reflects_near_me(self) -> None:
        """
        Checks that the location switch is on exactly when Near me is applied

        Args:
            None

        Returns:
            None
        """

        on  = self._html("near=40.741100,-73.989700")
        off = self._html("all=1")

        self.assertRegex(on, r"data-near-me-toggle\s+checked")
        self.assertNotRegex(off, r"data-near-me-toggle\s+checked")

    def test_a_cold_open_excludes_nothing(self) -> None:
        """
        Checks that a cold open leaves Outside NYC unchecked under Exclude

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('value="outside-nyc"', html)
        self.assertNotRegex(html, r'value="outside-nyc"[^>]*checked')

    def test_advanced_is_off_and_its_switches_hidden_by_default(self) -> None:
        """
        Checks that a plain search renders Advanced off with its switches hidden

        Args:
            None

        Returns:
            None
        """

        html = self._html("q=tech")

        self.assertNotRegex(html, r"data-advanced-toggle\s+checked")
        self.assertRegex(html, r"data-advanced-modes\s+hidden")

    def test_advanced_comes_up_on_when_a_switch_is_applied(self) -> None:
        """
        Checks that an applied switch keeps Advanced on and its switches showing

        Args:
            None

        Returns:
            None
        """

        html = self._html("q=tech&word=1")

        self.assertRegex(html, r"data-advanced-toggle\s+checked")
        self.assertNotRegex(html, r"data-advanced-modes\s+hidden")

    def test_both_panels_carry_tab_counts_and_an_active_area(self) -> None:
        """
        Checks that every filter tab has a count pill and each panel an Active area

        Args:
            None

        Returns:
            None
        """

        html = self._html("all=1")

        # Four tabs on each of two panels = eight pills
        self.assertEqual(html.count("data-tab-count"), 8)
        self.assertEqual(html.count("data-active-area"), 2)
        self.assertEqual(html.count('data-active-group="other"'), 2)

    def test_cost_moves_as_one_block(self) -> None:
        """
        Checks that each panel wraps Cost's heading and slider together

        Args:
            None

        Returns:
            None
        """

        html = self._html("all=1")

        self.assertEqual(html.count("data-cost-unit"), 2)
        self.assertRegex(
            html, r"data-cost-unit>\s*<p class=\"dropdown-group\"[^>]*>Cost</p>"
        )



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()