"""
Regression guard for the login gate.

2026-09-01: Manage (lists, tags, review, closures, seasonal, no pin,
import) went from wide open to behind one account. This suite pins down
the two ways that gate could quietly reopen -- a route on the tagging
blueprint added later with no opt-out, or the header nav rendering the
Manage button before the session has actually logged in -- plus the
handful of edge cases that are easy to get subtly wrong: JSON endpoints
returning a redirect instead of a 401, an open next= redirect, and the
three tagging.py routes that must stay public because they only ever
redirect into the read-only map.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import db


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run, with a
    fixed, known login so this suite never depends on the real one.
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs
    AUTH_USERNAME = "testuser"

    # A werkzeug hash of "test-password" -- see config.py's
    # _resolve_auth_password_hash for how this would normally be set.
    AUTH_PASSWORD_HASH = (
        "scrypt:32768:8:1$QQcWHb2paHer9HK9$296ecf15097e18d0d180e9c59e2e"
        "e4519b29388997aa988cd06850b9b24e60f382a67be8d74cd3616f42b289e7"
        "da38eb1af11548eb6b1288871adf129683dfa8"
    )


class AuthGateTest(unittest.TestCase):
    """
    Asserts what stays open, what gets gated, and how login/logout work.
    """

    def setUp(self):
        # A fresh temp file per test -- create_app() runs the schema
        # and default seeding against it on boot, same as a real clone.
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # let sqlite create it fresh
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            conn.execute(
                "INSERT INTO lists (name, slug, kind) "
                "VALUES ('Test List', 'test-list', 'saved_list')"
            )
            conn.commit()
            conn.close()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self):
        # Sets the session directly rather than posting the login form --
        # the form itself is covered by its own tests below.
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True

    # -- The gate itself --

    def test_manage_page_redirects_to_login_when_logged_out(self):
        resp = self.client.get("/tags/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])
        self.assertIn("next=/tags/", resp.headers["Location"])

    def test_manage_page_loads_once_logged_in(self):
        self._login()
        resp = self.client.get("/tags/")
        self.assertEqual(resp.status_code, 200)

    def test_manage_json_endpoint_returns_401_not_a_redirect(self):
        # A fetch() caller expects JSON back, not an HTML login page --
        # see tagging_bp's before_request.
        resp = self.client.post("/api/tags/toggle/", json={})
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json(), {"error": "login required"})

    def test_import_screen_requires_login(self):
        # The one Manage route outside the tagging blueprint -- carries
        # its own @login_required rather than the blueprint gate.
        resp = self.client.get("/import/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_map_and_list_redirects_stay_public(self):
        # These three tagging.py endpoints never render an edit surface
        # themselves -- they only ever redirect into the read-only map --
        # so they're the deliberate exception to the blueprint-wide gate.
        for path in ("/map/", "/lists/test-list/", "/map/list/test-list/"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertIn(resp.status_code, (301, 302))
                self.assertNotIn("/login/", resp.headers["Location"])

    # -- The header nav --

    def test_home_page_hides_manage_nav_when_logged_out(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("nav-manage", html)

    def test_home_page_shows_manage_nav_once_logged_in(self):
        self._login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("nav-manage", html)
        self.assertIn("manage-logout-btn", html)
        self.assertIn("manage-logout-icon", html)

    # -- The login form --

    def test_wrong_password_does_not_start_a_session(self):
        resp = self.client.post(
            "/login/", data={"username": "testuser", "password": "wrong"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Wrong username or password", resp.get_data(as_text=True))
        self.assertEqual(self.client.get("/tags/").status_code, 302)

    def test_correct_password_starts_a_session(self):
        resp = self.client.post(
            "/login/", data={"username": "testuser", "password": "test-password"}
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/tags/").status_code, 200)

    def test_next_only_follows_a_local_path(self):
        # A next value pointing off-site must never be honored -- see
        # blueprints/auth/routes.py's _safe_next.
        resp = self.client.post(
            "/login/",
            data={
                "username": "testuser",
                "password": "test-password",
                "next": "https://evil.example/steal",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/")

    def test_next_follows_a_local_path(self):
        resp = self.client.post(
            "/login/",
            data={
                "username": "testuser",
                "password": "test-password",
                "next": "/tags/",
            },
        )
        self.assertEqual(resp.headers["Location"], "/tags/")

    # -- Logout --

    def test_logout_ends_the_session(self):
        self._login()
        self.assertEqual(self.client.get("/tags/").status_code, 200)

        resp = self.client.post("/logout/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/tags/").status_code, 302)

    def test_logout_requires_a_post(self):
        # GET must not be a valid way to end the session -- a stray link
        # or a browser prefetch could otherwise trigger it.
        self._login()
        resp = self.client.get("/logout/")
        self.assertEqual(resp.status_code, 405)


if __name__ == "__main__":
    unittest.main()
