# ========================================================================
#   About This File
# ========================================================================

"""
Tests the daily "Undone tasks" modal, covering services/daily_review.py and
the /api/daily-review/ route. Follows tests/test_quick_add.py's pattern.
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
from services        import daily_review, quick_saves
from services.db     import get_db



# ========================================================================
#   Shared Test Setup
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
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



# ========================================================================
#   Should Show Today
# ========================================================================

class ShouldShowTodayTest(DailyReviewTestBase):
    """
    The once-a-day check behind should_show_today() and mark_shown_today()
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



# ========================================================================
#   Undone Tasks
# ========================================================================

class UndoneTasksTest(DailyReviewTestBase):
    """
    Tests undone_tasks(), the aggregated checklist itself.
    """

    def test_empty_library_reports_nothing(self) -> None:
        """
        Confirms an empty library produces no undone tasks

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
            conn    = get_db()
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
            conn    = get_db()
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

            tasks    = daily_review.undone_tasks(conn)
            tag_task = next((t for t in tasks if t["label"] == "Tags"), None)
            self.assertIsNone(tag_task)



# ========================================================================
#   API Route
# ========================================================================

class ApiDailyReviewTest(DailyReviewTestBase):
    """
    The /api/daily-review/ route's auth, response, and once-a-day guard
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



# ========================================================================
#   Nav Badges
# ========================================================================

class NavBadgesTest(DailyReviewTestBase):
    """
    The Manage menu's per-queue badges and their summed total
    """

    def _seed_untagged_place(self, name: str) -> None:
        """
        Seeds a trusted, listed place that has no tag at all

        Args:
            name (str): The place name to insert

        Returns:
            None
        """

        with self.app.app_context():
            conn    = get_db()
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
        Confirms no nav badges render, and the Manage icon stays its normal color, when nothing is waiting

        Args:
            None

        Returns:
            None
        """

        self._login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("nav-badge", html)
        self.assertNotIn("has-pending", html)

    def test_tag_and_quick_add_badges_show_their_live_counts(self) -> None:
        """
        Confirms the Tags and Quick Add nav badges show their live counts and the Manage icon turns red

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

        self.assertRegex(
            html, r"Your vocabulary, and what still needs tagging</small></span>\s*"
                  r"<span class=\"nav-badge\">1</span>"
        )
        self.assertRegex(
            html, r"Paste a Google Maps link, see it, tag it, add it</small></span>\s*"
                  r"<span class=\"nav-badge\">1</span>"
        )
        self.assertRegex(html, r'class="nav-manage[^"]*has-pending[^"]*"')



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()