"""
Tests for the broadened "needs a keyword-tag pass" queue -- services/
tags.py's NEEDS_TAG_REVIEW_CLAUSE / needs_tag_review_count(), and the
/tags/ dashboard's queue and progress bar that share it. Follows tests/
test_quick_add.py's pattern.

2026-09-03: a place could carry only tags Google itself confirmed (see
suggest.apply_google_confirmed_tags's source="google") and still have
zero tags a person had actually looked at. The old queue only checked
whether ANY tag existed at all, so a chat-added place with a Google-
confirmed amenity tag silently dropped off the "still needs review"
list the moment it was added, even though its keyword-guessed tags
were never offered for confirmation. This file pins down the fix: a
place with only Google-sourced tags still counts as needing a look.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import tags
from services.db import get_db


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None
    AUTH_USERNAME = "testuser"

    AUTH_PASSWORD_HASH = (
        "scrypt:32768:8:1$QQcWHb2paHer9HK9$296ecf15097e18d0d180e9c59e2e"
        "e4519b29388997aa988cd06850b9b24e60f382a67be8d74cd3616f42b289e7"
        "da38eb1af11548eb6b1288871adf129683dfa8"
    )


class TagReviewQueueTestBase(unittest.TestCase):
    """
    Shared setup only -- no test_* methods here, so the two other test
    classes below that build on this one don't also re-run every test
    in TagReviewQueueTest a second time under their own name.
    """

    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = get_db()
            self.list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Test List', 'test-list', 'saved_list')"
            ).lastrowid
            self.tag_slug = conn.execute(
                "SELECT slug FROM tags LIMIT 1"
            ).fetchone()["slug"]
            conn.commit()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self):
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True

    def _seed_place(self, name, source=None):
        """
        Adds one listed place, optionally with one tag under the given
        source ("google", "manual", or None for no tag at all).
        """
        with self.app.app_context():
            conn = get_db()
            slug = name.lower().replace(" ", "-")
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


class TagReviewQueueTest(TagReviewQueueTestBase):

    def test_a_completely_untagged_place_counts(self):
        self._seed_place("Bare Cafe")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 1)

    def test_a_google_only_tagged_place_still_counts(self):
        self._seed_place("Google Only Cafe", source="google")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 1)

    def test_a_manually_tagged_place_does_not_count(self):
        self._seed_place("Reviewed Cafe", source="manual")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 0)

    def test_an_implied_tag_also_clears_the_queue(self):
        # apply_tag() always writes an implied tag with source='implied',
        # regardless of the triggering tag's own source -- a person
        # picking a tag that implies another is still a real human
        # decision, so it counts the same as 'manual' here.
        self._seed_place("Implied Cafe", source="implied")
        with self.app.app_context():
            self.assertEqual(tags.needs_tag_review_count(get_db()), 0)

    def test_dashboard_queue_lists_the_google_only_place(self):
        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertIn("Google Only Cafe", html)

    def test_progress_bar_does_not_count_google_only_as_tagged(self):
        self._seed_place("Google Only Cafe", source="google")
        self._seed_place("Reviewed Cafe", source="manual")

        with self.app.app_context():
            progress = tags.tagging_progress(get_db())

        self.assertEqual(progress["total"], 2)
        self.assertEqual(progress["tagged"], 1)
        self.assertEqual(progress["untagged"], 1)

    def test_bulk_tag_a_whole_list_section_is_gone(self):
        # 2026-09-03: the "tag a whole list at once" UI was only ever
        # needed once, to bootstrap the taxonomy -- Annie's call to drop
        # it in favor of the queue itself being the page's primary
        # content. This pins down that it stays gone.
        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertNotIn("Tag a whole list at once", html)
        self.assertNotIn("Tag all", html)
        self.assertNotIn("Hide this list", html)

    def test_scope_callout_and_progress_bar_are_gone(self):
        # 2026-09-04: the list-count callout ("N lists in the app... /
        # Choose lists, or hide several at once") and its progress bar
        # were chrome the page didn't need to do its job -- the same
        # tagged/untagged fraction is already stated in plain text
        # right below, and "Choose lists" already has its own home
        # under Manage > Lists. The plain-text meta line stays.
        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertNotIn("lists in the app", html)
        self.assertNotIn("Choose lists, or hide several at once", html)
        self.assertNotIn('class="scope-callout"', html)
        self.assertNotIn('class="progress-bar"', html)
        self.assertIn("places tagged", html)

    def test_queue_renders_before_your_vocabulary(self):
        # The queue is the page's primary content now, not something
        # buried below the taxonomy shelves. Matches the <h2> itself
        # (not a bare substring search), since the nav's own "Your
        # vocabulary, and what still needs tagging" menu blurb also
        # contains "Your vocabulary" and renders earlier in the page,
        # in the header above the actual content.
        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertLess(html.find("<h2>Needs tagging</h2>"),
                        html.find("<h2>Your vocabulary</h2>"))

    def test_queue_row_still_links_straight_to_the_editor(self):
        # "No extra clicks" -- every row in the queue is itself the link
        # into that place's tag editor, same as before the reorder.
        self._seed_place("Google Only Cafe", source="google")
        self._login()

        html = self.client.get("/tags/").get_data(as_text=True)
        self.assertIn('href="/listing/google-only-cafe/edit"', html)


class NextNeedingTagTest(TagReviewQueueTestBase):
    """
    tags.next_needing_tag() -- the tagging screen's Commit button target,
    walking the exact same queue order the dashboard itself lists in.
    """

    def test_with_no_after_name_returns_the_first_in_the_queue(self):
        self._seed_place("Bare Zebra Cafe")
        self._seed_place("Bare Apple Cafe")

        with self.app.app_context():
            first = tags.next_needing_tag(get_db())

        self.assertEqual(first["name"], "Bare Apple Cafe")

    def test_returns_the_next_place_alphabetically_after_the_given_one(self):
        apple_id = self._seed_place("Bare Apple Cafe")
        self._seed_place("Bare Middle Cafe")
        self._seed_place("Bare Zebra Cafe")

        with self.app.app_context():
            nxt = tags.next_needing_tag(get_db(), after_name="Bare Apple Cafe", after_id=apple_id)

        self.assertEqual(nxt["name"], "Bare Middle Cafe")

    def test_a_place_already_reviewed_is_skipped(self):
        apple_id = self._seed_place("Bare Apple Cafe")
        self._seed_place("Bare Middle Cafe", source="manual")
        self._seed_place("Bare Zebra Cafe")

        with self.app.app_context():
            nxt = tags.next_needing_tag(get_db(), after_name="Bare Apple Cafe", after_id=apple_id)

        self.assertEqual(nxt["name"], "Bare Zebra Cafe")

    def test_returns_none_when_nothing_is_left(self):
        only_id = self._seed_place("Only Cafe")

        with self.app.app_context():
            nxt = tags.next_needing_tag(get_db(), after_name="Only Cafe", after_id=only_id)

        self.assertIsNone(nxt)

    def test_a_name_tie_is_broken_by_id(self):
        # Two places can share a name (a chain's two locations); ordering
        # has to stay well-defined rather than one silently shadowing
        # the other or getting skipped.
        first_id = self._seed_place("Twin Cafe")
        with self.app.app_context():
            conn = get_db()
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


class TagPlaceCommitButtonTest(TagReviewQueueTestBase):
    """
    The "Commit & next" button on the per-place tag editor.
    """

    def test_commit_button_links_to_the_next_place_in_the_queue(self):
        self._seed_place("Bare Apple Cafe")
        self._seed_place("Bare Zebra Cafe")
        self._login()

        html = self.client.get("/listing/bare-apple-cafe/edit").get_data(as_text=True)
        self.assertIn("Commit", html)
        self.assertIn('href="/listing/bare-zebra-cafe/edit"', html)

    def test_commit_button_falls_back_to_the_dashboard_when_the_queue_ends(self):
        self._seed_place("Only Cafe")
        self._login()

        html = self.client.get("/listing/only-cafe/edit").get_data(as_text=True)
        self.assertIn('href="/tags/"', html)


if __name__ == "__main__":
    unittest.main()
