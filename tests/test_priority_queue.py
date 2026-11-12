# ========================================================================
#   About This File
# ========================================================================

"""
Covers the personal priority queue: the service layer in
services/priority_queue.py, and the queue_bp routes that flag a place,
reorder it, and remove it. Follows tests/test_quick_add.py's pattern,
since queue_bp is gated the same way (login required, open to both
roles).
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest
from unittest import mock



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services.db     import get_db
from services        import priority_queue



# ========================================================================
#   Fixtures
# ========================================================================

class TestingConfig(Config):
    """
    Configures an isolated, throwaway database per test run.
    """

    TESTING             = True
    DATABASE_PATH       = None    # Set per-test, before create_app() runs
    ANTHROPIC_API_KEY   = ""
    GOOGLE_MAPS_API_KEY = ""
    ADMIN_EMAILS        = {"admin@example.com"}
    CHAT_EMAILS         = {"chat@example.com"}
    SHARED_QUEUE_EMAILS = [{"admin@example.com", "admin.two@example.com"}]

    WTF_CSRF_ENABLED = False


class PriorityQueueTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database, a test client, and two saved places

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
            conn    = get_db()
            list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('My List', 'my-list', 'saved_list')"
            ).lastrowid
            self.place_a = conn.execute(
                "INSERT INTO places (name, slug, address) VALUES ('Katz''s Deli', 'katzs-deli', 'LES')"
            ).lastrowid
            self.place_b = conn.execute(
                "INSERT INTO places (name, slug, address) VALUES ('The High Line', 'the-high-line', 'Chelsea')"
            ).lastrowid
            # A card needs a list to show on the map screen
            conn.executemany(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                [(self.place_a, list_id), (self.place_b, list_id)],
            )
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

    def _login(self, role: str, email: str) -> None:
        """
        Signs the test client in with a role and an email, both read by this feature

        Args:
            role (str): "admin" or "chat"
            email (str): The account's email, which is what scopes the queue

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"]  = role
            sess["email"] = email



# ========================================================================
#   Service Layer
# ========================================================================

