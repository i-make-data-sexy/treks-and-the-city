"""
Covers every URL rule the rest of the suite never requests directly.

Found by instrumenting werkzeug's MapAdapter.match while the full
suite ran: 30 of the app's 71 registered rules were never hit. Most
share one of three contracts, so this file asserts the contract rather
than each route's own business logic: a public page never redirects to
the login screen, an admin-only page refuses an anonymous visitor (sent
to login) and the chat role (sent to Chat, since that session is
already signed in and a second login screen would be a dead end for
it), and the two JSON admin endpoints answer 401/403 instead of
redirecting. /capture/ gets its own test locking down the contract the
security step put in place (docs/standards-cleanup/02-security.md,
decision 4a): a signed-out visit is sent to login and saves nothing.
tests/test_security.py covers that same route in more depth (the
shared fields riding along on the next= URL, a signed-in share still
saving).
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services.db import get_db


class TestingConfig(Config):
    """
    Configures an isolated, throwaway database per test run.

    ANTHROPIC_API_KEY and GOOGLE_MAPS_API_KEY are fixed to empty rather
    than left to inherit from the environment, so a route that touches
    either (the restroom AI lookup) reaches its own "not configured"
    branch instead of a real network call.
    """

    TESTING = True
    DATABASE_PATH = None  # Set per-test, before create_app() runs
    ANTHROPIC_API_KEY = ""
    GOOGLE_MAPS_API_KEY = ""
    ADMIN_EMAILS = {"admin@example.com"}
    CHAT_EMAILS = {"chat@example.com"}

    WTF_CSRF_ENABLED = False


class RouteCoverageTestBase(unittest.TestCase):
    """
    Shared setup only, with no test_* methods here, so the test classes
    below that build on this one don't also inherit a test that isn't
    theirs.
    """

    def setUp(self) -> None:
        """
        Builds a temporary database, a test client, and one list, place, and tag

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = get_db()
            self.list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
            ).lastrowid
            self.place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('My Place', 'my-place')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (self.place_id, self.list_id),
            )
            conn.commit()

    def tearDown(self) -> None:
        """
        Removes the temporary database file

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self, role: str) -> None:
        """
        Signs the test client in with the given role

        Args:
            role (str): "admin" or "chat"

        Returns:
            None
        """
        with self.client.session_transaction() as sess:
            sess["role"] = role


class PublicRouteTest(RouteCoverageTestBase):
    """
    Confirms a page nobody has to sign in for never redirects to login.
    """

    def test_api_stats_is_public(self) -> None:
        """
        Returns the homepage stats JSON to a signed-out visitor

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self.client.get("/api/stats/").status_code, 200)

    def test_manifest_is_public(self) -> None:
        """
        Serves the PWA manifest to a signed-out visitor

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self.client.get("/manifest.webmanifest").status_code, 200)

    def test_sitemap_is_public(self) -> None:
        """
        Serves the sitemap to a signed-out visitor

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self.client.get("/sitemap.xml").status_code, 200)

    def test_service_worker_is_public(self) -> None:
        """
        Serves the service worker script to a signed-out visitor

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(self.client.get("/sw.js").status_code, 200)

    def test_legacy_filter_paths_redirect_with_no_login_gate(self) -> None:
        """
        Redirects every legacy list/tag path straight to the filtered search

        The tag name in these URLs is never checked against a real tag;
        the route just carries the path segment into a query string.

        Args:
            None

        Returns:
            None
        """
        cases = {
            "/list/my-list/": "/?list=my-list",
            "/list/my-list/tag/water/": "/?list=my-list&tag=water",
            "/tag/water/": "/?tag=water",
        }
        for path, target in cases.items():
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 301)
                self.assertTrue(resp.headers["Location"].endswith(target))

    def test_legacy_map_filter_paths_redirect_with_no_login_gate(self) -> None:
        """
        Redirects every legacy map list/tag path straight to the filtered search

        Args:
            None

        Returns:
            None
        """
        cases = {
            "/map/tag/water/": "/?tag=water",
            "/map/list/my-list/tag/water/": "/?list=my-list&tag=water",
        }
        for path, target in cases.items():
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 301)
                self.assertTrue(resp.headers["Location"].endswith(target))

    def test_legacy_place_path_redirects_to_the_listing(self) -> None:
        """
        Redirects the old /place/<slug>/ path to /listing/<slug>/

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/place/my-place/")
        self.assertEqual(resp.status_code, 301)
        self.assertTrue(resp.headers["Location"].endswith("/listing/my-place/"))


