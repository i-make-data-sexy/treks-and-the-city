# ========================================================================
#   About This File
# ========================================================================

"""
Tests the linkify filter.

Covers the three things a saved note can turn into a link: a bare
http(s) address, a credited @handle, and a [words](address) link
written by the note editor's Ctrl-K / Command-K shortcut. Everything
else in a note has to stay plain, escaped text.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app             import create_app
from services.config import Config



# ========================================================================
#   Linkify
# ========================================================================

class LinkifyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        """
        Builds a throwaway app once, just to read its linkify filter off it

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        cls.db_path = path

        class TestingConfig(Config):
            TESTING       = True
            DATABASE_PATH = path

        app         = create_app(TestingConfig)
        cls.linkify = staticmethod(app.jinja_env.filters["linkify"])

    @classmethod
    def tearDownClass(cls) -> None:
        """
        Removes the throwaway database file

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(cls.db_path):
            os.remove(cls.db_path)

    def test_a_written_link_shows_its_own_words_and_opens_in_a_new_tab(self) -> None:
        """
        The [words](address) form Ctrl-K inserts becomes an anchor showing the words

        Args:
            None

        Returns:
            None
        """

        html = str(self.linkify(
            "Great pics from [Ian NYC](https://www.facebook.com/watch/?v=108)."))
        self.assertIn(
            '<a href="https://www.facebook.com/watch/?v=108" target="_blank" '
            'rel="noopener" class="note-link">Ian NYC</a>',
            html,
        )
        # The period belongs to the sentence, not the link
        self.assertTrue(html.endswith("</a>."))

    def test_a_bare_address_links_without_its_closing_punctuation(self) -> None:
        """
        A pasted address is linked too, with the sentence's period left outside it

        Args:
            None

        Returns:
            None
        """

        html = str(self.linkify("Video at https://youtu.be/abc."))
        self.assertIn('<a href="https://youtu.be/abc" target="_blank"', html)
        self.assertTrue(html.endswith("</a>."))

    def test_a_long_bare_address_shows_its_domain_rather_than_the_whole_path(self) -> None:
        """
        A long pasted address shows a short domain label, with the full URL still in the href

        Args:
            None

        Returns:
            None
        """

        url  = "https://www.example.com/some/really/long/path/that/keeps/going/and/going"
        html = str(self.linkify("Reel: %s" % url))
        self.assertIn('href="%s"' % url, html)
        self.assertIn(">example.com</a>", html)

    def test_a_credited_handle_links_to_its_instagram_profile(self) -> None:
        """
        An @handle links to the matching Instagram profile

        Args:
            None

        Returns:
            None
        """

        html = str(self.linkify("Spot from @some.handle"))
        self.assertIn(
            '<a href="https://www.instagram.com/some.handle/" target="_blank" '
            'rel="noopener" class="note-link">@some.handle</a>',
            html,
        )

    def test_everything_else_stays_escaped(self) -> None:
        """
        Markup in the note shows as text, and a javascript: address never becomes a link

        Args:
            None

        Returns:
            None
        """

        html = str(self.linkify("<b>salt</b> [click](javascript:alert(1)) & pepper"))
        self.assertNotIn("<b>", html)
        self.assertIn("&lt;b&gt;", html)
        self.assertNotIn("<a", html)
        self.assertIn("&amp; pepper", html)

    def test_a_written_links_url_can_carry_a_query_string(self) -> None:
        """
        An & inside a written link's address doesn't break the href or get double-escaped

        Args:
            None

        Returns:
            None
        """

        html = str(self.linkify(
            "[This restaurant](https://example.com/a?x=1&y=2) was great."))
        self.assertIn('href="https://example.com/a?x=1&amp;y=2"', html)

    def test_line_breaks_in_the_note_survive_the_filter(self) -> None:
        """
        A paragraph break in a note survives linking

        Args:
            None

        Returns:
            None
        """

        html = str(self.linkify("First paragraph.\n\nSecond paragraph."))
        self.assertIn("\n\n", html)

    def test_empty_notes_link_nothing(self) -> None:
        """
        A missing or blank note renders as nothing rather than the word None

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(str(self.linkify(None)), "")
        self.assertEqual(str(self.linkify("")), "")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()