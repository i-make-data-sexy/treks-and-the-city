# ========================================================================
#   About This File
# ========================================================================

"""
Covers the broadened "needs a keyword-tag pass" queue, including services/
tags.py's NEEDS_TAG_REVIEW_CLAUSE / needs_tag_review_count(), and the
/tags/ dashboard's queue and progress bar that share it. Follows tests/
test_quick_add.py's pattern.

A place can carry only tags Google itself confirmed (see
suggest.apply_google_confirmed_tags's source="google") and still have
zero tags a person has actually looked at, so the queue counts a
place with only Google-sourced tags as still needing a look rather
than treating any tag at all as proof it was reviewed.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import tags
from services.db     import get_db



# ========================================================================
#   Test Setup
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None


class TagReviewQueueTestBase(unittest.TestCase):
    """
    Shared setup only, with no tests of its own
    """

    def setUp(self) -> None:
        """
        Builds a temporary database, test client, and one list and tag for each test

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
                "INSERT INTO lists (name, slug, kind) VALUES ('Test List', 'test-list', 'saved_list')"
            ).lastrowid
            self.tag_slug = conn.execute(
                "SELECT slug FROM tags LIMIT 1"
            ).fetchone()["slug"]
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
        Signs the test client in as an admin

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

    def _seed_place(self, name: str, source: str | None = None) -> int:
        """
        Adds one listed place, optionally with one tag under the given source ("google", "manual", or None for no tag at all)

        Args:
            name (str): The place name
            source (str | None): The tag source to record, or None for no tag

        Returns:
            int: The new place id
        """

        with self.app.app_context():
            conn     = get_db()
            slug     = name.lower().replace(" ", "-")
            place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES (?, ?)", (name, slug)
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, self.list_id),
            )
            if source:
                tag_id = conn.execute(
                    "SELECT id FROM tags WHERE slug = ?", (self.tag_slug,)
                ).fetchone()["id"]
                conn.execute(
                    "INSERT INTO place_tags (place_id, tag_id, source) VALUES (?, ?, ?)",
                    (place_id, tag_id, source),
                )
            conn.commit()
        return place_id



# ========================================================================
#   Review Queue
# ========================================================================

class TagReviewQueueTest(TagReviewQueueTestBase):

    def test_a_completely_untagged_place_counts(self) -> None:
        """
        Counts a place with no tags at all as needing review

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Bare Cafe")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 1)

    def test_a_google_only_tagged_place_still_counts(self) -> None:
        """
        Counts a place tagged only by Google as needing review

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 1)

    def test_a_manually_tagged_place_does_not_count(self) -> None:
        """
        Leaves a manually tagged place out of the review count

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Reviewed Cafe", source="manual")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 0)

    def test_an_implied_tag_also_clears_the_queue(self) -> None:
        """
        Treats an implied tag as a human decision that clears the queue

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Implied Cafe", source="implied")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 0)

    def test_dashboard_queue_lists_the_google_only_place(self) -> None:
        """
        Lists a Google-only tagged place in the dashboard queue

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertIn("Google Only Cafe", html)

    def test_progress_bar_does_not_count_google_only_as_tagged(self) -> None:
        """
        Keeps Google-only places out of the tagged total in the progress figures

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        self._seed_place("Reviewed Cafe", source="manual")

        with self.app.app_context():
            progress = tags.tagging_progress(get_db())

        self.assertEqual(progress["total"], 2)
        self.assertEqual(progress["tagged"], 1)
        self.assertEqual(progress["untagged"], 1)

    def test_bulk_tag_a_whole_list_section_is_gone(self) -> None:
        """
        Confirms the tag-a-whole-list section no longer renders on the tags page

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertNotIn("Tag a whole list at once", html)
        self.assertNotIn("Tag all", html)
        self.assertNotIn("Hide this list", html)

    def test_scope_callout_and_progress_bar_are_gone(self) -> None:
        """
        Confirms the scope callout and progress bar no longer render while the plain-text meta line stays

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertNotIn("lists in the app", html)
        self.assertNotIn("Choose lists, or hide several at once", html)
        self.assertNotIn('class="scope-callout"', html)
        self.assertNotIn('class="progress-bar"', html)
        self.assertIn("places tagged", html)

    def test_queue_renders_before_your_vocabulary(self) -> None:
        """
        Places the Needs tagging queue above the vocabulary section

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertLess(html.find("<h2>Needs tagging</h2>"),
                        html.find("<h2>Your vocabulary</h2>"))

    def test_queue_row_still_links_straight_to_the_editor(self) -> None:
        """
        Links each queue row straight to that place's tag editor

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertIn('href="/listing/google-only-cafe/edit"', html)



