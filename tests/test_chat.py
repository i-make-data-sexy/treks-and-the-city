"""
Tests for the chatbot: the login gate, the budget and rate-limit caps
that guard every call before it happens, the search tool's own filters
and 10-result cap, the forced present_results happy path, and adding
what it finds back into the library.

Follows tests/test_auth.py's pattern: a temp SQLite db per test, a
TestingConfig subclass, and create_app() run against it exactly like a
real boot. No real Anthropic or Google Places calls happen anywhere here.
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import (chat_db, chat_sessions, chat_tools, chatbot, geo,
                      quick_saves, resolver, search)
from services.db import get_db


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.
    """

    TESTING = True
    DATABASE_PATH = None  # Set per-test, before create_app() runs
    ANTHROPIC_API_KEY = "sk-test-not-a-real-key"
    GOOGLE_MAPS_API_KEY = "test-not-a-real-key"

    WTF_CSRF_ENABLED = False


class ChatTestBase(unittest.TestCase):
    """
    Shared setup: a fresh temp database, a logged-in test client, and one
    saved place + list to search and add against.
    """

    def setUp(self):
        """
        Builds a throwaway app on a temp database and seeds one list with one place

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

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO lists (name, slug, kind) "
                "VALUES ('NYC Tacos', 'nyc-tacos', 'saved_list')"
            )
            list_id = conn.execute(
                "SELECT id FROM lists WHERE slug = 'nyc-tacos'"
            ).fetchone()["id"]

            conn.execute(
                "INSERT INTO places (name, slug, note, rating, place_id) "
                "VALUES ('Birria-Landia', 'birria-landia', 'Great birria tacos', 4.7, 'gplace-1')"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'birria-landia'"
            ).fetchone()["id"]
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            conn.commit()

            self.list_id = list_id
            self.place_id = place_id

    def tearDown(self):
        """
        Removes the temporary database file

        Args:
            None

        Returns:
            None
        """
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self):
        """
        Marks the test client's session as an admin

        Args:
            None

        Returns:
            None
        """
        with self.client.session_transaction() as sess:
            sess["role"] = "admin"


# ========================================================================
#   Login gate
# ========================================================================

class ChatAuthTest(ChatTestBase):

    def test_chat_page_redirects_when_logged_out(self) -> None:
        """
        Checks that chat page redirects when logged out

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/chat/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_api_chat_returns_401_not_a_redirect_when_logged_out(self) -> None:
        """
        Checks that api chat returns 401 not a redirect when logged out

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/api/chat/", json={"message": "hi"})
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json(), {"error": "login required"})

    def test_chat_page_loads_once_logged_in(self) -> None:
        """
        Checks that chat page loads once logged in

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.get("/chat/")
        self.assertEqual(resp.status_code, 200)

    def test_usage_page_requires_login(self) -> None:
        """
        Checks that usage page requires login

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/manage/chat-usage/")
        self.assertEqual(resp.status_code, 302)

    def test_map_shows_the_chat_button_once_logged_in(self) -> None:
        """
        Checks that map shows the chat button once logged in

        The map screen's entry point is the floating button, not a nav pill.

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("chat-fab", html)
        self.assertNotIn("nav-chat", html)

    def test_other_screens_show_the_chat_nav_pill(self) -> None:
        """
        Checks that other screens show the chat nav pill

        Away from the map and from Chat itself, the pill is how you get
        there. On those two it is dropped, since the map has the floating
        button and the Chat screens would only be pointing at
        themselves.

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get("/manage/chat-usage/").get_data(as_text=True)
        self.assertIn("nav-chat", html)
        self.assertNotIn("chat-fab", html)

    def test_the_back_link_matches_every_other_one_in_the_app(self) -> None:
        """
        Checks that the back link matches every other one in the app

        Same markup as the listing and tagging screens, which is what
        gives it their padding, muted styling, navy hover and the arrow
        that nudges left (see .back-row/.back-link/.back-arrow in
        app.css).

        Args:
            None

        Returns:
            None
        """
        self._login()
        for url in ("/chat/", "/chat/history/"):
            html = self.client.get(url).get_data(as_text=True)
            self.assertIn('<div class="wrap back-row">', html, url)
            self.assertIn('<span class="back-arrow" aria-hidden="true">&larr;</span>',
                          html, url)

    def test_back_to_map_keeps_the_filters_you_came_from(self) -> None:
        """
        Checks that back to map keeps the filters you came from

        Chat is usually opened from the floating button while looking at
        a filtered map, so a bare link home would undo the work that
        prompted the question. It is the same reason the listing page's back
        link returns you to your search.

        Args:
            None

        Returns:
            None
        """
        self._login()
        filtered = "/?near=40.793937%2C-73.973675&exclude=outside-nyc"
        html = self.client.get(
            "/chat/", headers={"Referer": "http://localhost" + filtered}
        ).get_data(as_text=True)
        self.assertIn("near=40.793937", html)
        self.assertIn("exclude=outside-nyc", html)

    def test_back_to_map_falls_home_when_there_is_no_map_to_return_to(self) -> None:
        """
        Checks that back to map falls home when there is no map to return to

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get(
            "/chat/", headers={"Referer": "http://localhost/manage/chat-usage/"}
        ).get_data(as_text=True)
        self.assertIn('<a class="back-link" href="/">', html)

    def test_the_chat_screens_drop_their_own_nav_pill(self) -> None:
        """
        Checks that the chat screens drop their own nav pill

        Args:
            None

        Returns:
            None
        """
        self._login()
        for url in ("/chat/", "/chat/history/"):
            html = self.client.get(url).get_data(as_text=True)
            self.assertNotIn("nav-chat", html, url)
            self.assertIn("Back to map" if url == "/chat/" else "Back to Chat", html)

    def test_the_old_ask_url_still_lands_on_chat(self) -> None:
        """
        Checks that the old ask url still lands on chat

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.get("/ask/")
        self.assertEqual(resp.status_code, 301)
        self.assertIn("/chat/", resp.headers["Location"])


# ========================================================================
#   Budget and rate limiting
# ========================================================================

class ChatCapsTest(ChatTestBase):

    def _seed_usage(self, count, cost_cents=0.0, minutes_ago=0):
        """
        Inserts chat_usage rows stamped a given number of minutes in the past

        Args:
            count (int): How many rows to insert
            cost_cents (float): Cost recorded on each row
            minutes_ago (int): How far back to stamp the rows

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            stamp = (datetime.utcnow() - timedelta(minutes=minutes_ago)).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            for _ in range(count):
                conn.execute(
                    "INSERT INTO chat_usage (created_at, model, scope, cost_cents) "
                    "VALUES (?, 'claude-sonnet-5', 'saved', ?)",
                    (stamp, cost_cents),
                )
            conn.commit()

    def test_rate_limit_blocks_at_cap(self) -> None:
        """
        Checks that rate limit blocks at cap

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(20, minutes_ago=5)
            self.assertFalse(chatbot.check_rate_limit(conn, limit_per_hour=20))

    def test_rate_limit_allows_under_cap(self) -> None:
        """
        Checks that rate limit allows under cap

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(19, minutes_ago=5)
            self.assertTrue(chatbot.check_rate_limit(conn, limit_per_hour=20))

    def test_rate_limit_window_expires(self) -> None:
        """
        Checks that rate limit window expires

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(20, minutes_ago=90)  # More than an hour ago
            self.assertTrue(chatbot.check_rate_limit(conn, limit_per_hour=20))

    def test_budget_blocks_once_month_spend_reaches_cap(self) -> None:
        """
        Checks that budget blocks once month spend reaches cap

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(1, cost_cents=500.0)
            self.assertFalse(chatbot.check_budget(conn, monthly_budget_cents=500))

    def test_budget_allows_under_cap(self) -> None:
        """
        Checks that budget allows under cap

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(1, cost_cents=100.0)
            self.assertTrue(chatbot.check_budget(conn, monthly_budget_cents=500))

    def test_api_chat_blocked_returns_429_without_reserving_a_row(self) -> None:
        """
        Checks that api chat blocked returns 429 without reserving a row

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(20, minutes_ago=5)

        resp = self.client.post("/api/chat/", json={"message": "hi"})
        self.assertEqual(resp.status_code, 429)

        with self.app.app_context():
            # Still exactly the 20 seeded rows, since a blocked attempt must
            # not itself count toward the next window
            count = chat_db.get_chat_db().execute(
                "SELECT COUNT(*) FROM chat_usage"
            ).fetchone()[0]
            self.assertEqual(count, 20)

    def test_reserve_usage_row_counts_before_the_api_call(self) -> None:
        """
        Checks that reserve usage row counts before the api call

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi")
            row = conn.execute(
                "SELECT model, scope, cost_cents FROM chat_usage WHERE id = ?", (row_id,)
            ).fetchone()
            self.assertEqual(row["model"], "claude-sonnet-5")
            self.assertEqual(row["scope"], "saved")
            self.assertEqual(row["cost_cents"], 0)

    def test_finalize_usage_row_records_cost(self) -> None:
        """
        Checks that finalize usage row records cost

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi")
            usage = SimpleNamespace(input_tokens=1000, output_tokens=500,
                                    cache_read_input_tokens=0, cache_creation_input_tokens=0)
            cost = chatbot.finalize_usage_row(conn, row_id, usage=usage)
            self.assertGreater(cost, 0)
            row = conn.execute(
                "SELECT cost_cents, input_tokens, output_tokens FROM chat_usage WHERE id = ?",
                (row_id,),
            ).fetchone()
            self.assertEqual(row["input_tokens"], 1000)
            self.assertAlmostEqual(row["cost_cents"], cost)

    def test_reserve_usage_row_records_source_env(self) -> None:
        """
        Checks that reserve usage row records source env

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(
                conn, "claude-sonnet-5", "saved", "hi", source_env="staging",
            )
            row = conn.execute(
                "SELECT source_env FROM chat_usage WHERE id = ?", (row_id,)
            ).fetchone()
            self.assertEqual(row["source_env"], "staging")


# ========================================================================
#   The shared ledger
# ========================================================================

# The whole point of splitting chat_usage into its own database
# (services/chat_db.py) is this. Two Flask apps standing in
# for staging and production, each with their OWN places.db but
# pointed at the SAME chat_usage.db, must see one combined total.

class SharedLedgerTest(unittest.TestCase):

    def setUp(self):
        # Two separate places.db files (staging and production each keep
        # their own real library on purpose), one shared chat_usage.db
        # (the fix). All three are throwaway temp files, cleaned up in
        # tearDown
        """
        Builds a staging app and a production app that share one chat usage database

        Args:
            None

        Returns:
            None
        """
        fd, self.staging_places = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.staging_places)

        fd, self.prod_places = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.prod_places)

        fd, self.shared_chat_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.shared_chat_db)

        def make_config(database_path, app_env):
            """
            Builds a test config class pointed at the given places database and the shared ledger

            Args:
                database_path (str): Path of the places database for this app
                app_env (str): Environment name, such as 'staging' or 'production'

            Returns:
                type: A TestingConfig subclass
            """
            return type("SharedLedgerConfig", (TestingConfig,), {
                "DATABASE_PATH": database_path,
                "CHAT_DB_PATH": self.shared_chat_db,
                "APP_ENV": app_env,
            })

        self.staging_app = create_app(make_config(self.staging_places, "staging"))
        self.prod_app = create_app(make_config(self.prod_places, "production"))

    def tearDown(self):
        """
        Removes the temporary database files and their WAL sidecars

        Args:
            None

        Returns:
            None
        """
        for path in (self.staging_places, self.prod_places, self.shared_chat_db):
            if os.path.exists(path):
                os.remove(path)
            for sidecar in (f"{path}-wal", f"{path}-shm"):
                if os.path.exists(sidecar):
                    os.remove(sidecar)

    def test_usage_logged_on_staging_counts_toward_productions_budget(self) -> None:
        """
        Checks that usage logged on staging counts toward productions budget

        Args:
            None

        Returns:
            None
        """
        with self.staging_app.app_context():
            conn = chat_db.get_chat_db()
            chatbot.reserve_usage_row(
                conn, "claude-sonnet-5", "saved", "hi", source_env="staging",
            )
            row_id = conn.execute(
                "SELECT id FROM chat_usage ORDER BY id DESC LIMIT 1"
            ).fetchone()["id"]
            conn.execute("UPDATE chat_usage SET cost_cents = 500 WHERE id = ?", (row_id,))
            conn.commit()

        # "Production" is a different app instance with a different
        # places.db, yet it reads the same spend and blocks on it, because
        # it's the same real Anthropic key and the same real budget
        with self.prod_app.app_context():
            conn = chat_db.get_chat_db()
            self.assertFalse(chatbot.check_budget(conn, monthly_budget_cents=500))
            self.assertEqual(chatbot.month_spend_cents(conn), 500)

    def test_usage_page_on_either_environment_shows_the_combined_total(self) -> None:
        """
        Checks that usage page on either environment shows the combined total

        Args:
            None

        Returns:
            None
        """
        with self.staging_app.app_context():
            conn = chat_db.get_chat_db()
            chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi", source_env="staging")

        with self.prod_app.app_context():
            conn = chat_db.get_chat_db()
            chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi", source_env="production")

        staging_client = self.staging_app.test_client()
        with staging_client.session_transaction() as sess:
            sess["role"] = "admin"
        html = staging_client.get("/manage/chat-usage/").get_data(as_text=True)
        # Both turns, though only one was ever sent through this app
        # instance's own /api/chat/
        self.assertIn("2", html)

    def test_a_places_db_wipe_does_not_touch_the_shared_ledger(self) -> None:
        """
        Checks that a places db wipe does not touch the shared ledger

        Args:
            None

        Returns:
            None
        """
        with self.staging_app.app_context():
            conn = chat_db.get_chat_db()
            chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi")

        os.remove(self.staging_places)

        with self.prod_app.app_context():
            count = chat_db.get_chat_db().execute(
                "SELECT COUNT(*) FROM chat_usage"
            ).fetchone()[0]
            self.assertEqual(count, 1)


# ========================================================================
#   Search_saved_places tool + sort_by
# ========================================================================

class SearchToolTest(ChatTestBase):

    def test_run_search_saved_places_finds_the_seeded_place(self) -> None:
        """
        Checks that run search saved places finds the seeded place

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            result = chat_tools.run_search_saved_places(conn, {"dish": "birria"})
            names = [r["name"] for r in result["results"]]
            self.assertIn("Birria-Landia", names)

    def test_run_search_saved_places_includes_the_slug(self) -> None:
        """
        Checks that run search saved places includes the slug

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            result = chat_tools.run_search_saved_places(conn, {"dish": "birria"})
            row = next(r for r in result["results"] if r["name"] == "Birria-Landia")
            self.assertEqual(row["slug"], "birria-landia")

    def test_run_search_saved_places_caps_at_ten(self) -> None:
        """
        Checks that run search saved places caps at ten

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            for i in range(15):
                conn.execute(
                    "INSERT INTO places (name, slug, rating) VALUES (?, ?, ?)",
                    (f"Extra Place {i}", f"extra-place-{i}", 4.0),
                )
            conn.commit()
            result = chat_tools.run_search_saved_places(conn, {"limit": 20})
            self.assertLessEqual(len(result["results"]), 10)

    def test_sort_by_rating_orders_highest_first(self) -> None:
        """
        Checks that sort by rating orders highest first

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, rating) VALUES ('Low Rated', 'low-rated', 3.0)"
            )
            conn.commit()
            rows = search.search_places(conn, sort_by="rating")
            rated = [r for r in rows if r["rating"] is not None]
            self.assertEqual(rated, sorted(rated, key=lambda r: -r["rating"]))

    def test_sort_by_price_orders_cheapest_first(self) -> None:
        """
        Checks that sort by price orders cheapest first

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Cheap Eats', 'cheap-eats')"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'cheap-eats'"
            ).fetchone()["id"]
            conn.execute(
                "INSERT INTO enrichment (place_id, price_amount) VALUES (?, 5)", (place_id,)
            )
            conn.commit()
            rows = search.search_places(conn, sort_by="price")
            priced = [r for r in rows if r["price_amount"] is not None]
            self.assertEqual(priced, sorted(priced, key=lambda r: r["price_amount"]))

    def test_omitting_sort_by_reproduces_default_ordering(self) -> None:
        """
        Checks that omitting sort by reproduces default ordering

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            default_order = [r["id"] for r in search.search_places(conn)]
            explicit_relevance = [r["id"] for r in search.search_places(conn, sort_by="relevance")]
            self.assertEqual(default_order, explicit_relevance)


# ========================================================================
#   The forced present_results happy path (stubbed Anthropic client)
# ========================================================================

class FakeToolUseBlock:
    def __init__(self, id, name, input):
        """
        Stores the fields of a stubbed tool_use content block

        Args:
            id (str): Tool call id
            name (str): Tool name
            input (dict): Tool input payload

        Returns:
            None
        """
        self.type = "tool_use"
        self.id = id
        self.name = name
        self.input = input


class FakeResponse:
    def __init__(self, content, stop_reason, usage):
        """
        Stores the fields of a stubbed final Anthropic message

        Args:
            content (list): Content blocks
            stop_reason (str): Why the model stopped
            usage (object): Token usage counts

        Returns:
            None
        """
        self.content = content
        self.stop_reason = stop_reason
        self.usage = usage


class FakeStreamEvent:
    """
    One event off the stream, in the shape run_chat_turn reads: a `type`
    plus whichever fields that type carries. The real SDK emits `text`
    events (with .text) and `input_json` events (with .snapshot, its
    running parse of the tool call being written).
    """

    def __init__(self, type, **fields):
        """
        Sets the event type and copies each extra field onto the event as an attribute

        Args:
            type (str): Event type
            **fields (object): Extra attributes carried by that event type

        Returns:
            None
        """
        self.type = type
        for name, value in fields.items():
            setattr(self, name, value)


class FakeStream:
    """A context manager standing in for client.messages.stream(...)."""

    def __init__(self, response, events=None):
        """
        Stores the final message and the events to emit, with an empty text stream

        Args:
            response (FakeResponse): The message returned by get_final_message
            events (list): Events emitted while iterating, or None for none

        Returns:
            None
        """
        self._response = response
        self._events = events or []
        self.text_stream = iter(())  # No incidental text in these tests

    def __iter__(self):
        """
        Iterates over the stubbed stream events

        Args:
            None

        Returns:
            iterator: An iterator over the stored events
        """
        return iter(self._events)

    def __enter__(self):
        """
        Enters the context manager and returns the stream itself

        Args:
            None

        Returns:
            FakeStream: This stream
        """
        return self

    def __exit__(self, *exc_info):
        """
        Leaves the context manager without suppressing exceptions

        Args:
            *exc_info (object): Exception type, value, and traceback, if any

        Returns:
            bool: Always False
        """
        return False

    def get_final_message(self):
        """
        Returns the stubbed final message

        Args:
            None

        Returns:
            FakeResponse: The response given at construction
        """
        return self._response


class FakeMessages:
    """
    Hands back one FakeResponse per call to .stream(), in order. A
    single response works for a one-turn test, and a list lets a test drive
    a multi-iteration tool loop (e.g. a search call, then present_results).

    `events` is what that stream emits on the way to the final message,
    for the tests that care about what streams rather than what lands.
    """

    def __init__(self, responses, events=None):
        """
        Stores the responses to hand back, one per stream call

        Args:
            responses (FakeResponse | list): A single response or a list used in order
            events (list): Events each stream emits before the final message, or None

        Returns:
            None
        """
        self._responses = responses if isinstance(responses, list) else [responses]
        self._events = events
        self._calls = 0

    def stream(self, **kwargs):
        """
        Returns a FakeStream for the next queued response, repeating the last one when the queue runs out

        Args:
            **kwargs (object): Ignored request arguments

        Returns:
            FakeStream: A stream wrapping the next response
        """
        response = self._responses[min(self._calls, len(self._responses) - 1)]
        self._calls += 1
        return FakeStream(response, self._events)


class FakeAnthropicClient:
    def __init__(self, responses, events=None, **kwargs):
        """
        Builds a client whose messages attribute serves the given stubbed responses

        Args:
            responses (FakeResponse | list): Responses to serve
            events (list): Events each stream emits, or None
            **kwargs (object): Ignored client arguments

        Returns:
            None
        """
        self.messages = FakeMessages(responses, events)


class ChatTurnTest(ChatTestBase):

    def test_present_results_is_delivered_as_the_done_event(self) -> None:
        """
        Checks that present results is delivered as the done event

        Args:
            None

        Returns:
            None
        """
        usage = SimpleNamespace(input_tokens=200, output_tokens=80,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        response = FakeResponse(
            content=[FakeToolUseBlock(
                "tool_1", "present_results",
                {
                    "summary": "Found one taco spot.",
                    "results": [{
                        "source": "saved", "place_id": self.place_id,
                        "name": "Birria-Landia", "why_matched": "on NYC Tacos",
                    }],
                },
            )],
            stop_reason="tool_use",
            usage=usage,
        )

        with self.app.app_context():
            conn = get_db()
            chat_conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(chat_conn, "claude-sonnet-5", "saved", "birria tacos")

            original_client_cls = chatbot.anthropic.Anthropic
            chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(response)
            try:
                events = list(chatbot.run_chat_turn(
                    conn, "birria tacos", [], "saved",
                    {"anthropic_key": "test", "google_maps_key": "test"},
                    row_id, chat_conn,
                ))
            finally:
                chatbot.anthropic.Anthropic = original_client_cls

            done_events = [e for e in events if '"type": "done"' in e]
            self.assertEqual(len(done_events), 1)
            self.assertIn("Found one taco spot.", done_events[0])
            self.assertIn("Birria-Landia", done_events[0])

            row = chat_conn.execute(
                "SELECT cost_cents, input_tokens FROM chat_usage WHERE id = ?", (row_id,)
            ).fetchone()
            self.assertEqual(row["input_tokens"], 200)
            self.assertGreater(row["cost_cents"], 0)

    def test_a_non_array_results_field_degrades_to_an_empty_list(self) -> None:
        """
        Checks that a non array results field degrades to an empty list

        Args:
            None

        Returns:
            None
        """
        usage = SimpleNamespace(input_tokens=150, output_tokens=60,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        response = FakeResponse(
            content=[FakeToolUseBlock(
                "tool_1", "present_results",
                {"summary": "Top-rated spots.", "results": "not actually a list"},
            )],
            stop_reason="tool_use",
            usage=usage,
        )

        with self.app.app_context():
            conn = get_db()
            chat_conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(chat_conn, "claude-sonnet-5", "all", "top rated")

            original_client_cls = chatbot.anthropic.Anthropic
            chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(response)
            try:
                events = list(chatbot.run_chat_turn(
                    conn, "top rated", [], "all",
                    {"anthropic_key": "test", "google_maps_key": "test"},
                    row_id, chat_conn,
                ))
            finally:
                chatbot.anthropic.Anthropic = original_client_cls

            done_events = [e for e in events if '"type": "done"' in e]
            self.assertEqual(len(done_events), 1)
            payload = json.loads(done_events[0].split("data: ", 1)[1])
            self.assertEqual(payload["results"], [])

    def test_done_event_reports_which_search_tools_actually_ran(self) -> None:
        """
        Checks that done event reports which search tools actually ran

        Args:
            None

        Returns:
            None
        """
        usage = SimpleNamespace(input_tokens=100, output_tokens=40,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        search_turn = FakeResponse(
            content=[FakeToolUseBlock("tool_1", "search_saved_places", {"dish": "birria"})],
            stop_reason="tool_use",
            usage=usage,
        )
        present_turn = FakeResponse(
            content=[FakeToolUseBlock(
                "tool_2", "present_results",
                {"summary": "Found it.", "results": []},
            )],
            stop_reason="tool_use",
            usage=usage,
        )

        with self.app.app_context():
            conn = get_db()
            chat_conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(chat_conn, "claude-sonnet-5", "saved", "birria tacos")

            original_client_cls = chatbot.anthropic.Anthropic
            chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(
                [search_turn, present_turn]
            )
            try:
                events = list(chatbot.run_chat_turn(
                    conn, "birria tacos", [], "saved",
                    {"anthropic_key": "test", "google_maps_key": "test"},
                    row_id, chat_conn,
                ))
            finally:
                chatbot.anthropic.Anthropic = original_client_cls

            done_events = [e for e in events if '"type": "done"' in e]
            self.assertEqual(len(done_events), 1)
            self.assertIn('"tools_used": ["search_saved_places"]', done_events[0])


# ========================================================================
#   Adding results back into the library
# ========================================================================

class NoteMergeTest(ChatTestBase):
    """
    A note typed into the add bar, landing on a place that already has
    one. It used to be discarded silently; now it is appended and handed
    back to be read through.
    """

    def _note(self):
        """
        Reads the seeded place's current note from the database

        Args:
            None

        Returns:
            str: The note text, or None when the place has none
        """
        with self.app.app_context():
            return get_db().execute(
                "SELECT note FROM places WHERE id = ?", (self.place_id,)
            ).fetchone()["note"]

    def test_a_note_is_appended_to_the_one_already_there(self) -> None:
        """
        Checks that a note is appended to the one already there

        Args:
            None

        Returns:
            None
        """
        self._login()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "new_list_name": "Weekend",
            "note": "Cash only, closes at 9",
        })

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            self._note(), "Great birria tacos\n\nCash only, closes at 9")

    def test_the_merge_comes_back_so_it_can_be_edited(self) -> None:
        """
        Checks that the merge comes back so it can be edited

        Two notes joined end to end rarely read as one, so the response
        names what it joined, and that is what opens the modal.

        Args:
            None

        Returns:
            None
        """
        self._login()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "new_list_name": "Weekend",
            "note": "Cash only",
        })

        merged = resp.get_json()["merged"]
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["place_id"], self.place_id)
        self.assertEqual(merged[0]["name"], "Birria-Landia")
        self.assertEqual(merged[0]["note"], "Great birria tacos\n\nCash only")

    def test_a_first_note_is_not_reported_as_a_merge(self) -> None:
        """
        Checks that a first note is not reported as a merge

        Nothing was joined, so there is nothing to read through.

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            conn = get_db()
            conn.execute("UPDATE places SET note = NULL WHERE id = ?", (self.place_id,))
            conn.commit()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "new_list_name": "Weekend",
            "note": "Cash only",
        })

        self.assertEqual(resp.get_json()["merged"], [])
        self.assertEqual(self._note(), "Cash only")

    def test_adding_the_same_place_twice_with_the_same_note_says_it_once(self) -> None:
        """
        Checks that adding the same place twice with the same note says it once

        Args:
            None

        Returns:
            None
        """
        self._login()

        for _ in range(2):
            self.client.post("/api/chat/add/", json={
                "items": [{"source": "saved", "place_id": self.place_id}],
                "new_list_name": "Weekend",
                "note": "Cash only",
            })

        self.assertEqual(self._note(), "Great birria tacos\n\nCash only")

    def test_adding_without_a_note_leaves_the_existing_one_alone(self) -> None:
        """
        Checks that adding without a note leaves the existing one alone

        Args:
            None

        Returns:
            None
        """
        self._login()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "new_list_name": "Weekend",
        })

        self.assertEqual(resp.get_json()["merged"], [])
        self.assertEqual(self._note(), "Great birria tacos")

    def test_a_new_result_that_is_already_saved_appends_too(self) -> None:
        """
        Checks that a new result that is already saved appends too

        The discovery path writes through importers.write_records, which
        only fills a BLANK note, so this branch needs the append of its
        own. It reaches a place already on file whenever "Both" or
        "Saved only" put one in front of you again.

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {"status": "ok", "address": "123 Fake St"}
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-1",
                    "name": "Birria-Landia", "lat": 40.7, "lng": -73.9,
                }],
                "new_list_name": "Weekend",
                "note": "Cash only",
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self._note(), "Great birria tacos\n\nCash only")
        self.assertEqual(len(resp.get_json()["merged"]), 1)

    def test_the_edited_note_can_be_saved_back(self) -> None:
        """
        Checks that the edited note can be saved back

        Args:
            None

        Returns:
            None
        """
        self._login()

        resp = self.client.post("/api/chat/note/", json={
            "place_id": self.place_id,
            "note": "Great birria tacos. Cash only, closes at 9.",
        })

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            self._note(), "Great birria tacos. Cash only, closes at 9.")

    def test_saving_a_note_for_a_place_that_is_not_there(self) -> None:
        """
        Checks that saving a note for a place that is not there

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post("/api/chat/note/", json={
            "place_id": 9999, "note": "Nowhere"})
        self.assertEqual(resp.status_code, 404)

    def test_saving_a_note_needs_a_place_id(self) -> None:
        """
        Checks that saving a note needs a place id

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post("/api/chat/note/", json={"note": "Nowhere"})
        self.assertEqual(resp.status_code, 400)

    def test_the_note_route_is_behind_the_login(self) -> None:
        """
        Checks that the note route is behind the login

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/api/chat/note/", json={
            "place_id": self.place_id, "note": "Nowhere"})
        self.assertEqual(resp.status_code, 401)


