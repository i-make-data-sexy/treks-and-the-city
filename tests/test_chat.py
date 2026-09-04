"""
Tests for the chatbot: the login gate, the budget and rate-limit caps
that guard every call before it happens, the search tool's own filters
and 10-result cap, the forced present_results happy path, and adding
what it finds back into the library.

Follows tests/test_auth.py's pattern -- a temp SQLite db per test, a
TestingConfig subclass, create_app() run against it exactly like a real
boot. No real Anthropic or Google Places calls happen anywhere here.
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
from services import chat_db, chat_tools, chatbot, quick_saves, resolver, search
from services.db import get_db


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs
    AUTH_USERNAME = "testuser"
    ANTHROPIC_API_KEY = "sk-test-not-a-real-key"
    GOOGLE_MAPS_API_KEY = "test-not-a-real-key"

    AUTH_PASSWORD_HASH = (
        "scrypt:32768:8:1$QQcWHb2paHer9HK9$296ecf15097e18d0d180e9c59e2e"
        "e4519b29388997aa988cd06850b9b24e60f382a67be8d74cd3616f42b289e7"
        "da38eb1af11548eb6b1288871adf129683dfa8"
    )


class ChatTestBase(unittest.TestCase):
    """
    Shared setup: a fresh temp database, a logged-in test client, and one
    saved place + list to search and add against.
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
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self):
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True


# ========================================================================
#   Login gate
# ========================================================================

class ChatAuthTest(ChatTestBase):

    def test_ask_page_redirects_when_logged_out(self):
        resp = self.client.get("/ask/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_api_chat_returns_401_not_a_redirect_when_logged_out(self):
        resp = self.client.post("/api/chat/", json={"message": "hi"})
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json(), {"error": "login required"})

    def test_ask_page_loads_once_logged_in(self):
        self._login()
        resp = self.client.get("/ask/")
        self.assertEqual(resp.status_code, 200)

    def test_usage_page_requires_login(self):
        resp = self.client.get("/manage/chat-usage/")
        self.assertEqual(resp.status_code, 302)

    def test_nav_shows_ask_link_once_logged_in(self):
        self._login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("nav-ask", html)


# ========================================================================
#   Budget and rate limiting
# ========================================================================

class ChatCapsTest(ChatTestBase):

    def _seed_usage(self, count, cost_cents=0.0, minutes_ago=0):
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

    def test_rate_limit_blocks_at_cap(self):
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(20, minutes_ago=5)
            self.assertFalse(chatbot.check_rate_limit(conn, limit_per_hour=20))

    def test_rate_limit_allows_under_cap(self):
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(19, minutes_ago=5)
            self.assertTrue(chatbot.check_rate_limit(conn, limit_per_hour=20))

    def test_rate_limit_window_expires(self):
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(20, minutes_ago=90)  # more than an hour ago
            self.assertTrue(chatbot.check_rate_limit(conn, limit_per_hour=20))

    def test_budget_blocks_once_month_spend_reaches_cap(self):
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(1, cost_cents=500.0)
            self.assertFalse(chatbot.check_budget(conn, monthly_budget_cents=500))

    def test_budget_allows_under_cap(self):
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(1, cost_cents=100.0)
            self.assertTrue(chatbot.check_budget(conn, monthly_budget_cents=500))

    def test_api_chat_blocked_returns_429_without_reserving_a_row(self):
        self._login()
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            self._seed_usage(20, minutes_ago=5)

        resp = self.client.post("/api/chat/", json={"message": "hi"})
        self.assertEqual(resp.status_code, 429)

        with self.app.app_context():
            # Still exactly the 20 seeded rows -- a blocked attempt must
            # not itself count toward the next window.
            count = chat_db.get_chat_db().execute(
                "SELECT COUNT(*) FROM chat_usage"
            ).fetchone()[0]
            self.assertEqual(count, 20)

    def test_reserve_usage_row_counts_before_the_api_call(self):
        # The whole point of reserving before the Anthropic call: a row
        # exists the moment a turn is allowed to start, not only once it
        # finishes -- see the module docstring in services/chatbot.py.
        with self.app.app_context():
            conn = chat_db.get_chat_db()
            row_id = chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi")
            row = conn.execute(
                "SELECT model, scope, cost_cents FROM chat_usage WHERE id = ?", (row_id,)
            ).fetchone()
            self.assertEqual(row["model"], "claude-sonnet-5")
            self.assertEqual(row["scope"], "saved")
            self.assertEqual(row["cost_cents"], 0)

    def test_finalize_usage_row_records_cost(self):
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

    def test_reserve_usage_row_records_source_env(self):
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
#   The shared ledger -- the whole point of splitting chat_usage into
#   its own database (services/chat_db.py). Two Flask apps standing in
#   for staging and production, each with their OWN places.db but
#   pointed at the SAME chat_usage.db, must see one combined total.
# ========================================================================

