# ========================================================================
#   About This File
# ========================================================================

"""
An opt-in browser check for the Chat page's Near me Location option.

Mocks the browser's own geolocation (Playwright's context.set_geolocation),
picks Near me, and intercepts the outgoing /api/chat/ request rather than
letting it reach a real Anthropic call -- this is a check that the client
resolves a real point and sends it, not a check of the chatbot turn
itself. Run with -m browser (see pytest.ini); skipped otherwise, for the
same reason as test_browser_map.py.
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

PORT = 5801

# A point near Union Square; only real coords matter
MOCK_LATITUDE  = 40.7359
MOCK_LONGITUDE = -73.9911



# ========================================================================
#   Browser Chat Near Me Checks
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
class ChatNearMeBrowserTest(unittest.TestCase):
    """
    Picks Near me on the real Chat page with real (mocked) geolocation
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

    def _fulfill_chat_request(self, route: "sync_api.Route") -> None:
        """
        Answers the intercepted /api/chat/ call with a minimal SSE "done" event

        Args:
            route (sync_api.Route): The intercepted request/response pair

        Returns:
            None
        """

        body = "data: " + json.dumps({
            "type": "done", "summary": "", "results": [], "tools_used": [],
        }) + "\n\n"
        route.fulfill(status=200, content_type="text/event-stream", body=body)

    def test_near_me_resolves_a_real_point_and_sends_it(self) -> None:
        """
        Checks that picking Near me sends a resolved lat,lng pair to the chat endpoint

        Args:
            None

        Returns:
            None
        """

        captured: list = []
        errors:   list = []

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    permissions=["geolocation"],
                    geolocation={"latitude": MOCK_LATITUDE, "longitude": MOCK_LONGITUDE},
                )
                context.add_cookies([{
                    "name": "session", "value": self.admin_cookie,
                    "url": f"http://127.0.0.1:{PORT}",
                }])
                page = context.new_page()
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

                def _handle(route: "sync_api.Route") -> None:
                    """
                    Records the request body, then answers without reaching Anthropic

                    Args:
                        route (sync_api.Route): The intercepted request/response pair

                    Returns:
                        None
                    """

                    captured.append(json.loads(route.request.post_data or "{}"))
                    self._fulfill_chat_request(route)

                page.route("**/api/chat/", _handle)

                page.goto(f"http://127.0.0.1:{PORT}/chat/", wait_until="networkidle", timeout=30000)

                # filter-chips.js turns this into a combo box
                location_filter = page.locator("label.chat-filter:has(#chat-location)")
                location_filter.locator(".combo-trigger").click()
                location_filter.locator('button.dropdown-row[data-value="near"]').click()

                # Resolves fast against the mocked position
                page.wait_for_function(
                    "window.chatNearMeCoords && window.chatNearMeCoords() !== null",
                    timeout=10000,
                )

                page.fill("#chat-input", "any museums nearby?")
                page.click("#chat-send")
                page.wait_for_timeout(500)
            finally:
                browser.close()

        self.assertEqual(errors, [])
        self.assertTrue(captured, "the chat endpoint was never called")

        location = captured[0].get("location") or ""
        self.assertIn(",", location)

        lat_str, _, lng_str = location.partition(",")
        self.assertAlmostEqual(float(lat_str), MOCK_LATITUDE, places=3)
        self.assertAlmostEqual(float(lng_str), MOCK_LONGITUDE, places=3)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()