# ========================================================================
#   Next Needing Tag
# ========================================================================

class NextNeedingTagTest(TagReviewQueueTestBase):
    """
    next_needing_tag() follows the dashboard's queue order
    """

    def test_with_no_after_name_returns_the_first_in_the_queue(self) -> None:
        """
        Returns the first place in the queue when no after name is given

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Bare Zebra Cafe")
        self._seed_place("Bare Apple Cafe")

        with self.app.app_context():
            first = tags.next_needing_tag(get_db())

        self.assertEqual(first["name"], "Bare Apple Cafe")

    def test_returns_the_next_place_alphabetically_after_the_given_one(self) -> None:
        """
        Returns the next place alphabetically after the given one

        Args:
            None

        Returns:
            None
        """

        apple_id = self._seed_place("Bare Apple Cafe")
        self._seed_place("Bare Middle Cafe")
        self._seed_place("Bare Zebra Cafe")

        with self.app.app_context():
            nxt = tags.next_needing_tag(get_db(), after_name="Bare Apple Cafe", after_id=apple_id)

        self.assertEqual(nxt["name"], "Bare Middle Cafe")

    def test_a_place_already_reviewed_is_skipped(self) -> None:
        """
        Skips a place that has already been reviewed

        Args:
            None

        Returns:
            None
        """

        apple_id = self._seed_place("Bare Apple Cafe")
        self._seed_place("Bare Middle Cafe", source="manual")
        self._seed_place("Bare Zebra Cafe")

        with self.app.app_context():
            nxt = tags.next_needing_tag(get_db(), after_name="Bare Apple Cafe", after_id=apple_id)

        self.assertEqual(nxt["name"], "Bare Zebra Cafe")

    def test_returns_none_when_nothing_is_left(self) -> None:
        """
        Returns None when no place is left in the queue

        Args:
            None

        Returns:
            None
        """

        only_id = self._seed_place("Only Cafe")

        with self.app.app_context():
            nxt = tags.next_needing_tag(get_db(), after_name="Only Cafe", after_id=only_id)

        self.assertIsNone(nxt)

    def test_a_name_tie_is_broken_by_id(self) -> None:
        """
        Breaks a tie between two places with the same name by id

        Args:
            None

        Returns:
            None
        """

        first_id = self._seed_place("Twin Cafe")
        with self.app.app_context():
            conn      = get_db()
            second_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Twin Cafe', 'twin-cafe-2')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (second_id, self.list_id),
            )
            conn.commit()

            nxt = tags.next_needing_tag(get_db(), after_name="Twin Cafe", after_id=first_id)

        self.assertEqual(nxt["id"], second_id)



# ========================================================================
#   Save Button
# ========================================================================

class TagPlaceSaveButtonTest(TagReviewQueueTestBase):
    """
    Covers the Save button on the per-place tag editor.
    """

    def test_save_button_points_home_with_other_places_still_needing_tags(self) -> None:
        """
        Points the Save button at the homescreen even while another place still needs tags

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Bare Apple Cafe")
        self._seed_place("Bare Zebra Cafe")
        self._login()

        html = self.client.get("/listing/bare-apple-cafe/edit").get_data(as_text=True)
        self.assertIn('<a class="action primary" href="/">Save</a>', html)

    def test_save_button_points_home_when_this_was_the_last_place_needing_tags(self) -> None:
        """
        Points the Save button at the homescreen when no other place needs tags

        Args:
            None

        Returns:
            None
        """

        self._seed_place("Only Cafe")
        self._login()

        html = self.client.get("/listing/only-cafe/edit").get_data(as_text=True)
        self.assertIn('<a class="action primary" href="/">Save</a>', html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()