# ========================================================================
#   About This File
# ========================================================================

"""
Covers the Chat Usage page's Search Fallback section (the second
section added to /manage/chat-usage/ in blueprints/chat/routes.py),
which reads services/semantic_search_cache rather than the chat
ledger. Follows tests/test_chat.py's pattern for a signed-in client
against a temp database.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest

# Local
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services.db     import get_db
from services        import semantic_search



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    """
    Configures an isolated, throwaway database per test run.
    """

    TESTING             = True
    DATABASE_PATH       = None    # Set per-test, before create_app() runs
    ANTHROPIC_API_KEY   = "sk-test-not-a-real-key"
    GOOGLE_MAPS_API_KEY = ""
    ADMIN_EMAILS        = {"admin@example.com"}
    CHAT_EMAILS         = {"chat@example.com"}
    SHARED_QUEUE_EMAILS = [{"admin@example.com", "admin.two@example.com"}]

    WTF_CSRF_ENABLED = False


class ChatUsagePageTest(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database and a signed-in test client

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

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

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

    def test_with_no_activity_shows_the_empty_note(self) -> None:
        """
        A fresh install shows $0.00 and the empty-state note, not an error
        """

        response = self.client.get("/manage/chat-usage/")
        body     = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Search Fallback", body)
        self.assertIn("No fallback calls logged yet.", body)

    def test_with_activity_shows_the_real_numbers(self) -> None:
        """
        A seeded fallback call shows its cost and count in the tiles and table
        """

        with self.app.app_context():
            conn = get_db()
            semantic_search._ensure_table(conn)
            conn.execute(
                "INSERT INTO semantic_search_cache (query_norm, fingerprint, place_ids, cost_cents)"
                " VALUES ('a query', 'fp', '[1]', 25.0)"
            )
            conn.commit()

        response = self.client.get("/manage/chat-usage/")
        body     = response.get_data(as_text=True)

        self.assertIn("$0.25", body)
        self.assertNotIn("No fallback calls logged yet.", body)