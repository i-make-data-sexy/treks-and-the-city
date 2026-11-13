# ========================================================================
#   About This File
# ========================================================================

"""
Walks travelling between environments. Reuses the two-library harness
tests/test_tombstones.py already built for places, since a walk's
sync is the same deal: a union, with an edit timestamp deciding whose
copy wins and a tombstone making a deletion stick.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tombstones import TombstoneTestBase  # noqa: E402

from services       import walk_sync, walks         # noqa: E402
from services.db    import get_db                   # noqa: E402



# ========================================================================
#   Helpers
# ========================================================================

class WalkSyncTestBase(TombstoneTestBase):
    """Adds places and walks on top of the places-only sync harness."""

    def make_walk(self, app, name: str, place_ids: list) -> int:
        """
        Creates a walk with stops on the given places, by their row ids

        Args:
            app (Flask): Library app to create the walk in
            name (str): The walk's name
            place_ids (list): The stops, in order

        Returns:
            int: The new walk's row id
        """

        with app.app_context():
            conn   = get_db()
            result = walks.create_walk(conn, name)
            row    = conn.execute(
                "SELECT id FROM walks WHERE slug = ?", (result["slug"],)
            ).fetchone()
            for place_id in place_ids:
                walks.add_stop(conn, row["id"], place_id)
            return row["id"]

    def set_edited_at(self, app, walk_id: int, edited_at: str) -> None:
        """
        Forces a walk's edit timestamp, so a test can control which side wins

        Args:
            app (Flask): Library app holding the walk
            walk_id (int): The walk row id
            edited_at (str): The timestamp to force

        Returns:
            None
        """

        with app.app_context():
            conn = get_db()
            conn.execute(
                "UPDATE walks SET edited_at = ? WHERE id = ?", (edited_at, walk_id)
            )
            conn.commit()

    def walk_names(self, app) -> set:
        """
        Returns every walk's name in a library

        Args:
            app (Flask): Library app to read from

        Returns:
            set: Walk names
        """

        with app.app_context():
            return {r["name"] for r in get_db().execute("SELECT name FROM walks")}

    def stop_names(self, app, slug: str) -> list:
        """
        Returns one walk's stop names, in order

        Args:
            app (Flask): Library app to read from
            slug (str): The walk's slug

        Returns:
            list: Place names, in position order
        """

        with app.app_context():
            conn = get_db()
            row  = walks.get_walk(conn, slug)
            return [s["name"] for s in walks.ordered_stops(conn, row["id"])]



# ========================================================================
#   A New Walk
# ========================================================================

class NewWalkSyncTest(WalkSyncTestBase):

    def test_a_new_walk_syncs_to_the_other_library(self) -> None:
        """
        Checks that a walk built on one library reaches the other with the same stops

        Args:
            None

        Returns:
            None
        """

        met   = self.add(self.apps[0], "The Met", "gp-met")
        frick = self.add(self.apps[0], "The Frick", "gp-frick")
        self.make_walk(self.apps[0], "Museum Mile", [met, frick])

        self.sync(0, 1)

        self.assertIn("Museum Mile", self.walk_names(self.apps[1]))
        self.assertEqual(self.stop_names(self.apps[1], "museum-mile"),
                         ["The Met", "The Frick"])



# ========================================================================
#   Edits on Each Side
# ========================================================================

class WalkEditConflictTest(WalkSyncTestBase):

    def test_the_more_recently_edited_rename_wins_on_both_sides(self) -> None:
        """
        Checks that whichever side renamed a walk more recently wins after syncing both ways

        Args:
            None

        Returns:
            None
        """

        met     = self.add(self.apps[0], "The Met", "gp-met")
        walk_id = self.make_walk(self.apps[0], "City Walk", [met])
        self.set_edited_at(self.apps[0], walk_id, "2020-01-01 00:00:00")

        self.sync(0, 1)

        with self.apps[1].app_context():
            other_id = get_db().execute(
                "SELECT id FROM walks WHERE name = 'City Walk'"
            ).fetchone()["id"]

        with self.apps[0].app_context():
            walks.rename_walk(get_db(), walk_id, "Renamed On A")
        self.set_edited_at(self.apps[0], walk_id, "2024-01-01 00:00:00")

        with self.apps[1].app_context():
            walks.rename_walk(get_db(), other_id, "Renamed On B")
        self.set_edited_at(self.apps[1], other_id, "2026-01-01 00:00:00")

        self.sync(0, 1)
        self.assertEqual(self.walk_names(self.apps[1]), {"Renamed On B"})

        self.sync(1, 0)
        self.assertEqual(self.walk_names(self.apps[0]), {"Renamed On B"})

    def test_a_renamed_walk_keeps_its_old_slug_as_a_redirect_on_the_other_side(self) -> None:
        """
        Checks that a rename that syncs over also leaves the old slug redirecting there

        Args:
            None

        Returns:
            None
        """

        met     = self.add(self.apps[0], "The Met", "gp-met")
        walk_id = self.make_walk(self.apps[0], "City Walk", [met])
        self.set_edited_at(self.apps[0], walk_id, "2020-01-01 00:00:00")
        self.sync(0, 1)

        with self.apps[0].app_context():
            walks.rename_walk(get_db(), walk_id, "Renamed Walk")
        self.set_edited_at(self.apps[0], walk_id, "2024-01-01 00:00:00")

        self.sync(0, 1)

        with self.apps[1].app_context():
            conn = get_db()
            self.assertEqual(walks.current_walk_slug(conn, "city-walk"),
                             "renamed-walk")



# ========================================================================
#   Deletion
# ========================================================================

class WalkDeletionTest(WalkSyncTestBase):

    def test_a_deleted_walk_stays_deleted_everywhere(self) -> None:
        """
        Checks that deleting a walk removes it from the other library and it does not come back

        Args:
            None

        Returns:
            None
        """

        met     = self.add(self.apps[0], "The Met", "gp-met")
        walk_id = self.make_walk(self.apps[0], "City Walk", [met])
        self.sync(0, 1)
        self.assertIn("City Walk", self.walk_names(self.apps[1]))

        with self.apps[0].app_context():
            walks.delete_walk(get_db(), walk_id)

        self.sync(0, 1)
        self.assertNotIn("City Walk", self.walk_names(self.apps[1]))

        self.sync(1, 0)
        self.assertNotIn("City Walk", self.walk_names(self.apps[0]))



# ========================================================================
#   A Stop Whose Place Has Not Arrived Yet
# ========================================================================

class MissingPlaceStopTest(WalkSyncTestBase):

    def test_a_stop_whose_place_is_missing_arrives_once_the_place_does(self) -> None:
        """
        Checks that a stop skipped for a missing place is added once that place later arrives

        Args:
            None

        Returns:
            None
        """

        incoming = {
            "uid":         "test-walk-uid",
            "name":        "City Walk",
            "description": None,
            "edited_at":   "2020-01-01 00:00:00",
            "stops":       [{"place_id": "gp-missing", "cid": None, "name": "Nowhere Yet"}],
        }

        with self.apps[0].app_context():
            conn   = get_db()
            result = walk_sync.merge_incoming_walk(conn, incoming)
            self.assertEqual(result["status"], "new")
            self.assertEqual(result["skipped_stops"], 1)

            walk_id = conn.execute(
                "SELECT id FROM walks WHERE uid = 'test-walk-uid'"
            ).fetchone()["id"]
            self.assertEqual(walks.ordered_stops(conn, walk_id), [])

            # The place arrives, on its own, in a later sync
            conn.execute(
                "INSERT INTO places (name, slug, place_id, review_status)"
                " VALUES ('Nowhere Yet', 'nowhere-yet', 'gp-missing', 'accepted')"
            )
            conn.commit()

            result = walk_sync.merge_incoming_walk(conn, incoming)
            self.assertEqual(result["skipped_stops"], 0)
            self.assertEqual(
                [s["name"] for s in walks.ordered_stops(conn, walk_id)],
                ["Nowhere Yet"],
            )



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()