class SharedLedgerTest(unittest.TestCase):

    def setUp(self):
        # Two separate places.db files (staging and production each keep
        # their own real library on purpose), one shared chat_usage.db
        # (the fix) -- all three are throwaway temp files, cleaned up in
        # tearDown.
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
            return type("SharedLedgerConfig", (TestingConfig,), {
                "DATABASE_PATH": database_path,
                "CHAT_DB_PATH": self.shared_chat_db,
                "APP_ENV": app_env,
            })

        self.staging_app = create_app(make_config(self.staging_places, "staging"))
        self.prod_app = create_app(make_config(self.prod_places, "production"))

    def tearDown(self):
        for path in (self.staging_places, self.prod_places, self.shared_chat_db):
            if os.path.exists(path):
                os.remove(path)
            for sidecar in (f"{path}-wal", f"{path}-shm"):
                if os.path.exists(sidecar):
                    os.remove(sidecar)

    def test_usage_logged_on_staging_counts_toward_productions_budget(self):
        # Spend the whole $5 budget from "staging" alone.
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

        # "Production" -- a different app instance, a different
        # places.db -- reads the same spend and blocks on it, because
        # it's the same real Anthropic key and the same real budget.
        with self.prod_app.app_context():
            conn = chat_db.get_chat_db()
            self.assertFalse(chatbot.check_budget(conn, monthly_budget_cents=500))
            self.assertEqual(chatbot.month_spend_cents(conn), 500)

    def test_usage_page_on_either_environment_shows_the_combined_total(self):
        with self.staging_app.app_context():
            conn = chat_db.get_chat_db()
            chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi", source_env="staging")

        with self.prod_app.app_context():
            conn = chat_db.get_chat_db()
            chatbot.reserve_usage_row(conn, "claude-sonnet-5", "saved", "hi", source_env="production")

        staging_client = self.staging_app.test_client()
        with staging_client.session_transaction() as sess:
            sess["logged_in"] = True
        html = staging_client.get("/manage/chat-usage/").get_data(as_text=True)
        # Both turns, though only one was ever sent through this app
        # instance's own /api/chat/.
        self.assertIn("2", html)

    def test_a_places_db_wipe_does_not_touch_the_shared_ledger(self):
        # Confirms the split actually happened -- deleting one
        # environment's own database must never take the ledger with it.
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
#   search_saved_places tool + sort_by
# ========================================================================

class SearchToolTest(ChatTestBase):

    def test_run_search_saved_places_finds_the_seeded_place(self):
        with self.app.app_context():
            conn = get_db()
            result = chat_tools.run_search_saved_places(conn, {"dish": "birria"})
            names = [r["name"] for r in result["results"]]
            self.assertIn("Birria-Landia", names)

    def test_run_search_saved_places_includes_the_slug(self):
        # The chat UI links a saved result straight to its own listing
        # page (/listing/<slug>/), which needs the slug in the tool
        # result -- present_results can only carry through what it saw.
        with self.app.app_context():
            conn = get_db()
            result = chat_tools.run_search_saved_places(conn, {"dish": "birria"})
            row = next(r for r in result["results"] if r["name"] == "Birria-Landia")
            self.assertEqual(row["slug"], "birria-landia")

    def test_run_search_saved_places_caps_at_ten(self):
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

    def test_sort_by_rating_orders_highest_first(self):
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, rating) VALUES ('Low Rated', 'low-rated', 3.0)"
            )
            conn.commit()
            rows = search.search_places(conn, sort_by="rating")
            rated = [r for r in rows if r["rating"] is not None]
            self.assertEqual(rated, sorted(rated, key=lambda r: -r["rating"]))

    def test_sort_by_price_orders_cheapest_first(self):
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

    def test_omitting_sort_by_reproduces_default_ordering(self):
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
        self.type = "tool_use"
        self.id = id
        self.name = name
        self.input = input


class FakeResponse:
    def __init__(self, content, stop_reason, usage):
        self.content = content
        self.stop_reason = stop_reason
        self.usage = usage


class FakeStream:
    """A context manager standing in for client.messages.stream(...)."""

    def __init__(self, response):
        self._response = response
        self.text_stream = iter(())  # no incidental text in these tests

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def get_final_message(self):
        return self._response


