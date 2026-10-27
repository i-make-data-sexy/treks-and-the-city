# ========================================================================
#   About This File
# ========================================================================

"""
Tests the note_preview filter.

Covers the plain-text sibling of linkify: the same three link shapes a
saved note can carry, reduced to readable text instead of anchors, then
trimmed to a tooltip-length opening line. Used by the note badge's
data-tip so a listing's tooltip shows the start of its own note.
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
#   Note Preview
# ========================================================================

class NotePreviewTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        """
        Builds a throwaway app once, just to read its note_preview filter off it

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

        app              = create_app(TestingConfig)
        cls.note_preview = staticmethod(app.jinja_env.filters["note_preview"])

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

    def test_plain_text_passes_through_unchanged(self) -> None:
        """
        A note with no link shows as its own opening words

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self.note_preview("A cozy spot, great for brunch."),
            "A cozy spot, great for brunch.",
        )

    def test_a_written_link_shows_only_its_own_words(self) -> None:
        """
        The [words](address) form keeps the words and drops the address

        Args:
            None

        Returns:
            None
        """

        preview = self.note_preview(
            "Check their Reel [here](https://www.instagram.com/reel/abc123/) before you go.")
        self.assertEqual(preview, "Check their Reel here before you go.")
        self.assertNotIn("instagram.com", preview)

    def test_a_long_bare_address_shows_its_domain_rather_than_the_whole_path(self) -> None:
        """
        A long pasted address shrinks to its domain, same as linkify's own label

        Args:
            None

        Returns:
            None
        """

        url     = "https://www.example.com/some/really/long/path/that/keeps/going/and/going"
        preview = self.note_preview("Menu is at %s for now." % url)
        self.assertIn("example.com", preview)
        self.assertNotIn(url, preview)

    def test_a_credited_handle_stays_as_its_own_handle(self) -> None:
        """
        An @handle reads as plain text, with no profile address attached

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(
            self.note_preview("Spot from @some.handle"),
            "Spot from @some.handle",
        )

    def test_a_long_note_trims_at_a_word_boundary_with_an_ellipsis(self) -> None:
        """
        A note past the limit cuts cleanly at a space and ends with an ellipsis

        Args:
            None

        Returns:
            None
        """

        preview = self.note_preview("Word boundary check here, " * 10, limit=50)
        self.assertLessEqual(len(preview), 51)
        self.assertTrue(preview.endswith("…"))
        self.assertFalse(preview.endswith(" …"))

    def test_a_short_note_keeps_its_own_length_with_no_ellipsis(self) -> None:
        """
        A note under the limit is returned whole, with nothing trimmed off

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self.note_preview("Short note.", limit=50), "Short note.")

    def test_empty_notes_preview_as_nothing(self) -> None:
        """
        A missing or blank note previews as nothing rather than the word None

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self.note_preview(None), "")
        self.assertEqual(self.note_preview(""), "")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()