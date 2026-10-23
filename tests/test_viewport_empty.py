# ========================================================================
#   About This File
# ========================================================================

"""
Guards against regressions in every shape of "zero results" on the map screen.

2026-09: zooming into an empty "search this area" (Update) box rendered
a blank page. The markers list was empty, so map.html's {% if markers %} guard
skipped the map entirely, and the page fell through to the general
"Nothing matches those filters" empty state as if no map screen had ever
loaded. The first fix kept the map up for that one case only, on
Update's own exact camera, and left every other empty result (a plain
filter or search mismatch) on the old full-page "wall of text" state.

A later fix the same day settled that a user should never land on
that full-page dead end at all. The map now stays up on EVERY
empty result, pins-less, with a notice modal over it explaining why
(render_map() always hands the template a map_view to open on: Update's
own camera when that's why results are empty, services/mapview.py's
DEFAULT_MAP_VIEW fallback otherwise). Only the modal's copy still varies
by cause. The viewport_empty flag is a wording switch now, not a "does the map
even render" switch. Run this before touching viewport_empty,
DEFAULT_MAP_VIEW, resolved_map_view, the show_map/map_view setup in
map.html, or the map-init guard in map.js again.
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
from services        import db



# ========================================================================
#   Empty Viewport Results
# ========================================================================

class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.
    """

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs


class ViewportEmptyTest(unittest.TestCase):
    """
    Every empty result shape keeps the map and its notice up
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

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur  = conn.execute(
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

        # No full-page empty state on this screen
        self.assertNotIn('class="empty"', html)

    def test_a_malformed_viewport_with_no_view_still_shows_a_map(self) -> None:
        """
        Confirms a viewport without its paired view param still renders a map on the default camera

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/?all=1&viewport=0,150,1,151")
        html = resp.get_data(as_text=True)

        self.assertIn('id="list-map"', html)
        self.assertIn('id="empty-results-notice"', html)
        self.assertIn("No listings match your search criteria.", html)

    def test_a_real_but_untrusted_match_still_shows_a_map(self) -> None:
        """
        Confirms a match that earns no marker still renders a map

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            cur  = conn.execute(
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

        resp = self.client.get("/?list=untrusted-list")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn("Unreviewed Spot", html)  # A real card renders
        self.assertIn('id="list-map"', html)    # The map itself is up
        self.assertIn('id="map-data">[]</script>', html)
        self.assertNotIn('data-results-empty="1"', html)
        self.assertNotIn('id="map-view">null</script>', html)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()