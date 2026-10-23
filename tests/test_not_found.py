# ========================================================================
#   About This File
# ========================================================================

"""
Covers the branded 404 page for a URL that matches no route.

base.html builds a canonical link with canonical_url(), which calls
url_for(request.endpoint), and a request that matched no route has no
endpoint, so Flask would otherwise raise a TypeError and the visitor
would get a bare 500. Run this before touching canonical_url(),
register_error_pages(), or the page_heading and canonical_link blocks
in base.html.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest
from unittest import mock



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import db, slugs



# ========================================================================
#   Fakes
# ========================================================================

class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run
    """

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs



# ========================================================================
#   The 404 Page
# ========================================================================

class NotFoundPageTest(unittest.TestCase):
    """
    Asserts what an unmatched URL and a stale place slug render
    """

    def setUp(self) -> None:
        """
        Builds a test app on a throwaway database

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # Let sqlite create it fresh
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        """
        Deletes the throwaway database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _html(self, path: str) -> str:
        """
        Fetches a URL and returns its body as text

        Args:
            path (str): The URL path to request

        Returns:
            str: The response body
        """

        return self.client.get(path).get_data(as_text=True)

    def test_an_unmatched_url_returns_a_404_and_not_a_crash(self) -> None:
        """
        Confirms a URL that matches no route answers 404 with the branded page

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/no-such-page-anywhere/")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("You've wandered off the trail.", resp.get_data(as_text=True))

    def test_the_page_carries_the_headline_once(self) -> None:
        """
        Confirms the page has exactly one H1, the hero headline, and not the shared heading band

        Args:
            None

        Returns:
            None
        """

        html = self._html("/no-such-page-anywhere/")
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn('class="off-trail-title"', html)

    def test_the_page_stays_out_of_the_index_and_names_no_canonical(self) -> None:
        """
        Confirms a 404 is noindex and does not claim a canonical address

        Args:
            None

        Returns:
            None
        """

        html = self._html("/no-such-page-anywhere/")
        self.assertIn("noindex", html)
        self.assertNotIn('rel="canonical"', html)

    def test_the_search_field_sends_its_query_to_the_home_screen(self) -> None:
        """
        Confirms the field is a GET form to the home screen with the q parameter and a real label

        Args:
            None

        Returns:
            None
        """

        html = self._html("/no-such-page-anywhere/")
        self.assertIn('method="get"', html)
        self.assertIn('name="q"', html)
        self.assertIn('placeholder="Shortcut back to the trail"', html)
        self.assertIn('<label class="visually-hidden" for="off-trail-q">', html)

    def test_there_is_one_way_back_and_it_is_not_duplicated(self) -> None:
        """
        Confirms the page carries a single Back to the trailhead button and no second one that does the same job

        Args:
            None

        Returns:
            None
        """

        html    = self._html("/no-such-page-anywhere/")
        actions = html.split('class="off-trail-actions"', 1)[1].split("</div>", 1)[0]
        self.assertEqual(actions.count("<a "), 1)
        self.assertIn("Back to the trailhead", actions)

    def test_the_way_back_button_leads_with_a_hiker_hidden_from_readers(self) -> None:
        """
        Confirms the hiker image comes before the label and is decorative so the label is not read twice

        Args:
            None

        Returns:
            None
        """

        html    = self._html("/no-such-page-anywhere/")
        actions = html.split('class="off-trail-actions"', 1)[1].split("</a>", 1)[0]
        self.assertIn("img/hiker.svg", actions)
        self.assertIn('alt=""', actions)
        self.assertIn("<span>Back to the trailhead</span>", actions)
        self.assertLess(actions.index("<img"), actions.index("<span>"))

    def test_the_hiker_file_is_served(self) -> None:
        """
        Confirms the hiker image the button points at exists and is served as an SVG

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/static/img/hiker.svg")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("svg", resp.content_type)
        resp.close()

    def test_the_map_is_described_for_a_screen_reader(self) -> None:
        """
        Confirms the drawing carries a role and a title so it is not silent

        Args:
            None

        Returns:
            None
        """

        html = self._html("/no-such-page-anywhere/")
        self.assertIn('role="img"', html)
        self.assertIn("A topographic map.", html)

    def test_a_stale_place_slug_gets_the_same_page(self) -> None:
        """
        Confirms a listing URL that no longer resolves renders the same 404 page

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/listing/a-place-that-was-removed/")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("You've wandered off the trail.", resp.get_data(as_text=True))

    def test_canonical_url_falls_back_to_the_site_root_without_an_endpoint(self) -> None:
        """
        Confirms canonical_url() answers with the site root when the request matched no route

        Args:
            None

        Returns:
            None
        """

        with self.app.test_request_context("/no-such-page-anywhere/"):
            context = {}
            self.app.update_template_context(context)
            url = context["canonical_url"]()
        self.assertTrue(url.endswith("/"))
        self.assertNotIn("no-such-page-anywhere", url)

    def test_a_real_page_still_builds_its_own_canonical(self) -> None:
        """
        Confirms the guard did not change the canonical of a page that has an endpoint

        Args:
            None

        Returns:
            None
        """

        with self.app.test_request_context("/auth/login/"):
            context = {}
            self.app.update_template_context(context)
            url = context["canonical_url"]()
        self.assertTrue(url.endswith("/auth/login/"))



# ========================================================================
#   Did You Mean Suggestions
# ========================================================================

class DidYouMeanTest(unittest.TestCase):
    """
    The 404 page suggests a likely listing only when it is not guessing
    """

    PLACES = (
        ("Liz's Book Bar", "lizs-book-bar", 0),
        ("The Grand Feast", "the-grand-feast", 0),
        ("53rd Street Library", "53rd-street-library", 0),
        ("58th Street Library", "58th-street-library", 0),
        ("Removed Cafe", "removed-cafe", 1),
    )

    def setUp(self) -> None:
        """
        Builds a test app on a throwaway database seeded with a few places, one of them removed

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # Let sqlite create it fresh
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            for name, slug, excluded in self.PLACES:
                conn.execute(
                    "INSERT INTO places (name, lat, lng, excluded, review_status, slug) "
                    "VALUES (?, 40.73, -73.99, ?, 'accepted', ?)",
                    (name, excluded, slug),
                )
            conn.commit()
            conn.close()

    def tearDown(self) -> None:
        """
        Deletes the throwaway database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _html(self, path: str) -> str:
        """
        Fetches a URL and returns its body as text

        Args:
            path (str): The URL path to request

        Returns:
            str: The response body
        """

        return self.client.get(path).get_data(as_text=True)

    def test_a_mistyped_slug_is_matched_to_the_place_it_meant(self) -> None:
        """
        Confirms a slug missing a letter offers the real place and links to its page

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/listing/liz-book-bar/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Did you mean", html)
        self.assertIn("Liz&#39;s Book Bar", html)
        self.assertIn('href="/listing/lizs-book-bar/"', html)

    def test_the_suggested_link_leads_to_a_real_page(self) -> None:
        """
        Confirms following the suggestion reaches the place and not another 404

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self.client.get("/listing/lizs-book-bar/").status_code, 200)

    def test_a_slug_that_fits_several_places_offers_nothing(self) -> None:
        """
        Confirms a slug that matches two numbered libraries about equally is not guessed at

        Args:
            None

        Returns:
            None
        """

        html = self._html("/listing/street-library/")
        self.assertNotIn("Did you mean", html)

    def test_a_removed_place_is_never_suggested(self) -> None:
        """
        Confirms a place that has been removed is not offered, since it would lead to another 404

        Args:
            None

        Returns:
            None
        """

        html = self._html("/listing/removed-cafes/")
        self.assertNotIn("Did you mean", html)
        self.assertNotIn("Removed Cafe", html)

    def test_an_unrelated_slug_offers_nothing(self) -> None:
        """
        Confirms a slug like a bot's probe gets the plain 404 and no suggestion

        Args:
            None

        Returns:
            None
        """

        self.assertNotIn("Did you mean", self._html("/listing/wp-admin/"))

    def test_a_404_that_is_not_a_listing_offers_nothing(self) -> None:
        """
        Confirms only a stale place link gets a suggestion, and an unmatched URL does not

        Args:
            None

        Returns:
            None
        """

        self.assertNotIn("Did you mean", self._html("/no-such-page-anywhere/"))

    def test_a_failing_lookup_still_serves_the_404(self) -> None:
        """
        Confirms an error inside the suggestion lookup leaves a 404 page and does not become a 500

        Args:
            None

        Returns:
            None
        """

        with mock.patch.object(slugs, "suggest_place", side_effect=RuntimeError("boom")):
            resp = self.client.get("/listing/liz-book-bar/")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("You've wandered off the trail.", resp.get_data(as_text=True))
        self.assertNotIn("Did you mean", resp.get_data(as_text=True))


class SlugSimilarityTest(unittest.TestCase):
    """
    Pins down how alike two slugs score
    """

    def test_identical_slugs_score_one(self) -> None:
        """
        Confirms the same slug scores a perfect match

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(slugs.slug_similarity("the-grand-feast", "the-grand-feast"), 1.0)

    def test_a_numeric_suffix_does_not_count_as_a_word(self) -> None:
        """
        Confirms the number that separates two same-named places is ignored when comparing words

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(slugs._slug_tokens("the-grand-feast-2"), {"the", "grand", "feast"})

    def test_a_renamed_place_still_scores_high_on_shared_words(self) -> None:
        """
        Confirms a name that gained a word is recognised even though most characters changed

        Args:
            None

        Returns:
            None
        """

        score = slugs.slug_similarity("union-square-greenmarket", "union-square-greenmarket-market")
        self.assertGreaterEqual(score, slugs.SUGGEST_CUTOFF)

    def test_unrelated_slugs_score_low(self) -> None:
        """
        Confirms two names with nothing in common fall well under the cutoff

        Args:
            None

        Returns:
            None
        """

        self.assertLess(slugs.slug_similarity("wp-admin", "the-grand-feast"), slugs.SUGGEST_CUTOFF)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()