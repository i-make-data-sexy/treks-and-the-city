"""
Guards against regressions in every shape of "zero results" on the map screen.

2026-09: zooming into an empty "search this area" (Update) box rendered
a blank page. The markers list was empty, so map.html's {% if markers %} guard
skipped the map entirely, and the page fell through to the general
"Nothing matches those filters" empty state as if no map screen had ever
loaded. The first fix kept the map up for that one case only, on
Update's own exact camera, and left every other empty result (a plain
filter or search mismatch) on the old full-page "wall of text" state.

2026-09-02 (later the same day): Annie's call was that a user should never
land on that full-page dead end at all. The map now stays up on EVERY
empty result, pins-less, with a notice modal over it explaining why
(render_map() always hands the template a map_view to open on: Update's
own camera when that's why results are empty, services/mapview.py's
DEFAULT_MAP_VIEW fallback otherwise). Only the modal's copy still varies
by cause. The viewport_empty flag is a wording switch now, not a "does the map
even render" switch. Run this before touching viewport_empty,
DEFAULT_MAP_VIEW, resolved_map_view, the show_map/map_view setup in
map.html, or the map-init guard in app.js again.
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
    DATABASE_PATH = None  # Set per-test, before create_app() runs


class ViewportEmptyTest(unittest.TestCase):
    """
    Asserts what renders across every shape of empty result (an empty
    Update box, an ordinary empty filter, and a malformed viewport)
    and confirms the map (and its notice modal) stays up for all three.
    """

    def setUp(self) -> None:
        """
        Builds a test app on a throwaway database seeded with one accepted NYC place on a list

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # Let sqlite create it fresh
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

    def test_map_stays_up_with_a_notice_when_update_finds_nothing(self) -> None:
        """
        Confirms an Update search with no matches keeps the map up and shows the Update-specific empty notice

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get(
            "/?all=1&viewport=0,150,1,151&view=0.5,150.5,15"
        )
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="list-map"', html)
        self.assertIn('id="empty-results-notice"', html)
        self.assertIn('data-results-empty="1"', html)
        # The Update-specific wording, not the generic filter wording, which
        # confirms viewport_empty picked the right copy branch
        self.assertIn("No listings match your search criteria.", html)
        self.assertNotIn("Nothing matches those filters", html)

    def test_a_viewport_search_with_a_match_is_unaffected(self) -> None:
        """
        Confirms an Update search that finds a place shows the map with no empty notice

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get(
            "/?all=1&viewport=40,-75,41,-73&view=40.73,-73.99,12"
        )
        html = resp.get_data(as_text=True)

        self.assertIn('id="list-map"', html)
        self.assertNotIn('id="empty-results-notice"', html)
        self.assertNotIn('data-results-empty="1"', html)

    def test_an_ordinary_empty_filter_also_keeps_the_map_up(self) -> None:
        """
        Confirms an ordinary filter with no matches keeps the map up and shows the filter-specific empty notice

        There is no viewport here. An Include/Exclude combination (or a
        search) that matches nothing used to fall through to a full-page
        "Nothing matches those filters" state with no map.

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/?all=1&q=zzz-nomatch-zzz")
        html = resp.get_data(as_text=True)

        self.assertIn('id="list-map"', html)
        self.assertIn('id="empty-results-notice"', html)
        self.assertIn('data-results-empty="1"', html)
        self.assertIn("Nothing matches those filters", html)
        self.assertNotIn("No listings match your search criteria.", html)
        # The old full-page empty state is gone from this screen entirely
        self.assertNotIn('class="empty"', html)

    def test_a_malformed_viewport_with_no_view_still_shows_a_map(self) -> None:
        """
        Confirms a viewport without its paired view param still renders a map on the default camera

        A hand-edited URL could carry viewport without the view param
        Update always pairs it with. There's no exact camera to reopen on,
        but the map still comes up on DEFAULT_MAP_VIEW's standing fallback.

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/?all=1&viewport=0,150,1,151")
        html = resp.get_data(as_text=True)

        self.assertIn('id="list-map"', html)
        self.assertIn('id="empty-results-notice"', html)
        # Viewport was present, so this is still viewport_empty's cause
        # even without an exact camera, so the Update wording applies
        self.assertIn("No listings match your search criteria.", html)

    def test_a_real_but_untrusted_match_still_shows_a_map(self) -> None:
        """
        Confirms a match that earns no marker still renders a map

        2026-09-03: render_map() used to hand the template a map_view
        only when `places` (its own full result list) was completely
        empty. A place with real coordinates but nothing confirmed about
        it yet (no accepted review, no confident match_score) earns
        no marker (see the `trusted` flag in mapview.filtered_places()),
        so a filter that only turned up rows like that left `places`
        non-empty (a real card, a real count) but `markers` empty AND
        map_view still None. app.js only creates the map at all with
        either a marker or a map_view (see the map-init section), so the
        whole map area rendered blank, with no tiles, no pins, no notice
        modal, nothing. That is the exact "just no map" state that must
        never happen, whether or not there is technically a result.

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            cur = conn.execute(
                "INSERT INTO lists (name, slug, kind) "
                "VALUES ('Untrusted List', 'untrusted-list', 'saved_list')"
            )
            list_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO places (name, lat, lng, excluded, review_status,
                                     match_score, slug)
                VALUES ('Unreviewed Spot', 40.72, -73.98, 0, NULL, NULL,
                        'unreviewed-spot')
                """
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'unreviewed-spot'"
            ).fetchone()["id"]
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id),
            )
            conn.commit()
            conn.close()

        # Scoped to the new list alone, so the trusted "NYC Place" from
        # setUp() never enters the result set, so this has to be a case
        # with one real, matched, but wholly untrusted place
        resp = self.client.get("/?list=untrusted-list")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn("Unreviewed Spot", html)  # A real card renders
        self.assertIn('id="list-map"', html)    # The map itself is up
        # Confirms this actually reproduces the bug's precondition: zero
        # trusted markers even though a place matched
        self.assertIn('id="map-data">[]</script>', html)
        # A genuine match exists. This is not the "nothing matched"
        # state, so the empty-results notice must not fire for it.
        self.assertNotIn('data-results-empty="1"', html)
        # The fix itself: with nothing trusted to fitBounds() to, the
        # map still needs a camera of its own (DEFAULT_MAP_VIEW) rather
        # than a null map_view, which is what left the map uncreated
        self.assertNotIn('id="map-view">null</script>', html)


if __name__ == "__main__":
    unittest.main()
