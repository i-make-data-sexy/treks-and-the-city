# ========================================================================
#   About This File
# ========================================================================

"""
Covers services/semantic_search.py: the search box's AI-assisted
fallback for a query whose own words never appear in the library.
Follows tests/test_priority_queue.py's pattern for an isolated,
throwaway database. Every Anthropic call is faked, same as
tests/test_chat.py's pattern (monkeypatch chatbot.anthropic.Anthropic),
so this suite never makes a real network call.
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


class SemanticSearchTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database, an app context, and two saved places

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config   = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)

        self.ctx = self.app.app_context()
        self.ctx.push()

        self.conn = get_db()

        list_id = self.conn.execute(
            "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
        ).lastrowid

        self.studio_id = self.conn.execute(
            "INSERT INTO places (name, slug, primary_type_label, note, generative_summary)"
            " VALUES ('81st Street Studio', '81st-street-studio', 'Museum',"
            "         'A children''s museum inside the Metropolitan Museum of Art',"
            "         'Free museum playroom with hands-on exhibits for kids')"
        ).lastrowid

        self.deli_id = self.conn.execute(
            "INSERT INTO places (name, slug, note) VALUES ('Katz''s Deli', 'katzs-deli', 'Pastrami on rye')"
        ).lastrowid

        self.conn.executemany(
            "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
            [(self.studio_id, list_id), (self.deli_id, list_id)],
        )
        self.conn.commit()

    def tearDown(self) -> None:
        """
        Tears down the app context and removes the temporary database file

        Args:
            None

        Returns:
            None
        """

        self.ctx.pop()

        if os.path.exists(self.db_path):
            os.remove(self.db_path)



# ========================================================================
#   The Catalog and Fingerprint
# ========================================================================

class CatalogTest(SemanticSearchTestBase):

    def test_catalog_includes_a_places_tags_and_summary(self) -> None:
        """
        A place's notes and summary make it into the catalog Claude reads
        """

        catalog = semantic_search._build_catalog(self.conn)

        self.assertIn("81st Street Studio", catalog)
        self.assertIn("Metropolitan Museum of Art", catalog)
        self.assertIn("playroom", catalog)

    def test_fingerprint_changes_when_a_place_is_edited(self) -> None:
        """
        Editing a place changes the fingerprint, so a stale cache entry self-invalidates
        """

        before = semantic_search._catalog_fingerprint(self.conn)

        self.conn.execute(
            "UPDATE places SET updated_at = datetime('now', '+1 hour') WHERE id = ?",
            (self.studio_id,),
        )
        self.conn.commit()

        after = semantic_search._catalog_fingerprint(self.conn)
        self.assertNotEqual(before, after)

    def test_a_multi_paragraph_note_stays_on_one_catalog_line(self) -> None:
        """
        An embedded newline in a place's own note can't be mistaken for a second entry
        """

        self.conn.execute(
            "UPDATE places SET review_summary = 'On the burger.\n\nQuiet restaurant.' WHERE id = ?",
            (self.deli_id,),
        )
        self.conn.commit()

        catalog = semantic_search._build_catalog(self.conn)
        ids     = {int(line.split(" | ", 1)[0]) for line in catalog.splitlines() if line}

        self.assertEqual(ids, {self.studio_id, self.deli_id})



# ========================================================================
#   The Cache
# ========================================================================

class CacheTest(SemanticSearchTestBase):

    def test_cache_round_trips_an_answer(self) -> None:
        """
        A cached answer comes back for the same query and library state
        """

        fingerprint = semantic_search._catalog_fingerprint(self.conn)
        semantic_search._cache_put(self.conn, "playground in the met", fingerprint,
                                    [self.studio_id], 0.01)

        cached = semantic_search._cache_get(self.conn, "playground in the met", fingerprint)
        self.assertEqual(cached, [self.studio_id])

    def test_cache_misses_under_a_different_fingerprint(self) -> None:
        """
        A library change invalidates a cached answer rather than serving it stale
        """

        fingerprint = semantic_search._catalog_fingerprint(self.conn)
        semantic_search._cache_put(self.conn, "playground in the met", fingerprint,
                                    [self.studio_id], 0.01)

        cached = semantic_search._cache_get(self.conn, "playground in the met", "stale:fingerprint")
        self.assertIsNone(cached)

    def test_recent_call_count_reflects_real_calls_only(self) -> None:
        """
        The rate limit counts cache writes (real calls), not an arbitrary number
        """

        self.assertEqual(semantic_search._recent_call_count(self.conn), 0)

        fingerprint = semantic_search._catalog_fingerprint(self.conn)
        semantic_search._cache_put(self.conn, "one query", fingerprint, [], 0.0)
        semantic_search._cache_put(self.conn, "another query", fingerprint, [], 0.0)

        self.assertEqual(semantic_search._recent_call_count(self.conn), 2)



# ========================================================================
#   Parsing Claude's Reply
# ========================================================================

class ParseIdsTest(unittest.TestCase):

    def test_keeps_only_ids_offered_in_the_catalog(self) -> None:
        """
        An id Claude names that was never in the catalog is dropped as a hallucination guard
        """

        ids = semantic_search._parse_ids('{"ids": [1, 2, 999]}', valid_ids={1, 2})
        self.assertEqual(ids, [1, 2])

    def test_keeps_order_and_drops_duplicates(self) -> None:
        """
        Reply order is preserved and a repeated id counts once
        """

        ids = semantic_search._parse_ids('{"ids": [2, 1, 2]}', valid_ids={1, 2})
        self.assertEqual(ids, [2, 1])

    def test_an_unparseable_reply_is_a_clean_miss(self) -> None:
        """
        Reply text with no JSON in it is reported as unparseable, not as an empty match
        """

        self.assertIsNone(semantic_search._parse_ids("I'm not sure.", valid_ids={1}))



# ========================================================================
#   The Full Match
# ========================================================================

class SemanticMatchIdsTest(SemanticSearchTestBase):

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

    def test_finds_a_place_whose_own_words_differ_from_the_query(self) -> None:
        """
        "playground in the met" resolves to 81st Street Studio, grounded in its real text
        """

        self._patch_client([self.studio_id])

        ids = semantic_search.semantic_match_ids(self.conn, "playground in the met", self.app.config)
        self.assertEqual(ids, [self.studio_id])

    def test_a_second_identical_query_is_served_from_cache(self) -> None:
        """
        An unchanged query never pays for a second call
        """

        fake = self._patch_client([self.studio_id])

        semantic_search.semantic_match_ids(self.conn, "playground in the met", self.app.config)
        semantic_search.semantic_match_ids(self.conn, "playground in the met", self.app.config)

        self.assertEqual(fake.messages.calls, 1)

    def test_no_api_key_skips_the_call_entirely(self) -> None:
        """
        With no key configured, the fallback reports it could not run, never an empty match
        """

        fake   = self._patch_client([self.studio_id])
        config = dict(self.app.config, ANTHROPIC_API_KEY="")

        result = semantic_search.semantic_match_ids(self.conn, "playground in the met", config)
        self.assertIsNone(result)
        self.assertEqual(fake.messages.calls, 0)

    def test_rate_limit_skips_the_call_without_erroring(self) -> None:
        """
        Once the hourly cap is reached, a new query is skipped rather than charged
        """

        fingerprint = semantic_search._catalog_fingerprint(self.conn)
        for i in range(semantic_search.RATE_LIMIT_PER_HOUR):
            semantic_search._cache_put(self.conn, f"query {i}", fingerprint, [], 0.0)

        fake   = self._patch_client([self.studio_id])
        result = semantic_search.semantic_match_ids(self.conn, "one query too many", self.app.config)

        self.assertIsNone(result)
        self.assertEqual(fake.messages.calls, 0)

    def test_a_genuine_no_match_is_a_real_empty_answer(self) -> None:
        """
        An empty reply is cached and returned as-is, not treated as a failure
        """

        self._patch_client([])

        result = semantic_search.semantic_match_ids(self.conn, "something nobody has", self.app.config)
        self.assertEqual(result, [])

    def test_over_budget_skips_the_call_and_emails_once(self) -> None:
        """
        Past the monthly cap, the fallback stops calling and sends one alert
        """

        fingerprint = semantic_search._catalog_fingerprint(self.conn)
        semantic_search._cache_put(self.conn, "already spent", fingerprint, [], 1000.0)

        sent          = []
        original_send = semantic_search.mail.send_email

        semantic_search.mail.send_email = lambda **kw: (sent.append(kw) or True)
        self.addCleanup(lambda: setattr(semantic_search.mail, "send_email", original_send))

        fake   = self._patch_client([self.studio_id])
        result = semantic_search.semantic_match_ids(self.conn, "a brand new query", self.app.config)

        self.assertIsNone(result)
        self.assertEqual(fake.messages.calls, 0)
        self.assertEqual(len(sent), 1)
        self.assertIn("annielytics.com", sent[0]["body"])

        # A second query past budget sends no second email
        semantic_search.semantic_match_ids(self.conn, "yet another query", self.app.config)
        self.assertEqual(len(sent), 1)



if __name__ == "__main__":
    unittest.main()