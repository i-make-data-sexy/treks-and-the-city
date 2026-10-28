# ========================================================================
#   About This File
# ========================================================================

"""
What keeps a deleted listing from coming back through a gap in
identity matching.

A tombstone can be keyed by place id or by cid, so matching has to
check both, not just one with the other as a fallback, or a deletion
keyed one way misses a copy keyed the other and the union sync hands
the place back. Consolidating a duplicate removes a row too, so a
tombstone must be written even when the row holds no place id, and an
import must skip anything a tombstone already covers.

These tests run the real export and import scripts between two
libraries, the same way tests/test_tombstones.py does, so the whole
door is exercised, not just the lock.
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_tombstones import TombstoneTestBase  # noqa: E402

from services    import importers, place_maintenance, tombstones    # noqa: E402
from services.db import get_db                             # noqa: E402

PID = "ChIJlWL5BiL2wokRd6ytmvcmyiE"
CID = importers.cid_from_place_id(PID)

# Same identity, as a desktop URL's hex ftid pair
URL = ("https://www.google.com/maps/place/Great+Hill/"
       "data=!4m2!3m1!1s0x89c2f62206f96295:0x21ca26f79aadac77")



# ========================================================================
#   Deletions Travel by Either Key
# ========================================================================

class CrossKeyDeletionTest(TombstoneTestBase):
    """One deletion, two spellings of the identity."""

    def test_pid_keyed_deletion_removes_a_cid_only_copy(self) -> None:
        """
        Removes a copy holding only the cid when the deletion was keyed by place id

        Args:
            None

        Returns:
            None
        """

        self.add(self.apps[0], "Great Hill", PID)
        self.add(self.apps[1], "Great Hill", None, cid=CID)

        with self.apps[0].app_context():
            conn = get_db()
            row  = conn.execute(
                "SELECT id FROM places WHERE place_id = ?", (PID,)
            ).fetchone()
            place_maintenance.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))

        # B does not hand the deleted copy back either
        self.sync(1, 0)
        self.assertNotIn("Great Hill", self.names(self.apps[0]))

    def test_cid_keyed_deletion_removes_a_pid_only_copy(self) -> None:
        """
        Removes a copy holding only the place id when the deletion was keyed by cid

        Args:
            None

        Returns:
            None
        """

        self.add(self.apps[0], "Great Hill", None, cid=CID)
        self.add(self.apps[1], "Great Hill", PID)

        with self.apps[0].app_context():
            conn = get_db()
            row  = conn.execute(
                "SELECT id FROM places WHERE cid = ?", (CID,)
            ).fetchone()
            place_maintenance.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))

        self.sync(1, 0)
        self.assertNotIn("Great Hill", self.names(self.apps[0]))

    def test_a_deletion_reaches_a_copy_with_no_stored_ids_at_all(self) -> None:
        """
        Carries a deletion to a copy whose identity lives only in its Maps link

        Args:
            None

        Returns:
            None
        """

        self.add(self.apps[0], "Great Hill", PID)

        with self.apps[1].app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, maps_url, review_status)"
                " VALUES ('Great Hill', 'great-hill', ?, 'accepted')",
                (URL,),
            )
            conn.commit()

        with self.apps[0].app_context():
            conn = get_db()
            row  = conn.execute(
                "SELECT id FROM places WHERE place_id = ?", (PID,)
            ).fetchone()
            place_maintenance.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))

    def test_deleting_an_id_less_place_still_travels_via_its_link(self) -> None:
        """
        Carries the deletion of an id-less place using the identity in its own Maps link

        Args:
            None

        Returns:
            None
        """

        self.add(self.apps[1], "Great Hill", PID,
                 created_at="2020-01-01 00:00:00")

        with self.apps[0].app_context():
            conn   = get_db()
            cursor = conn.execute(
                "INSERT INTO places (name, slug, maps_url, review_status)"
                " VALUES ('Great Hill', 'great-hill', ?, 'accepted')",
                (URL,),
            )
            conn.commit()
            place_maintenance.delete_place(conn, cursor.lastrowid)
            self.assertTrue(tombstones.is_deleted(conn, PID, CID))

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))


class CustomPinDeletionTest(TombstoneTestBase):
    """
    A hand-placed pin's deletion travels, keyed by name and coordinates
    """

    def _seed_pin(
        self,
        app:        Flask,
        name:       str,
        lat:        float,
        lng:        float,
        created_at: str | None = None,
    ) -> int:
        """
        Inserts one accepted hand-placed pin into the given app's database

        Args:
            app (Flask): The app whose database receives the pin
            name (str): Pin name
            lat (float): Latitude
            lng (float): Longitude
            created_at (str | None): Creation timestamp, or None for now

        Returns:
            int: The new place id
        """

        with app.app_context():
            conn   = get_db()
            cursor = conn.execute(
                "INSERT INTO places (name, slug, lat, lng, review_status,"
                "                    created_at)"
                " VALUES (?, ?, ?, ?, 'accepted',"
                "         COALESCE(?, datetime('now')))",
                (name, name.lower().replace(" ", "-").replace("'", ""),
                 lat, lng, created_at),
            )
            conn.commit()
            return cursor.lastrowid

    def test_a_deleted_custom_pin_stays_deleted_everywhere(self) -> None:
        """
        Keeps a deleted hand-placed pin deleted in both libraries in either sync direction

        Args:
            None

        Returns:
            None
        """

        self._seed_pin(self.apps[1], "Governors Island Grassy Hill",
                       40.6863298, -74.0238538,
                       created_at="2020-01-01 00:00:00")
        pin = self._seed_pin(self.apps[0], "Governors Island Grassy Hill",
                             40.6863298, -74.0238538,
                             created_at="2020-01-01 00:00:00")

        with self.apps[0].app_context():
            conn = get_db()
            place_maintenance.delete_place(conn, pin)
            self.assertTrue(tombstones.is_deleted(
                conn, None, None, name="Governors Island Grassy Hill",
                lat=40.6863298, lng=-74.0238538,
            ))

        # Deletion travels and removes the other copy
        self.sync(0, 1)
        self.assertNotIn("Governors Island Grassy Hill",
                         self.names(self.apps[1]))

        # Neither library hands it back, in either direction
        self.sync(1, 0)
        self.sync(0, 1)
        self.assertNotIn("Governors Island Grassy Hill",
                         self.names(self.apps[0]))
        self.assertNotIn("Governors Island Grassy Hill",
                         self.names(self.apps[1]))

    def test_a_same_named_pin_far_away_is_never_touched(self) -> None:
        """
        Leaves a same-named pin far from the deleted one untouched

        Args:
            None

        Returns:
            None
        """

        far  = self._seed_pin(self.apps[1], "Sledding Hill",
                              40.8656, -73.8807,
                              created_at="2020-01-01 00:00:00")
        near = self._seed_pin(self.apps[0], "Sledding Hill",
                              40.6863, -74.0238,
                              created_at="2020-01-01 00:00:00")

        with self.apps[0].app_context():
            place_maintenance.delete_place(get_db(), near)

        self.sync(0, 1)
        self.assertIn("Sledding Hill", self.names(self.apps[1]))
        self.assertIsNotNone(far)

    def test_a_custom_pin_re_added_after_deletion_wins(self) -> None:
        """
        Lets a pin re-created after its deletion win over the older tombstone

        Args:
            None

        Returns:
            None
        """

        pin = self._seed_pin(self.apps[0], "Picnic Rock",
                             40.7, -74.0, created_at="2020-01-01 00:00:00")
        with self.apps[0].app_context():
            conn = get_db()
            place_maintenance.delete_place(conn, pin)
            conn.execute("UPDATE deleted_places SET deleted_at ="
                         " '2020-06-01 00:00:00'")
            conn.commit()

        # Re-created later, in the other library
        self._seed_pin(self.apps[1], "Picnic Rock", 40.7, -74.0)

        self.sync(0, 1)
        self.assertIn("Picnic Rock", self.names(self.apps[1]))

        self.sync(1, 0)
        self.assertIn("Picnic Rock", self.names(self.apps[0]))



# ========================================================================
#   Consolidation and Reimport
# ========================================================================

class ConsolidateTombstoneTest(TombstoneTestBase):

    def _flag_duplicate(
        self,
        app:          Flask,
        dup_name:     str,
        dup_pid:      str,
        primary_name: str,
        primary_pid:  str,
        primary_cid:  str | None = None,
    ) -> tuple:
        """
        Adds a duplicate and its primary place and flags the first as a duplicate of the second

        Args:
            app (Flask): The app whose database receives the rows
            dup_name (str): Name of the duplicate
            dup_pid (str): Place id of the duplicate
            primary_name (str): Name of the primary place
            primary_pid (str): Place id of the primary place
            primary_cid (str | None): Cid of the primary place, or None

        Returns:
            tuple: (duplicate id, primary id)
        """

        dup_id     = self.add(app, dup_name, dup_pid)
        primary_id = self.add(app, primary_name, primary_pid, cid=primary_cid)
        with app.app_context():
            conn = get_db()
            conn.execute(
                "UPDATE places SET duplicate_of = ? WHERE id = ?",
                (primary_id, dup_id),
            )
            conn.commit()
        return dup_id, primary_id

    def test_a_consolidated_duplicate_stays_gone_everywhere(self) -> None:
        """
        Keeps a consolidated duplicate gone from both libraries

        Args:
            None

        Returns:
            None
        """

        other_pid = "ChIJc9lk6Rj2wokR0xEyHyhjF0c"
        dup_id, _ = self._flag_duplicate(
            self.apps[0], "Great Hill copy", other_pid, "Great Hill", PID
        )
        self.add(self.apps[1], "Great Hill copy", other_pid)

        with self.apps[0].app_context():
            result = place_maintenance.consolidate(get_db(), dup_id)
        self.assertEqual(result["removed"], dup_id)

        self.sync(0, 1)
        self.assertNotIn("Great Hill copy", self.names(self.apps[1]))

        self.sync(1, 0)
        self.assertNotIn("Great Hill copy", self.names(self.apps[0]))
        self.assertIn("Great Hill", self.names(self.apps[0]))

    def test_a_duplicate_sharing_the_survivors_identity_is_not_tombstoned(self) -> None:
        """
        Skips the tombstone when the duplicate shares the survivor's identity

        Args:
            None

        Returns:
            None
        """

        dup_id, _ = self._flag_duplicate(
            self.apps[0], "Great Hill dup", PID, "Great Hill", None,
            primary_cid=CID,
        )
        self.add(self.apps[1], "Great Hill", None, cid=CID)

        with self.apps[0].app_context():
            conn = get_db()
            place_maintenance.consolidate(conn, dup_id)
            self.assertFalse(tombstones.is_deleted(conn, PID, CID))

        self.sync(0, 1)
        self.assertIn("Great Hill", self.names(self.apps[1]))


class TakeoutReimportTest(TombstoneTestBase):

    def _csv_with(self, *rows: tuple) -> Path:
        """
        Writes a temporary Takeout style CSV holding the given rows

        Args:
            *rows (tuple): (title, url) pairs to write

        Returns:
            Path: Location of the temporary CSV file
        """

        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("Title,Note,URL\n")
            for title, url in rows:
                handle.write(f"{title},,{url}\n")
        return Path(path)

    def test_a_reimported_takeout_file_does_not_resurrect_a_deletion(self) -> None:
        """
        Keeps a deleted place deleted when a Takeout file that lists it is imported again

        Args:
            None

        Returns:
            None
        """

        self.add(self.apps[0], "Great Hill", PID)
        with self.apps[0].app_context():
            conn = get_db()
            row  = conn.execute(
                "SELECT id FROM places WHERE place_id = ?", (PID,)
            ).fetchone()
            place_maintenance.delete_place(conn, row["id"])

        keeper_url = ("https://www.google.com/maps/place/Sheep+Meadow/"
                      "data=!4m2!3m1!1s0x89c2f618e964d973:0x471763281f3211d3")
        csv_path   = self._csv_with(("Great Hill", URL),
                                    ("Sheep Meadow", keeper_url))
        try:
            with self.apps[0].app_context():
                stats = importers.import_file(get_db(), csv_path)
        finally:
            os.remove(csv_path)

        # Deleted place stays gone; other row imports fine
        self.assertEqual(stats["skipped_deleted"], 1)
        self.assertEqual(stats["created"], 1)
        self.assertNotIn("Great Hill", self.names(self.apps[0]))
        self.assertIn("Sheep Meadow", self.names(self.apps[0]))



# ========================================================================
#   Identity Repair
# ========================================================================

class CorrectedIdentityTravelsTest(TombstoneTestBase):

    def test_a_repointed_listing_syncs_under_its_corrected_id(self) -> None:
        """
        Syncs a re-pointed listing under its corrected id rather than the stale one in its link

        Args:
            None

        Returns:
            None
        """

        stale_pid = "EjJzb21lLXN0YWxlLWdlb2NvZGUtaWQ"
        stale_url = ("https://www.google.com/maps/search/?api=1"
                     "&query=Great+Hill&query_place_id=" + stale_pid)

        with self.apps[0].app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, cid, maps_url,"
                "                    review_status)"
                " VALUES ('Great Hill', 'great-hill', ?, ?, ?, 'accepted')",
                (PID, CID, stale_url),
            )
            conn.commit()

        self.sync(0, 1)

        with self.apps[1].app_context():
            row = get_db().execute(
                "SELECT place_id, cid FROM places WHERE name = 'Great Hill'"
            ).fetchone()
        self.assertEqual(row["place_id"], PID)
        self.assertEqual(row["cid"], CID)


class HealTest(TombstoneTestBase):

    def test_heal_fills_the_missing_cid_on_an_old_tombstone(self) -> None:
        """
        Fills the missing cid on an old tombstone and does nothing on a second run

        Args:
            None

        Returns:
            None
        """

        with self.apps[0].app_context():
            conn = get_db()

            # A stone holding only place_id and name, no cid
            conn.execute(
                "INSERT INTO deleted_places (place_id, name) VALUES (?, ?)",
                (PID, "Great Hill"),
            )
            conn.commit()

            self.assertEqual(tombstones.heal(conn), 1)
            stone = conn.execute(
                "SELECT place_id, cid FROM deleted_places"
            ).fetchone()
            self.assertEqual(stone["place_id"], PID)
            self.assertEqual(stone["cid"], CID)

            # Idempotent
            self.assertEqual(tombstones.heal(conn), 0)

    def test_heal_merges_two_half_keyed_stones_for_one_deletion(self) -> None:
        """
        Merges two half-keyed tombstones for one deletion into a single row

        Args:
            None

        Returns:
            None
        """

        with self.apps[0].app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO deleted_places (place_id, name) VALUES (?, ?)",
                (PID, "Great Hill"),
            )
            conn.execute(
                "INSERT INTO deleted_places (place_id, cid, name)"
                " VALUES (NULL, ?, ?)",
                (CID, "Great Hill"),
            )
            conn.commit()

            tombstones.heal(conn)
            stones = conn.execute(
                "SELECT COUNT(*) AS n FROM deleted_places"
            ).fetchone()
            self.assertEqual(stones["n"], 1)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()