# ========================================================================
#   About This File
# ========================================================================

"""
Tests for the filters only signed-in accounts see.

Visited, Never visited, and Missing Google info are for the signed-in
accounts (the admin and chat roles) only. A signed-out visitor gets no
switch for any of the three, and render_map() ignores the three query
parameters for them, so a shared link can't narrow their map by a
filter they can't see or turn off.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest
from unittest import mock



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_keyword_search import _app

SWITCH_LABELS = ("Visited</span>", "Never visited</span>", "Missing Google info</span>")



# ========================================================================
#   Signed-In Filters
# ========================================================================

class SignedInFiltersTest(unittest.TestCase):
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

    def _sign_in(self, role: str) -> None:
        """
        Puts a role in the session, the way a Google sign-in would

        Args:
            role (str): admin or chat

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"] = role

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

    def test_signed_out_visitors_get_none_of_the_three_switches(self) -> None:
        """
        A signed-out page has none of the three signed-in switches

        Args:
            None

        Returns:
            None
        """

        html = self._html("tag=eat")

        for label in SWITCH_LABELS:
            self.assertNotIn(label, html)
        self.assertIn("Includes media link</span>", html)

    def _filter_flags(self, query_string: str) -> dict:
        """
        Captures the three flags render_map hands to filtered_places

        Args:
            query_string (str): Everything after the "?"

        Returns:
            dict: visited_only, unvisited_only, and missing_google_info
        """

        from services import mapview

        seen = {}
        real = mapview.filtered_places

        def spy(*args: object, **kwargs: object) -> list:
            """
            Records the three flags from the main query, then runs it

            Args:
                *args: Passed through
                **kwargs: Passed through

            Returns:
                list: Whatever the real filtered_places returns
            """

            if "visited_only" in kwargs:
                for key in ("visited_only", "unvisited_only", "missing_google_info"):
                    seen[key] = kwargs.get(key)
            return real(*args, **kwargs)

        with mock.patch.object(mapview, "filtered_places", spy):
            self._html(query_string)

        return seen

    def test_signed_out_visitors_ignore_the_three_parameters(self) -> None:
        """
        Checks that the three parameters apply no filter when signed out

        Args:
            None

        Returns:
            None
        """

        flags = self._filter_flags("visited=1&unvisited=1&missing_info=1")

        self.assertEqual(
            flags,
            {"visited_only": False, "unvisited_only": False,
             "missing_google_info": False},
        )

    def test_signed_in_sessions_apply_the_three_parameters(self) -> None:
        """
        Checks that a signed-in session's parameters still reach the query

        Args:
            None

        Returns:
            None
        """

        self._sign_in("chat")
        flags = self._filter_flags("visited=1&unvisited=1&missing_info=1")

        self.assertEqual(
            flags,
            {"visited_only": True, "unvisited_only": True,
             "missing_google_info": True},
        )

    def test_both_roles_see_the_three_switches(self) -> None:
        """
        Checks that admin and chat sessions both get all three switches

        Args:
            None

        Returns:
            None
        """

        for role in ("admin", "chat"):
            with self.subTest(role=role):
                self._sign_in(role)
                html = self._html("tag=eat")

                for label in SWITCH_LABELS:
                    self.assertIn(label, html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()