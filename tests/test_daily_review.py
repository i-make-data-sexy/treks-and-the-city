"""
Tests the daily "Undone tasks" modal, covering services/daily_review.py and
the /api/daily-review/ route. Follows tests/test_quick_add.py's pattern.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import daily_review, quick_saves
from services.db import get_db


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None


class DailyReviewTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a test app on a throwaway database file and a test client

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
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

    def _login(self) -> None:
        """
        Puts an admin role into the test client's session

        Args:
            None

        Returns:
            None
        """
        with self.client.session_transaction() as sess:
            sess["role"] = "admin"


class ShouldShowTodayTest(DailyReviewTestBase):
    """
    Tests should_show_today() / mark_shown_today(), the cheap, global,
    once-a-day check the context processor runs on every request.
    """

    def test_shows_the_first_time(self) -> None:
        """
        Confirms the daily review shows the first time it is checked

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            self.assertTrue(daily_review.should_show_today(get_db()))

    def test_stays_off_for_the_rest_of_the_day_once_marked(self) -> None:
        """
        Confirms the daily review stays off for the rest of the day once marked shown

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            daily_review.mark_shown_today(conn)
            self.assertFalse(daily_review.should_show_today(conn))

    def test_marking_shown_twice_does_not_error(self) -> None:
        """
        Confirms marking today shown twice updates the existing row instead of erroring

        ON CONFLICT DO UPDATE, not a plain INSERT. A second mark on
        the same day (the route's own two-tab race guard, or a retry)
        has to update the existing row rather than violating the
        app_state primary key.

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            daily_review.mark_shown_today(conn)
            daily_review.mark_shown_today(conn)
            self.assertFalse(daily_review.should_show_today(conn))


class UndoneTasksTest(DailyReviewTestBase):
    """
    Tests undone_tasks(), the aggregated checklist itself.
    """

    def test_empty_library_reports_nothing(self) -> None:
        """
        Confirms an empty library produces no undone tasks

        Uses test_request_context(), not just app_context(), since undone_tasks()
        calls url_for() for each task's link, which needs an active
        request context to resolve without SERVER_NAME configured (the
        real caller, api_daily_review(), always has one).

        Args:
            None

        Returns:
            None
        """
        with self.app.test_request_context():
            self.assertEqual(daily_review.undone_tasks(get_db()), [])

    def test_a_pending_quick_add_save_shows_up(self) -> None:
        """
        Confirms a pending Quick Add save appears as a task with a count, link, and description

        Args:
            None

        Returns:
            None
        """
        with self.app.test_request_context():
            conn = get_db()
            quick_saves.log_save(conn, "https://maps.google.com/?q=Test+Place")

            tasks = daily_review.undone_tasks(conn)

            quick_add_task = next((t for t in tasks if t["label"] == "Quick Add"), None)
            self.assertIsNotNone(quick_add_task)
            self.assertEqual(quick_add_task["count"], 1)
            self.assertIn("/quick-add/", quick_add_task["url"])
            # Every task carries a description a person can act on, not
            # just a bare count
            self.assertTrue(quick_add_task["description"])

    def test_a_place_with_only_a_google_tag_shows_up_under_tags(self) -> None:
        """
        Confirms a place carrying only a Google-sourced tag is counted under the Tags task

        Args:
            None

        Returns:
            None
        """
        with self.app.test_request_context():
            conn = get_db()
            list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Test List', 'test-list', 'saved_list')"
            ).lastrowid
            place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Google Only Cafe', 'google-only-cafe')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            tag_id = conn.execute("SELECT id FROM tags LIMIT 1").fetchone()["id"]
            conn.execute(
                "INSERT INTO place_tags (place_id, tag_id, source) VALUES (?, ?, 'google')",
                (place_id, tag_id),
            )
            conn.commit()

            tasks = daily_review.undone_tasks(conn)

            tag_task = next((t for t in tasks if t["label"] == "Tags"), None)
            self.assertIsNotNone(tag_task)
            self.assertGreaterEqual(tag_task["count"], 1)

    def test_a_manually_tagged_place_does_not_count_as_needing_review(self) -> None:
        """
        Confirms a place with a manually applied tag is not counted as needing a tag review

        Args:
            None

        Returns:
            None
        """
        with self.app.test_request_context():
            conn = get_db()
            list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Test List', 'test-list', 'saved_list')"
            ).lastrowid
            place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Reviewed Cafe', 'reviewed-cafe')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            tag_id = conn.execute("SELECT id FROM tags LIMIT 1").fetchone()["id"]
            conn.execute(
                "INSERT INTO place_tags (place_id, tag_id, source) VALUES (?, ?, 'manual')",
                (place_id, tag_id),
            )
            conn.commit()

            tasks = daily_review.undone_tasks(conn)
            tag_task = next((t for t in tasks if t["label"] == "Tags"), None)
            # This place is the only one seeded, and it already has a
            # real (non-Google) tag, so the Tags bucket should not exist
            # at all, or if something else in an empty db produced a
            # nonzero count that would be a real bug, so assert it's gone
            self.assertIsNone(tag_task)


