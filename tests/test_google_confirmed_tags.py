# ========================================================================
#   About This File
# ========================================================================

"""
Verifies resolver.save_place_details()'s auto-apply of Google-confirmed
tags, the fix that makes a confirmed Google fact a real tag the
moment it's saved, rather than a suggestion waiting on a click.
Follows tests/test_render_map.py's pattern.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sqlite3
import sys
import tempfile
import unittest



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services.config import Config
from services        import resolver
from services.db     import get_db



# ========================================================================
#   Google-Confirmed Tags
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None


class SavePlaceDetailsAutoTagTest(unittest.TestCase):

    def setUp(self) -> None:
        """
        Creates a temp database and app with one place for each test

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

        with self.app.app_context():
            conn          = get_db()
            self.place_id = conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Ramp Cafe', 'ramp-cafe')"
            ).lastrowid
            conn.commit()

    def tearDown(self) -> None:
        """
        Removes the temp database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _applied_slugs(self, conn: sqlite3.Connection) -> set:
        """
        Lists the tag slugs applied to the test place

        Args:
            conn (sqlite3.Connection): Open database connection

        Returns:
            set: The applied tag slugs
        """

        return {
            row["slug"] for row in conn.execute(
                "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ?", (self.place_id,)
            )
        }

    def test_a_confirmed_true_field_becomes_a_real_tag_immediately(self) -> None:
        """
        Applies a real tag right away when Google confirms a field as true

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            resolver.save_place_details(conn, self.place_id, {
                "status": "ok", "wheelchair_accessible": True,
            })

            self.assertIn("wheelchair-accessible", self._applied_slugs(conn))

    def test_the_applied_tag_is_sourced_google_not_manual(self) -> None:
        """
        Records the tag's source as google and not manual

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            resolver.save_place_details(conn, self.place_id, {
                "status": "ok", "outdoor_seating": True,
            })

            row = conn.execute(
                "SELECT pt.source FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ? AND t.slug = 'outdoor-seating'",
                (self.place_id,),
            ).fetchone()
            self.assertEqual(row["source"], "google")

    def test_a_confirmed_false_field_applies_no_tag(self) -> None:
        """
        Applies no tag when Google confirms a field as false

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            resolver.save_place_details(conn, self.place_id, {
                "status": "ok", "wheelchair_accessible": False,
            })

            self.assertNotIn("wheelchair-accessible", self._applied_slugs(conn))

    def test_an_unanswered_field_applies_no_tag_either(self) -> None:
        """
        Applies no tag when Google never answered a field

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            resolver.save_place_details(conn, self.place_id, {"status": "ok"})

            self.assertEqual(self._applied_slugs(conn), set())

    def test_re_saving_does_not_duplicate_the_tag(self) -> None:
        """
        Saves the same details twice without duplicating the tag

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            resolver.save_place_details(conn, self.place_id, {
                "status": "ok", "delivery": True,
            })
            resolver.save_place_details(conn, self.place_id, {
                "status": "ok", "delivery": True,
            })

            rows = conn.execute(
                "SELECT COUNT(*) FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                " WHERE pt.place_id = ? AND t.slug = 'delivery'",
                (self.place_id,),
            ).fetchone()[0]
            self.assertEqual(rows, 1)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()