# ========================================================================
#   About This File
# ========================================================================

"""
Covers the search box's wiring to its AI-assisted fallback, in
blueprints/main/map_routes.py: a query that already matches a place
under keyword_match_ids never reaches the fallback at all, and a query
that matches nothing shows a place the fallback names, labeled as such.
Follows tests/test_render_map.py's pattern for an isolated database;
the Anthropic client is faked the same way tests/test_semantic_search.py
fakes it, so this never makes a real network call.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import os
import sys
import tempfile
import unittest

# Local
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services.db     import get_db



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


class FakeTextBlock:
    """
    Stands in for an Anthropic text content block.
    """

    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class FakeResponse:
    """
    Stands in for an Anthropic Message, carrying a canned reply.
    """

    def __init__(self, reply_ids: list) -> None:
        self.content = [FakeTextBlock(json.dumps({"ids": reply_ids}))]
        self.usage   = None


class FakeMessages:
    """
    Stands in for client.messages, counting every call it serves.
    """

    def __init__(self, reply_ids: list) -> None:
        self.reply_ids = reply_ids
        self.calls     = 0

    def create(self, **kwargs) -> FakeResponse:
        """
        Records the call and returns the canned reply

        Args:
            **kwargs: Whatever semantic_match_ids passed to messages.create, unused here

        Returns:
            FakeResponse: The canned reply this fake was built with
        """

        self.calls += 1
        return FakeResponse(self.reply_ids)


class FakeAnthropicClient:
    """
    Stands in for anthropic.Anthropic, so no test makes a real call.
    """

    def __init__(self, reply_ids: list, **kwargs) -> None:
        self.messages = FakeMessages(reply_ids)



# ========================================================================
#   The Search Box's Fallback
# ========================================================================

class SemanticFallbackRouteTest(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database, a test client, and one saved place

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

        with self.app.app_context():
            conn    = get_db()
            list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
            ).lastrowid
            self.studio_id = conn.execute(
                "INSERT INTO places (name, slug, primary_type_label, note, generative_summary)"
                " VALUES ('81st Street Studio', '81st-street-studio', 'Museum',"
                "         'A children''s museum inside the Metropolitan Museum of Art',"
                "         'Free museum playroom with hands-on exhibits for kids')"
            ).lastrowid

            # Matches "the met" by accident, through "meet"
            self.cemetery_id = conn.execute(
                "INSERT INTO places (name, slug, note)"
                " VALUES ('Cemetery Park', 'cemetery-park',"
                "         'A playground in the park, a nice spot to meet up')"
            ).lastrowid

            self.park_ids = []
            for i in range(5):
                self.park_ids.append(conn.execute(
                    "INSERT INTO places (name, slug, note)"
                    f" VALUES ('Riverside Park {i}', 'riverside-park-{i}', 'A park by the river')"
                ).lastrowid)

            conn.executemany(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                [(self.studio_id, list_id), (self.cemetery_id, list_id)]
                + [(pid, list_id) for pid in self.park_ids],
            )
            conn.commit()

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

    def _patch_client(self, reply_ids: list) -> FakeAnthropicClient:
        """
        Swaps in a fake Anthropic client for the duration of one test

        Args:
            reply_ids (list): The place ids the fake should hand back

        Returns:
            FakeAnthropicClient: The fake, so a test can read its call count
        """

        import anthropic

        fake                  = FakeAnthropicClient(reply_ids)
        self._original_client = anthropic.Anthropic
        anthropic.Anthropic   = lambda **kw: fake
        self.addCleanup(self._restore_client)

        return fake

    def _restore_client(self) -> None:
        """
        Puts the real anthropic.Anthropic class back

        Args:
            None

        Returns:
            None
        """

        import anthropic
        anthropic.Anthropic = self._original_client

    def test_a_query_with_no_literal_match_falls_through_to_the_ai_fallback(self) -> None:
        """
        A query that matches nothing literally shows Claude's pick, labeled as not an exact match
        """

        self._patch_client([self.studio_id])

        response = self.client.get("/?q=quiet+reading+nook")
        body     = response.get_data(as_text=True)

        self.assertIn("81st Street Studio", body)
        self.assertIn("No exact matches.", body)

    def test_a_few_accidental_literal_hits_still_add_the_right_place(self) -> None:
        """
        "met" matching inside "meet" doesn't stop the fallback from finding 81st Street Studio
        """

        self._patch_client([self.studio_id])

        response = self.client.get("/?q=playground+in+the+met")
        body     = response.get_data(as_text=True)

        self.assertIn("Cemetery Park", body)
        self.assertIn("81st Street Studio", body)
        self.assertIn("Also close.", body)

    def test_a_thin_but_correct_match_shows_no_banner(self) -> None:
        """
        Finding nothing new to add never shows either fallback banner
        """

        self._patch_client([self.studio_id])

        response = self.client.get("/?q=Studio")
        body     = response.get_data(as_text=True)

        self.assertIn("81st Street Studio", body)
        self.assertNotIn("No exact matches.", body)
        self.assertNotIn("Also close.", body)

    def test_an_abundant_literal_match_skips_the_fallback_entirely(self) -> None:
        """
        Enough literal hits already (the ordinary case) never pay for a call
        """

        fake = self._patch_client([self.studio_id])

        response = self.client.get("/?q=Park")
        body     = response.get_data(as_text=True)

        self.assertIn("Riverside Park 0", body)
        self.assertEqual(fake.messages.calls, 0)

    def test_a_query_nothing_fits_still_shows_the_ordinary_empty_state(self) -> None:
        """
        When the fallback itself finds nothing, the page falls through to the normal empty-results notice
        """

        self._patch_client([])

        response = self.client.get("/?q=something+nobody+has+saved")
        body     = response.get_data(as_text=True)

        self.assertIn("Nothing matches those filters", body)
        self.assertNotIn("No exact matches.", body)



if __name__ == "__main__":
    unittest.main()