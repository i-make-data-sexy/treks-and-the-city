# ========================================================================
#   About This File
# ========================================================================

"""
Covers the search box's own "did you mean" correction: the character
scoring in services/search_suggest.py, and its wiring into the search
box's thin-match branch in blueprints/main/map_routes.py. Follows
tests/test_semantic_search_fallback_route.py's pattern for an isolated
database and a faked Anthropic client, so a misspelled query never
makes a real network call.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

# Local
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services.db     import get_db
from services        import search_suggest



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
    Stands in for client.messages, always handing back the same reply.
    """

    def __init__(self, reply_ids: list) -> None:
        self.reply_ids = reply_ids

    def create(self, **kwargs) -> FakeResponse:
        """
        Returns the canned reply instead of calling Anthropic

        Args:
            **kwargs: Whatever semantic_match_ids passed to messages.create, unused here

        Returns:
            FakeResponse: The canned reply this fake was built with
        """

        return FakeResponse(self.reply_ids)


class FakeAnthropicClient:
    """
    Stands in for anthropic.Anthropic, so no test makes a real call.
    """

    def __init__(self, reply_ids: list, **kwargs) -> None:
        self.messages = FakeMessages(reply_ids)



# ========================================================================
#   Name Similarity
# ========================================================================

class NameSimilarityTest(unittest.TestCase):
    """
    Pins down how alike a search box query and a place name score.
    """

    def test_a_couple_of_swapped_letters_scores_well_above_cutoff(self) -> None:
        """
        "teh garrett" reads as close to "The Garret"
        """

        score = search_suggest.name_similarity("teh garrett", "The Garret")
        self.assertGreater(score, search_suggest.SUGGEST_CUTOFF)

    def test_an_unrelated_name_scores_far_below_cutoff(self) -> None:
        """
        A name sharing almost nothing with the query scores low
        """

        score = search_suggest.name_similarity("teh garrett", "Riverside Park")
        self.assertLess(score, search_suggest.SUGGEST_CUTOFF)

    def test_a_short_typo_still_matches_a_longer_suffixed_name(self) -> None:
        """
        "stabucks" reads as close to "Starbucks", even inside "Starbucks Reserve"
        """

        score = search_suggest.name_similarity("stabucks", "Starbucks Reserve")
        self.assertGreater(score, search_suggest.SUGGEST_CUTOFF)



# ========================================================================
#   Suggest Query
# ========================================================================

