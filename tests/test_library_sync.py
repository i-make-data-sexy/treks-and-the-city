# ========================================================================
#   About This File
# ========================================================================

"""
Tests the three-way library reconcile.

Covers the arithmetic (who is missing what) against the real
importer's matching rules. The SSH plumbing around it is not covered
here; that is exercised by running scripts/sync_library.py --dry-run,
which reads all three libraries without writing to any of them.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest
from pathlib import Path

# Third party
from flask import Flask



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app             import create_app
from services.config import Config
from services        import library_sync
from services.db     import get_db



# ========================================================================
#   Planning the Sync
# ========================================================================

class PlanTest(unittest.TestCase):
    """What a union says each environment still needs."""

    def test_each_environment_is_told_what_the_others_have(self) -> None:
        """
        Checks that each environment is told which places the other environments hold that it lacks

        Args:
            None

        Returns:
            None
        """

        holdings = {
            "local":      {"a", "b"},
            "staging":    {"b", "c"},
            "production": {"a"},
        }
        missing = library_sync.plan_transfers(holdings)

        self.assertEqual(missing["local"], {"c"})
        self.assertEqual(missing["staging"], {"a"})
        self.assertEqual(missing["production"], {"b", "c"})

    def test_libraries_that_already_agree_need_nothing(self) -> None:
        """
        Checks that libraries holding identical places produce an empty transfer plan

        Args:
            None

        Returns:
            None
        """

        holdings = {"local": {"a", "b"}, "staging": {"a", "b"}}
        missing  = library_sync.plan_transfers(holdings)

        self.assertFalse(any(missing.values()))

    def test_an_empty_environment_is_given_everything(self) -> None:
        """
        Checks that an empty environment is planned to receive every place from the others

        Args:
            None

        Returns:
            None
        """

        holdings = {"local": {"a", "b", "c"}, "production": set()}
        self.assertEqual(library_sync.plan_transfers(holdings)["production"],
                         {"a", "b", "c"})

    def test_a_place_with_no_google_id_is_left_out_of_the_comparison(self) -> None:
        """
        Leaves a place with no Google identifier out of the cross-database comparison

        Args:
            None

        Returns:
            None
        """

        places = [
            {"place_id": "gp-1", "name": "The Met"},
            {"place_id": None, "name": "Untitled place"},
            {"name": "No id at all"},
        ]
        self.assertEqual(library_sync.place_ids(places), {"pid:gp-1"})

    def test_two_spellings_of_one_identity_compare_as_one_place(self) -> None:
        """
        Treats two place ids that share a cid as one place in the comparison

        Args:
            None

        Returns:
            None
        """

        here  = [{"place_id": "gp-old", "cid": "42", "name": "Great Hill"}]
        there = [{"place_id": "gp-new", "cid": "42", "name": "Great Hill"}]
        self.assertEqual(library_sync.place_ids(here),
                         library_sync.place_ids(there))


class DetailGapTest(unittest.TestCase):
    """
    Spots a place whose Google details are filled in on one side only
    """

    def test_a_fetched_place_is_not_flagged_where_it_was_fetched(self) -> None:
        """
        Checks that a place with a fetch timestamp yields a detail token

        Args:
            None

        Returns:
            None
        """

        places = [{"place_id": "gp-1", "details_fetched_at": "2026-09-06 12:00:00"}]
        self.assertEqual(library_sync.detail_ids(places), {"pid:gp-1"})

    def test_an_unfetched_place_carries_no_detail_token(self) -> None:
        """
        Checks that a place with no fetch timestamp yields no detail token

        Args:
            None

        Returns:
            None
        """

        places = [{"place_id": "gp-1", "details_fetched_at": None}]
        self.assertEqual(library_sync.detail_ids(places), set())

    def test_an_environment_missing_details_another_already_fetched_is_flagged(self) -> None:
        """
        Checks that an environment lacking details another has already fetched is flagged with a gap

        Args:
            None

        Returns:
            None
        """

        holdings = {"local": {"pid:gp-1"}, "staging": {"pid:gp-1"}}
        detailed = {"local": set(), "staging": {"pid:gp-1"}}

        gaps = library_sync.plan_detail_gaps(holdings, detailed)

        self.assertEqual(gaps["local"], {"pid:gp-1"})
        self.assertEqual(gaps["staging"], set())

    def test_a_place_neither_environment_has_fetched_flags_nobody(self) -> None:
        """
        Checks that a place no environment has fetched details for produces no gap

        Args:
            None

        Returns:
            None
        """

        holdings = {"local": {"pid:gp-1"}, "staging": {"pid:gp-1"}}
        detailed = {"local": set(), "staging": set()}

        gaps = library_sync.plan_detail_gaps(holdings, detailed)

        self.assertFalse(any(gaps.values()))

    def test_a_detail_gap_never_flags_a_place_this_environment_lacks_entirely(self) -> None:
        """
        Checks that a detail gap never flags a place the environment does not hold at all

        Args:
            None

        Returns:
            None
        """

        holdings = {"local": {"pid:gp-1"}, "staging": {"pid:gp-1", "pid:gp-2"}}
        detailed = {"local": set(), "staging": {"pid:gp-1", "pid:gp-2"}}

        gaps = library_sync.plan_detail_gaps(holdings, detailed)

        self.assertEqual(gaps["local"], {"pid:gp-1"})

    def test_the_summary_names_every_environment(self) -> None:
        """
        Checks that the plan summary has one line per environment with the right wording

        Args:
            None

        Returns:
            None
        """

        holdings = {"local": {"a"}, "staging": set()}
        lines    = library_sync.describe_plan(holdings, library_sync.plan_transfers(holdings))

        self.assertEqual(len(lines), 2)
        self.assertIn("already has everything", lines[0])
        self.assertIn("1 to add", lines[1])



# ========================================================================
#   Planning Walks
# ========================================================================

class WalkPlanTest(unittest.TestCase):
    """A walk-only change still gives the sync something to do."""

    def _bundle(self, walks: list, deleted: list | None = None) -> Path:
        """
        Writes a bundle holding only walks

        Args:
            walks (list): Walk dicts as export_places writes them
            deleted (list | None): Walk tombstone dicts, or None for none

        Returns:
            Path: The bundle file
        """

        import json

        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as handle:
            json.dump({"places": [], "walks": walks, "deleted_walks": deleted or []}, handle)
        self.addCleanup(os.remove, path)
        return Path(path)

    def test_identical_walks_need_nothing(self) -> None:
        """
        Checks that two libraries holding the same walk plan no walk changes

        Args:
            None

        Returns:
            None
        """

        walk  = {"uid": "w1", "edited_at": "2026-01-01 00:00:00", "stops": [{}]}
        known = {"local":   library_sync.walk_tokens(self._bundle([walk])),
                 "staging": library_sync.walk_tokens(self._bundle([walk]))}

        self.assertFalse(any(library_sync.plan_deletions(known).values()))

    def test_a_walk_only_edit_is_flagged(self) -> None:
        """
        Checks that a walk edited on one side gives the other side a change to take in

        Args:
            None

        Returns:
            None
        """

        old   = {"uid": "w1", "edited_at": "2026-01-01 00:00:00", "stops": []}
        new   = {"uid": "w1", "edited_at": "2026-02-01 00:00:00", "stops": []}
        known = {"local":   library_sync.walk_tokens(self._bundle([new])),
                 "staging": library_sync.walk_tokens(self._bundle([old]))}

        self.assertTrue(library_sync.plan_deletions(known)["staging"])

    def test_a_walk_deletion_is_flagged(self) -> None:
        """
        Checks that a walk deleted on one side gives the other side a change to take in

        Args:
            None

        Returns:
            None
        """

        walk  = {"uid": "w1", "edited_at": "2026-01-01 00:00:00", "stops": []}
        known = {"local":   library_sync.walk_tokens(self._bundle([], [{"uid": "w1"}])),
                 "staging": library_sync.walk_tokens(self._bundle([walk]))}

        self.assertIn("wdel:w1", library_sync.plan_deletions(known)["staging"])



# ========================================================================
#   Fakes
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None



# ========================================================================
#   Export and Import Round Trip
# ========================================================================

class RoundTripTest(unittest.TestCase):
    """
    A bundle exported from one library imports cleanly into another
    """

    def setUp(self) -> None:
        """
        Creates two temporary databases and an app bound to each

        Args:
            None

        Returns:
            None
        """

        self.paths = []
        self.apps  = []
        for _ in range(2):
            fd, path = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            os.remove(path)
            self.paths.append(path)
            config = type("C", (TestingConfig,), {"DATABASE_PATH": path})
            self.apps.append(create_app(config))

    def tearDown(self) -> None:
        """
        Removes the temporary database files after each test

        Args:
            None

        Returns:
            None
        """

        for path in self.paths:
            if os.path.exists(path):
                os.remove(path)

    def _add_place(
        self,
        app:                Flask,
        name:               str,
        google_id:          str,
        rating:             float | None = None,
        details_fetched_at: str | None   = None,
    ) -> None:
        """
        Inserts a list and an accepted place linked to it into one app's database

        Args:
            app (Flask): The app whose database receives the place
            name (str): Place name, also used to build the list name and slugs
            google_id (str): Google place id to store
            rating (float | None): Optional rating to store
            details_fetched_at (str | None): Optional timestamp marking details as fetched

        Returns:
            None
        """

        with app.app_context():
            conn = get_db()
            conn.execute("INSERT INTO lists (name, slug, kind) VALUES (?, ?, 'saved_list')",
                         (f"{name} List", f"{name.lower()}-list"))
            list_id = conn.execute("SELECT id FROM lists ORDER BY id DESC LIMIT 1").fetchone()["id"]
            cursor  = conn.execute(
                "INSERT INTO places (name, slug, place_id, review_status, match_score,"
                "                    rating, details_fetched_at)"
                " VALUES (?, ?, ?, 'accepted', 1.0, ?, ?)",
                (name, name.lower().replace(" ", "-"), google_id,
                 rating, details_fetched_at),
            )
            conn.execute("INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                         (cursor.lastrowid, list_id))
            conn.commit()

    def _library(self, app: Flask) -> set:
        """
        Collects every Google place id held in one app's database

        Args:
            app (Flask): The app whose database is read

        Returns:
            set: The non-null place ids
        """

        with app.app_context():
            return {r["place_id"] for r in get_db().execute(
                "SELECT place_id FROM places WHERE place_id IS NOT NULL")}

    def _rating(self, app: Flask, google_id: str) -> tuple:
        """
        Reads the rating and fetch timestamp stored for one Google place id

        Args:
            app (Flask): The app whose database is read
            google_id (str): Google place id to look up

        Returns:
            tuple: (rating, details_fetched_at)
        """

        with app.app_context():
            row = get_db().execute(
                "SELECT rating, details_fetched_at FROM places WHERE place_id = ?",
                (google_id,),
            ).fetchone()
            return (row["rating"], row["details_fetched_at"])

    def test_a_place_saved_in_one_library_reaches_the_other(self) -> None:
        """
        Checks that exporting one library and importing it into another carries the place across without disturbing either side

        Args:
            None

        Returns:
            None
        """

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

        # Both places now sit in the second library
        self.assertEqual(self._library(self.apps[1]), {"gp-met", "gp-frick"})

        # ...and the first was not touched by the export
        self.assertEqual(self._library(self.apps[0]), {"gp-met"})

    def test_google_details_fill_a_blank_on_the_other_side(self) -> None:
        """
        Checks that a fetched rating in one library fills the blank in the other after an export and import

        Args:
            None

        Returns:
            None
        """

        import subprocess

        root = Path(__file__).resolve().parent.parent
        self._add_place(self.apps[0], "The Met", "gp-met",
                         rating=4.8, details_fetched_at="2026-09-06 12:00:00")
        self._add_place(self.apps[1], "The Met", "gp-met")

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

        rating, fetched_at = self._rating(self.apps[1], "gp-met")
        self.assertEqual(rating, 4.8)
        self.assertEqual(fetched_at, "2026-09-06 12:00:00")

    def test_google_details_never_overwrite_what_is_already_on_file(self) -> None:
        """
        Checks that an import never replaces details the receiving library already holds

        Args:
            None

        Returns:
            None
        """

        import subprocess

        root = Path(__file__).resolve().parent.parent
        self._add_place(self.apps[0], "The Met", "gp-met",
                         rating=4.8, details_fetched_at="2026-09-06 12:00:00")
        self._add_place(self.apps[1], "The Met", "gp-met",
                         rating=3.1, details_fetched_at="2026-09-05 09:00:00")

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

        rating, fetched_at = self._rating(self.apps[1], "gp-met")
        self.assertEqual(rating, 3.1)
        self.assertEqual(fetched_at, "2026-09-05 09:00:00")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()