"""
Covers the branded 404 page for a URL that matches no route.

2026-09-21: an unmatched URL used to crash instead of rendering the 404
page. base.html builds a canonical link with canonical_url(), which calls
url_for(request.endpoint), and a request that matched no route has no
endpoint, so Flask raised a TypeError and the visitor got a bare 500. The
only 404 that ever rendered was place_detail()'s stale-slug case, since
that request had matched a route. Run this before touching
canonical_url(), register_error_pages(), or the page_heading and
canonical_link blocks in base.html.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run
    """

    TESTING = True
    DATABASE_PATH = None  # Set per-test, before create_app() runs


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

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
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
        html = self._html("/no-such-page-anywhere/")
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
        html = self._html("/no-such-page-anywhere/")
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


if __name__ == "__main__":
    unittest.main()
