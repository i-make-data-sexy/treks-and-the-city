# ========================================================================
#   About This File
# ========================================================================

"""
Covers services/google_calendar.py: saving a Calendar grant, refreshing
an expired access token, building the all-day event body, and syncing
dated queue items. Every requests call is mocked, so no test ever
reaches the real Google API. Follows tests/test_priority_queue.py's
fixture pattern (a throwaway SQLite file per test).
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services.db     import get_db
from services        import google_calendar



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    """
    Configures an isolated, throwaway database and Google credentials per test run.
    """

    TESTING              = True
    DATABASE_PATH        = None    # Set per-test, before create_app() runs
    ANTHROPIC_API_KEY    = ""
    GOOGLE_MAPS_API_KEY  = ""
    GOOGLE_CLIENT_ID     = "test-client-id"
    GOOGLE_CLIENT_SECRET = "test-client-secret"
    WTF_CSRF_ENABLED     = False


class GoogleCalendarTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database and app context

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config   = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.conn = get_db()

    def tearDown(self) -> None:
        """
        Pops the app context and removes the temporary database file

        Args:
            None

        Returns:
            None
        """

        self.ctx.pop()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)


def _response(json_body: dict) -> mock.Mock:
    """
    Builds a fake requests.Response that raises nothing and returns json_body

    Args:
        json_body (dict): The body .json() should return

    Returns:
        mock.Mock: A response stand-in with .raise_for_status() and .json()
    """

    resp                  = mock.Mock()
    resp.raise_for_status = mock.Mock()
    resp.json             = mock.Mock(return_value=json_body)
    return resp



# ========================================================================
#   Tokens
# ========================================================================

class TokenTest(GoogleCalendarTestBase):
    """
    Exercises saving, reading, and refreshing one account's Calendar grant
    """

    def test_save_tokens_then_is_connected(self) -> None:
        """
        Marks an account connected once a refresh token is on file

        Args:
            None

        Returns:
            None
        """

        self.assertFalse(google_calendar.is_connected(self.conn, "annie@annielytics.com"))

        google_calendar.save_tokens(
            self.conn, "annie@annielytics.com",
            {"access_token": "at-1", "expires_in": 3600, "refresh_token": "rt-1"},
        )
        self.assertTrue(google_calendar.is_connected(self.conn, "annie@annielytics.com"))

    def test_access_token_raises_when_never_connected(self) -> None:
        """
        Raises GoogleCalendarNotConnected rather than hitting the network

        Args:
            None

        Returns:
            None
        """

        with self.assertRaises(google_calendar.GoogleCalendarNotConnected):
            google_calendar._access_token(self.conn, "nobody@example.com")

    def test_access_token_reuses_an_unexpired_token(self) -> None:
        """
        Returns the stored access token without calling requests when it is still fresh

        Args:
            None

        Returns:
            None
        """

        google_calendar.save_tokens(
            self.conn, "annie@annielytics.com",
            {"access_token": "at-fresh", "expires_in": 3600, "refresh_token": "rt-1"},
        )

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            token = google_calendar._access_token(self.conn, "annie@annielytics.com")

        self.assertEqual(token, "at-fresh")
        requests_mock.post.assert_not_called()

    def test_access_token_refreshes_when_expired(self) -> None:
        """
        Refreshes an expired access token through the token endpoint

        Args:
            None

        Returns:
            None
        """

        google_calendar.save_tokens(
            self.conn, "annie@annielytics.com",
            {"access_token": "at-old", "expires_in": -10, "refresh_token": "rt-1"},
        )

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.post.return_value = _response({"access_token": "at-new", "expires_in": 3600})
            token = google_calendar._access_token(self.conn, "annie@annielytics.com")

        self.assertEqual(token, "at-new")
        requests_mock.post.assert_called_once()
        self.assertEqual(requests_mock.post.call_args.args[0], google_calendar.TOKEN_URL)



# ========================================================================
#   The Event Body
# ========================================================================

class EventBodyTest(unittest.TestCase):
    """
    Exercises the all-day event shape built for one dated queue item
    """

    def test_end_date_is_the_day_after_start(self) -> None:
        """
        Sets an exclusive end date, as Google Calendar's all-day events require

        Args:
            None

        Returns:
            None
        """

        item = {"name": "Dumbo waterfront walk", "address": "Water St", "planned_date": "2026-11-21"}
        body = google_calendar._event_body(item, "https://example.com/listing/dumbo/")

        self.assertEqual(body["summary"], "Dumbo waterfront walk")
        self.assertEqual(body["location"], "Water St")
        self.assertEqual(body["start"], {"date": "2026-11-21"})
        self.assertEqual(body["end"], {"date": "2026-11-22"})
        self.assertIn("https://example.com/listing/dumbo/", body["description"])



# ========================================================================
#   Syncing
# ========================================================================

class SyncTest(GoogleCalendarTestBase):
    """
    Exercises upsert_event_for_item and sync_dated_items against a mocked Calendar API
    """

    def setUp(self) -> None:
        super().setUp()
        google_calendar.save_tokens(
            self.conn, "annie@annielytics.com",
            {"access_token": "at-1", "expires_in": 3600, "refresh_token": "rt-1"},
        )
        self.place_id = self.conn.execute(
            "INSERT INTO places (name, slug, address) VALUES ('Lilia', 'lilia', 'Williamsburg')"
        ).lastrowid
        self.conn.execute(
            "INSERT INTO priority_queue (user_email, place_id, rank, planned_date) VALUES (?, ?, 0, '2026-11-21')",
            ("annie@annielytics.com", self.place_id),
        )
        self.conn.commit()

    def test_upsert_posts_a_new_event_when_none_exists_yet(self) -> None:
        """
        Creates a new event when the item has no calendar_event_id yet

        Args:
            None

        Returns:
            None
        """

        item = {"name": "Lilia", "address": "Williamsburg", "planned_date": "2026-11-21",
                "calendar_event_id": None, "synced_by_email": None}

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.post.return_value = _response({"id": "evt-1"})
            event_id = google_calendar.upsert_event_for_item(self.conn, "annie@annielytics.com", item, "")

        self.assertEqual(event_id, "evt-1")
        requests_mock.post.assert_called_once()
        requests_mock.patch.assert_not_called()

    def test_upsert_patches_an_event_this_same_account_already_made(self) -> None:
        """
        Updates the existing event in place rather than creating a duplicate

        Args:
            None

        Returns:
            None
        """

        item = {"name": "Lilia", "address": "Williamsburg", "planned_date": "2026-11-21",
                "calendar_event_id": "evt-1", "synced_by_email": "annie@annielytics.com"}

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.patch.return_value = _response({"id": "evt-1"})
            event_id = google_calendar.upsert_event_for_item(self.conn, "annie@annielytics.com", item, "")

        self.assertEqual(event_id, "evt-1")
        requests_mock.patch.assert_called_once()
        requests_mock.post.assert_not_called()

    def test_upsert_creates_a_fresh_event_when_the_other_account_synced_it(self) -> None:
        """
        Never tries to patch an event that belongs to the other signed-in account

        Args:
            None

        Returns:
            None
        """

        item = {"name": "Lilia", "address": "Williamsburg", "planned_date": "2026-11-21",
                "calendar_event_id": "evt-from-other-account", "synced_by_email": "annie.cushing@gmail.com"}

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.post.return_value = _response({"id": "evt-2"})
            event_id = google_calendar.upsert_event_for_item(self.conn, "annie@annielytics.com", item, "")

        self.assertEqual(event_id, "evt-2")
        requests_mock.post.assert_called_once()
        requests_mock.patch.assert_not_called()

    def test_sync_dated_items_updates_the_row_on_success(self) -> None:
        """
        Writes calendar_event_id and synced_by_email back onto the row after a successful sync

        Args:
            None

        Returns:
            None
        """

        from services.priority_queue import queue_for_user
        items = queue_for_user(self.conn, "annie@annielytics.com")

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.post.return_value = _response({"id": "evt-9"})
            result = google_calendar.sync_dated_items(
                self.conn, "annie@annielytics.com", "annie@annielytics.com", items, lambda place_id: ""
            )

        self.assertEqual(result, {"synced": 1, "failed": []})

        refreshed = queue_for_user(self.conn, "annie@annielytics.com")
        self.assertEqual(refreshed[0]["calendar_event_id"], "evt-9")
        self.assertTrue(refreshed[0]["is_synced"])

    def test_sync_dated_items_collects_a_failure_without_aborting_the_batch(self) -> None:
        """
        Records a per-item failure rather than raising out of the whole sync

        Args:
            None

        Returns:
            None
        """

        import requests as real_requests

        from services.priority_queue import queue_for_user
        items = queue_for_user(self.conn, "annie@annielytics.com")

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.RequestException = real_requests.RequestException
            requests_mock.post.side_effect = real_requests.RequestException("boom")

            result = google_calendar.sync_dated_items(
                self.conn, "annie@annielytics.com", "annie@annielytics.com", items, lambda place_id: ""
            )

        self.assertEqual(result["synced"], 0)
        self.assertEqual(len(result["failed"]), 1)
        self.assertEqual(result["failed"][0]["name"], "Lilia")



# ========================================================================
#   Deleting
# ========================================================================

class DeleteEventTest(GoogleCalendarTestBase):
    """
    Exercises delete_event against a mocked Calendar API, best-effort
    """

    def setUp(self) -> None:
        super().setUp()
        google_calendar.save_tokens(
            self.conn, "annie@annielytics.com",
            {"access_token": "at-1", "expires_in": 3600, "refresh_token": "rt-1"},
        )

    def test_a_204_counts_as_deleted(self) -> None:
        """
        Treats a 204 No Content as success

        Args:
            None

        Returns:
            None
        """

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.delete.return_value = mock.Mock(status_code=204)
            ok = google_calendar.delete_event(self.conn, "annie@annielytics.com", "evt-1")

        self.assertTrue(ok)

    def test_a_410_also_counts_as_deleted(self) -> None:
        """
        Treats an already-gone event as success, not a failure

        Args:
            None

        Returns:
            None
        """

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.delete.return_value = mock.Mock(status_code=410)
            ok = google_calendar.delete_event(self.conn, "annie@annielytics.com", "evt-1")

        self.assertTrue(ok)

    def test_a_server_error_reports_failure_without_raising(self) -> None:
        """
        Returns False on an unexpected status rather than raising

        Args:
            None

        Returns:
            None
        """

        import requests as real_requests

        bad_response = mock.Mock(status_code=500)
        bad_response.raise_for_status.side_effect = real_requests.HTTPError("boom")

        with mock.patch.object(google_calendar, "requests") as requests_mock:
            requests_mock.RequestException    = real_requests.RequestException
            requests_mock.delete.return_value = bad_response

            ok = google_calendar.delete_event(self.conn, "annie@annielytics.com", "evt-1")

        self.assertFalse(ok)

    def test_an_unconnected_account_reports_failure_without_raising(self) -> None:
        """
        Returns False rather than raising when the account never connected Calendar

        Args:
            None

        Returns:
            None
        """

        ok = google_calendar.delete_event(self.conn, "nobody@example.com", "evt-1")
        self.assertFalse(ok)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()