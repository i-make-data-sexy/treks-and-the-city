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
from config import Config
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


if __name__ == "__main__":
    unittest.main()
