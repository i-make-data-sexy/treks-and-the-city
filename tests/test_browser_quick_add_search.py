# ========================================================================
#   About This File
# ========================================================================

"""
An opt-in browser check for Quick Add's search by name. Intercepts the
search endpoint with fixed matches, then checks that each match is a
clickable card with no checkbox, that a library match links to its edit
page, and that clicking a new place posts it as a pick. Run with
-m browser (see pytest.ini); skipped otherwise.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs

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

PORT = 5809

MINE_ID = "ChIJmine000000000000000"
NEW_ID  = "ChIJnew00000000000000000"

CANDIDATES = [
    {
        "place_id": MINE_ID, "name": "The Garret", "address": "296 Bleecker St",
        "type_label": "Bar", "rating": 4.2, "rating_count": 857, "closed": None,
        "in_library": {"slug": "the-garret", "url": "/listing/the-garret/edit"},
        "waiting":    False,
    },
    {
        "place_id": NEW_ID, "name": "The Garret East", "address": "206 Avenue A",
        "type_label": "Bar", "rating": 4.4, "rating_count": 512, "closed": None,
        "in_library": None, "waiting": False,
    },
]



# ========================================================================
#   Helpers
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



# ========================================================================
#   Browser Search Checks
# ========================================================================

@pytest.mark.browser
class QuickAddSearchBrowserTest(unittest.TestCase):
    """
    Drives the name search with fixed matches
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

        from app import create_app
        cls.app            = create_app()
        cls.app.secret_key = env["SECRET_KEY"]
        with cls.app.test_request_context():
            from flask import session
            session["role"]  = "admin"
            serializer       = cls.app.session_interface.get_signing_serializer(cls.app)
            cls.admin_cookie = serializer.dumps(dict(session))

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

    def _fulfill_search(self, route: "sync_api.Route") -> None:
        """
        Answers the name search with the fixed matches

        Args:
            route (sync_api.Route): The intercepted request/response pair

        Returns:
            None
        """

        route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"status": "ok", "candidates": CANDIDATES}),
        )

    def test_matches_are_clickable_cards(self) -> None:
        """
        Shows matches as cards with no checkboxes, links a library match to its edit page, and posts a new one as a pick

        Args:
            None

        Returns:
            None
        """

        errors: list = []
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(viewport={"width": 900, "height": 900}, service_workers="block")
                context.add_cookies([{
                    "name": "session", "value": self.admin_cookie,
                    "url": f"http://127.0.0.1:{PORT}",
                }])
                page = context.new_page()
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.route("**/manage/quick-add/search/**", self._fulfill_search)

                page.goto(f"http://127.0.0.1:{PORT}/manage/quick-add/", wait_until="networkidle")

                # Dismisses the daily review popup
                got_it = page.locator("[data-daily-review-dismiss]")
                if got_it.is_visible():
                    got_it.click()

                self.assertNotIn("Paste a link above to log one", page.content())

                page.fill("[data-place-search-input]", "the garrett")
                page.press("[data-place-search-input]", "Enter")

                cards = page.locator(".place-search-hit")
                cards.first.wait_for(state="visible", timeout=10000)
                self.assertEqual(cards.count(), 2)
                self.assertEqual(page.locator(".place-search input[type=checkbox]").count(), 0)
                self.assertFalse(page.locator("[data-place-search-submit]").is_visible())

                mine = cards.nth(0)
                self.assertEqual(mine.evaluate("el => el.tagName"), "A")
                self.assertEqual(mine.get_attribute("href"), "/listing/the-garret/edit")

                with page.expect_request(
                    lambda r: r.method == "POST" and r.url.endswith("/manage/quick-add/")
                ) as posted:
                    cards.nth(1).click()

                form = parse_qs(posted.value.post_data)
                self.assertEqual(form.get("pick"), [NEW_ID])
            finally:
                browser.close()

        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()