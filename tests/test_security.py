# ========================================================================
#   About This File
# ========================================================================

"""
Covers the fixes in docs/standards-cleanup/02-security.md: the capture
share-target login gate (2a), the production secret-key guard (2c), the
default environment (2d), and the closed-by-default allowlist (2f).
Follows tests/test_auth.py's pattern. CSRF (2b) and the response
headers (2e) each get their own test module alongside the code that
adds them.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config, _DEFAULT_ADMIN_EMAILS, _DEFAULT_CHAT_EMAILS, _parse_email_list
from services.db     import connect_standalone



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    """
    A throwaway database per test, same pattern as test_auth.py.
    """

    TESTING       = True
    DATABASE_PATH = None


class CSRFEnabledConfig(Config):
    """
    Throwaway database with CSRF protection left on
    """

    TESTING       = True
    DATABASE_PATH = None
    ADMIN_EMAILS  = {"admin@example.com"}



# ========================================================================
#   Capture Login Gate
# ========================================================================

class CaptureLoginGateTest(unittest.TestCase):
    """
    A refused share survives login and saves once signed in
    """

    def setUp(self) -> None:
        """
        Creates a fresh temporary database and boots the app against it

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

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

    def _place_count(self) -> int:
        """
        Counts the rows in places, to confirm a refused share saved nothing

        Args:
            None

        Returns:
            int: The current row count
        """

        conn  = connect_standalone(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]
        conn.close()
        return count

    def test_anonymous_post_keeps_the_shared_fields_in_next(self) -> None:
        """
        Checks that the refused share's fields ride along on the next= URL

        Args:
            None

        Returns:
            None
        """

        resp = self.client.post("/capture/", data={
            "title": "A reel",
            "text":  "Check this out",
            "url":   "https://example.com/reel/1",
        })

        location = resp.headers["Location"]
        self.assertIn("next=", location)
        self.assertIn("title", location)
        self.assertIn("url", location)

    def test_signed_in_post_still_saves_the_share(self) -> None:
        """
        Checks that a signed-in POST still saves the shared link

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"]  = "chat"
            sess["email"] = "chat@example.com"

        before = self._place_count()

        resp = self.client.post("/capture/", data={
            "title": "A reel",
            "text":  "Check this out",
            "url":   "https://example.com/reel/1",
        })

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self._place_count(), before + 1)



# ========================================================================
#   Secret Key Guard
# ========================================================================

class SecretKeyGuardTest(unittest.TestCase):
    """
    Production refuses to start without a real secret key
    """

    def setUp(self) -> None:
        """
        Remembers the ambient FLASK_ENV/SECRET_KEY before each test changes them

        Args:
            None

        Returns:
            None
        """

        self._saved_env = os.environ.get("FLASK_ENV")
        self._saved_key = os.environ.get("SECRET_KEY")

    def tearDown(self) -> None:
        """
        Restores whatever FLASK_ENV/SECRET_KEY the rest of the suite expects

        Args:
            None

        Returns:
            None
        """

        for name, value in (("FLASK_ENV", self._saved_env), ("SECRET_KEY", self._saved_key)):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_production_with_no_secret_key_raises(self) -> None:
        """
        Checks that an unset SECRET_KEY under FLASK_ENV=production raises

        Args:
            None

        Returns:
            None
        """

        from services.config import get_config

        os.environ["FLASK_ENV"] = "production"
        os.environ.pop("SECRET_KEY", None)

        with self.assertRaises(RuntimeError):
            get_config()

    def test_production_with_the_development_default_raises(self) -> None:
        """
        Checks that SECRET_KEY left at the dev-only default also raises in production

        Args:
            None

        Returns:
            None
        """

        from services.config import get_config

        os.environ["FLASK_ENV"]  = "production"
        os.environ["SECRET_KEY"] = "dev-only-change-me"

        with self.assertRaises(RuntimeError):
            get_config()

    def test_production_with_a_real_secret_key_does_not_raise(self) -> None:
        """
        Checks that a real, non-default SECRET_KEY boots fine in production

        Args:
            None

        Returns:
            None
        """

        from services.config import ProdConfig, get_config

        os.environ["FLASK_ENV"]  = "production"
        os.environ["SECRET_KEY"] = "a-real-generated-value"

        self.assertIs(get_config(), ProdConfig)



# ========================================================================
#   Default Environment
# ========================================================================

class DefaultEnvironmentTest(unittest.TestCase):
    """
    An unset FLASK_ENV resolves to production
    """

    def setUp(self) -> None:
        """
        Remembers the ambient FLASK_ENV/SECRET_KEY before each test changes them

        Args:
            None

        Returns:
            None
        """

        self._saved_env = os.environ.get("FLASK_ENV")
        self._saved_key = os.environ.get("SECRET_KEY")

    def tearDown(self) -> None:
        """
        Restores whatever FLASK_ENV/SECRET_KEY the rest of the suite expects

        Args:
            None

        Returns:
            None
        """

        for name, value in (("FLASK_ENV", self._saved_env), ("SECRET_KEY", self._saved_key)):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_an_unset_flask_env_resolves_to_production(self) -> None:
        """
        Checks that no FLASK_ENV at all now means production, not development

        Args:
            None

        Returns:
            None
        """

        from services.config import ProdConfig, get_config

        os.environ.pop("FLASK_ENV", None)
        os.environ["SECRET_KEY"] = "a-real-generated-value"

        self.assertIs(get_config(), ProdConfig)

    def test_flask_env_development_still_resolves_to_development(self) -> None:
        """
        Checks that an explicit FLASK_ENV=development still resolves to development

        Args:
            None

        Returns:
            None
        """

        from services.config import DevConfig, get_config

        os.environ["FLASK_ENV"] = "development"

        self.assertIs(get_config(), DevConfig)



# ========================================================================
#   Allowlist Defaults
# ========================================================================

class AllowlistDefaultsClosedTest(unittest.TestCase):
    """
    Missing allowlist variables still keep strangers out
    """

    def test_default_admin_list_is_the_real_fixed_roster(self) -> None:
        """
        Checks that the hardcoded admin default is a specific, fixed roster, not a wildcard

        Args:
            None

        Returns:
            None
        """

        admins = _parse_email_list(_DEFAULT_ADMIN_EMAILS)
        self.assertEqual(admins, {"annie.cushing@gmail.com", "annie@annielytics.com"})

    def test_default_chat_list_is_the_real_fixed_roster(self) -> None:
        """
        Checks that the hardcoded chat default is a specific, fixed roster, not a wildcard

        Args:
            None

        Returns:
            None
        """

        chat = _parse_email_list(_DEFAULT_CHAT_EMAILS)
        self.assertEqual(chat, {"destineeryan118@gmail.com"})

    def test_a_missing_admin_emails_env_var_still_excludes_a_stranger(self) -> None:
        """
        Checks that os.environ.get's own fallback for a missing allowlist variable still excludes a stranger's email

        Args:
            None

        Returns:
            None
        """

        resolved = _parse_email_list(
            os.environ.get("ADMIN_EMAILS_NOT_SET_IN_THIS_PROCESS", _DEFAULT_ADMIN_EMAILS)
        )
        self.assertNotIn("stranger@example.com", resolved)
        self.assertIn("annie@annielytics.com", resolved)



# ========================================================================
#   CSRF Protection
# ========================================================================

class CSRFProtectionTest(unittest.TestCase):
    """
    A POST without a CSRF token is refused, and one with a token goes through
    """

    def setUp(self) -> None:
        """
        Boots the app with CSRF enabled and a token-generating test route

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config   = type("TestConfigInstance", (CSRFEnabledConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True

        from flask_wtf.csrf import generate_csrf
        self.app.add_url_rule("/__test_csrf_token__", view_func=generate_csrf)

        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess["role"]  = "admin"
            sess["email"] = "admin@example.com"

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

    def test_a_post_with_no_token_is_refused_with_400(self) -> None:
        """
        Checks that a signed-in POST with no CSRF token is refused with 400

        Args:
            None

        Returns:
            None
        """

        resp = self.client.post("/tags/new/", data={"name": "rooftop", "group_slug": "vibe"})
        self.assertEqual(resp.status_code, 400)

    def test_a_post_with_a_real_token_goes_through(self) -> None:
        """
        Checks that the same POST succeeds once a valid CSRF token rides along

        Args:
            None

        Returns:
            None
        """

        token = self.client.get("/__test_csrf_token__").get_data(as_text=True)

        resp = self.client.post("/tags/new/", data={
            "name": "rooftop", "group_slug": "vibe", "csrf_token": token,
        })
        self.assertNotEqual(resp.status_code, 400)

    def test_a_script_post_without_the_header_is_refused(self) -> None:
        """
        Checks that a JSON POST with no X-CSRFToken header is refused with 400

        Args:
            None

        Returns:
            None
        """

        resp = self.client.post("/api/tags/toggle/", json={"place_id": 1, "slug": "rooftop"})
        self.assertEqual(resp.status_code, 400)

    def test_a_script_post_with_the_header_goes_through(self) -> None:
        """
        Checks that the same JSON POST passes the CSRF check once the header rides along

        Args:
            None

        Returns:
            None
        """

        token = self.client.get("/__test_csrf_token__").get_data(as_text=True)

        resp = self.client.post("/api/tags/toggle/", json={"place_id": 1, "slug": "rooftop"},
                                headers={"X-CSRFToken": token})
        self.assertNotEqual(resp.status_code, 400)



# ========================================================================
#   Security Headers
# ========================================================================

class SecurityHeadersTest(unittest.TestCase):
    """
    The three baseline headers land on public, signed-in, and 404 pages
    """

    _HEADERS = ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy")

    def setUp(self) -> None:
        """
        Creates a fresh temporary database and boots the app against it

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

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

    def _assert_headers_present(self, path: str) -> None:
        """
        Fetches a path and asserts all three security headers are set

        Args:
            path (str): The path to request

        Returns:
            None
        """

        resp = self.client.get(path)
        for name in self._HEADERS:
            with self.subTest(path=path, header=name):
                self.assertIsNotNone(resp.headers.get(name))

    def test_headers_on_a_public_page(self) -> None:
        """
        Checks that the home page carries all three headers

        Args:
            None

        Returns:
            None
        """

        self._assert_headers_present("/")

    def test_headers_on_a_signed_in_page(self) -> None:
        """
        Checks that a Manage page carries all three headers once signed in

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"]  = "admin"
            sess["email"] = "admin@example.com"
        self._assert_headers_present("/tags/")

    def test_headers_on_the_404(self) -> None:
        """
        Checks that the not-found page carries all three headers

        Args:
            None

        Returns:
            None
        """

        self._assert_headers_present("/no-such-page/")



# ========================================================================
#   Content Security Policy
# ========================================================================

class ContentSecurityPolicyTest(unittest.TestCase):
    """
    The policy is present, enforced, and carries no unsafe keyword
    """

    def setUp(self) -> None:
        """
        Creates a fresh temporary database and boots the app against it

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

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

    def _policy(self, path: str) -> str:
        """
        Fetches a path and returns its Content-Security-Policy header value

        Args:
            path (str): The path to request

        Returns:
            str: The header value, empty if the header is missing
        """

        resp = self.client.get(path)
        return resp.headers.get("Content-Security-Policy", "")

    def test_policy_is_enforced_not_report_only(self) -> None:
        """
        Checks that the header name is the enforced one, not the report-only variant

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/")
        self.assertIsNotNone(resp.headers.get("Content-Security-Policy"))
        self.assertIsNone(resp.headers.get("Content-Security-Policy-Report-Only"))

    def test_policy_on_a_public_page(self) -> None:
        """
        Checks that the home page carries the policy

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(self._policy("/"))

    def test_policy_on_a_signed_in_page(self) -> None:
        """
        Checks that a Manage page carries the policy once signed in

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"]  = "admin"
            sess["email"] = "admin@example.com"
        self.assertTrue(self._policy("/tags/"))

    def test_policy_on_the_404(self) -> None:
        """
        Checks that the not-found page carries the policy

        Args:
            None

        Returns:
            None
        """

        self.assertTrue(self._policy("/no-such-page/"))

    def test_policy_names_every_directive_decision_27_and_28_call_for(self) -> None:
        """
        Checks that the policy covers every directive the step calls for

        Args:
            None

        Returns:
            None
        """

        for directive in ("default-src", "script-src", "style-src", "img-src", "font-src",
                          "connect-src", "worker-src", "manifest-src", "form-action",
                          "base-uri", "object-src", "frame-ancestors"):
            with self.subTest(directive=directive):
                self.assertIn(directive, self._policy("/"))

    def test_policy_carries_no_unsafe_keyword(self) -> None:
        """
        Checks that the policy never relaxes itself with unsafe-inline or unsafe-eval

        Args:
            None

        Returns:
            None
        """

        policy = self._policy("/")
        self.assertNotIn("unsafe-inline", policy)
        self.assertNotIn("unsafe-eval", policy)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()