class ApiDailyReviewTest(DailyReviewTestBase):
    """
    The /api/daily-review/ route: auth, response shape, and the mark-
    shown-once-a-day guard.
    """

    def test_requires_login(self) -> None:
        """
        Confirms the daily review endpoint answers 401 when logged out

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/api/daily-review/")
        self.assertEqual(resp.status_code, 401)

    def test_returns_tasks_and_marks_today_shown(self) -> None:
        """
        Confirms the daily review endpoint returns tasks and marks today as shown

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            quick_saves.log_save(get_db(), "https://maps.google.com/?q=Test")

        resp = self.client.get("/api/daily-review/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(any(t["label"] == "Quick Add" for t in body["tasks"]))

        with self.app.app_context():
            self.assertFalse(daily_review.should_show_today(get_db()))

    def test_a_second_call_the_same_day_returns_no_tasks(self) -> None:
        """
        Confirms a second call the same day returns an empty task list

        This is the route's own race guard (two tabs open at once could both
        have rendered show_daily_review=True before either fetch
        landed). Once today is marked shown, a second hit skips the
        scan entirely rather than running it again for a day already
        answered.

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            quick_saves.log_save(get_db(), "https://maps.google.com/?q=Test")

        self.client.get("/api/daily-review/")
        second = self.client.get("/api/daily-review/")

        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.get_json()["tasks"], [])


class NavBadgesTest(DailyReviewTestBase):
    """
    Tests the Manage-menu badges in base.html, one per queue, plus a summed
    total on the Manage dropdown itself. Follows tests/test_tag_review_
    queue.py's seeding pattern.
    """

    def _seed_untagged_place(self, name) -> None:
        """
        Seeds a trusted, listed place that has no tag at all

        A place that is trusted (real coordinates, review_status
        accepted) and on a real list, but has no tag at all. It is isolated
        to trip only the Tags badge, not Review or No Pin too. A bare
        INSERT with no lat/lng would make the place trip all three at
        once (no location IS both "needs review" and "no pin"), which
        would make a badge-count assertion here about more than just Tags.

        Args:
            name (str): The place name to insert

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Test List', 'test-list', 'saved_list')"
            ).lastrowid
            place_id = conn.execute(
                "INSERT INTO places (name, slug, lat, lng, review_status)"
                " VALUES (?, ?, 40.73, -73.99, 'accepted')",
                (name, name.lower().replace(" ", "-")),
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            conn.commit()

    def test_no_badges_when_nothing_is_waiting(self) -> None:
        """
        Confirms no nav badges render when nothing is waiting

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("nav-badge", html)

    def test_tag_and_quick_add_badges_show_their_live_counts(self) -> None:
        """
        Confirms the Tags and Quick Add nav badges show their live counts and the Manage badge sums them

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._seed_untagged_place("Bare Cafe")

        with self.app.app_context():
            quick_saves.log_save(get_db(), "https://maps.google.com/?q=Test+Place")

        html = self.client.get("/").get_data(as_text=True)

        # Both badges render with the right count, each right after its
        # own menu item's <small> description
        self.assertRegex(
            html, r"Your vocabulary, and what still needs tagging</small></span>\s*"
                  r"<span class=\"nav-badge\">1</span>"
        )
        self.assertRegex(
            html, r"Paste a Google Maps link, see it, tag it, add it</small></span>\s*"
                  r"<span class=\"nav-badge\">1</span>"
        )
        # The Manage summary itself sums every badge, which is exactly these
        # two here, so the total reads 2, not 1.
        self.assertRegex(html, r"Manage\s*<span class=\"nav-badge\">2</span>")

if __name__ == "__main__":
    unittest.main()
