"""
The three-way library reconcile.

Covers the arithmetic -- who is missing what -- against the real
importer's matching rules. The SSH plumbing around it is not covered
here; that is exercised by running scripts/sync_library.py --dry-run,
which reads all three libraries without writing to any of them.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
from config import Config
from services import library_sync
from services.db import get_db


class PlanTest(unittest.TestCase):
    """What a union says each environment still needs."""

    def test_each_environment_is_told_what_the_others_have(self):
        holdings = {
            "local": {"a", "b"},
            "staging": {"b", "c"},
            "production": {"a"},
        }
        missing = library_sync.plan_transfers(holdings)

        self.assertEqual(missing["local"], {"c"})
        self.assertEqual(missing["staging"], {"a"})
        self.assertEqual(missing["production"], {"b", "c"})

    def test_libraries_that_already_agree_need_nothing(self):
        holdings = {"local": {"a", "b"}, "staging": {"a", "b"}}
        missing = library_sync.plan_transfers(holdings)

        self.assertFalse(any(missing.values()))

    def test_an_empty_environment_is_given_everything(self):
        holdings = {"local": {"a", "b", "c"}, "production": set()}
        self.assertEqual(library_sync.plan_transfers(holdings)["production"],
                         {"a", "b", "c"})

    def test_a_place_with_no_google_id_is_left_out_of_the_comparison(self):
        """
        Six branches of one shop share a name, so a place carrying no
        identifier cannot be matched across databases with any
        confidence -- counting it would report a false difference.
        """
        places = [
            {"place_id": "gp-1", "name": "The Met"},
            {"place_id": None, "name": "Untitled place"},
            {"name": "No id at all"},
        ]
        self.assertEqual(library_sync.place_ids(places), {"pid:gp-1"})

    def test_two_spellings_of_one_identity_compare_as_one_place(self):
        """
        A listing re-pointed at the right Google entity in one library
        keeps its old place id in another until the next merge. The cid
        rides inside both spellings, so comparing on it stops the pair
        reading as a place each library is missing forever.
        """
        here = [{"place_id": "gp-old", "cid": "42", "name": "Great Hill"}]
        there = [{"place_id": "gp-new", "cid": "42", "name": "Great Hill"}]
        self.assertEqual(library_sync.place_ids(here),
                         library_sync.place_ids(there))

    def test_the_summary_names_every_environment(self):
        holdings = {"local": {"a"}, "staging": set()}
        lines = library_sync.describe_plan(holdings, library_sync.plan_transfers(holdings))

        self.assertEqual(len(lines), 2)
        self.assertIn("already has everything", lines[0])
        self.assertIn("1 to add", lines[1])


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None


class RoundTripTest(unittest.TestCase):
    """
    A bundle out of one library and into another, using the real export
    and import, so the two halves cannot drift apart.
    """

    def setUp(self):
        self.paths = []
        self.apps = []
        for _ in range(2):
            fd, path = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            os.remove(path)
            self.paths.append(path)
            config = type("C", (TestingConfig,), {"DATABASE_PATH": path})
            self.apps.append(create_app(config))

    def tearDown(self):
        for path in self.paths:
            if os.path.exists(path):
                os.remove(path)

    def _add_place(self, app, name, google_id):
        with app.app_context():
            conn = get_db()
            conn.execute("INSERT INTO lists (name, slug, kind) VALUES (?, ?, 'saved_list')",
                         (f"{name} List", f"{name.lower()}-list"))
            list_id = conn.execute("SELECT id FROM lists ORDER BY id DESC LIMIT 1").fetchone()["id"]
            cursor = conn.execute(
                "INSERT INTO places (name, slug, place_id, review_status, match_score)"
                " VALUES (?, ?, ?, 'accepted', 1.0)",
                (name, name.lower().replace(" ", "-"), google_id),
            )
            conn.execute("INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                         (cursor.lastrowid, list_id))
            conn.commit()

    def _library(self, app):
        with app.app_context():
            return {r["place_id"] for r in get_db().execute(
                "SELECT place_id FROM places WHERE place_id IS NOT NULL")}

    def test_a_place_saved_in_one_library_reaches_the_other(self):
        import subprocess

        root = Path(__file__).resolve().parent.parent
        self._add_place(self.apps[0], "The Met", "gp-met")
        self._add_place(self.apps[1], "The Frick", "gp-frick")

        bundle = Path(tempfile.mkdtemp()) / "b.json"
        subprocess.run(
            [sys.executable, str(root / "scripts" / "export_places.py"),
             "--all", "--database", self.paths[0], "-o", str(bundle)],
            check=True, capture_output=True,
        )
        subprocess.run(
            [sys.executable, str(root / "scripts" / "import_places.py"),
             str(bundle), "--database", self.paths[1]],
            check=True, capture_output=True,
        )

        # The second library now holds both, and kept its own
        self.assertEqual(self._library(self.apps[1]), {"gp-met", "gp-frick"})
        # ...and the first was not touched by the export
        self.assertEqual(self._library(self.apps[0]), {"gp-met"})


if __name__ == "__main__":
    unittest.main()
