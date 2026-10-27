# ========================================================================
#   About This File
# ========================================================================

"""
Tests joining and writing notes.

The note is the one thing in the library written entirely by hand, so
these cover the two ways an automatic write could damage one: losing
what was just typed, and piling up the same words on every repeat.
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
from services        import notes
from services.db     import get_db



# ========================================================================
#   Merging Notes
# ========================================================================

class MergeTest(unittest.TestCase):
    """Checks merge(), a pure function, so it needs no database."""

    def test_a_first_note_is_written_as_is(self) -> None:
        """
        Checks that a first note is written unchanged

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge(None, "Great birria tacos")
        self.assertEqual(text, "Great birria tacos")
        self.assertFalse(appended)

    def test_a_blank_incoming_note_leaves_the_existing_one_alone(self) -> None:
        """
        Checks that a blank incoming note leaves the existing note alone

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge("Great birria tacos", "")
        self.assertEqual(text, "Great birria tacos")
        self.assertFalse(appended)

    def test_a_second_note_is_appended_rather_than_dropped(self) -> None:
        """
        Checks that a second note is appended rather than dropped

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge("Great birria tacos", "Cash only, closes at 9")
        self.assertEqual(text, "Great birria tacos\n\nCash only, closes at 9")
        self.assertTrue(appended)

    def test_the_same_note_twice_is_not_appended_twice(self) -> None:
        """
        Checks that the same note is not appended twice

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge("Great birria tacos", "Great birria tacos")
        self.assertEqual(text, "Great birria tacos")
        self.assertFalse(appended)

    def test_a_note_already_contained_in_the_existing_one_is_not_appended(self) -> None:
        """
        Checks that a note already contained in the existing one is not appended

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge(
            "Great birria tacos\n\nCash only", "Cash only")
        self.assertEqual(text, "Great birria tacos\n\nCash only")
        self.assertFalse(appended)

    def test_surrounding_whitespace_does_not_make_a_note_look_new(self) -> None:
        """
        Checks that surrounding whitespace does not make a repeated note look new

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge("Great birria tacos", "  Great birria tacos  ")
        self.assertFalse(appended)
        self.assertEqual(text, "Great birria tacos")

    def test_two_blanks_stay_blank(self) -> None:
        """
        Checks that merging two empty notes gives an empty note

        Args:
            None

        Returns:
            None
        """

        text, appended = notes.merge(None, None)
        self.assertEqual(text, "")
        self.assertFalse(appended)



# ========================================================================
#   Saving Notes
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None


class SaveTest(unittest.TestCase):

    def setUp(self) -> None:
        """
        Creates a temporary database with one place and a note before each test

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config   = type("C", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, note) "
                "VALUES ('Birria-Landia', 'birria-landia', 'Great birria tacos')")
            self.place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'birria-landia'").fetchone()["id"]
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

    def test_it_writes_the_note(self) -> None:
        """
        Checks that saving writes the note to the place

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            self.assertTrue(notes.save(conn, self.place_id, "Cash only"))
            row = conn.execute(
                "SELECT note FROM places WHERE id = ?", (self.place_id,)).fetchone()
            self.assertEqual(row["note"], "Cash only")

    def test_the_search_index_moves_with_the_text(self) -> None:
        """
        Checks that the search index follows the saved note text

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            notes.save(conn, self.place_id, "Great birria tacos")
            self.assertIsNotNone(conn.execute(
                "SELECT rowid FROM places_fts WHERE places_fts MATCH 'tacos'"
            ).fetchone())

            notes.save(conn, self.place_id, "Closes at nine on Sundays")

            hit = conn.execute(
                "SELECT rowid FROM places_fts WHERE places_fts MATCH 'Sundays'"
            ).fetchone()
            self.assertIsNotNone(hit)
            self.assertEqual(hit["rowid"], self.place_id)

            self.assertIsNone(conn.execute(
                "SELECT rowid FROM places_fts WHERE places_fts MATCH 'tacos'"
            ).fetchone())

    def test_an_emptied_note_clears_rather_than_storing_an_empty_string(self) -> None:
        """
        Checks that an emptied note is cleared rather than stored as an empty string

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            notes.save(conn, self.place_id, "   ")
            row = conn.execute(
                "SELECT note FROM places WHERE id = ?", (self.place_id,)).fetchone()
            self.assertIsNone(row["note"])

    def test_it_reports_a_place_that_does_not_exist(self) -> None:
        """
        Checks that saving a note for a missing place reports failure

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            self.assertFalse(notes.save(get_db(), 9999, "Nowhere"))



# ========================================================================
#   Editing On The Listing Page
# ========================================================================

class EditPageTest(unittest.TestCase):
    """Covers the note badge and the delete-note route on /listing/<slug>/edit."""

    def setUp(self) -> None:
        """
        Creates a temporary database with a signed-in client and one note

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config = type("C", (TestingConfig,), {
            "DATABASE_PATH":     path,
            "ADMIN_EMAILS":      {"admin@example.com"},
            "CHAT_EMAILS":       {"chat@example.com"},
            "WTF_CSRF_ENABLED":  False,
        })
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, note) "
                "VALUES ('Frederick Douglass Mini Pool', 'frederick-douglass-mini-pool', 'Pool closest to me')")
            self.place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'frederick-douglass-mini-pool'").fetchone()["id"]
            conn.commit()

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

    def test_the_note_badge_does_not_collide_with_the_restroom_pencil(self) -> None:
        """
        Checks that the edit page hides the note badge, since the note has its own row

        Args:
            None

        Returns:
            None
        """

        html = self.client.get("/listing/frederick-douglass-mini-pool/edit").get_data(as_text=True)
        self.assertNotIn('class="note-badge"', html)

    def test_remove_note_shows_only_when_a_note_exists(self) -> None:
        """
        Checks that the remove-note control only renders when there is a note to remove

        Args:
            None

        Returns:
            None
        """

        html = self.client.get("/listing/frederick-douglass-mini-pool/edit").get_data(as_text=True)
        self.assertIn("/note/delete/", html)

        self.client.post(f"/places/{self.place_id}/note/delete/")

        html = self.client.get("/listing/frederick-douglass-mini-pool/edit").get_data(as_text=True)
        self.assertNotIn("/note/delete/", html)

    def test_removing_a_note_clears_it(self) -> None:
        """
        Checks that posting to the delete-note route clears the note

        Args:
            None

        Returns:
            None
        """

        self.client.post(f"/places/{self.place_id}/note/delete/")

        with self.app.app_context():
            row = get_db().execute(
                "SELECT note FROM places WHERE id = ?", (self.place_id,)).fetchone()
            self.assertIsNone(row["note"])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()