"""
Regression guard for an empty "search this area" (Update).

2026-09: zooming into a box with nothing in it rendered a blank page --
markers was empty, so map.html's {% if markers %} guard skipped the map
entirely, and the page fell through to the general "Nothing matches
those filters" empty state as if no map screen had ever loaded. Update
has no fallback the way near_me_matches() does (see viewport_empty's own
comment in render_map()), so zooming in far enough is a real dead end a
person can land on, not just a hand-edited URL. The map has to stay up
-- panning or zooming back out is the actual fix, and it lives on the
map that would otherwise have vanished -- with a modal explaining why
there's nothing on it. Run this before touching viewport_empty, the
show_map condition in map.html, or the map-init guard in app.js again.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import db


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs


class ViewportEmptyTest(unittest.TestCase):
    """
    Asserts what renders when Update zooms to a box with nothing in it,
    versus every other shape of empty result.
    """

    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # let sqlite create it fresh
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            )
            list_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO places (name, lat, lng, excluded, review_status, slug)
                VALUES ('NYC Place', 40.73, -73.99, 0, 'accepted', 'nyc-place')
                """
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'nyc-place'"
            ).fetchone()["id"]
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            conn.commit()
            conn.close()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_map_stays_up_with_a_notice_when_update_finds_nothing(self):
        # A box nowhere near the seeded place, with the "view" param
        # Update always sends alongside viewport (see searchThisArea()
        # in app.js) -- the exact camera to reopen the map on.
        resp = self.client.get(
            "/?all=1&viewport=0,150,1,151&view=0.5,150.5,15"
        )
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="list-map"', html)
        self.assertIn('id="empty-viewport-notice"', html)
        self.assertIn('data-viewport-empty="1"', html)
        self.assertNotIn("Nothing matches those filters", html)

    def test_a_viewport_search_with_a_match_is_unaffected(self):
        resp = self.client.get(
            "/?all=1&viewport=40,-75,41,-73&view=40.73,-73.99,12"
        )
        html = resp.get_data(as_text=True)

        self.assertIn('id="list-map"', html)
        self.assertNotIn('id="empty-viewport-notice"', html)
        self.assertNotIn('data-viewport-empty="1"', html)

    def test_an_ordinary_empty_filter_keeps_the_old_empty_state(self):
        # No viewport at all -- an Include/Exclude combination (or a
        # search) that matches nothing is a different situation than an
        # empty box, and still gets the plain "Nothing matches those
        # filters" page with no map.
        resp = self.client.get("/?all=1&q=zzz-nomatch-zzz")
        html = resp.get_data(as_text=True)

        self.assertNotIn('id="list-map"', html)
        self.assertNotIn('id="empty-viewport-notice"', html)
        self.assertIn("Nothing matches those filters", html)

    def test_a_malformed_viewport_with_no_view_falls_back_safely(self):
        # A hand-edited URL could carry viewport without the view
        # param Update always pairs it with -- with no camera to
        # reopen the map on, this falls back to the ordinary empty
        # state rather than trying (and failing) to draw a map.
        resp = self.client.get("/?all=1&viewport=0,150,1,151")
        html = resp.get_data(as_text=True)

        self.assertNotIn('id="list-map"', html)
        self.assertNotIn('id="empty-viewport-notice"', html)
        self.assertIn("Nothing matches those filters", html)


if __name__ == "__main__":
    unittest.main()