class ServiceLayerTest(PriorityQueueTestBase):
    """
    Exercises services/priority_queue.py directly, with no HTTP involved
    """

    def test_toggle_adds_then_removes(self) -> None:
        """
        Adds a place on the first toggle and removes it on the second

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()

            added = priority_queue.toggle(conn, "admin@example.com", self.place_a)
            self.assertTrue(added["queued"])
            self.assertEqual(len(added["queue"]), 1)

            removed = priority_queue.toggle(conn, "admin@example.com", self.place_a)
            self.assertFalse(removed["queued"])
            self.assertEqual(removed["queue"], [])

    def test_move_swaps_two_places(self) -> None:
        """
        Moves the second place to the front when moved up

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            priority_queue.toggle(conn, email, self.place_a)
            priority_queue.toggle(conn, email, self.place_b)

            items = priority_queue.move(conn, email, self.place_b, -1)
            self.assertEqual([item["place_id"] for item in items], [self.place_b, self.place_a])

    def test_move_past_either_end_does_nothing(self) -> None:
        """
        Leaves the order unchanged when the move would run past the front or back

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            priority_queue.toggle(conn, email, self.place_a)
            priority_queue.toggle(conn, email, self.place_b)

            unchanged_front = priority_queue.move(conn, email, self.place_a, -1)
            self.assertEqual([item["place_id"] for item in unchanged_front], [self.place_a, self.place_b])

            unchanged_back = priority_queue.move(conn, email, self.place_b, 1)
            self.assertEqual([item["place_id"] for item in unchanged_back], [self.place_a, self.place_b])

    def test_remove_many_clears_both_and_resequences_what_remains(self) -> None:
        """
        Drops several places at once and keeps a surviving row's rank at zero

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            priority_queue.toggle(conn, email, self.place_a)
            priority_queue.toggle(conn, email, self.place_b)

            third = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Smorgasburg', 'smorgasburg')"
            ).lastrowid
            conn.commit()
            priority_queue.toggle(conn, email, third)

            remaining = priority_queue.remove_many(conn, email, [self.place_a, self.place_b])
            self.assertEqual([item["place_id"] for item in remaining], [third])

    def test_ensure_queued_adds_a_place_once(self) -> None:
        """
        Adds a place to the queue on the first call

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            items = priority_queue.ensure_queued(conn, email, self.place_a)
            self.assertEqual([item["place_id"] for item in items], [self.place_a])

    def test_ensure_queued_is_a_no_op_once_already_queued(self) -> None:
        """
        Leaves an already-queued place where it is, rather than removing it

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            priority_queue.ensure_queued(conn, email, self.place_a)
            items = priority_queue.ensure_queued(conn, email, self.place_a)
            self.assertEqual([item["place_id"] for item in items], [self.place_a])

    def test_two_accounts_have_independent_queues_even_for_the_same_place(self) -> None:
        """
        Keeps one account's flag on a place from showing up on the other account's queue

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()

            priority_queue.toggle(conn, "admin@example.com", self.place_a)
            priority_queue.toggle(conn, "chat@example.com", self.place_a)
            priority_queue.toggle(conn, "chat@example.com", self.place_b)

            admin_queue = priority_queue.queue_for_user(conn, "admin@example.com")
            chat_queue  = priority_queue.queue_for_user(conn, "chat@example.com")

            self.assertEqual([item["place_id"] for item in admin_queue], [self.place_a])
            self.assertEqual(
                sorted(item["place_id"] for item in chat_queue),
                sorted([self.place_a, self.place_b]),
            )

    def test_set_date_sets_then_clears_a_planned_date(self) -> None:
        """
        Writes a planned date onto a queued place, then clears it back to None

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            priority_queue.toggle(conn, email, self.place_a)

            dated = priority_queue.set_date(conn, email, self.place_a, "2026-11-21")
            self.assertEqual(dated[0]["planned_date"], "2026-11-21")
            self.assertFalse(dated[0]["is_synced"])

            cleared = priority_queue.set_date(conn, email, self.place_a, None)
            self.assertIsNone(cleared[0]["planned_date"])

    def test_clearing_a_synced_date_also_drops_the_sync_record(self) -> None:
        """
        Clears calendar_event_id, calendar_synced_at, and synced_by_email along with the date

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn  = get_db()
            email = "admin@example.com"

            priority_queue.toggle(conn, email, self.place_a)
            priority_queue.set_date(conn, email, self.place_a, "2026-11-21")
            conn.execute(
                "UPDATE priority_queue SET calendar_event_id = 'evt-1', "
                "calendar_synced_at = datetime('now'), synced_by_email = ? "
                "WHERE user_email = ? AND place_id = ?",
                (email, email, self.place_a),
            )
            conn.commit()

            cleared = priority_queue.set_date(conn, email, self.place_a, None)
            self.assertIsNone(cleared[0]["calendar_event_id"])
            self.assertIsNone(cleared[0]["calendar_synced_at"])
            self.assertIsNone(cleared[0]["synced_by_email"])
            self.assertFalse(cleared[0]["is_synced"])



# ========================================================================
#   Shared Accounts
# ========================================================================

class SharedQueueTest(PriorityQueueTestBase):
    """
    Covers the accounts in SHARED_QUEUE_EMAILS sharing one queue
    """

    def test_both_grouped_addresses_map_to_one_owner(self) -> None:
        """
        Sends both grouped addresses to the same owner and leaves an ungrouped one alone

        Args:
            None

        Returns:
            None
        """

        groups = TestingConfig.SHARED_QUEUE_EMAILS

        self.assertEqual(
            priority_queue.queue_owner("admin@example.com", groups),
            priority_queue.queue_owner("Admin.Two@example.com", groups),
        )
        self.assertEqual(priority_queue.queue_owner("chat@example.com", groups), "chat@example.com")
        self.assertIsNone(priority_queue.queue_owner(None, groups))

    def test_merge_combines_both_queues_with_one_copy_of_each_place(self) -> None:
        """
        Moves the second account's queue onto the owner's, dropping the place both had

        Args:
            None

        Returns:
            None
        """

        groups = TestingConfig.SHARED_QUEUE_EMAILS
        owner  = priority_queue.queue_owner("admin@example.com", groups)
        member = ({"admin@example.com", "admin.two@example.com"} - {owner}).pop()

        with self.app.app_context():
            conn = get_db()

            priority_queue.toggle(conn, owner, self.place_a)
            priority_queue.toggle(conn, member, self.place_a)
            priority_queue.toggle(conn, member, self.place_b)
            priority_queue.toggle(conn, "chat@example.com", self.place_b)

            moved = priority_queue.merge_shared_queues(conn, groups)

            owner_queue = priority_queue.queue_for_user(conn, owner)
            self.assertEqual(moved, 1)
            self.assertEqual([item["place_id"] for item in owner_queue], [self.place_a, self.place_b])
            self.assertEqual(priority_queue.queue_for_user(conn, member), [])
            self.assertEqual(len(priority_queue.queue_for_user(conn, "chat@example.com")), 1)

            self.assertEqual(priority_queue.merge_shared_queues(conn, groups), 0)

    def test_a_flag_from_one_account_shows_on_the_other(self) -> None:
        """
        Shows a place flagged from one grouped account as flagged from the other

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        self._login("admin", "admin.two@example.com")
        result = self.client.post(f"/queue/toggle/{self.place_b}/").get_json()
        self.assertEqual(
            [item["place_id"] for item in result["queue"]], [self.place_a, self.place_b]
        )

        html = self.client.get("/listing/katzs-deli/").get_data(as_text=True)
        self.assertIn("icon-queue is-active", html)

    def test_the_chat_account_keeps_its_own_queue(self) -> None:
        """
        Keeps the grouped accounts' flags off an account outside the group

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        self._login("chat", "chat@example.com")
        result = self.client.post(f"/queue/toggle/{self.place_b}/").get_json()
        self.assertEqual([item["place_id"] for item in result["queue"]], [self.place_b])



# ========================================================================
#   Route Authentication
# ========================================================================

class QueueRouteAuthTest(PriorityQueueTestBase):
    """
    Confirms the queue is login-required but open to both roles
    """

    def test_toggle_redirects_to_login_when_logged_out(self) -> None:
        """
        Redirects a signed-out toggle request to the login screen

        Args:
            None

        Returns:
            None
        """

        resp = self.client.post(f"/queue/toggle/{self.place_a}/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_admin_can_toggle(self) -> None:
        """
        Lets the admin role flag a place

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        resp = self.client.post(f"/queue/toggle/{self.place_a}/")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["queued"])

    def test_chat_role_can_also_toggle(self) -> None:
        """
        Lets the chat role flag a place too, since this is a personal list, not a Manage tool

        Args:
            None

        Returns:
            None
        """

        self._login("chat", "chat@example.com")
        resp = self.client.post(f"/queue/toggle/{self.place_a}/")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["queued"])