class CaptureLockInTest(RouteCoverageTestBase):
    """
    Locks down /capture/'s signed-out contract after the security step.

    Pins the behavior docs/standards-cleanup/02-security.md (decision
    4a) put in place: a signed-out visit, POST or GET, with a link
    shared or not, is sent to login and never writes to the library.
    """

    def test_signed_out_post_with_a_link_is_sent_to_login_and_files_nothing(self) -> None:
        """
        Sends a signed-out share to login instead of filing it on the Inbox list

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/capture/", data={
            "url": "https://example.com/some-spot",
            "text": "Check out this place",
            "title": "Cool Spot",
        })
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

        with self.app.app_context():
            conn = get_db()
            place = conn.execute(
                "SELECT 1 FROM places WHERE name = 'Cool Spot'"
            ).fetchone()
            self.assertIsNone(place)

    def test_a_link_inside_the_shared_text_still_reaches_login_unfiled(self) -> None:
        """
        Sends a signed-out share with the link in the text field to login, unfiled

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/capture/", data={
            "text": "Check this out https://example.com/from-text",
        })
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

        with self.app.app_context():
            conn = get_db()
            place = conn.execute(
                "SELECT 1 FROM places WHERE media_url = 'https://example.com/from-text'"
            ).fetchone()
            self.assertIsNone(place)

    def test_a_bare_signed_out_visit_with_no_link_is_also_sent_to_login(self) -> None:
        """
        Sends a signed-out, payload-free visit to login and leaves the library untouched

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/capture/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

        with self.app.app_context():
            conn = get_db()
            count = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]
        self.assertEqual(count, 1)  # Only the one place seeded in setUp


class AdminOnlyPageRouteTest(RouteCoverageTestBase):
    """
    Confirms every admin-only, redirect-style route refuses an
    anonymous visitor and the chat role.
    """

    def _admin_only_page_routes(self) -> list[tuple[str, str]]:
        """
        Lists every never-exercised admin page route, as (method, path)

        Args:
            None

        Returns:
            list: (method, path) pairs, with real ids from setUp filled in
        """
        return [
            ("GET", "/closures/"),
            ("GET", "/lists/"),
            ("GET", "/lists/my-list/edit/"),
            ("GET", "/review/"),
            ("POST", "/review/consolidate-group/"),
            ("POST", "/tags/archive/"),
            ("POST", "/tags/bulk/"),
            ("POST", "/tags/new/"),
            ("POST", "/tags/reseed/"),
            ("POST", f"/places/{self.place_id}/adopt-name/"),
            ("POST", f"/places/{self.place_id}/ai-guess/delete/"),
            ("POST", f"/places/{self.place_id}/lists/"),
            ("POST", f"/places/{self.place_id}/note/"),
            ("POST", f"/places/{self.place_id}/rename/"),
            ("POST", f"/places/{self.place_id}/restroom/"),
            ("POST", f"/places/{self.place_id}/restroom/search/"),
            ("POST", f"/places/{self.place_id}/visit/"),
        ]

    def test_an_anonymous_visitor_is_sent_to_login(self) -> None:
        """
        Sends a signed-out visitor to the login screen for every admin page route

        Args:
            None

        Returns:
            None
        """
        for method, path in self._admin_only_page_routes():
            with self.subTest(method=method, path=path):
                resp = self.client.open(path, method=method)
                self.assertEqual(resp.status_code, 302)
                self.assertTrue(resp.headers["Location"].startswith("/auth/login/"))

    def test_the_chat_role_is_sent_to_chat_instead_of_login(self) -> None:
        """
        Sends a chat-role session to Chat, not the login screen, for every admin page route

        Args:
            None

        Returns:
            None
        """
        self._login("chat")
        for method, path in self._admin_only_page_routes():
            with self.subTest(method=method, path=path):
                resp = self.client.open(path, method=method)
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(resp.headers["Location"], "/chat/")


class AdminOnlyJsonRouteTest(RouteCoverageTestBase):
    """
    Confirms the two never-exercised /api/ admin routes answer JSON
    errors rather than redirecting, since fetch() cannot follow a
    redirect to an HTML login page.
    """

    def test_an_anonymous_visitor_gets_401(self) -> None:
        """
        Answers 401 to a signed-out fetch for both JSON admin routes

        Args:
            None

        Returns:
            None
        """
        for path in ("/api/places/restore-filtered/", "/api/tags/apply/"):
            with self.subTest(path=path):
                resp = self.client.post(path)
                self.assertEqual(resp.status_code, 401)

    def test_the_chat_role_gets_403(self) -> None:
        """
        Answers 403 to a chat-role fetch for both JSON admin routes

        Args:
            None

        Returns:
            None
        """
        self._login("chat")
        for path in ("/api/places/restore-filtered/", "/api/tags/apply/"):
            with self.subTest(path=path):
                resp = self.client.post(path)
                self.assertEqual(resp.status_code, 403)


if __name__ == "__main__":
    unittest.main()
