# ========================================================================
#   About This File
# ========================================================================

"""
Locks down step 13's canonical, robots, and literal-prefix rules.

Confirms the 404 page carries no canonical and no og:url, every
signed-in and admin page is noindex while every other public page
keeps its own canonical, a public page's canonical is absolute and
starts with the production prefix when reached through the
production Host and SCRIPT_NAME nginx and gunicorn supply, and the
literal URL prefix never reappears in a non-comment line outside its
two named exceptions.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services.db     import get_db



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    """
    Runs as production would (DEBUG off), with an isolated, throwaway database
    """

    TESTING             = True
    DEBUG               = False
    DATABASE_PATH       = None    # Set per-test, before create_app() runs
    SECRET_KEY          = "a-real-generated-value-for-this-test-run"
    ANTHROPIC_API_KEY   = ""
    GOOGLE_MAPS_API_KEY = ""
    ADMIN_EMAILS        = {"admin@example.com"}
    CHAT_EMAILS         = {"chat@example.com"}

    WTF_CSRF_ENABLED = False


PRODUCTION_ENVIRON = {
    "HTTP_HOST":   "www.annielytics.com",
    "SCRIPT_NAME": "/tools/treks-and-the-city",
}


class UrlPrefixTestBase(unittest.TestCase):
    """
    Shared setup only, with no tests of its own
    """

    def setUp(self) -> None:
        """
        Builds a temporary database, a test client, and one list, place, and walk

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
            conn = get_db()
            conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
            )
            conn.execute(
                "INSERT INTO places (name, slug) VALUES ('My Place', 'my-place')"
            )
            conn.execute(
                "INSERT INTO walks (name, slug) VALUES ('My Walk', 'my-walk')"
            )
            conn.commit()

    def tearDown(self) -> None:
        """
        Removes the temporary database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self) -> None:
        """
        Signs the test client in as admin

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

    def _meta(self, html: str, attr: str, value: str) -> re.Match | None:
        """
        Searches rendered HTML for one meta or link attribute's value

        Args:
            html (str): The rendered page
            attr (str): "rel" or "property" or "name"
            value (str): The attribute's expected value, e.g. "canonical"

        Returns:
            re.Match | None: The match against the tag's href/content, or None
        """

        pattern = rf'{attr}="{value}"\s+(?:href|content)="([^"]*)"'
        return re.search(pattern, html)



# ========================================================================
#   The 404 Page
# ========================================================================