# ========================================================================
#   Route Behavior
# ========================================================================

class QueueRouteBehaviorTest(PriorityQueueTestBase):
    """
    Exercises the toggle, move, remove, and remove-many routes end to end
    """

    def test_toggle_response_carries_the_full_queue(self) -> None:
        """
        Returns queued, place_id, and the account's queue on a toggle

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        data = self.client.post(f"/queue/toggle/{self.place_a}/").get_json()

        self.assertEqual(data["place_id"], self.place_a)
        self.assertEqual(len(data["queue"]), 1)
        self.assertEqual(data["queue"][0]["name"], "Katz's Deli")

    def test_move_endpoint_reorders_the_queue(self) -> None:
        """
        Moves a place to the front through the move route

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")
        self.client.post(f"/queue/toggle/{self.place_b}/")

        resp = self.client.post(
            f"/queue/move/{self.place_b}/",
            json={"direction": -1},
        )
        data = resp.get_json()
        self.assertEqual([item["place_id"] for item in data["queue"]], [self.place_b, self.place_a])

    def test_move_endpoint_rejects_a_bad_direction(self) -> None:
        """
        Answers 400 when direction is not -1 or 1

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        resp = self.client.post(f"/queue/move/{self.place_a}/", json={"direction": 7})
        self.assertEqual(resp.status_code, 400)

    def test_remove_endpoint_drops_one_place(self) -> None:
        """
        Removes a single place through the remove route

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")
        self.client.post(f"/queue/toggle/{self.place_b}/")

        resp = self.client.post(f"/queue/remove/{self.place_a}/")
        data = resp.get_json()
        self.assertEqual([item["place_id"] for item in data["queue"]], [self.place_b])

    def test_remove_many_endpoint_drops_several_at_once(self) -> None:
        """
        Removes two places in one request through the remove-many route

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")
        self.client.post(f"/queue/toggle/{self.place_b}/")

        resp = self.client.post(
            "/queue/remove-many/",
            json={"place_ids": [self.place_a, self.place_b]},
        )
        data = resp.get_json()
        self.assertEqual(data["queue"], [])
        self.assertEqual(data["count"], 0)

    def test_date_endpoint_sets_then_clears_a_planned_date(self) -> None:
        """
        Sets a planned date through the date route, then clears it with a null date

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        resp = self.client.post(f"/queue/date/{self.place_a}/", json={"date": "2026-11-21"})
        data = resp.get_json()
        self.assertEqual(data["queue"][0]["planned_date"], "2026-11-21")

        resp = self.client.post(f"/queue/date/{self.place_a}/", json={"date": None})
        self.assertIsNone(resp.get_json()["queue"][0]["planned_date"])

    def test_date_endpoint_rejects_a_bad_format(self) -> None:
        """
        Answers 400 when the date is not a plain YYYY-MM-DD

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        resp = self.client.post(f"/queue/date/{self.place_a}/", json={"date": "11/21/2026"})
        self.assertEqual(resp.status_code, 400)

    def test_clearing_a_synced_date_deletes_its_calendar_event(self) -> None:
        """
        Calls google_calendar.delete_event before clearing a synced item's date

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")
        self.client.post(f"/queue/date/{self.place_a}/", json={"date": "2026-11-21"})

        with self.app.app_context():
            get_db().execute(
                "UPDATE priority_queue SET calendar_event_id = 'evt-1', synced_by_email = 'admin@example.com' "
                "WHERE place_id = ?",
                (self.place_a,),
            )
            get_db().commit()

        with mock.patch("blueprints.main.queue_routes.google_calendar.delete_event") as delete_mock:
            delete_mock.return_value = True
            resp = self.client.post(f"/queue/date/{self.place_a}/", json={"date": None})

        delete_mock.assert_called_once_with(mock.ANY, "admin@example.com", "evt-1")
        self.assertIsNone(resp.get_json()["queue"][0]["calendar_event_id"])

    def test_sync_endpoint_reports_not_connected_with_no_calendar_grant(self) -> None:
        """
        Answers connected: False rather than erroring when the account never connected Calendar

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")
        self.client.post(f"/queue/date/{self.place_a}/", json={"date": "2026-11-21"})

        resp = self.client.post("/queue/sync/")
        data = resp.get_json()
        self.assertFalse(data["connected"])
        self.assertEqual(data["queue"][0]["planned_date"], "2026-11-21")

    def test_the_flag_icon_shows_up_on_the_card_once_flagged(self) -> None:
        """
        Marks the flag icon active on the home screen once a place is queued

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('data-place-id="%d"' % self.place_a, html)
        self.assertIn("icon-queue is-active", html)

    def test_the_flag_icon_shows_up_on_the_listings_own_page_too(self) -> None:
        """
        Marks the flag icon active on the standalone listing page once flagged

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        html = self.client.get("/listing/katzs-deli/").get_data(as_text=True)
        self.assertIn('data-place-id="%d"' % self.place_a, html)
        self.assertIn("icon-queue is-active", html)

    def test_the_flag_icon_shows_up_on_the_edit_screen_too(self) -> None:
        """
        Marks the flag icon active on the edit screen once flagged

        Args:
            None

        Returns:
            None
        """

        self._login("admin", "admin@example.com")
        self.client.post(f"/queue/toggle/{self.place_a}/")

        html = self.client.get("/listing/katzs-deli/edit").get_data(as_text=True)
        self.assertIn('data-place-id="%d"' % self.place_a, html)
        self.assertIn("icon-queue is-active", html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()