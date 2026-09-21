"""
Regression guard for the login gate.

2026-09-01: Manage (lists, tags, review, closures, no pin -- plus
Import, gated on its own route) went from wide open to behind one
account. 2026-09-04: that one account/password login was replaced by
Google Sign-In, restricted to a fixed allowlist of Google accounts and
split into two roles -- admin (Manage and Chat) and chat (Chat only).

This suite pins down the same things the original did -- a route on the
tagging blueprint added later with no opt-out, the header nav rendering
Manage before a session is actually logged in, a JSON endpoint returning
a redirect instead of a 401, an open next= redirect, the three tagging.py
routes that must stay public -- plus what's new: that only an allowlisted
Google account ever gets a session at all, that a chat-only session
genuinely cannot reach Manage (redirect on a normal page, 403 on a JSON
one), and that the OAuth callback itself does the right thing with a
mocked Google response.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import redirect as flask_redirect

from app import create_app
from config import Config
from services import db
from services.google_oauth import oauth as google_oauth_client


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run, with a
    fixed, known Google allowlist so this suite never depends on the
    real one -- and fake OAuth credentials so services.google_oauth
    actually registers a client for google_login()/google_callback() to
    run against (its network calls are mocked per-test below; only the
    client needs to exist).
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs

    GOOGLE_CLIENT_ID = "test-client-id"
    GOOGLE_CLIENT_SECRET = "test-client-secret"
    ADMIN_EMAILS = {"admin@example.com"}
    CHAT_EMAILS = {"chat@example.com"}


class AuthGateTest(unittest.TestCase):
    """
    Asserts what stays open, what gets gated to which role, and how the
    Google sign-in and logout routes behave.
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

    def _login(self, role="admin", email=None):
        # Sets the session directly rather than running the OAuth
        # handshake -- the handshake itself is covered by its own tests
        # below, mocked at the point Google's token exchange would run.
        with self.client.session_transaction() as sess:
            sess["role"] = role
            sess["email"] = email or (
                "admin@example.com" if role == "admin" else "chat@example.com"
            )

    # ===============================
    #   The gate itself
    # ===============================

    def test_manage_page_redirects_to_login_when_logged_out(self):
        resp = self.client.get("/tags/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])
        self.assertIn("next=/tags/", resp.headers["Location"])

    def test_manage_page_loads_for_admin(self):
        self._login(role="admin")
        resp = self.client.get("/tags/")
        self.assertEqual(resp.status_code, 200)

    def test_manage_page_redirects_chat_only_session_to_chat(self):
        # Already signed in, just not as the role that reaches Manage --
        # sent to Chat rather than back to a login screen that Google
        # account would only fail again.
        self._login(role="chat")
        resp = self.client.get("/tags/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/chat/", resp.headers["Location"])

    def test_manage_json_endpoint_returns_401_when_logged_out(self):
        # A fetch() caller expects JSON back, not an HTML login page --
        # see tagging_bp's before_request.
        resp = self.client.post("/api/tags/toggle/", json={})
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json(), {"error": "login required"})

    def test_manage_json_endpoint_returns_403_for_chat_only_session(self):
        # Logged in, but the wrong role -- a 403, not the 401 a logged
        # out caller gets, since the two situations are different.
        self._login(role="chat")
        resp = self.client.post("/api/tags/toggle/", json={})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json(), {"error": "forbidden"})

    def test_import_screen_requires_admin(self):
        # The one Manage route outside the tagging blueprint -- carries
        # its own @admin_required rather than the blueprint gate.
        resp = self.client.get("/import/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

        self._login(role="chat")
        resp = self.client.get("/import/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/chat/", resp.headers["Location"])

        self._login(role="admin")
        self.assertEqual(self.client.get("/import/").status_code, 200)

    def test_map_and_list_redirects_stay_public(self):
        # These three tagging.py endpoints never render an edit surface
        # themselves -- they only ever redirect into the read-only map --
        # so they're the deliberate exception to the blueprint-wide gate.
        for path in ("/map/", "/lists/test-list/", "/map/list/test-list/"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertIn(resp.status_code, (301, 302))
                self.assertNotIn("/login/", resp.headers["Location"])

    def test_chat_reaches_both_roles(self):
        # Chat is chat-role territory, and admin reaches it too --
        # neither redirects away.
        for role in ("admin", "chat"):
            with self.subTest(role=role):
                self._login(role=role)
                self.assertEqual(self.client.get("/chat/").status_code, 200)

    def test_quick_add_reaches_both_roles(self):
        # Quick Add is the one Manage-side screen the chat role reaches
        # (pasting a Google Maps link with a list, a note, and tags) --
        # Annie's call, 2026-09-04. Both roles get a 200, unlike the
        # rest of Manage.
        for role in ("admin", "chat"):
            with self.subTest(role=role):
                self._login(role=role)
                self.assertEqual(
                    self.client.get("/manage/quick-add/").status_code, 200
                )

    def test_quick_add_capture_works_for_the_chat_role(self):
        # Not just the screen -- the actual paste-a-link write path.
        self._login(role="chat")
        resp = self.client.post("/manage/quick-add/", data={
            "maps_url": "https://maps.google.com/?q=Test+Spot",
            "list_hint": "Test List",
            "note": "from the chat role",
        })
        self.assertEqual(resp.status_code, 302)
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("from the chat role", html)

    # ===============================
    #   The header nav
    # ===============================

    def test_home_page_hides_nav_when_logged_out(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("nav-manage", html)
        self.assertNotIn("nav-chat", html)

    def test_home_page_shows_manage_nav_for_admin(self):
        self._login(role="admin")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("nav-manage", html)
        self.assertIn("Log out", html)

    def test_home_page_shows_scoped_manage_nav_for_chat_only(self):
        # Destinee's role: Chat and her own Manage menu are offered, but
        # that Manage menu only holds Add a listing (Quick Add) and Log
        # out -- none of admin's metadata/listings/chat submenus, and no
        # badge (that count is Annie's queue to work, not hers).
        self._login(role="chat")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("nav-manage", html)
        self.assertIn("Add a listing", html)
        self.assertIn("Log out", html)
        self.assertNotIn("nav-badge", html)
        self.assertNotIn("Manage tags", html)
        self.assertNotIn("Manage lists", html)
        self.assertNotIn("Review matches", html)
        self.assertNotIn("Remove closed listings", html)
        self.assertNotIn("Update addresses", html)
        self.assertNotIn("Past conversations", html)
        self.assertNotIn("Review usage", html)

    def test_admin_nav_has_only_one_add_a_listing_entry(self):
        # Admin reaches Quick Add through Manage > Add a listing -- one
        # entry point, not a duplicate top-level pill alongside it.
        self._login(role="admin")
        html = self.client.get("/").get_data(as_text=True)
        self.assertEqual(html.count("Add a listing"), 1)

    # ===============================
    #   The allowlist
    # ===============================

    def test_allowlisted_admin_email_resolves_to_admin(self):
        from services.auth import ROLE_ADMIN, resolve_role_for_email

        with self.app.app_context():
            self.assertEqual(resolve_role_for_email("admin@example.com"), ROLE_ADMIN)
            # Case shouldn't matter -- Google's own email is always
            # lowercase in practice, but the check doesn't rely on that
            self.assertEqual(resolve_role_for_email("Admin@Example.com"), ROLE_ADMIN)

    def test_allowlisted_chat_email_resolves_to_chat(self):
        from services.auth import ROLE_CHAT, resolve_role_for_email

        with self.app.app_context():
            self.assertEqual(resolve_role_for_email("chat@example.com"), ROLE_CHAT)

    def test_unlisted_email_resolves_to_no_role(self):
        from services.auth import resolve_role_for_email

        with self.app.app_context():
            self.assertIsNone(resolve_role_for_email("stranger@example.com"))
            self.assertIsNone(resolve_role_for_email(""))
            self.assertIsNone(resolve_role_for_email(None))

    # ===============================
    #   Google Sign-In
    # ===============================

    def test_login_screen_shows_the_google_button_when_configured(self):
        html = self.client.get("/auth/login/").get_data(as_text=True)
        self.assertIn("Sign in with Google", html)
        self.assertIn("/auth/google/", html)

    def test_google_login_stashes_next_and_redirects_to_google(self):
        # authorize_redirect() itself is Authlib reaching out to Google's
        # real discovery endpoint -- mocked here so this test never makes
        # a network call; what's under test is only this route's own
        # next= handling.
        with patch.object(
            google_oauth_client.google, "authorize_redirect",
            return_value=flask_redirect("https://accounts.google.com/mock"),
        ) as mock_redirect:
            resp = self.client.get("/auth/google/?next=/tags/")

        self.assertEqual(resp.status_code, 302)
        mock_redirect.assert_called_once()
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("oauth_next"), "/tags/")

    def test_google_login_drops_an_unsafe_next(self):
        with patch.object(
            google_oauth_client.google, "authorize_redirect",
            return_value=flask_redirect("https://accounts.google.com/mock"),
        ):
            self.client.get("/auth/google/?next=https://evil.example/steal")

        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("oauth_next"), "")

    def test_callback_starts_an_admin_session_for_an_allowed_email(self):
        with self.client.session_transaction() as sess:
            sess["oauth_next"] = "/tags/"

        with patch.object(
            google_oauth_client.google, "authorize_access_token",
            return_value={"userinfo": {
                "email": "admin@example.com", "email_verified": True,
            }},
        ):
            resp = self.client.get("/auth/google/callback/")

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/tags/")
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("role"), "admin")
            self.assertEqual(sess.get("email"), "admin@example.com")
        # oauth_next is popped, not left behind for the next login
        with self.client.session_transaction() as sess:
            self.assertNotIn("oauth_next", sess)

    def test_callback_starts_a_chat_session_for_the_chat_email(self):
        with patch.object(
            google_oauth_client.google, "authorize_access_token",
            return_value={"userinfo": {
                "email": "chat@example.com", "email_verified": True,
            }},
        ):
            self.client.get("/auth/google/callback/")

        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("role"), "chat")

    def test_callback_denies_an_unlisted_google_account(self):
        with patch.object(
            google_oauth_client.google, "authorize_access_token",
            return_value={"userinfo": {
                "email": "stranger@example.com", "email_verified": True,
            }},
        ):
            resp = self.client.get("/auth/google/callback/")

        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])
        self.assertIn("denied=1", resp.headers["Location"])
        with self.client.session_transaction() as sess:
            self.assertNotIn("role", sess)

        # And the denial shows on the login screen it lands on
        html = self.client.get(resp.headers["Location"]).get_data(as_text=True)
        self.assertIn("isn't on the list", html)

    def test_callback_denies_an_unverified_email_even_if_allowlisted(self):
        # Belt-and-suspenders -- Google always verifies a Gmail/Workspace
        # account's email before issuing it, but this app shouldn't
        # trust that blindly.
        with patch.object(
            google_oauth_client.google, "authorize_access_token",
            return_value={"userinfo": {
                "email": "admin@example.com", "email_verified": False,
            }},
        ):
            resp = self.client.get("/auth/google/callback/")

        self.assertIn("denied=1", resp.headers["Location"])
        with self.client.session_transaction() as sess:
            self.assertNotIn("role", sess)

    def test_already_logged_in_visit_to_login_skips_straight_past_it(self):
        self._login(role="admin")
        resp = self.client.get("/auth/login/?next=/tags/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/tags/")

    # ===============================
    #   Logout
    # ===============================

    def test_logout_ends_the_session(self):
        self._login(role="admin")
        self.assertEqual(self.client.get("/tags/").status_code, 200)

        resp = self.client.post("/auth/logout/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/tags/").status_code, 302)

    def test_logout_requires_a_post(self):
        # GET must not be a valid way to end the session -- a stray link
        # or a browser prefetch could otherwise trigger it.
        self._login(role="admin")
        resp = self.client.get("/auth/logout/")
        self.assertEqual(resp.status_code, 405)


