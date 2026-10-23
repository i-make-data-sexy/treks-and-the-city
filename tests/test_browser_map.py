# ========================================================================
#   About This File
# ========================================================================

"""
An opt-in browser check: loads the map signed in and signed out,
opens a card, applies a filter, and fails on any console error.

Run with -m browser (see pytest.ini); skipped otherwise, since a real
server and a real headless browser cost much more than every other
test here. Builds its own server process on its own scratch database,
the same way scripts/screenshot-diff/ does, rather than the Flask test
client the rest of the suite uses, since a console error can only be
observed from an actual browser.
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

PORT = 5799



# ========================================================================
#   Browser Map Checks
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
class MapBrowserTest(unittest.TestCase):
    """
    Loads the real map in a real browser, signed in and signed out.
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

    def _walk_the_map(self, page: sync_api.Page) -> list:
        """
        Opens a card, then opens and applies one filter, watching the console throughout

        Args:
            page (sync_api.Page): A fresh page, not yet navigated anywhere

        Returns:
            list: Every console error text observed during the walk
        """

        errors: list = []

        def _on_console(message: sync_api.ConsoleMessage) -> None:
            """
            Records an error-level console message

            Args:
                message (sync_api.ConsoleMessage): The message the page logged

            Returns:
                None
            """

            if message.type == "error":
                errors.append(message.text)

        page.on("console", _on_console)
        page.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle", timeout=30000)

        pin_button = page.locator("article.place-card button[data-focus-pin]").first
        pin_button.wait_for(state="visible", timeout=10000)
        pin_button.click()
        page.wait_for_timeout(1000)

        page.locator("details[data-options-menu] > summary").click()
        dropdown = page.locator('details[data-filter-dropdown][data-side="in"]')
        dropdown.locator("summary").click()
        tag_checkbox = dropdown.locator('input[data-chip-kind="tag"]').first
        tag_checkbox.wait_for(state="visible", timeout=10000)
        tag_checkbox.check()
        page.wait_for_timeout(500)

        return errors

    def test_the_map_has_no_console_errors_signed_out(self) -> None:
        """
        Walks the signed-out map with no console error

        Args:
            None

        Returns:
            None
        """

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page   = browser.new_context().new_page()
                errors = self._walk_the_map(page)
            finally:
                browser.close()
        self.assertEqual(errors, [])

    def test_the_map_has_no_console_errors_signed_in(self) -> None:
        """
        Walks the signed-in map with no console error

        Args:
            None

        Returns:
            None
        """

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                ctx = browser.new_context()
                ctx.add_cookies([{"name": "session", "value": self.admin_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
                page        = ctx.new_page()
                errors      = self._walk_the_map(page)
                tags_status = page.goto(f"http://127.0.0.1:{PORT}/tags/").status
            finally:
                browser.close()
        self.assertEqual(errors, [])
        self.assertEqual(tags_status, 200)

    def test_signed_in_saves_pass_the_csrf_check(self) -> None:
        """
        Toggles a tag chip and saves a note in a real browser with CSRF on

        Args:
            None

        Returns:
            None
        """

        url = f"http://127.0.0.1:{PORT}/listing/fixture-brooklyn-roastery/edit"

        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                ctx = browser.new_context()
                ctx.add_cookies([{"name": "session", "value": self.admin_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.goto(url, wait_until="networkidle", timeout=30000)

                chip = page.locator("[data-tagger] .tag-row .tag-chip").first
                with page.expect_response(lambda r: "/api/tags/toggle/" in r.url) as toggle:
                    chip.click()
                toggle_status = toggle.value.status

                page.locator('[data-edit-toggle="note-editor"]').first.click()
                page.locator("form.note-form textarea").first.fill("Saved through the browser")
                with page.expect_response(lambda r: "/note" in r.url and r.request.method == "POST") as note:
                    page.locator("form.note-form button[type=submit]").first.click()
                note_status = note.value.status
            finally:
                browser.close()

        self.assertEqual(toggle_status, 200)
        self.assertNotEqual(note_status, 400)
        self.assertLess(note_status, 400)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()