# ========================================================================
#   About This File
# ========================================================================

"""
Covers the branded 500 page for an unhandled exception.

A crash anywhere in a view would otherwise leave a visitor staring at
the bare Werkzeug traceback, since FLASK_ENV=testing (and production)
both run with DEBUG off. PROPAGATE_EXCEPTIONS is forced off here too,
since TESTING=True would otherwise make Flask re-raise instead of
calling the registered error handler, the one thing a real deployment
never does.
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config



# ========================================================================
#   Fakes
# ========================================================================

class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run
    """

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs



# ========================================================================
#   The 500 Page
# ========================================================================

class ServerErrorPageTest(unittest.TestCase):
    """
    Asserts what an unhandled exception renders, and what it never shows
    """

    def setUp(self) -> None:
        """
        Builds a test app that calls its error handler instead of re-raising

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # Let sqlite create it fresh
        self.db_path = path

        config   = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)

        self.app.config["TESTING"]              = True
        self.app.config["PROPAGATE_EXCEPTIONS"] = False

        self.client = self.app.test_client()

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

    def test_an_unhandled_exception_answers_500_with_no_crawl_and_no_canonical(self) -> None:
        """
        Confirms the branded page renders at 500, noindex, with no canonical or og:url

        Args:
            None

        Returns:
            None
        """

        @self.app.route("/_test-crash/")
        def _crash() -> None:
            raise RuntimeError("deliberately broken for the test")

        resp = self.client.get("/_test-crash/")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 500)
        self.assertIn("That one's on us.", html)
        self.assertIn("noindex", html)
        self.assertNotIn('rel="canonical"', html)
        self.assertNotIn('property="og:url"', html)

    def test_the_page_names_no_exception_text(self) -> None:
        """
        Confirms the crash's own message never reaches the response body

        Args:
            None

        Returns:
            None
        """

        @self.app.route("/_test-crash-detail/")
        def _crash() -> None:
            raise RuntimeError("a detail a visitor should never see")

        resp = self.client.get("/_test-crash-detail/")
        html = resp.get_data(as_text=True)

        self.assertNotIn("a detail a visitor should never see", html)
        self.assertNotIn("RuntimeError", html)
        self.assertNotIn("Traceback", html)

    def test_the_crash_is_logged(self) -> None:
        """
        Confirms the exception is logged rather than silently swallowed

        Args:
            None

        Returns:
            None
        """

        @self.app.route("/_test-crash-logged/")
        def _crash() -> None:
            raise RuntimeError("logged for the admin, not shown to the visitor")

        with mock.patch.object(self.app.logger, "exception") as fake_log:
            self.client.get("/_test-crash-logged/")

        fake_log.assert_called_once()

    def test_a_404_still_renders_its_own_page_and_not_the_500(self) -> None:
        """
        Confirms the broader exception handler leaves the 404 page alone

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/no-such-page-anywhere/")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("You've wandered off the trail.", resp.get_data(as_text=True))



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()