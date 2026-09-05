"""
Deletions travelling between environments.

The sync is a union and only ever adds, so without these a deletion
never sticks: remove a place in one library and the next sync hands it
back from another. These cover that it now sticks, and the two rules
that stop it deleting the wrong thing.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app
from config import Config
from services import resolver, tombstones
from services.db import get_db


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None


class TombstoneTestBase(unittest.TestCase):
    """Two libraries, to move deletions between."""

    def setUp(self):
        self.paths, self.apps = [], []
        for _ in range(2):
            fd, path = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            os.remove(path)
            self.paths.append(path)
            config = type("C", (TestingConfig,), {"DATABASE_PATH": path})
            self.apps.append(create_app(config))
        self.work = Path(tempfile.mkdtemp())

    def tearDown(self):
        for path in self.paths:
            if os.path.exists(path):
                os.remove(path)

    def add(self, app, name, google_id, created_at=None, cid=None):
        """Saves a place on a list, the way an import would."""
        with app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT OR IGNORE INTO lists (name, slug, kind)"
                " VALUES ('Shared', 'shared', 'saved_list')")
            list_id = conn.execute(
                "SELECT id FROM lists WHERE slug = 'shared'").fetchone()["id"]
            cursor = conn.execute(
                "INSERT INTO places (name, slug, place_id, cid, review_status,"
                "                    match_score, created_at)"
                " VALUES (?, ?, ?, ?, 'accepted', 1.0, COALESCE(?, datetime('now')))",
                (name, name.lower().replace(" ", "-"), google_id, cid, created_at),
            )
            conn.execute("INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                         (cursor.lastrowid, list_id))
            conn.commit()
            return cursor.lastrowid

    def names(self, app):
        with app.app_context():
            return {r["name"] for r in get_db().execute("SELECT name FROM places")}

    def sync(self, source, target):
        """Exports one library and merges it into the other, as the sync does."""
        bundle = self.work / "bundle.json"
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "export_places.py"),
             "--all", "--database", self.paths[source], "-o", str(bundle)],
            check=True, capture_output=True)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "import_places.py"),
             str(bundle), "--database", self.paths[target]],
            check=True, capture_output=True, text=True).stdout


class DeletionPropagatesTest(TombstoneTestBase):

    def test_a_deletion_reaches_the_other_library(self):
        self.add(self.apps[0], "The Met", "gp-met")
        self.sync(0, 1)
        self.assertIn("The Met", self.names(self.apps[1]))

        # Removed in the first library...
        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        # ...and the removal travels rather than the place coming back
        self.sync(0, 1)
        self.assertNotIn("The Met", self.names(self.apps[1]))

    def test_the_place_does_not_come_back_from_the_library_that_still_has_it(self):
        """
        The case the whole thing turns on. Deleting in A used to be undone
        by the next sync FROM B, which still held it and could not tell a
        deletion from a place it had simply never sent.
        """
        self.add(self.apps[0], "The Met", "gp-met")
        self.sync(0, 1)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)          # the deletion goes out
        self.sync(1, 0)          # and B does not hand it back

        self.assertNotIn("The Met", self.names(self.apps[0]))
        self.assertNotIn("The Met", self.names(self.apps[1]))

    def test_a_place_saved_again_after_the_deletion_wins(self):
        """
        Re-saving is the later, more deliberate act. Without this the two
        would fight on every sync.
        """
        self.add(self.apps[0], "The Met", "gp-met", created_at="2020-01-01 00:00:00")
        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        # Saved again in the other library, after the deletion
        self.add(self.apps[1], "The Met", "gp-met", created_at="2099-01-01 00:00:00")

        self.sync(0, 1)
        self.assertIn("The Met", self.names(self.apps[1]))

        with self.apps[1].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), "gp-met"))

    def test_saving_it_again_reaches_a_library_that_already_deleted_it(self):
        """
        The mirror of the test above, and the one that bit in practice.
        Once the deletion has travelled, EVERY library holds a tombstone
        for it -- so saving the place again has to overrule the tombstone
        at each door it arrives at, not only at the one it was saved
        behind. Otherwise a deliberate re-save reaches nowhere.
        """
        self.add(self.apps[0], "The Met", "gp-met", created_at="2020-01-01 00:00:00")
        self.sync(0, 1)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("The Met", self.names(self.apps[1]))
        with self.apps[1].app_context():
            self.assertTrue(tombstones.is_deleted(get_db(), "gp-met"))

        # Saved again where it was deleted, which is the later act
        self.add(self.apps[0], "The Met", "gp-met", created_at="2099-01-01 00:00:00")

        self.sync(0, 1)
        self.assertIn("The Met", self.names(self.apps[1]))
        with self.apps[1].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), "gp-met"))

    def test_a_library_drops_a_tombstone_it_has_overruled_itself(self):
        """
        Saving the place again here settles it here too. A tombstone left
        standing over a place the library deliberately holds would keep
        being handed to everyone else as a deletion.
        """
        self.add(self.apps[0], "The Met", "gp-met", created_at="2020-01-01 00:00:00")
        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.add(self.apps[0], "The Met", "gp-met", created_at="2099-01-01 00:00:00")

        self.sync(0, 1)          # exporting reconciles first
        with self.apps[0].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), "gp-met"))
        with self.apps[1].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), "gp-met"))
        self.assertIn("The Met", self.names(self.apps[1]))

    def test_a_deletion_leaves_everything_else_alone(self):
        self.add(self.apps[0], "The Met", "gp-met")
        self.add(self.apps[0], "The Frick", "gp-frick")
        self.sync(0, 1)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertEqual(self.names(self.apps[1]), {"The Frick"})


class DeleteCascadeTest(TombstoneTestBase):

    def test_a_place_added_through_chat_can_be_deleted(self):
        """
        quick_saves points at a place with no ON DELETE CASCADE, so its
        row has to be cleared by hand. Until it was, a place added
        through Chat or Quick Add -- the only two that leave a
        quick_saves row -- could not be removed at all: the delete died
        on a foreign key.
        """
        place_id = self.add(self.apps[0], "Chat Find", "gp-chat-find")

        with self.apps[0].app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO quick_saves (maps_url, status, added_place_id)"
                " VALUES ('https://maps.google.com/x', 'added', ?)",
                (place_id,),
            )
            conn.commit()

            resolver.delete_place(conn, place_id)

            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM places WHERE id = ?",
                             (place_id,)).fetchone()[0], 0)
            # ...and its now-pointless reminder went with it, rather than
            # being left behind pointing at nothing
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM quick_saves").fetchone()[0], 0)


class CidFallbackTest(TombstoneTestBase):
    """
    2026-09-05: a place with no Google place id -- including anything
    Reject had un-mapped, which clears place_id on purpose -- could
    never be tombstoned at all, so deleting it never stuck across a
    sync. These are the same shapes DeletionPropagatesTest already
    proves for a place_id, run again for a place that only ever carried
    the legacy cid instead.
    """

    def test_a_deletion_with_no_place_id_but_a_cid_still_propagates(self):
        self.add(self.apps[0], "Rejected Match", None, cid="legacy-1")
        self.sync(0, 1)
        self.assertIn("Rejected Match", self.names(self.apps[1]))

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE cid = 'legacy-1'").fetchone()
            resolver.delete_place(conn, row["id"])
            # The whole point: a place_id-less place still gets a tombstone
            self.assertEqual(len(tombstones.all_tombstones(conn)), 1)

        self.sync(0, 1)
        self.assertNotIn("Rejected Match", self.names(self.apps[1]))

    def test_a_cid_only_place_does_not_come_back_from_the_library_that_still_has_it(self):
        """
        The same case DeletionPropagatesTest's own version of this test
        turns on, just with no place_id to key the tombstone on.
        """
        self.add(self.apps[0], "Rejected Match", None, cid="legacy-1")
        self.sync(0, 1)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE cid = 'legacy-1'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)          # the deletion goes out
        self.sync(1, 0)          # and B does not hand it back

        self.assertNotIn("Rejected Match", self.names(self.apps[0]))
        self.assertNotIn("Rejected Match", self.names(self.apps[1]))

    def test_a_place_saved_again_after_a_cid_only_deletion_wins(self):
        self.add(self.apps[0], "Rejected Match", None, cid="legacy-1",
                  created_at="2020-01-01 00:00:00")
        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE cid = 'legacy-1'").fetchone()
            resolver.delete_place(conn, row["id"])

        # Saved again in the other library, after the deletion
        self.add(self.apps[1], "Rejected Match", None, cid="legacy-1",
                  created_at="2099-01-01 00:00:00")

        self.sync(0, 1)
        self.assertIn("Rejected Match", self.names(self.apps[1]))

        with self.apps[1].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), None, "legacy-1"))

    def test_a_library_drops_a_cid_tombstone_it_has_overruled_itself(self):
        self.add(self.apps[0], "Rejected Match", None, cid="legacy-1",
                  created_at="2020-01-01 00:00:00")
        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE cid = 'legacy-1'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.add(self.apps[0], "Rejected Match", None, cid="legacy-1",
                  created_at="2099-01-01 00:00:00")

        self.sync(0, 1)          # exporting reconciles first
        with self.apps[0].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), None, "legacy-1"))
        with self.apps[1].app_context():
            self.assertFalse(tombstones.is_deleted(get_db(), None, "legacy-1"))
        self.assertIn("Rejected Match", self.names(self.apps[1]))

    def test_a_place_id_deletion_still_works_unchanged(self):
        # Regression guard: the place_id path is untouched by the cid
        # fallback being added alongside it.
        self.add(self.apps[0], "The Met", "gp-met")
        self.sync(0, 1)

        with self.apps[0].app_context():
            conn = get_db()
            row = conn.execute("SELECT id FROM places WHERE place_id = 'gp-met'").fetchone()
            resolver.delete_place(conn, row["id"])

        self.sync(0, 1)
        self.assertNotIn("The Met", self.names(self.apps[1]))


class TombstoneSafetyTest(TombstoneTestBase):

    def test_a_place_with_no_google_id_is_not_tombstoned(self):
        """
        It could only be matched by name in another library, and six
        branches of one shop share a name -- deleting the wrong place is
        far worse than failing to carry one deletion. Still true when
        NEITHER a place id nor a cid exists -- the cid fallback added
        alongside this only covers the case where one of the two is
        present.
        """
        place_id = self.add(self.apps[0], "Nameless Spot", None)

        with self.apps[0].app_context():
            conn = get_db()
            resolver.delete_place(conn, place_id)
            self.assertEqual(tombstones.all_tombstones(conn), [])

    def test_recording_the_same_deletion_twice_keeps_one_tombstone(self):
        with self.apps[0].app_context():
            conn = get_db()
            tombstones.record(conn, "gp-met", "The Met")
            tombstones.record(conn, "gp-met", "The Met")
            conn.commit()
            self.assertEqual(len(tombstones.all_tombstones(conn)), 1)

    def test_the_sync_deleting_does_not_write_a_second_tombstone(self):
        """
        The sync is already carrying the tombstone that sent it here;
        recording another would just restamp it with a later time and
        outrank a legitimate re-save elsewhere.
        """
        self.add(self.apps[1], "The Met", "gp-met")
        with self.apps[1].app_context():
            conn = get_db()
            before = tombstones.all_tombstones(conn)
            tombstones.apply(conn, [{"place_id": "gp-met", "name": "The Met",
                                     "deleted_at": "2099-01-01 00:00:00"}])
            after = tombstones.all_tombstones(conn)

        self.assertEqual(len(before), 0)
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0]["deleted_at"], "2099-01-01 00:00:00")


if __name__ == "__main__":
    unittest.main()