class FakeMessages:
    """
    Hands back one FakeResponse per call to .stream(), in order -- a
    single response works for a one-turn test; a list lets a test drive
    a multi-iteration tool loop (e.g. a search call, then present_results).
    """

    def __init__(self, responses):
        self._responses = responses if isinstance(responses, list) else [responses]
        self._calls = 0

    def stream(self, **kwargs):
        response = self._responses[min(self._calls, len(self._responses) - 1)]
        self._calls += 1
        return FakeStream(response)


class FakeAnthropicClient:
    def __init__(self, responses, **kwargs):
        self.messages = FakeMessages(responses)


class ChatTurnTest(ChatTestBase):

    def test_present_results_is_delivered_as_the_done_event(self):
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

    def test_a_non_array_results_field_degrades_to_an_empty_list(self):
        # present_results' own schema declares `results` as an array, but
        # a tool call is still just JSON the model wrote -- this is what
        # actually reached the client as "results.forEach is not a
        # function": the model handed back a bare string for `results`
        # instead of an array, [:MAX_RESULTS] silently sliced the string
        # rather than erroring, and a JSON string reached the browser
        # where an array was expected.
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

    def test_done_event_reports_which_search_tools_actually_ran(self):
        # The point of tools_used: the UI shows a "Searched X and Y" line
        # from this rather than leaving the person to infer it from the
        # result badges -- see chat.js's finish().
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

class AddResultsTest(ChatTestBase):

    def test_adding_a_saved_result_links_it_to_the_chosen_list(self):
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

    def test_adding_a_new_result_creates_exactly_one_place(self):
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

    def test_adding_a_new_result_auto_applies_google_confirmed_amenity_tags(self):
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
            # field Google never answered at all.
            self.assertNotIn("wheelchair-accessible", applied)

    def test_adding_a_new_result_marks_it_reviewed(self):
        # 2026-09-03: a brand-new place written from a live Google Place
        # Details lookup by its own place id used to leave review_status
        # and match_score both unset, same as an ordinary unresolved
        # Takeout import -- which meant it drew no pin and sat in the
        # review/no-pin queues for a second, redundant approval on a
        # match that was never actually uncertain. This is the fix:
        # a chat add IS the confirmation, so it should read the same as
        # resolver.accept() would for a match you looked at by hand.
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
            # trusted, per mapview.filtered_places(), is exactly this:
            # a real coordinate plus review_status accepted or a
            # confident match_score -- confirming both is what actually
            # buys the place its pin.
            self.assertIsNotNone(row["lat"])

    def test_adding_a_new_result_tags_google_confirmed_facts_with_google_source(self):
        # The source column is what needs_tag_review_count() (services/
        # tags.py) reads to tell "Google already answered this" apart
        # from "a person has actually confirmed a keyword tag" -- a tag
        # applied here with the old "manual" default would have made a
        # place with only Google-confirmed tags silently disappear from
        # the tagging queue with no keyword pass ever offered for it.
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

    def test_adding_a_saved_result_auto_applies_google_confirmed_tags_already_on_file(self):
        self._login()

        with self.app.app_context():
            conn = get_db()
            # Simulates a place an earlier backfill already fetched
            # Google details for, but that never got a chat-add pass
            # (or any tagging-screen visit) to turn the confirmed
            # answer into a real tag.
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

    def test_adding_a_new_result_queues_a_quick_add_reminder_to_save_it_on_maps(self):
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
            # Google Maps yet -- that reminder is what makes this row
            # different from an ordinary Quick Add paste.
            rows = quick_saves.pending_saves(get_db())
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["resolved_name"], "Zip Line Adventure")
            self.assertEqual(rows[0]["added_place_id"], added_place_id)
            self.assertEqual(rows[0]["list_hint"], "Adrenaline")
            self.assertIn("gplace-needs-resave", rows[0]["maps_url"])

        # A "saved" result already exists on Maps by definition -- it
        # shouldn't pick up a reminder too.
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

    def test_adding_the_same_new_place_twice_does_not_duplicate(self):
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

    def test_add_requires_login(self):
        resp = self.client.post("/api/chat/add/", json={
            "items": [{"source": "saved", "place_id": self.place_id}],
            "list_id": self.list_id,
        })
        self.assertEqual(resp.status_code, 401)

    def test_adding_a_saved_result_with_tags_applies_them(self):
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

    def test_adding_a_new_result_with_tags_applies_them(self):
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


if __name__ == "__main__":
    unittest.main()
