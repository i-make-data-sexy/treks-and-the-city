"""
Covers the fixes in docs/standards-cleanup/02-security.md: the capture
share-target login gate (2a), the production secret-key guard (2c), the
default environment (2d), and the closed-by-default allowlist (2f).
Follows tests/test_auth.py's pattern. CSRF (2b) and the response
headers (2e) each get their own test module alongside the code that
adds them.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config, _DEFAULT_ADMIN_EMAILS, _DEFAULT_CHAT_EMAILS, _parse_email_list
from services.db import connect_standalone


class TestingConfig(Config):
    """
    A throwaway database per test, same pattern as test_auth.py.
    """

    TESTING = True
    DATABASE_PATH = None


class CaptureLoginGateTest(unittest.TestCase):
    """
    Covers /capture/'s login gate beyond the basic refusal
    tests/test_route_coverage.py::CaptureLockInTest already pins: the
    refused share's own fields surviving the round trip through login,
    and the share target still working once signed in.
    """

    def setUp(self):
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

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _place_count(self):
        """
        Counts the rows in places, to confirm a refused share saved nothing

        Args:
            None

        Returns:
            int: The current row count
        """
        conn = connect_standalone(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]
        conn.close()
        return count

    def test_anonymous_post_keeps_the_shared_fields_in_next(self):
        # So a successful login can finish the very share that triggered
        # it, rather than losing what was shared
        """
        Checks that the refused share's fields ride along on the next= URL

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/capture/", data={
            "title": "A reel",
            "text": "Check this out",
            "url": "https://example.com/reel/1",
        })

        location = resp.headers["Location"]
        self.assertIn("next=", location)
        self.assertIn("title", location)
        self.assertIn("url", location)

    def test_signed_in_post_still_saves_the_share(self):
        # The one thing decision 4a is explicit must keep working: the
        # installed app's share target, for a signed-in phone
        """
        Checks that a signed-in POST still saves the shared link

        Args:
            None

        Returns:
            None
        """
        with self.client.session_transaction() as sess:
            sess["role"] = "chat"
            sess["email"] = "chat@example.com"

        before = self._place_count()

        resp = self.client.post("/capture/", data={
            "title": "A reel",
            "text": "Check this out",
            "url": "https://example.com/reel/1",
        })

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self._place_count(), before + 1)


class SecretKeyGuardTest(unittest.TestCase):
    """
    Checks that a production config with no real secret key refuses to
    resolve at all, per decision 6a.
    """

    def setUp(self):
        """
        Remembers the ambient FLASK_ENV/SECRET_KEY before each test changes them

        Args:
            None

        Returns:
            None
        """
        self._saved_env = os.environ.get("FLASK_ENV")
        self._saved_key = os.environ.get("SECRET_KEY")

    def tearDown(self):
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

    def test_production_with_no_secret_key_raises(self):
        """
        Checks that an unset SECRET_KEY under FLASK_ENV=production raises

        Args:
            None

        Returns:
            None
        """
        from config import get_config

        os.environ["FLASK_ENV"] = "production"
        os.environ.pop("SECRET_KEY", None)

        with self.assertRaises(RuntimeError):
            get_config()

    def test_production_with_the_development_default_raises(self):
        # Set, but to the exact checked-in placeholder, which is just as
        # unsafe as leaving it unset, so it has to fail the same way
        """
        Checks that SECRET_KEY left at the dev-only default also raises in production

        Args:
            None

        Returns:
            None
        """
        from config import get_config

        os.environ["FLASK_ENV"] = "production"
        os.environ["SECRET_KEY"] = "dev-only-change-me"

        with self.assertRaises(RuntimeError):
            get_config()

    def test_production_with_a_real_secret_key_does_not_raise(self):
        """
        Checks that a real, non-default SECRET_KEY boots fine in production

        Args:
            None

        Returns:
            None
        """
        from config import ProdConfig, get_config

        os.environ["FLASK_ENV"] = "production"
        os.environ["SECRET_KEY"] = "a-real-generated-value"

        self.assertIs(get_config(), ProdConfig)


class DefaultEnvironmentTest(unittest.TestCase):
    """
    Checks that leaving FLASK_ENV unset now resolves to production
    rather than development, per decision 7a.
    """

    def setUp(self):
        """
        Remembers the ambient FLASK_ENV/SECRET_KEY before each test changes them

        Args:
            None

        Returns:
            None
        """
        self._saved_env = os.environ.get("FLASK_ENV")
        self._saved_key = os.environ.get("SECRET_KEY")

    def tearDown(self):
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

    def test_an_unset_flask_env_resolves_to_production(self):
        """
        Checks that no FLASK_ENV at all now means production, not development

        Args:
            None

        Returns:
            None
        """
        from config import ProdConfig, get_config

        os.environ.pop("FLASK_ENV", None)
        os.environ["SECRET_KEY"] = "a-real-generated-value"

        self.assertIs(get_config(), ProdConfig)

    def test_flask_env_development_still_resolves_to_development(self):
        # docs/standards-cleanup/README.md notes local's .env already
        # carries this line, so a local clone is unaffected by the
        # new default above
        """
        Checks that an explicit FLASK_ENV=development still resolves to development

        Args:
            None

        Returns:
            None
        """
        from config import DevConfig, get_config

        os.environ["FLASK_ENV"] = "development"

        self.assertIs(get_config(), DevConfig)


class AllowlistDefaultsClosedTest(unittest.TestCase):
    """
    Checks that a missing ADMIN_EMAILS/CHAT_EMAILS still leaves the
    allowlist closed to a stranger, per decision 9a (fix 2f).
    """

    def test_default_admin_list_is_the_real_fixed_roster(self):
        """
        Checks that the hardcoded admin default is a specific, fixed roster, not a wildcard

        Args:
            None

        Returns:
            None
        """
        admins = _parse_email_list(_DEFAULT_ADMIN_EMAILS)
        self.assertEqual(admins, {"annie.cushing@gmail.com", "annie@annielytics.com"})

    def test_default_chat_list_is_the_real_fixed_roster(self):
        """
        Checks that the hardcoded chat default is a specific, fixed roster, not a wildcard

        Args:
            None

        Returns:
            None
        """
        chat = _parse_email_list(_DEFAULT_CHAT_EMAILS)
        self.assertEqual(chat, {"destineeryan118@gmail.com"})

    def test_a_missing_admin_emails_env_var_still_excludes_a_stranger(self):
        # The exact fallback config.py itself runs: os.environ.get() with
        # the hardcoded default as its second argument, so this is
        # genuinely what "the variable isn't set" resolves to, not a
        # hand-picked stand-in for it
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


if __name__ == "__main__":
    unittest.main()
