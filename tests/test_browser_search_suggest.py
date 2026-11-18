# ========================================================================
#   About This File
# ========================================================================

"""
An opt-in browser check for the search box's "did you mean" bar: a
misspelled search offers the correction, Yes reruns the search, and
No removes the bar in place.

Run with -m browser (see pytest.ini); skipped otherwise. Follows
tests/test_browser_map.py's pattern of a real server subprocess and a
scratch database, since No's removal happens entirely in the browser
and a Flask test client never runs that JavaScript.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

# Third party
import pytest



# ========================================================================
#   Global Variables
# ========================================================================

sync_api  = pytest.importorskip("playwright.sync_api")

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests" / "fixtures"))

from seed import build_fixture_database  # noqa: E402

PORT = 5798



# ========================================================================
#   Browser Did You Mean Checks
# ========================================================================

def _wait_until_up(port: int, seconds: int = 30) -> None:
    """
    Blocks until the server answers on the given port, or raises

    Args:
        port (int): The port to poll
        seconds (int): How long to wait before giving up

    Returns:
        None
    """

    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"Server never came up on port {port}")


@pytest.mark.browser
class DidYouMeanBrowserTest(unittest.TestCase):
    """
    Loads a misspelled search in a real browser and works the bar.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Builds a scratch database and boots a real server on it for the whole class

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        cls.db_path = path
        build_fixture_database(path)

        env = {
            "PATH":                    os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH":              str(REPO_ROOT),
            "FLASK_ENV":               "testing",
            "SECRET_KEY":              "browser-test-throwaway-secret",
            "DATABASE_PATH":           path,
            "CHAT_DB_PATH":            "",
            "ANTHROPIC_API_KEY":       "fake",
            "GOOGLE_MAPS_API_KEY":     "fake",
            "GOOGLE_CLIENT_ID":        "",
            "GOOGLE_CLIENT_SECRET":    "",
        }
        cls.server = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "scripts" / "screenshot-diff" / "serve.py"), str(PORT)],
            cwd=str(REPO_ROOT), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        _wait_until_up(PORT)

    @classmethod
    def tearDownClass(cls) -> None:
        """
        Stops the server and removes the scratch database

        Args:
            None

        Returns:
            None
        """

        cls.server.terminate()
        cls.server.wait(timeout=10)
        if os.path.exists(cls.db_path):
            os.remove(cls.db_path)

    def _open_misspelled_search(self, page: "sync_api.Page") -> "sync_api.Locator":
        """
        Navigates to a typo of a real fixture place and waits for the bar

        Args:
            page (sync_api.Page): A fresh page, not yet navigated anywhere

        Returns:
            sync_api.Locator: The visible "did you mean" bar
        """

        page.goto(
            f"http://127.0.0.1:{PORT}/?q=fixture+brooklin+roastery",
            wait_until="networkidle", timeout=30000,
        )
        bar = page.locator("[data-search-suggest]")
        bar.wait_for(state="visible", timeout=10000)
        return bar

    def test_a_misspelled_search_offers_a_correction_with_yes_and_no(self) -> None:
        """
        A typo of a real place's name shows the bar with both buttons
        """

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_context().new_page()
                bar  = self._open_misspelled_search(page)

                self.assertIn("Fixture Brooklyn Roastery", bar.inner_text())
                self.assertTrue(bar.locator("[data-search-suggest-no]").is_visible())
                self.assertTrue(bar.locator("a.action.primary").is_visible())
            finally:
                browser.close()

    def test_saying_no_removes_the_bar_without_reloading(self) -> None:
        """
        Clicking No removes the bar in place, with no new page load
        """

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_context().new_page()
                bar  = self._open_misspelled_search(page)

                page.locator("[data-search-suggest-no]").click()
                bar.wait_for(state="detached", timeout=5000)
            finally:
                browser.close()

    def test_saying_yes_shows_the_corrected_place(self) -> None:
        """
        Clicking Yes reruns the search and the real place appears
        """

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_context().new_page()
                bar  = self._open_misspelled_search(page)

                with page.expect_navigation(wait_until="networkidle", timeout=10000):
                    bar.locator("a.action.primary").click()

                card = page.locator("article.place-card", has_text="Fixture Brooklyn Roastery")
                self.assertTrue(card.first.is_visible())
            finally:
                browser.close()



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()