class SuggestQueryTest(unittest.TestCase):
    """
    Covers suggest_query() against a throwaway database.
    """

    def setUp(self) -> None:
        """
        Builds a temporary database and opens a standalone connection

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

        with self.app.app_context():
            self.conn    = get_db()
            self.list_id = self.conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
            ).lastrowid
            self.conn.commit()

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

    def _add_place(self, name: str, slug: str) -> int:
        """
        Inserts one minimal place row, on the shared list

        Args:
            name (str): The place's name
            slug (str): Its unique URL slug

        Returns:
            int: The new place's row id
        """

        with self.app.app_context():
            conn     = get_db()
            place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES (?, ?)", (name, slug)
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, self.list_id),
            )
            conn.commit()
            return place_id

    def test_a_misspelled_name_is_the_only_suggestion(self) -> None:
        """
        A clear, unambiguous typo offers the correctly spelled name
        """

        self._add_place("The Garret", "the-garret")
        self._add_place("Riverside Park", "riverside-park")

        with self.app.app_context():
            suggestion = search_suggest.suggest_query(get_db(), "teh garrett", [])

        self.assertEqual(suggestion, {"name": "The Garret"})

    def test_a_place_already_matched_is_never_suggested_again(self) -> None:
        """
        Excluding an id from matched_ids keeps it from being offered, even when its name scores well
        """

        garret_id = self._add_place("The Garret", "the-garret")

        with self.app.app_context():
            suggestion = search_suggest.suggest_query(get_db(), "teh garrett", [garret_id])

        self.assertIsNone(suggestion)

    def test_two_identically_named_places_offer_nothing(self) -> None:
        """
        A tie between two candidates is too ambiguous to guess at
        """

        self._add_place("Taco Town", "taco-town-1")
        self._add_place("Taco Town", "taco-town-2")

        with self.app.app_context():
            suggestion = search_suggest.suggest_query(get_db(), "tac0 town", [])

        self.assertIsNone(suggestion)

    def test_a_removed_place_is_never_suggested(self) -> None:
        """
        A place marked excluded doesn't surface, since it isn't shown anywhere
        """

        with self.app.app_context():
            conn     = get_db()
            place_id = conn.execute(
                "INSERT INTO places (name, slug, excluded) VALUES ('The Garret', 'the-garret', 1)"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, self.list_id),
            )
            conn.commit()

            suggestion = search_suggest.suggest_query(conn, "teh garrett", [])

        self.assertIsNone(suggestion)

    def test_an_empty_query_offers_nothing(self) -> None:
        """
        A blank query has nothing to compare, so nothing comes back
        """

        self._add_place("The Garret", "the-garret")

        with self.app.app_context():
            suggestion = search_suggest.suggest_query(get_db(), "", [])

        self.assertIsNone(suggestion)



# ========================================================================
#   The Search Box's Did You Mean
# ========================================================================

class DidYouMeanSearchRouteTest(unittest.TestCase):
    """
    Covers the "did you mean" banner's wiring on the search page itself.
    """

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
            conn         = get_db()
            self.list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
            ).lastrowid
            self.garret_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('The Garret', 'the-garret')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (self.garret_id, self.list_id),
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

    def _patch_client(self, reply_ids: list) -> None:
        """
        Swaps in a fake Anthropic client for the duration of one test

        Args:
            reply_ids (list): The place ids the fake fallback should hand back

        Returns:
            None
        """

        import anthropic

        fake                  = FakeAnthropicClient(reply_ids)
        self._original_client = anthropic.Anthropic
        anthropic.Anthropic   = lambda **kw: fake
        self.addCleanup(self._restore_client)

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

    def test_a_misspelled_search_with_no_other_results_offers_it_in_the_modal(self) -> None:
        """
        "teh garrett" finds nothing else, so the empty-results modal offers The Garret
        """

        self._patch_client([])

        response = self.client.get("/?q=teh+garrett")
        body     = response.get_data(as_text=True)

        self.assertIn('id="empty-results-suggest-link"', body)
        self.assertIn("The Garret", body)
        self.assertNotIn('class="wrap search-suggest"', body)

    def test_following_the_modal_suggestion_finds_the_place(self) -> None:
        """
        Clicking the modal's suggestion runs the corrected search and shows the place
        """

        self._patch_client([])

        first = self.client.get("/?q=teh+garrett").get_data(as_text=True)
        href  = re.search(r'id="empty-results-suggest-link" href="([^"]+)"', first).group(1)

        body = self.client.get(href).get_data(as_text=True)
        self.assertIn("The Garret", body)

    def test_a_misspelled_search_alongside_other_results_offers_it_as_a_banner(self) -> None:
        """
        A query with some other results shows the correction as a banner, not the modal
        """

        with self.app.app_context():
            conn    = get_db()
            park_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Riverside Park', 'riverside-park')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (park_id, self.list_id),
            )
            conn.commit()

        self._patch_client([park_id])

        response = self.client.get("/?q=teh+garrett")
        body     = response.get_data(as_text=True)

        self.assertIn('class="wrap search-suggest"', body)
        self.assertIn("The Garret", body)
        self.assertIn("Riverside Park", body)
        self.assertNotIn('id="empty-results-suggest-link"', body)

    def test_a_query_already_showing_the_place_offers_nothing(self) -> None:
        """
        A query that already matches by name never also gets a correction
        """

        self._patch_client([])

        response = self.client.get("/?q=Garret")
        body     = response.get_data(as_text=True)

        self.assertIn("The Garret", body)
        self.assertNotIn("Did you mean", body)

    def test_a_query_the_ai_fallback_already_found_offers_nothing(self) -> None:
        """
        Once the semantic fallback has already surfaced the place, the correction is redundant
        """

        self._patch_client([self.garret_id])

        response = self.client.get("/?q=cozy+rooftop+spot")
        body     = response.get_data(as_text=True)

        self.assertIn("The Garret", body)
        self.assertNotIn("Did you mean", body)

    def test_an_abundant_literal_match_is_never_even_checked(self) -> None:
        """
        Enough literal hits already never pay for the did-you-mean lookup
        """

        with self.app.app_context():
            conn = get_db()
            for i in range(5):
                conn.execute(
                    "INSERT INTO places (name, slug, note) VALUES "
                    f"('Riverside Park {i}', 'riverside-park-{i}', 'A park by the river')"
                )
            conn.commit()

        self._patch_client([])

        with mock.patch.object(search_suggest, "suggest_query") as suggest:
            response = self.client.get("/?q=Park")

        self.assertEqual(response.status_code, 200)
        suggest.assert_not_called()

    def test_a_failing_lookup_still_serves_the_search_page(self) -> None:
        """
        An error inside the did-you-mean lookup leaves an ordinary page, not a 500
        """

        self._patch_client([])

        with mock.patch.object(search_suggest, "suggest_query", side_effect=RuntimeError("boom")):
            response = self.client.get("/?q=teh+garrett")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Did you mean", response.get_data(as_text=True))



if __name__ == "__main__":
    unittest.main()