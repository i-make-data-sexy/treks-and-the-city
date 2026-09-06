"""
The holes that let a deleted listing come back, each closed.

A tombstone used to hold exactly one identifier -- whichever the
deleted row happened to store -- and matching checked the place id
first with the cid only as a fallback. So a deletion keyed one way
sailed straight past a copy keyed the other, and the union sync handed
the place back. On top of that, consolidating a duplicate deleted its
row with no tombstone at all, and re-importing a Takeout file happily
resurrected anything it predated deleting.

These tests run the real export and import scripts between two
libraries, the same way tests/test_tombstones.py does, so the whole
door is exercised, not just the lock.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_tombstones import TombstoneTestBase  # noqa: E402

from services import importers, resolver, tombstones  # noqa: E402
from services.db import get_db  # noqa: E402

# A real, decodable id pair (Great Hill the park): the cid is the second
# half of the ftid the id encodes, so the two are one identity.
PID = "ChIJlWL5BiL2wokRd6ytmvcmyiE"
CID = importers.cid_from_place_id(PID)

# A desktop URL carrying that same identity only as its hex ftid pair
URL = ("https://www.google.com/maps/place/Great+Hill/"
       "data=!4m2!3m1!1s0x89c2f62206f96295:0x21ca26f79aadac77")


class CrossKeyDeletionTest(TombstoneTestBase):
    """One deletion, two spellings of the identity."""

    def test_pid_keyed_deletion_removes_a_cid_only_copy(self):
        # A stores the place id; B's copy predates ids and holds only
        # the cid. The old one-key matching missed this entirely.
        self.add(self.apps[0], "Great Hill", PID)
        self.add(self.apps[1], "Great Hill", None, cid=CID)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute(
                "SELECT id FROM places WHERE place_id = ?", (PID,)
            ).fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))

        # And B does not hand its (now gone) copy back either way
        self.sync(1, 0)
        self.assertNotIn("Great Hill", self.names(self.apps[0]))

    def test_cid_keyed_deletion_removes_a_pid_only_copy(self):
        # The reverse: A's row holds only the cid, B's copy holds only
        # the place id that decodes to it.
        self.add(self.apps[0], "Great Hill", None, cid=CID)
        self.add(self.apps[1], "Great Hill", PID)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute(
                "SELECT id FROM places WHERE cid = ?", (CID,)
            ).fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))

        self.sync(1, 0)
        self.assertNotIn("Great Hill", self.names(self.apps[0]))

    def test_a_deletion_reaches_a_copy_with_no_stored_ids_at_all(self):
        # B's copy predates identifier storage entirely -- its identity
        # lives only inside its own Maps link.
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
            row = conn.execute(
                "SELECT id FROM places WHERE place_id = ?", (PID,)
            ).fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))

    def test_deleting_an_id_less_place_still_travels_via_its_link(self):
        # The deleted row itself stored no ids -- the tombstone's
        # identity comes out of the row's own Maps link. The other
        # library's copy exists BEFORE the deletion (a copy created
        # after it would legitimately outrank the tombstone).
        self.add(self.apps[1], "Great Hill", PID,
                 created_at="2020-01-01 00:00:00")

        with self.apps[0].app_context():
            conn = get_db()
            cursor = conn.execute(
                "INSERT INTO places (name, slug, maps_url, review_status)"
                " VALUES ('Great Hill', 'great-hill', ?, 'accepted')",
                (URL,),
            )
            conn.commit()
            resolver.delete_place(conn, cursor.lastrowid)
            self.assertTrue(tombstones.is_deleted(conn, PID, CID))

        self.sync(0, 1)
        self.assertNotIn("Great Hill", self.names(self.apps[1]))


class CustomPinDeletionTest(TombstoneTestBase):
    """
    The Governors Island hills case: a hand-placed pin with no Google
    identity anywhere -- no place id, no cid, no Maps link. Its
    deletion is keyed by name and coordinates together, and must
    finally travel instead of the pin resurrecting on every sync.
    """

    def _seed_pin(self, app, name, lat, lng, created_at=None):
        with app.app_context():
            conn = get_db()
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

    def test_a_deleted_custom_pin_stays_deleted_everywhere(self):
        self._seed_pin(self.apps[1], "Governors Island Grassy Hill",
                       40.6863298, -74.0238538,
                       created_at="2020-01-01 00:00:00")
        pin = self._seed_pin(self.apps[0], "Governors Island Grassy Hill",
                             40.6863298, -74.0238538,
                             created_at="2020-01-01 00:00:00")

        with self.apps[0].app_context():
            conn = get_db()
            resolver.delete_place(conn, pin)
            self.assertTrue(tombstones.is_deleted(
                conn, None, None, name="Governors Island Grassy Hill",
                lat=40.6863298, lng=-74.0238538,
            ))

        # The deletion travels and removes the other library's copy...
        self.sync(0, 1)
        self.assertNotIn("Governors Island Grassy Hill",
                         self.names(self.apps[1]))

        # ...and neither library hands it back, in either direction
        self.sync(1, 0)
        self.sync(0, 1)
        self.assertNotIn("Governors Island Grassy Hill",
                         self.names(self.apps[0]))
        self.assertNotIn("Governors Island Grassy Hill",
                         self.names(self.apps[1]))

    def test_a_same_named_pin_far_away_is_never_touched(self):
        # Two custom pins sharing a name in different places are
        # different places -- the location half of the key protects the
        # far one.
        far = self._seed_pin(self.apps[1], "Sledding Hill",
                             40.8656, -73.8807,
                             created_at="2020-01-01 00:00:00")
        near = self._seed_pin(self.apps[0], "Sledding Hill",
                              40.6863, -74.0238,
                              created_at="2020-01-01 00:00:00")

        with self.apps[0].app_context():
            resolver.delete_place(get_db(), near)

        self.sync(0, 1)
        self.assertIn("Sledding Hill", self.names(self.apps[1]))
        self.assertIsNotNone(far)

    def test_a_custom_pin_re_added_after_deletion_wins(self):
        pin = self._seed_pin(self.apps[0], "Picnic Rock",
                             40.7, -74.0, created_at="2020-01-01 00:00:00")
        with self.apps[0].app_context():
            conn = get_db()
            resolver.delete_place(conn, pin)
            # Backdate the stone so the re-add below is unambiguously
            # LATER -- in one test both land in the same clock second,
            # and a tie correctly goes to the deletion
            conn.execute("UPDATE deleted_places SET deleted_at ="
                         " '2020-06-01 00:00:00'")
            conn.commit()

        # Re-created deliberately, later, in the other library
        self._seed_pin(self.apps[1], "Picnic Rock", 40.7, -74.0)

        self.sync(0, 1)
        self.assertIn("Picnic Rock", self.names(self.apps[1]))

        self.sync(1, 0)
        self.assertIn("Picnic Rock", self.names(self.apps[0]))


class ConsolidateTombstoneTest(TombstoneTestBase):

    def _flag_duplicate(self, app, dup_name, dup_pid, primary_name, primary_pid,
                        primary_cid=None):
        dup_id = self.add(app, dup_name, dup_pid)
        primary_id = self.add(app, primary_name, primary_pid, cid=primary_cid)
        with app.app_context():
            conn = get_db()
            conn.execute(
                "UPDATE places SET duplicate_of = ? WHERE id = ?",
                (primary_id, dup_id),
            )
            conn.commit()
        return dup_id, primary_id

    def test_a_consolidated_duplicate_stays_gone_everywhere(self):
        # The duplicate exists in both libraries under its own identity;
        # consolidating it in A used to leave no tombstone, so B handed
        # it straight back.
        other_pid = "ChIJc9lk6Rj2wokR0xEyHyhjF0c"
        dup_id, _ = self._flag_duplicate(
            self.apps[0], "Great Hill copy", other_pid, "Great Hill", PID
        )
        self.add(self.apps[1], "Great Hill copy", other_pid)

        with self.apps[0].app_context():
            result = resolver.consolidate(get_db(), dup_id)
        self.assertEqual(result["removed"], dup_id)

        self.sync(0, 1)
        self.assertNotIn("Great Hill copy", self.names(self.apps[1]))

        self.sync(1, 0)
        self.assertNotIn("Great Hill copy", self.names(self.apps[0]))
        self.assertIn("Great Hill", self.names(self.apps[0]))

    def test_a_duplicate_sharing_the_survivors_identity_is_not_tombstoned(self):
        # The duplicate's id decodes to the survivor's own cid -- one
        # entity, two spellings. A tombstone here would mark the
        # survivor's copies elsewhere for deletion.
        dup_id, _ = self._flag_duplicate(
            self.apps[0], "Great Hill dup", PID, "Great Hill", None,
            primary_cid=CID,
        )
        self.add(self.apps[1], "Great Hill", None, cid=CID)

        with self.apps[0].app_context():
            conn = get_db()
            resolver.consolidate(conn, dup_id)
            self.assertFalse(tombstones.is_deleted(conn, PID, CID))

        self.sync(0, 1)
        self.assertIn("Great Hill", self.names(self.apps[1]))


class TakeoutReimportTest(TombstoneTestBase):

    def _csv_with(self, *rows):
        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("Title,Note,URL\n")
            for title, url in rows:
                handle.write(f"{title},,{url}\n")
        return Path(path)

    def test_a_reimported_takeout_file_does_not_resurrect_a_deletion(self):
        self.add(self.apps[0], "Great Hill", PID)
        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute(
                "SELECT id FROM places WHERE place_id = ?", (PID,)
            ).fetchone()
            resolver.delete_place(conn, row["id"])

        keeper_url = ("https://www.google.com/maps/place/Sheep+Meadow/"
                      "data=!4m2!3m1!1s0x89c2f618e964d973:0x471763281f3211d3")
        csv_path = self._csv_with(("Great Hill", URL),
                                  ("Sheep Meadow", keeper_url))
        try:
            with self.apps[0].app_context():
                stats = importers.import_file(get_db(), csv_path)
        finally:
            os.remove(csv_path)

        # The deleted place stayed deleted; the other row imported fine
        self.assertEqual(stats["skipped_deleted"], 1)
        self.assertEqual(stats["created"], 1)
        self.assertNotIn("Great Hill", self.names(self.apps[0]))
        self.assertIn("Sheep Meadow", self.names(self.apps[0]))


class CorrectedIdentityTravelsTest(TombstoneTestBase):

    def test_a_repointed_listing_syncs_under_its_corrected_id(self):
        # The row was re-pointed at the right entity, so its columns
        # carry the corrected id -- but its original link still embeds
        # the stale one. The sync must trust the columns, or the stale
        # identity gets re-created in every other library.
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

    def test_heal_fills_the_missing_cid_on_an_old_tombstone(self):
        with self.apps[0].app_context():
            conn = get_db()
            # An old-style stone, exactly as pre-fix code wrote it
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

    def test_heal_merges_two_half_keyed_stones_for_one_deletion(self):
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


if __name__ == "__main__":
    unittest.main()