class AddResultsTest(ChatTestBase):

    def test_adding_a_saved_result_links_it_to_the_chosen_list(self) -> None:
        """
        Checks that adding a saved result links it to the chosen list

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Weekend Plans', 'weekend-plans', 'saved_list')"
            )
            new_list_id = conn.execute(
                "SELECT id FROM lists WHERE slug = 'weekend-plans'"
            ).fetchone()["id"]
            conn.commit()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": new_list_id,
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["added"], [self.place_id])

        with self.app.app_context():
            linked = get_db().execute(
                "SELECT 1 FROM place_lists WHERE place_id = ? AND list_id = ?",
                (self.place_id, new_list_id),
            ).fetchone()
            self.assertIsNotNone(linked)

    def test_adding_a_new_result_creates_exactly_one_place(self) -> None:
        """
        Checks that adding a new result creates exactly one place

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {
            "status": "ok", "address": "123 Fake St", "rating": 4.5,
            "price_level": 2, "business_status": "OPERATIONAL",
        }
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-brand-new",
                    "name": "Zip Line Adventure", "lat": 40.7, "lng": -73.9,
                }],
                "new_list_name": "Adrenaline",
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(len(body["added"]), 1)
        self.assertEqual(body["errors"], [])

        with self.app.app_context():
            conn = get_db()
            rows = conn.execute(
                "SELECT * FROM places WHERE place_id = 'gplace-brand-new'"
            ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["address"], "123 Fake St")
            self.assertEqual(rows[0]["rating"], 4.5)

    def test_adding_a_new_result_auto_applies_google_confirmed_amenity_tags(self) -> None:
        """
        Checks that adding a new result auto applies google confirmed amenity tags

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {
            "status": "ok", "address": "1 Amenity Ave",
            "outdoor_seating": True, "wheelchair_accessible": False,
            "delivery": True,
        }
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-amenities",
                    "name": "Patio Place", "lat": 40.7, "lng": -73.9,
                }],
                "new_list_name": "Patios",
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        place_id = resp.get_json()["added"][0]

        with self.app.app_context():
            applied = {
                row["slug"] for row in get_db().execute(
                    "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                    " WHERE pt.place_id = ?", (place_id,)
                )
            }
            # True answers become real tags with no click required...
            self.assertIn("outdoor-seating", applied)
            self.assertIn("delivery", applied)
            # ...and a confirmed false never gets applied, same as a
            # field Google never answered at all
            self.assertNotIn("wheelchair-accessible", applied)

    def test_adding_a_new_result_marks_it_reviewed(self) -> None:
        """
        Checks that adding a new result marks it reviewed

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {"status": "ok", "address": "1 Confirmed Way"}
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-reviewed",
                    "name": "Confirmed Cafe", "lat": 40.7, "lng": -73.9,
                }],
                "new_list_name": "Confirmed",
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        place_id = resp.get_json()["added"][0]

        with self.app.app_context():
            row = get_db().execute(
                "SELECT review_status, match_score, lat FROM places WHERE id = ?",
                (place_id,),
            ).fetchone()
            self.assertEqual(row["review_status"], "accepted")
            self.assertEqual(row["match_score"], 1.0)
            # Trusted, per mapview.filtered_places(), is exactly this:
            # a real coordinate plus review_status accepted or a
            # confident match_score. Confirming both is what actually
            # buys the place its pin
            self.assertIsNotNone(row["lat"])

    def test_adding_a_new_result_tags_google_confirmed_facts_with_google_source(self) -> None:
        """
        Checks that adding a new result tags google confirmed facts with google source

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {"status": "ok", "address": "1 Amenity Ave",
                        "outdoor_seating": True}
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-source-check",
                    "name": "Source Check Cafe", "lat": 40.7, "lng": -73.9,
                }],
                "new_list_name": "Source Check",
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        place_id = resp.get_json()["added"][0]

        with self.app.app_context():
            row = get_db().execute(
                "SELECT pt.source FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ? AND t.slug = 'outdoor-seating'",
                (place_id,),
            ).fetchone()
            self.assertEqual(row["source"], "google")

    def test_adding_a_saved_result_auto_applies_google_confirmed_tags_already_on_file(self) -> None:
        """
        Checks that adding a saved result auto applies google confirmed tags already on file

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            conn = get_db()
            # Simulates a place an earlier backfill already fetched
            # Google details for, but that never got a chat-add pass
            # (or any tagging-screen visit) to turn the confirmed
            # answer into a real tag
            conn.execute(
                "UPDATE places SET outdoor_seating = 1, dine_in = 1 WHERE id = ?",
                (self.place_id,),
            )
            conn.commit()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": self.list_id,
        })
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            applied = {
                row["slug"] for row in get_db().execute(
                    "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                    " WHERE pt.place_id = ?", (self.place_id,)
                )
            }
            self.assertIn("outdoor-seating", applied)
            self.assertIn("dine-in", applied)

    def test_adding_a_new_result_queues_a_quick_add_reminder_to_save_it_on_maps(self) -> None:
        """
        Checks that adding a new result queues a quick add reminder to save it on maps

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {"status": "ok", "address": "1 Adrenaline Way"}
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-needs-resave",
                    "name": "Zip Line Adventure", "lat": 40.7, "lng": -73.9,
                }],
                "new_list_name": "Adrenaline",
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        added_place_id = resp.get_json()["added"][0]

        with self.app.app_context():
            # The place is already in the app, but nobody's saved it on
            # Google Maps yet. That reminder is what makes this row
            # different from an ordinary Quick Add paste
            rows = quick_saves.pending_saves(get_db())
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["resolved_name"], "Zip Line Adventure")
            self.assertEqual(rows[0]["added_place_id"], added_place_id)
            self.assertEqual(rows[0]["list_hint"], "Adrenaline")
            self.assertIn("gplace-needs-resave", rows[0]["maps_url"])

        # A "saved" result already exists on Maps by definition, so it
        # shouldn't pick up a reminder too
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Coffee', 'coffee', 'saved_list')"
            )
            coffee_list_id = conn.execute("SELECT id FROM lists WHERE slug = 'coffee'").fetchone()["id"]
            conn.commit()

        self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": coffee_list_id,
        })

        with self.app.app_context():
            self.assertEqual(len(quick_saves.pending_saves(get_db())), 1)

    def test_adding_the_same_new_place_twice_does_not_duplicate(self) -> None:
        """
        Checks that adding the same new place twice does not duplicate

        Args:
            None

        Returns:
            None
        """
        self._login()

        fake_details = {"status": "ok", "address": "1 Loop Rd"}
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            for _ in range(2):
                self.client.post("/api/chat/add/", json={
                    "items": [{
                        "source": "new", "google_place_id": "gplace-dedup",
                        "name": "Loop Park", "lat": 1.0, "lng": 2.0,
                    }],
                    "new_list_name": "Loops",
                })
        finally:
            resolver.fetch_place_details = original_fetch

        with self.app.app_context():
            count = get_db().execute(
                "SELECT COUNT(*) FROM places WHERE place_id = 'gplace-dedup'"
            ).fetchone()[0]
            self.assertEqual(count, 1)

    def test_add_requires_login(self) -> None:
        """
        Checks that add requires login

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": self.list_id,
        })
        self.assertEqual(resp.status_code, 401)

    def test_adding_a_saved_result_with_tags_applies_them(self) -> None:
        """
        Checks that adding a saved result with tags applies them

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            some_slug = get_db().execute("SELECT slug FROM tags LIMIT 1").fetchone()["slug"]

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": self.list_id,
            "tags": [some_slug],
        })
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            applied = get_db().execute(
                "SELECT 1 FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ? AND t.slug = ?",
                (self.place_id, some_slug),
            ).fetchone()
            self.assertIsNotNone(applied)

    def test_adding_a_new_result_with_tags_applies_them(self) -> None:
        """
        Checks that adding a new result with tags applies them

        Args:
            None

        Returns:
            None
        """
        self._login()

        with self.app.app_context():
            some_slug = get_db().execute("SELECT slug FROM tags LIMIT 1").fetchone()["slug"]

        fake_details = {"status": "ok", "address": "1 Tag St"}
        original_fetch = resolver.fetch_place_details
        resolver.fetch_place_details = lambda session, key, gid, timeout=20: fake_details
        try:
            resp = self.client.post("/api/chat/add/", json={
                "items": [{
                    "source": "new", "google_place_id": "gplace-tagged",
                    "name": "Tagged Spot", "lat": 3.0, "lng": 4.0,
                }],
                "new_list_name": "Tag Test List",
                "tags": [some_slug],
            })
        finally:
            resolver.fetch_place_details = original_fetch

        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(len(body["added"]), 1)

        with self.app.app_context():
            new_id = body["added"][0]
            applied = get_db().execute(
                "SELECT 1 FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ? AND t.slug = ?",
                (new_id, some_slug),
            ).fetchone()
            self.assertIsNotNone(applied)


# ========================================================================
#   Saved conversations
# ========================================================================

# The screen used to keep nothing at all: a reload started over. These
# cover the reversal: that a thread is created, appended to, read
# back for the model, and rendered again on the way in.

class ChatSessionTest(ChatTestBase):

    def _present_response(self, summary="Found one taco spot.", results=None):
        """
        Builds one stubbed turn that goes straight to present_results

        Args:
            summary (str): Summary the model reports
            results (list): Result items to present, or None for an empty list

        Returns:
            FakeResponse: The stubbed response
        """
        usage = SimpleNamespace(input_tokens=100, output_tokens=40,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        return FakeResponse(
            content=[FakeToolUseBlock("tool_1", "present_results", {
                "summary": summary,
                "results": results if results is not None else [],
            })],
            stop_reason="tool_use",
            usage=usage,
        )

    def _ask(self, message, scope="saved", token=None, summary="Found one taco spot."):
        """
        Posts one question with the Anthropic client stubbed out

        Args:
            message (str): The question to ask
            scope (str): Search scope sent with the question
            token (str): Session token of an existing thread, or None to start one
            summary (str): Summary the stubbed model returns

        Returns:
            tuple: The response object and its body text
        """
        original = chatbot.anthropic.Anthropic
        chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(
            self._present_response(summary=summary)
        )
        try:
            payload = {"message": message, "scope": scope}
            if token:
                payload["session_token"] = token
            resp = self.client.post("/api/chat/", json=payload)
            body = resp.get_data(as_text=True)
        finally:
            chatbot.anthropic.Anthropic = original
        return resp, body

    def _latest(self):
        """
        Returns the most recent saved conversation

        Args:
            None

        Returns:
            Row: The newest chat session row
        """
        with self.app.app_context():
            return chat_sessions.recent_sessions(get_db())[0]

    def test_first_question_creates_a_thread_and_announces_it(self) -> None:
        """
        Checks that first question creates a thread and announces it

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp, body = self._ask("where can I get birria tacos")

        self.assertEqual(resp.status_code, 200)
        self.assertIn('"type": "session"', body)

        with self.app.app_context():
            sessions = chat_sessions.recent_sessions(get_db())
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0]["title"], "where can I get birria tacos")

    def test_both_sides_of_the_turn_are_saved(self) -> None:
        """
        Checks that both sides of the turn are saved

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos", summary="Birria-Landia is your spot.")

        with self.app.app_context():
            conn = get_db()
            session_id = chat_sessions.recent_sessions(conn)[0]["id"]
            messages = chat_sessions.messages_for_render(conn, session_id)

        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual(messages[0]["content"], "birria tacos")
        self.assertEqual(messages[1]["content"], "Birria-Landia is your spot.")

    def test_a_follow_up_carries_the_thread_to_the_model(self) -> None:
        """
        Checks that a follow up carries the thread to the model

        The second question is answered with the first one in context.

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")

        session = self._latest()

        seen = {}
        original = chatbot.run_chat_turn

        def spy(conn, message, history, scope, *args, **kwargs):
            """
            Records the history handed to run_chat_turn, then delegates to the real function

            Args:
                conn (Connection): Database connection
                message (str): The question being asked
                history (list): Prior turns passed to the model
                scope (str): Search scope
                *args (object): Passed through unchanged
                **kwargs (object): Passed through unchanged

            Returns:
                generator: The real run_chat_turn result
            """
            seen["history"] = history
            return original(conn, message, history, scope, *args, **kwargs)

        chatbot.run_chat_turn = spy
        try:
            self._ask("what about tortas", token=session["token"])
        finally:
            chatbot.run_chat_turn = original

        self.assertEqual(
            [turn["content"] for turn in seen["history"]],
            ["birria tacos", "Found one taco spot."],
        )

    def test_a_follow_up_stays_in_the_same_thread(self) -> None:
        """
        Checks that a follow up stays in the same thread

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")

        session = self._latest()
        self._ask("what about tortas", token=session["token"])

        with self.app.app_context():
            conn = get_db()
            self.assertEqual(len(chat_sessions.recent_sessions(conn)), 1)
            self.assertEqual(len(chat_sessions.messages_for_render(conn, session["id"])), 4)

    def test_changing_scope_mid_thread_is_remembered(self) -> None:
        """
        Checks that changing scope mid thread is remembered

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos", scope="saved")

        session = self._latest()
        self._ask("anywhere new", scope="new", token=session["token"])

        self.assertEqual(self._latest()["scope"], "new")

    def test_reopening_a_thread_renders_what_was_said(self) -> None:
        """
        Checks that reopening a thread renders what was said

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos", summary="Birria-Landia is your spot.")

        session = self._latest()
        url = f"/chat/{session['token']}/"

        html = self.client.get(url).get_data(as_text=True)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertIn("Birria-Landia is your spot.", html)
        # The thread's own title takes the heading over the generic one
        self.assertIn("birria tacos", html)

    def test_a_thread_that_no_longer_exists_starts_a_fresh_one(self) -> None:
        """
        Checks that a thread that no longer exists starts a fresh one

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.get("/chat/deadbeefdeadbeef/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/chat/", resp.headers["Location"])

    def test_a_blocked_question_leaves_no_empty_thread_behind(self) -> None:
        """
        Checks that a blocked question leaves no empty thread behind

        Nothing is created for a turn the budget refuses to run.

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.app.config["CHAT_MONTHLY_BUDGET_CENTS"] = 0

        resp = self.client.post("/api/chat/", json={"message": "hi", "scope": "saved"})
        self.assertEqual(resp.status_code, 402)

        with self.app.app_context():
            self.assertEqual(chat_sessions.recent_sessions(get_db()), [])

    def test_visiting_the_screen_without_asking_saves_nothing(self) -> None:
        """
        Checks that visiting the screen without asking saves nothing

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.get("/chat/")

        with self.app.app_context():
            self.assertEqual(chat_sessions.recent_sessions(get_db()), [])

    def test_history_lists_the_thread(self) -> None:
        """
        Checks that history lists the thread

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")

        html = self.client.get("/chat/history/").get_data(as_text=True)
        self.assertIn("birria tacos", html)
        # Both menus a thread was asked under show on its row
        self.assertIn("Saved only", html)
        self.assertIn("All of NYC", html)

    def test_adding_from_a_thread_credits_it(self) -> None:
        """
        Checks that adding from a thread credits it

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")

        session = self._latest()

        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": self.list_id,
            "session_token": session["token"],
        })
        self.assertEqual(resp.status_code, 200)

        self.assertEqual(self._latest()["places_added"], 1)

    def test_a_long_question_is_cut_to_a_readable_title(self) -> None:
        """
        Checks that a long question is cut to a readable title

        Args:
            None

        Returns:
            None
        """
        long_question = (
            "where can I find somewhere quiet to read on a rainy afternoon "
            "without paying too much for coffee"
        )
        title = chat_sessions.derive_title(long_question)
        self.assertLessEqual(len(title), chat_sessions.MAX_TITLE_LENGTH + 1)
        self.assertTrue(title.endswith("\u2026"))
        # Cut on a word boundary, never mid-word
        self.assertNotIn("afterno\u2026", title)

    def test_a_thread_is_addressed_by_a_random_token_not_its_row_number(self) -> None:
        """
        Checks that a thread is addressed by a random token not its row number

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")

        session = self._latest()
        self.assertRegex(session["token"], r"^[0-9a-f]{16}$")
        # Not "the id does not appear in the token", since a random hex string
        # contains any given digit most of the time, which made that
        # assertion fail roughly nine runs in ten for the right reason and
        # pass for the wrong one. What matters is that the URL carries
        # something other than the row number.
        self.assertNotEqual(session["token"], str(session["id"]))

        html = self.client.get("/chat/history/").get_data(as_text=True)
        self.assertIn(f"/chat/{session['token']}/", html)
        self.assertNotIn(f'href="/chat/{session["id"]}/"', html)

    def test_two_threads_get_different_tokens(self) -> None:
        """
        Checks that two threads get different tokens

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")
        self._ask("tortas")

        with self.app.app_context():
            tokens = [s["token"] for s in chat_sessions.recent_sessions(get_db())]
        self.assertEqual(len(set(tokens)), 2)

    def test_an_old_numeric_url_still_reaches_its_thread(self) -> None:
        """
        Checks that an old numeric url still reaches its thread

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")
        session = self._latest()

        resp = self.client.get(f"/chat/id/{session['id']}/")
        self.assertEqual(resp.status_code, 301)
        self.assertIn(session["token"], resp.headers["Location"])

    def test_a_conversation_saved_before_tokens_existed_gets_one(self) -> None:
        """
        Checks that a conversation saved before tokens existed gets one

        The column arrived after the rows could have, so init_schema
        backfills it, the same as it does for place and list slugs.

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO chat_sessions (title, scope, location) VALUES (?, ?, ?)",
                ("An older thread", "saved", "nyc"),
            )
            conn.commit()

            filled = chat_sessions.backfill_tokens(conn)
            self.assertEqual(filled, 1)

            row = conn.execute(
                "SELECT token FROM chat_sessions WHERE title = 'An older thread'"
            ).fetchone()
        self.assertRegex(row["token"], r"^[0-9a-f]{16}$")

    def test_a_thread_can_be_renamed(self) -> None:
        """
        Checks that a thread can be renamed

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")
        session = self._latest()

        resp = self.client.post(f"/chat/{session['token']}/rename/",
                                data={"title": "  Taco   research  "})
        self.assertEqual(resp.status_code, 302)

        renamed = self._latest()
        self.assertEqual(renamed["title"], "Taco research")
        self.assertEqual(renamed["token"], session["token"])

        html = self.client.get(f"/chat/{session['token']}/").get_data(as_text=True)
        self.assertIn("Taco research", html)

    def test_renaming_to_nothing_falls_back_to_the_question_asked(self) -> None:
        """
        Checks that renaming to nothing falls back to the question asked

        A row with no title at all would read as a broken thread.

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._ask("birria tacos")
        session = self._latest()

        self.client.post(f"/chat/{session['token']}/rename/", data={"title": "   "})
        self.assertEqual(self._latest()["title"], "birria tacos")

    def test_the_rename_control_only_appears_once_there_is_a_thread(self) -> None:
        """
        Checks that the rename control only appears once there is a thread

        Args:
            None

        Returns:
            None
        """
        self._login()
        fresh = self.client.get("/chat/").get_data(as_text=True)
        self.assertNotIn("chat-title-editor", fresh)

        self._ask("birria tacos")
        opened = self.client.get(
            f"/chat/{self._latest()['token']}/"
        ).get_data(as_text=True)
        self.assertIn("chat-title-editor", opened)

    def test_the_answer_is_told_not_to_narrate_its_own_search(self) -> None:
        """
        Checks that the answer is told not to narrate its own search

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            prompt = chatbot.build_system_prompt(get_db(), "all", "nyc")
        self.assertIn("never about your own search", prompt)
        self.assertIn("what you discarded", prompt)

    def test_a_short_question_keeps_its_own_wording(self) -> None:
        """
        Checks that a short question keeps its own wording

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(chat_sessions.derive_title("any good tacos?"), "any good tacos?")

    def test_the_model_window_always_starts_with_a_question(self) -> None:
        """
        Checks that the model window always starts with a question

        The window is a slice out of the middle of a long thread, so it
        can begin on an answer whose question fell off the end, and the
        API rejects a conversation that opens with an assistant turn,
        failing the whole question rather than losing a little context.

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            session_id = chat_sessions.create_session(conn, "first question", "saved")

            # More exchanges than the window holds, so it has to slice,
            # plus one unanswered question on the end. That odd count
            # is what lands the slice on an answer rather than a
            # question. An even thread happens to slice cleanly, so a
            # test built on one would pass with the bug still in place.
            for n in range(chat_sessions.MODEL_HISTORY_TURNS):
                chat_sessions.append_message(conn, session_id, "user", f"question {n}")
                chat_sessions.append_message(conn, session_id, "assistant", f"answer {n}")
            chat_sessions.append_message(conn, session_id, "user", "unanswered")

            history = chat_sessions.history_for_model(conn, session_id)

        self.assertTrue(history)
        self.assertEqual(history[0]["role"], "user")

    def test_a_question_whose_answer_was_never_saved_is_dropped(self) -> None:
        """
        Checks that a question whose answer was never saved is dropped

        A turn that died mid-answer (closed tab, model error) leaves a
        user message with nothing after it. The next question is about to
        be appended right behind it, so it goes.

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            session_id = chat_sessions.create_session(conn, "first question", "saved")
            chat_sessions.append_message(conn, session_id, "user", "first question")
            chat_sessions.append_message(conn, session_id, "assistant", "first answer")
            chat_sessions.append_message(conn, session_id, "user", "orphaned question")

            history = chat_sessions.history_for_model(conn, session_id)

        self.assertEqual([turn["role"] for turn in history], ["user", "assistant"])
        self.assertEqual(history[-1]["content"], "first answer")

    def test_a_thread_of_one_orphaned_question_sends_no_history(self) -> None:
        """
        Checks that a thread of one orphaned question sends no history

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            session_id = chat_sessions.create_session(conn, "only question", "saved")
            chat_sessions.append_message(conn, session_id, "user", "only question")

            self.assertEqual(chat_sessions.history_for_model(conn, session_id), [])


# ========================================================================
#   New only
# ========================================================================

# The scope's whole promise is "places you do not have yet", so what
# enforces it is which tools exist and what gets filtered before the
# model ever sees it, not a line in the prompt

class NewOnlyScopeTest(ChatTestBase):

    def test_already_saved_places_are_filtered_out_of_discovery(self) -> None:
        """
        Checks that already saved places are filtered out of discovery

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            # The place gplace-1 is the seeded Birria-Landia; gplace-new is not on file
            result = chat_tools.drop_already_saved(conn, {"results": [
                {"google_place_id": "gplace-1", "name": "Birria-Landia"},
                {"google_place_id": "gplace-new", "name": "Somewhere New"},
            ]})

        self.assertEqual([r["name"] for r in result["results"]], ["Somewhere New"])
        self.assertEqual(result["already_saved_count"], 1)

    def test_a_candidate_with_no_place_id_is_kept(self) -> None:
        """
        Checks that a candidate with no place id is kept

        Unmatchable is not the same as already-saved.

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            result = chat_tools.drop_already_saved(get_db(), {"results": [
                {"name": "No Id Here"},
            ]})
        self.assertEqual(len(result["results"]), 1)

    def test_an_error_result_passes_straight_through(self) -> None:
        """
        Checks that an error result passes straight through

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            result = chat_tools.drop_already_saved(get_db(), {"error": "lookup failed"})
        self.assertEqual(result, {"error": "lookup failed"})

    def _tools_offered_for(self, scope):
        """
        Runs one stubbed turn and reports which tools the model was given

        Which tools exist is how each scope is actually enforced. A
        prompt asking the model not to search saved places is a request,
        while not handing it the tool is a guarantee, so this is what the
        scope tests assert on.

        Args:
            scope (str): 'new', 'saved', or 'all'

        Returns:
            list: The tool names passed to the Anthropic client
        """
        captured = {}

        class CapturingMessages(FakeMessages):
            def stream(self, **kwargs):
                """
                Records the tool names in the request, then delegates to the base stream

                Args:
                    **kwargs (object): Request arguments, including the tools list

                Returns:
                    FakeStream: A stream wrapping the next response
                """
                captured["tools"] = [t["name"] for t in kwargs.get("tools", [])]
                return super().stream(**kwargs)

        usage = SimpleNamespace(input_tokens=10, output_tokens=5,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        response = FakeResponse(
            content=[FakeToolUseBlock("t1", "present_results", {"summary": "none", "results": []})],
            stop_reason="tool_use", usage=usage,
        )

        class CapturingClient:
            def __init__(self, **kwargs):
                """
                Builds a client whose messages attribute captures the tools it is given

                Args:
                    **kwargs (object): Ignored client arguments

                Returns:
                    None
                """
                self.messages = CapturingMessages(response)

        with self.app.app_context():
            conn = get_db()
            chat_conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(chat_conn, "claude-sonnet-5", scope, "a question")

            original = chatbot.anthropic.Anthropic
            chatbot.anthropic.Anthropic = lambda **kw: CapturingClient(**kw)
            try:
                list(chatbot.run_chat_turn(
                    conn, "a question", [], scope,
                    {"anthropic_key": "test", "google_maps_key": "test"},
                    row_id, chat_conn,
                ))
            finally:
                chatbot.anthropic.Anthropic = original

        return captured["tools"]

    def test_new_only_never_gets_the_saved_search_tool(self) -> None:
        """
        Checks that new only never gets the saved search tool

        Args:
            None

        Returns:
            None
        """
        tools = self._tools_offered_for("new")
        self.assertIn("search_new_places", tools)
        self.assertNotIn("search_saved_places", tools)

    def test_saved_only_never_gets_the_discovery_tool(self) -> None:
        """
        Checks that saved only never gets the discovery tool

        Args:
            None

        Returns:
            None
        """
        tools = self._tools_offered_for("saved")
        self.assertIn("search_saved_places", tools)
        self.assertNotIn("search_new_places", tools)

    def test_all_listings_gets_both(self) -> None:
        """
        Checks that all listings gets both

        Args:
            None

        Returns:
            None
        """
        tools = self._tools_offered_for("all")
        self.assertIn("search_saved_places", tools)
        self.assertIn("search_new_places", tools)

    def test_the_new_only_prompt_says_saved_places_were_filtered_out(self) -> None:
        """
        Checks that the new only prompt says saved places were filtered out

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            prompt = chatbot.build_system_prompt(get_db(), "new")
        self.assertIn("discovery ONLY", prompt)
        self.assertIn("filtered out", prompt)

    def test_new_only_needs_a_maps_key(self) -> None:
        """
        Checks that new only needs a maps key

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.app.config["GOOGLE_MAPS_API_KEY"] = ""
        resp = self.client.post("/api/chat/", json={"message": "hi", "scope": "new"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("GOOGLE_MAPS_API_KEY", resp.get_json()["error"])

    def test_an_unknown_scope_falls_back_to_new(self) -> None:
        """
        Checks that an unknown scope falls back to new

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(chat_sessions.normalize_scope("nonsense"), "new")
        self.assertEqual(chat_sessions.normalize_scope(None), "new")
        self.assertEqual(chat_sessions.normalize_scope("all"), "all")


# ========================================================================
#   Location
# ========================================================================

# Every option is a real box on the map rather than a string matched
# against an address, so both halves of a search (Google's and the
# library's) answer to the same definition of "in Manhattan"

class LocationTest(ChatTestBase):

    # Times Square, Brooklyn Botanic Garden, a Catskills trailhead, and a
    # Jersey City spot just across the water. The last one is the
    # case a box alone gets wrong, since every rectangle drawn around New
    # York also covers northern New Jersey
    MANHATTAN = (40.7580, -73.9855, "1 Times Sq, New York, NY 10036, USA")
    BROOKLYN = (40.6680, -73.9630, "990 Washington Ave, Brooklyn, NY 11225, USA")
    CATSKILLS = (42.0300, -74.3000, "Phoenicia, NY 12464, USA")
    NEW_JERSEY = (40.7280, -74.0780, "1 Exchange Pl, Jersey City, NJ 07302, USA")

    def _seed(self, name, lat, lng, address=None):
        """
        Saves one place on a list

        Args:
            name (str): Place name
            lat (float): Latitude, or None
            lng (float): Longitude, or None
            address (str): Address text, or None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            cursor = conn.execute(
                "INSERT INTO places (name, slug, lat, lng, address) VALUES (?, ?, ?, ?, ?)",
                (name, name.lower().replace(" ", "-"), lat, lng, address),
            )
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (cursor.lastrowid, self.list_id),
            )
            conn.commit()

    def _names_within(self, location):
        """
        Returns the names of saved places that pass every rule for a location

        Args:
            location (str): Location key, such as 'manhattan'

        Returns:
            set: Matching place names
        """
        with self.app.app_context():
            rows = search.search_places(
                get_db(),
                box=geo.box_for(location),
                states=geo.states_for(location),
                exclude_states=geo.excluded_states_for(location),
                cities=geo.cities_for(location),
            )
        return {row["name"] for row in rows}

    def setUp(self):
        """
        Seeds the base fixtures plus one place in each test region

        Args:
            None

        Returns:
            None
        """
        super().setUp()
        self._seed("Times Square", *self.MANHATTAN)
        self._seed("Botanic Garden", *self.BROOKLYN)
        self._seed("Catskills Trail", *self.CATSKILLS)
        self._seed("Jersey Spot", *self.NEW_JERSEY)

    def test_manhattan_excludes_the_other_boroughs(self) -> None:
        """
        Checks that manhattan excludes the other boroughs

        Args:
            None

        Returns:
            None
        """
        names = self._names_within("manhattan")
        self.assertIn("Times Square", names)
        self.assertNotIn("Botanic Garden", names)
        self.assertNotIn("Jersey Spot", names)

    def test_all_of_nyc_covers_the_boroughs_but_not_the_state(self) -> None:
        """
        Checks that all of nyc covers the boroughs but not the state

        Args:
            None

        Returns:
            None
        """
        names = self._names_within("nyc")
        self.assertIn("Times Square", names)
        self.assertIn("Botanic Garden", names)
        self.assertNotIn("Catskills Trail", names)

    def test_all_of_ny_reaches_upstate(self) -> None:
        """
        Checks that all of ny reaches upstate

        Args:
            None

        Returns:
            None
        """
        names = self._names_within("ny")
        self.assertIn("Catskills Trail", names)
        self.assertIn("Times Square", names)
        self.assertNotIn("Jersey Spot", names)

    def test_outside_ny_is_the_mirror_image(self) -> None:
        """
        Checks that outside ny is the mirror image

        Args:
            None

        Returns:
            None
        """
        names = self._names_within("outside_ny")
        self.assertIn("Jersey Spot", names)
        self.assertNotIn("Times Square", names)
        self.assertNotIn("Catskills Trail", names)

    def test_new_jersey_is_not_new_york_however_close_it_sits(self) -> None:
        """
        Checks that new jersey is not new york however close it sits

        The case a box alone gets wrong. Jersey City is inside every
        rectangle you can draw around New York, so only the address
        settles it, which is why the two mechanisms both exist.

        Args:
            None

        Returns:
            None
        """
        for location in ("nyc", "manhattan", "ny"):
            self.assertNotIn("Jersey Spot", self._names_within(location), location)

        self.assertTrue(geo.contains(geo.NY_STATE_BOX, *self.NEW_JERSEY[:2]))
        self.assertTrue(geo.contains(geo.NYC_BOX, *self.NEW_JERSEY[:2]))

    def test_a_discovery_result_across_the_river_is_trimmed_too(self) -> None:
        """
        Checks that a discovery result across the river is trimmed too

        The same rule, applied to what Google hands back.

        Args:
            None

        Returns:
            None
        """
        candidates = [
            {"name": "Manhattan Spot", "address": "5 Ave, New York, NY 10011, USA"},
            {"name": "Hoboken Spot", "address": "1 Hudson St, Hoboken, NJ 07030, USA"},
        ]
        kept = [c for c in candidates if geo.address_allowed("nyc", c["address"])]
        self.assertEqual([c["name"] for c in kept], ["Manhattan Spot"])

    def test_a_place_with_no_address_is_not_dropped_by_either_state_rule(self) -> None:
        """
        Checks that a place with no address is not dropped by either state rule

        SQL's NOT of a NULL is NULL, not true, so without an explicit
        IS NULL arm, a place with no address on file passes "All of NY"
        and is silently dropped by "Outside NY", which cannot both be
        right. geo.address_allowed takes the same view: an address that
        names no state breaks no rule.

        Args:
            None

        Returns:
            None
        """
        # Coordinates in Manhattan, but nothing written down about where
        # it is, so only the boxless option can speak to it
        self._seed("Unaddressed Spot", 40.7580, -73.9855, None)
        self.assertIn("Unaddressed Spot", self._names_within("outside_ny"))
        self.assertTrue(geo.address_allowed("outside_ny", None))
        self.assertTrue(geo.address_allowed("ny", None))

    def test_a_place_with_no_coordinates_is_judged_on_its_address(self) -> None:
        """
        Checks that a place with no coordinates is judged on its address

        Roughly a tenth of the library has no coordinates on file.
        Failing them at the box would put all of them out of reach of
        Chat under every location at once, including the default, so
        they pass the box and the address decides, like everything else.

        Args:
            None

        Returns:
            None
        """
        self._seed("Coordinateless Midtown", None, None,
                   "1 W 34th St, New York, NY 10001, USA")
        self._seed("Coordinateless Hoboken", None, None,
                   "1 Hudson St, Hoboken, NJ 07030, USA")

        manhattan = self._names_within("manhattan")
        self.assertIn("Coordinateless Midtown", manhattan)

        # ...and the filter still has teeth: the address rules out the
        # one across the river even with nothing to place it by
        self.assertNotIn("Coordinateless Hoboken", manhattan)
        self.assertNotIn("Coordinateless Hoboken", self._names_within("nyc"))
        self.assertIn("Coordinateless Hoboken", self._names_within("outside_ny"))

    def test_manhattan_only_excludes_the_other_boroughs(self) -> None:
        """
        Checks that manhattan only excludes the other boroughs

        The case a box gets wrong in the other direction. Brooklyn Bridge
        Park sits INSIDE any rectangle drawn around Manhattan, and it is
        as much New York as Midtown is, so neither the box nor the state
        can rule it out, and only the city can.

        Args:
            None

        Returns:
            None
        """
        self._seed("Brooklyn Bridge Park", 40.7003, -73.9967,
                   "334 Furman St, Brooklyn, NY 11201, USA")
        self._seed("Yankee Stadium", 40.8296, -73.9262,
                   "1 E 161 St, Bronx, NY 10451, USA")

        self.assertTrue(geo.contains(geo.MANHATTAN_BOX, 40.7003, -73.9967))

        manhattan = self._names_within("manhattan")
        self.assertIn("Times Square", manhattan)
        self.assertNotIn("Brooklyn Bridge Park", manhattan)
        self.assertNotIn("Yankee Stadium", manhattan)

        # Both are still New York City, which is the whole distinction
        nyc = self._names_within("nyc")
        self.assertIn("Brooklyn Bridge Park", nyc)
        self.assertIn("Yankee Stadium", nyc)

    def test_google_gets_a_restriction_not_a_bias(self) -> None:
        """
        Checks that google gets a restriction not a bias

        A bias would happily hand back Hoboken when Manhattan ran thin.

        Args:
            None

        Returns:
            None
        """
        sent = {}

        class FakeResponse:
            status_code = 200

            @staticmethod
            def json():
                """
                Returns an empty places payload

                Args:
                    None

                Returns:
                    dict: A payload with no places
                """
                return {"places": []}

        class FakeSession:
            def post(self, url, headers=None, json=None, timeout=None):
                """
                Records the JSON body sent and returns a stubbed response

                Args:
                    url (str): Request URL
                    headers (dict): Request headers
                    json (dict): Request body, copied into the sent record
                    timeout (int): Request timeout

                Returns:
                    FakeResponse: A stubbed 200 response
                """
                sent.update(json or {})
                return FakeResponse()

        chat_tools.run_search_new_places(
            FakeSession(), "test-key", {"query": "coffee"}, location="manhattan",
        )

        self.assertIn("locationRestriction", sent)
        self.assertNotIn("locationBias", sent)
        rectangle = sent["locationRestriction"]["rectangle"]
        self.assertAlmostEqual(rectangle["low"]["latitude"], geo.MANHATTAN_BOX[0])
        self.assertAlmostEqual(rectangle["high"]["longitude"], geo.MANHATTAN_BOX[3])

    def test_outside_ny_drops_the_new_york_bias(self) -> None:
        """
        Checks that outside ny drops the new york bias

        Biasing to New York on an explicitly not-New-York search is
        exactly backwards.

        Args:
            None

        Returns:
            None
        """
        sent = {}

        class FakeResponse:
            status_code = 200

            @staticmethod
            def json():
                """
                Returns an empty places payload

                Args:
                    None

                Returns:
                    dict: A payload with no places
                """
                return {"places": []}

        class FakeSession:
            def post(self, url, headers=None, json=None, timeout=None):
                """
                Records the JSON body sent and returns a stubbed response

                Args:
                    url (str): Request URL
                    headers (dict): Request headers
                    json (dict): Request body, copied into the sent record
                    timeout (int): Request timeout

                Returns:
                    FakeResponse: A stubbed 200 response
                """
                sent.update(json or {})
                return FakeResponse()

        chat_tools.run_search_new_places(
            FakeSession(), "test-key", {"query": "coffee"}, location="outside_ny",
        )

        self.assertNotIn("locationBias", sent)
        self.assertNotIn("locationRestriction", sent)

    def test_the_prompt_says_where_it_is_looking(self) -> None:
        """
        Checks that the prompt says where it is looking

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            prompt = chatbot.build_system_prompt(get_db(), "new", "manhattan")
        self.assertIn("Manhattan", prompt)
        self.assertIn("must not widen it", prompt)

    def test_a_thread_remembers_where_it_was_looking(self) -> None:
        """
        Checks that a thread remembers where it was looking

        Args:
            None

        Returns:
            None
        """
        self._login()

        original = chatbot.anthropic.Anthropic
        usage = SimpleNamespace(input_tokens=10, output_tokens=5,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        response = FakeResponse(
            content=[FakeToolUseBlock("t1", "present_results", {"summary": "ok", "results": []})],
            stop_reason="tool_use", usage=usage,
        )
        chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(response)
        try:
            self.client.post("/api/chat/", json={
                "message": "hiking", "scope": "new", "location": "ny",
            })
        finally:
            chatbot.anthropic.Anthropic = original

        with self.app.app_context():
            session = chat_sessions.recent_sessions(get_db())[0]
        self.assertEqual(session["location"], "ny")

        html = self.client.get(f"/chat/{session['token']}/").get_data(as_text=True)
        self.assertIn('value="ny"\n                        selected', html)

    def test_an_unknown_location_falls_back_to_nyc(self) -> None:
        """
        Checks that an unknown location falls back to nyc

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(geo.normalize("mars"), "nyc")
        self.assertEqual(geo.normalize(None), "nyc")
        self.assertEqual(geo.normalize("manhattan"), "manhattan")


# ========================================================================
#   Streaming the results
# ========================================================================

# present_results arrives as one tool call, but the SDK hands back a
# running parse of it, so cards can be drawn as they are written
# instead of all landing together at the end

class ResultStreamingTest(ChatTestBase):

    def test_a_finished_result_is_released_and_the_half_written_one_held(self) -> None:
        """
        Checks that a finished result is released and the half written one held

        Args:
            None

        Returns:
            None
        """
        snapshot = {"summary": "Two spots", "results": [
            {"source": "new", "name": "First Place", "address": "1 Main St"},
            {"source": "new", "name": "Second Pl"},   # Still being written
        ]}
        ready = chatbot.stream_ready_results(snapshot, already_seen=0)
        self.assertEqual([r["name"] for r in ready], ["First Place"])

    def test_nothing_is_released_twice(self) -> None:
        """
        Checks that nothing is released twice

        Args:
            None

        Returns:
            None
        """
        snapshot = {"results": [{"name": "A"}, {"name": "B"}, {"name": "C"}]}
        first = chatbot.stream_ready_results(snapshot, already_seen=0)
        self.assertEqual([r["name"] for r in first], ["A", "B"])
        self.assertEqual(chatbot.stream_ready_results(snapshot, already_seen=2), [])

    def test_another_tools_input_is_ignored(self) -> None:
        """
        Checks that another tools input is ignored

        Only present_results has a `results` array, which is what makes
        this safe to run against every tool's input stream.

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(
            chatbot.stream_ready_results({"text": "birria", "vibes": ["cozy"]}, 0), []
        )
        self.assertEqual(chatbot.stream_ready_results("not a dict", 0), [])
        self.assertEqual(chatbot.stream_ready_results({"results": "oops"}, 0), [])

    def test_cards_stream_out_as_the_model_writes_them(self) -> None:
        """
        Checks that cards stream out as the model writes them

        Args:
            None

        Returns:
            None
        """
        usage = SimpleNamespace(input_tokens=10, output_tokens=5,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        final = FakeResponse(
            content=[FakeToolUseBlock("t1", "present_results", {
                "summary": "Three spots.",
                "results": [{"source": "new", "name": "One"},
                            {"source": "new", "name": "Two"},
                            {"source": "new", "name": "Three"}],
            })],
            stop_reason="tool_use", usage=usage,
        )

        # The snapshot growing an entry at a time, the way the SDK
        # reports a tool call being written
        events = [
            FakeStreamEvent("input_json", snapshot={"results": [{"name": "One"}]}),
            FakeStreamEvent("input_json", snapshot={"results": [
                {"name": "One"}, {"name": "Two"}]}),
            FakeStreamEvent("input_json", snapshot={"results": [
                {"name": "One"}, {"name": "Two"}, {"name": "Three"}]}),
        ]

        with self.app.app_context():
            conn = get_db()
            chat_conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(chat_conn, "claude-sonnet-5", "new", "q")

            original = chatbot.anthropic.Anthropic
            chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(final, events)
            try:
                stream = list(chatbot.run_chat_turn(
                    conn, "q", [], "new",
                    {"anthropic_key": "test", "google_maps_key": "test"},
                    row_id, chat_conn,
                ))
            finally:
                chatbot.anthropic.Anthropic = original

        streamed = [json.loads(e[6:]) for e in stream if '"type": "result"' in e]
        self.assertEqual([e["result"]["name"] for e in streamed], ["One", "Two"])
        self.assertEqual([e["index"] for e in streamed], [0, 1])

        # The last card never streamed, so the done event has to carry
        # the full set for the client to finish the list from
        done = [json.loads(e[6:]) for e in stream if '"type": "done"' in e][0]
        self.assertEqual([r["name"] for r in done["results"]], ["One", "Two", "Three"])


# ========================================================================
#   How many results come back
# ========================================================================

# Everything was capped at 10, in four separate places, which quietly
# truncated real answers. Ask for every pedestrian bridge in the city
# and you got ten of them with nothing saying there were more

class ResultCountTest(ChatTestBase):

    def _seed_many(self, count):
        """
        Saves a number of Manhattan bridge places on the seeded list

        Args:
            count (int): How many places to insert

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            for n in range(count):
                cursor = conn.execute(
                    "INSERT INTO places (name, slug, lat, lng, address) VALUES (?, ?, ?, ?, ?)",
                    (f"Bridge {n}", f"bridge-{n}", 40.75, -73.98,
                     f"{n} Span Way, New York, NY 10001, USA"),
                )
                conn.execute("INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                             (cursor.lastrowid, self.list_id))
            conn.commit()

    def test_a_saved_search_can_return_more_than_ten(self) -> None:
        """
        Checks that a saved search can return more than ten

        Args:
            None

        Returns:
            None
        """
        self._seed_many(40)
        with self.app.app_context():
            found = chat_tools.run_search_saved_places(
                get_db(), {"text": "Bridge", "limit": 40},
            )
        self.assertEqual(len(found["results"]), 40)

    def test_a_saved_search_still_has_a_ceiling(self) -> None:
        """
        Checks that a saved search still has a ceiling

        Generous, but not a way to pull the whole library into one turn.

        Args:
            None

        Returns:
            None
        """
        self._seed_many(60)
        with self.app.app_context():
            found = chat_tools.run_search_saved_places(
                get_db(), {"text": "Bridge", "limit": 5000},
            )
        self.assertEqual(len(found["results"]), chat_tools.SAVED_SEARCH_MAX)

    def test_present_results_no_longer_caps_the_answer(self) -> None:
        """
        Checks that present results no longer caps the answer

        Args:
            None

        Returns:
            None
        """
        schema = chat_tools.PRESENT_RESULTS_TOOL["input_schema"]
        self.assertNotIn("maxItems", schema["properties"]["results"])

    def test_the_prompt_asks_for_every_match_rather_than_ten(self) -> None:
        """
        Checks that the prompt asks for every match rather than ten

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            prompt = chatbot.build_system_prompt(get_db(), "all", "nyc")
        self.assertNotIn("Cap every result list", prompt)
        self.assertIn("not a sample", prompt)

    def test_an_answer_of_twenty_five_survives_the_turn(self) -> None:
        """
        Checks that an answer of twenty five survives the turn

        Args:
            None

        Returns:
            None
        """
        results = [{"source": "new", "name": f"Bridge {n}"} for n in range(25)]
        usage = SimpleNamespace(input_tokens=10, output_tokens=5,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
        final = FakeResponse(
            content=[FakeToolUseBlock("t1", "present_results",
                                      {"summary": "Twenty-five.", "results": results})],
            stop_reason="tool_use", usage=usage,
        )

        with self.app.app_context():
            conn = get_db()
            chat_conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(chat_conn, "claude-sonnet-5", "new", "bridges")

            original = chatbot.anthropic.Anthropic
            chatbot.anthropic.Anthropic = lambda **kw: FakeAnthropicClient(final)
            try:
                events = list(chatbot.run_chat_turn(
                    conn, "bridges", [], "new",
                    {"anthropic_key": "test", "google_maps_key": "test"},
                    row_id, chat_conn,
                ))
            finally:
                chatbot.anthropic.Anthropic = original

        done = [json.loads(e[6:]) for e in events if '"type": "done"' in e][0]
        self.assertEqual(len(done["results"]), 25)


if __name__ == "__main__":
    unittest.main()
