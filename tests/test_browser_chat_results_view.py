# ========================================================================
#   About This File
# ========================================================================

"""
An opt-in browser check for the List/Map tabs, the Rating/Distance sort,
and the "10 more by distance" button above a chat answer's result cards.

Intercepts /api/chat/ and /api/chat/more/ so the whole flow is driven by
fixed, known data rather than a real Anthropic call or a real search --
this is a check of the client-side wiring (chat.js <-> chat-results-view.js
<-> the backend's enriched results and search_context), not of search
correctness, which tests/test_chat_more_and_map.py already covers. Run
with -m browser (see pytest.ini); skipped otherwise, for the same reason
as test_browser_map.py.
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

PORT = 5807

FIRST_RESULTS = [
    {
        "source": "saved", "place_id": 101, "slug": "far-but-top-rated",
        "name": "Far But Top Rated", "address": "1 Far St", "rating": 4.9,
        "lat": 40.80, "lng": -73.95, "distance_miles": 3.0,
        "why_matched": "4.9 rating, 3.0 mi away",
    },
    {
        "source": "saved", "place_id": 102, "slug": "close-but-lower-rated",
        "name": "Close But Lower Rated", "address": "2 Near St", "rating": 4.0,
        "lat": 40.736, "lng": -73.991, "distance_miles": 0.2,
        "why_matched": "4.0 rating, 0.2 mi away",
    },
]

MORE_RESULT = {
    "source": "saved", "place_id": 103, "slug": "loaded-after",
    "name": "Loaded After", "address": "3 Loaded Ave", "rating": 3.5,
    "lat": 40.738, "lng": -73.989, "distance_miles": 0.5,
    "why_matched": "3.5 rating, 0.5 mi away",
}

SEARCH_CONTEXT = {
    "filters": {}, "tag_slugs": None, "location": "40.7359,-73.9911",
}



# ========================================================================
#   Browser Results View Checks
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
class ChatResultsViewBrowserTest(unittest.TestCase):
    """
    Drives the List/Map tabs, the sort, and "10 more" with mocked responses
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

    def _fulfill_chat_turn(self, route: "sync_api.Route") -> None:
        """
        Answers /api/chat/ with a fixed two-result "done" event

        Args:
            route (sync_api.Route): The intercepted request/response pair

        Returns:
            None
        """

        body = "data: " + json.dumps({
            "type": "done", "summary": "Here are two places.",
            "results": FIRST_RESULTS, "tools_used": ["search_saved_places"],
            "search_context": SEARCH_CONTEXT,
        }) + "\n\n"
        route.fulfill(status=200, content_type="text/event-stream", body=body)

    def _fulfill_more(self, route: "sync_api.Route") -> None:
        """
        Answers /api/chat/more/ with one additional result

        Args:
            route (sync_api.Route): The intercepted request/response pair

        Returns:
            None
        """

        route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"results": [MORE_RESULT]}),
        )

    def test_tabs_sort_and_load_more(self) -> None:
        """
        Checks that the tabs, sort, and load-more button all work end to end

        Args:
            None

        Returns:
            None
        """

        errors: list = []

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(viewport={"width": 420, "height": 900})
                context.add_cookies([{
                    "name": "session", "value": self.admin_cookie,
                    "url": f"http://127.0.0.1:{PORT}",
                }])
                page = context.new_page()
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

                page.route("**/api/chat/", self._fulfill_chat_turn)
                page.route("**/api/chat/more/", self._fulfill_more)

                page.goto(f"http://127.0.0.1:{PORT}/chat/", wait_until="networkidle", timeout=30000)

                page.fill("#chat-input", "any museums nearby?")
                page.click("#chat-send")

                cards = page.locator(".chat-result-card")
                cards.first.wait_for(state="visible", timeout=10000)
                self.assertEqual(cards.count(), 2)

                # Default sort is Rating, highest first
                first_name = page.locator(".chat-result-card h4").first.inner_text()
                self.assertIn("Far But Top Rated", first_name)

                # Switch to Distance; the nearer place moves up
                page.locator(".chat-sort-select").select_option("distance")
                first_name = page.locator(".chat-result-card h4").first.inner_text()
                self.assertIn("Close But Lower Rated", first_name)

                # Map view renders a circle pin per result
                page.locator(".chat-view-tab", has_text="Map view").click()
                pins = page.locator(".leaflet-overlay-pane path.leaflet-interactive")
                pins.first.wait_for(timeout=10000)
                self.assertEqual(pins.count(), 2)

                # New card slots in by distance, not appended last
                page.locator(".chat-view-tab", has_text="List view").click()
                page.locator(".chat-more-button").click()
                page.locator(".chat-result-card", has_text="Loaded After").wait_for(
                    state="visible", timeout=10000
                )
                self.assertEqual(cards.count(), 3)
                self.assertIn("Loaded After", cards.nth(1).inner_text())
            finally:
                browser.close()

        self.assertEqual(errors, [])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()