class NotFoundPageTest(UrlPrefixTestBase):
    """
    The 404 page carries no canonical and no og:url
    """

    def test_the_404_page_renders_no_canonical_and_no_og_url(self) -> None:
        """
        Confirms neither meta tag appears on a page that resolved to nothing

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/no-such-page/")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 404)
        self.assertIsNone(self._meta(html, "rel", "canonical"))
        self.assertIsNone(self._meta(html, "property", "og:url"))



# ========================================================================
#   Signed-In and Admin Pages
# ========================================================================

class SignedInPagesAreNoindexTest(UrlPrefixTestBase):
    """
    Every page only a signed-in visitor ever reaches stays out of search
    """

    def _signed_in_page_routes(self) -> list[str]:
        """
        Lists every page template that renders only behind a login

        Args:
            None

        Returns:
            list[str]: GET paths, with the fixture's own slugs filled in
        """

        return [
            "/capture/",
            "/closures/",
            "/lists/",
            "/lists/my-list/edit/",
            "/review/",
            "/tags/",
            "/listing/my-place/edit",
            "/manage/quick-add/",
            "/manage/chat-usage/",
            "/import/",
            "/admin/no-pin/",
            "/admin/link-sweep/",
            "/walks/my-walk/edit/",
            "/chat/",
            "/chat/history/",
        ]

    def test_every_signed_in_page_is_noindex(self) -> None:
        """
        Confirms robots says noindex, follow on every signed-in-only page

        Args:
            None

        Returns:
            None
        """

        self._login()
        for path in self._signed_in_page_routes():
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                robots = self._meta(resp.get_data(as_text=True), "name", "robots")
                self.assertIsNotNone(robots, f"{path} has no robots meta tag")
                self.assertEqual(robots.group(1), "noindex, follow")



# ========================================================================
#   Public Pages Keep Their Own Canonical
# ========================================================================

class PublicCanonicalTest(UrlPrefixTestBase):
    """
    A public page's canonical is absolute and carries the production prefix
    """

    def test_public_pages_canonical_is_absolute_under_the_production_host(self) -> None:
        """
        Confirms the canonical starts with the production Host and prefix

        Args:
            None

        Returns:
            None
        """

        expected_start = "https://www.annielytics.com/tools/treks-and-the-city"

        for path in ("/", "/listing/my-place/", "/walks/my-walk/", "/?list=my-list"):
            with self.subTest(path=path):
                resp      = self.client.get(path, environ_overrides=dict(PRODUCTION_ENVIRON))
                html      = resp.get_data(as_text=True)
                canonical = self._meta(html, "rel", "canonical")
                self.assertIsNotNone(canonical, f"{path} has no canonical link")
                self.assertTrue(canonical.group(1).startswith(expected_start))

                robots = self._meta(html, "name", "robots")
                self.assertEqual(robots.group(1), "index, follow")

    def test_a_signed_in_visit_to_a_public_page_still_indexes(self) -> None:
        """
        Confirms being signed in does not noindex a page anyone can reach

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp   = self.client.get("/")
        robots = self._meta(resp.get_data(as_text=True), "name", "robots")
        self.assertEqual(robots.group(1), "index, follow")



# ========================================================================
#   The Literal Prefix
# ========================================================================

ALLOWED_FILES = {
    "scripts/deploy.py",             # Curls the running server by its mounted path
    "scripts/url-list/capture.py",   # Documents the --prefix gunicorn itself needs
    "services/semantic_search.py",   # Emails a budget alert outside any request
    "tests/test_url_prefix.py",      # Needs it to know what to look for
}

LITERAL_PREFIX = "/tools/treks-and-the-city"

# A whole line that is only a comment
COMMENT_LINE = re.compile(r'^\s*(//|/\*|\*|\{#|<!--)')


class LiteralPrefixTest(unittest.TestCase):
    """
    The literal URL prefix stays out of the code that would hardcode it
    """

    def test_no_python_string_outside_the_named_exceptions_has_the_prefix(self) -> None:
        """
        Walks every tracked .py file's own AST for a string constant carrying it

        Args:
            None

        Returns:
            None
        """

        import ast

        repo_root = Path(__file__).resolve().parent.parent
        offenders = []

        for path in repo_root.rglob("*.py"):
            if "venv" in path.parts:
                continue

            relative = path.relative_to(repo_root).as_posix()
            if relative in ALLOWED_FILES:
                continue

            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and LITERAL_PREFIX in node.value):
                    offenders.append(f"{relative}:{node.lineno}")

        self.assertEqual(offenders, [])

    def test_no_non_comment_html_or_js_line_has_the_prefix(self) -> None:
        """
        A comment can be excluded by its own syntax; a template or script can't, via AST

        Args:
            None

        Returns:
            None
        """

        repo_root = Path(__file__).resolve().parent.parent
        offenders = []

        for pattern in ("**/*.html", "**/*.js"):
            for path in repo_root.glob(pattern):
                if "venv" in path.parts or "node_modules" in path.parts:
                    continue

                relative = path.relative_to(repo_root).as_posix()
                for lineno, line in enumerate(path.read_text().splitlines(), start=1):
                    if LITERAL_PREFIX in line and not COMMENT_LINE.match(line):
                        offenders.append(f"{relative}:{lineno}")

        self.assertEqual(offenders, [])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()