class UnconfiguredGoogleAuthTest(unittest.TestCase):
    """
    A clone with no Google credentials set at all -- the state a fresh
    checkout boots into before .env has GOOGLE_CLIENT_ID/SECRET. Nothing
    should crash; the button just has nowhere useful to send you.
    """

    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        # Explicitly blank rather than relying on Config's own default --
        # Config.GOOGLE_CLIENT_ID reads os.environ once at import time
        # (see config.py's load_dotenv), so on a machine whose real
        # .env has real credentials (like Annie's own), the bare Config
        # class is NOT actually unconfigured. This subclass is.
        config = type("UnconfiguredConfigInstance", (Config,), {
            "TESTING": True, "DATABASE_PATH": path,
            "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
        })
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_login_screen_still_renders(self):
        resp = self.client.get("/auth/login/")
        self.assertEqual(resp.status_code, 200)

    def test_google_login_redirects_back_to_login(self):
        resp = self.client.get("/auth/google/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_config_denial_message_shows_on_the_login_screen(self):
        # No query param needed -- is_configured() reads the same app
        # config on a cold visit as it would on a bounce-back.
        html = self.client.get("/auth/login/").get_data(as_text=True)
        self.assertIn("isn't set up yet", html)
        self.assertNotIn("Sign in with Google", html)


if __name__ == "__main__":
    unittest.main()
