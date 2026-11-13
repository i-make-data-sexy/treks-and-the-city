# ========================================================================
#   About This File
# ========================================================================

"""
The walk editor: forking a draft, reordering and removing its stops,
and publishing or discarding it, with the original list never touched.

Doesn't re-cover log_picks()/quick_saves.add() themselves (searching
Google and resolving a pick into the library) -- test_quick_add.py and
test_quick_add_search.py already do, and this suite's draft/reorder/
remove/publish/discard logic is what's actually new.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app             import create_app
from services        import db
from services.config import Config



# ========================================================================
#   Fakes
# ========================================================================

class TestingConfig(Config):
    """
    Throwaway database, CSRF off, same as the auth suite
    """

    TESTING          = True
    DATABASE_PATH    = None
    WTF_CSRF_ENABLED = False

    GOOGLE_CLIENT_ID     = "test-client-id"
    GOOGLE_CLIENT_SECRET = "test-client-secret"
    ADMIN_EMAILS         = {"admin@example.com"}
    CHAT_EMAILS          = {"chat@example.com"}



# ========================================================================
#   The Walk Editor
# ========================================================================

class WalkEditorTest(unittest.TestCase):
    """
    Drafting, editing, publishing, and discarding a walk
    """

    def setUp(self) -> None:
        """
        Boots the app against a fresh database seeded with a two-stop walk

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = db.connect_standalone(path)

            self.list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES (?, ?, ?)",
                ("Christmas Lights Walk", "christmas-lights-walk", "saved_list"),
            ).lastrowid

            self.place_a = conn.execute(
                "INSERT INTO places (name, slug, lat, lng, review_status)"
                " VALUES ('Rockefeller Center Tree', 'rockefeller-center-tree', 40.7587, -73.9787, 'accepted')"
            ).lastrowid
            self.place_b = conn.execute(
                "INSERT INTO places (name, slug, lat, lng, review_status)"
                " VALUES ('Grand Central Terminal', 'grand-central-terminal', 40.7527, -73.9772, 'accepted')"
            ).lastrowid

            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?), (?, ?)",
                (self.place_a, self.list_id, self.place_b, self.list_id),
            )
            conn.commit()
            conn.close()

    def tearDown(self) -> None:
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self, role: str = "admin") -> None:
        """
        Puts a signed-in session on the test client without the OAuth handshake

        Args:
            role (str): Session role to set, admin or chat

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"]  = role
            sess["email"] = "admin@example.com" if role == "admin" else "chat@example.com"

    def _draft_id(self) -> int:
        """
        Reads back the draft fork's own row id for the seeded walk

        Args:
            None

        Returns:
            int: The draft's list row id
        """

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            row  = conn.execute(
                "SELECT id FROM lists WHERE draft_of = ?", (self.list_id,)
            ).fetchone()
            conn.close()
            return row["id"]

    def test_public_walk_page_needs_no_login(self) -> None:
        """
        A logged-out visitor can see the walk itself

        Args:
            None

        Returns:
            None
        """

        response = self.client.get("/lists/christmas-lights-walk/walk/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Rockefeller Center Tree", response.data)

    def test_editor_redirects_a_logged_out_visitor(self) -> None:
        """
        Opening the editor with no session bounces to login, not the editor

        Args:
            None

        Returns:
            None
        """

        response = self.client.get("/lists/christmas-lights-walk/walk/edit/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/auth/login", response.location)

    def test_editor_refuses_a_chat_role_session(self) -> None:
        """
        A chat-only session cannot reach the editor, same as the rest of tagging_bp

        Args:
            None

        Returns:
            None
        """

        self._login("chat")
        response = self.client.get("/lists/christmas-lights-walk/walk/edit/")
        self.assertNotEqual(response.status_code, 200)

    def test_opening_the_editor_forks_a_draft_without_touching_the_original(self) -> None:
        """
        A fresh edit creates one new list row, flagged as this one's draft, with the same stops

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.get("/lists/christmas-lights-walk/walk/edit/")
        self.assertEqual(response.status_code, 200)

        with self.app.app_context():
            conn   = db.connect_standalone(self.db_path)
            drafts = conn.execute(
                "SELECT * FROM lists WHERE draft_of = ?", (self.list_id,)
            ).fetchall()
            original_count = conn.execute(
                "SELECT COUNT(*) FROM place_lists WHERE list_id = ?", (self.list_id,)
            ).fetchone()[0]
            conn.close()

        self.assertEqual(len(drafts), 1)
        self.assertEqual(original_count, 2)  # The original never gains or loses a row

    def test_reopening_the_editor_resumes_the_same_draft(self) -> None:
        """
        A second visit to the editor does not fork a second draft

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")
        self.client.get("/lists/christmas-lights-walk/walk/edit/")

        with self.app.app_context():
            conn  = db.connect_standalone(self.db_path)
            count = conn.execute(
                "SELECT COUNT(*) FROM lists WHERE draft_of = ?", (self.list_id,)
            ).fetchone()[0]
            conn.close()

        self.assertEqual(count, 1)

    def test_reorder_renumbers_the_draft_and_leaves_the_original_alone(self) -> None:
        """
        Flipping the stop order writes new positions on the draft only

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")
        draft_id = self._draft_id()

        response = self.client.post(
            "/lists/christmas-lights-walk/walk/edit/reorder/",
            json={"place_ids": [self.place_b, self.place_a]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["stops"][0]["id"], self.place_b)

        with self.app.app_context():
            conn               = db.connect_standalone(self.db_path)
            original_positions = {
                row["place_id"]: row["position"] for row in conn.execute(
                    "SELECT place_id, position FROM place_lists WHERE list_id = ?", (self.list_id,)
                )
            }
            conn.close()

        # Alphabetical backfill, not a reorder
        self.assertEqual(original_positions[self.place_b], 0)
        self.assertEqual(original_positions[self.place_a], 1)
        self.assertNotEqual(draft_id, self.list_id)

    def test_remove_drops_a_stop_from_the_draft_only(self) -> None:
        """
        Removing a stop takes it off the draft without deleting the place or touching the original

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")

        response = self.client.post(
            "/lists/christmas-lights-walk/walk/edit/remove/",
            json={"place_id": self.place_a},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()["stops"]), 1)

        with self.app.app_context():
            conn           = db.connect_standalone(self.db_path)
            original_count = conn.execute(
                "SELECT COUNT(*) FROM place_lists WHERE list_id = ?", (self.list_id,)
            ).fetchone()[0]
            place_still_exists = conn.execute(
                "SELECT 1 FROM places WHERE id = ?", (self.place_a,)
            ).fetchone()
            conn.close()

        self.assertEqual(original_count, 2)
        self.assertIsNotNone(place_still_exists)

    def test_discard_deletes_the_draft_and_leaves_the_original_untouched(self) -> None:
        """
        Discarding removes the draft list row entirely, with the original's stops intact

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")
        draft_id = self._draft_id()

        response = self.client.post("/lists/christmas-lights-walk/walk/edit/discard/")
        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            conn       = db.connect_standalone(self.db_path)
            draft_gone = conn.execute(
                "SELECT 1 FROM lists WHERE id = ?", (draft_id,)
            ).fetchone()
            original_count = conn.execute(
                "SELECT COUNT(*) FROM place_lists WHERE list_id = ?", (self.list_id,)
            ).fetchone()[0]
            conn.close()

        self.assertIsNone(draft_gone)
        self.assertEqual(original_count, 2)

    def test_publish_renames_the_draft_into_a_real_walk(self) -> None:
        """
        Publishing clears the draft flag and gives it the chosen name, leaving the original as it was

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")

        response = self.client.post(
            "/lists/christmas-lights-walk/walk/edit/publish/",
            data={"name": "Christmas Lights Walk (copy)"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/walk/", response.location)
        self.assertNotIn("christmas-lights-walk/", response.location.rsplit("/walk/", 1)[0] + "/")

        with self.app.app_context():
            conn      = db.connect_standalone(self.db_path)
            published = conn.execute(
                "SELECT name, draft_of FROM lists WHERE name = ?",
                ("Christmas Lights Walk (copy)",),
            ).fetchone()
            original_name = conn.execute(
                "SELECT name FROM lists WHERE id = ?", (self.list_id,)
            ).fetchone()["name"]
            conn.close()

        self.assertIsNotNone(published)
        self.assertIsNone(published["draft_of"])
        self.assertEqual(original_name, "Christmas Lights Walk")

    def test_publish_rejects_a_name_already_in_use(self) -> None:
        """
        Publishing under a name that collides with an existing list bounces back with an error

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Taken Name', 'taken-name', 'saved_list')"
            )
            conn.commit()
            conn.close()

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")

        response = self.client.post(
            "/lists/christmas-lights-walk/walk/edit/publish/",
            data={"name": "Taken Name"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("list_error", response.location)

    def test_rename_renames_the_walk_in_place_and_keeps_its_link(self) -> None:
        """
        Renaming changes the walk's name, keeps its slug, and renames its draft to match

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.get("/lists/christmas-lights-walk/walk/edit/")

        response = self.client.post(
            "/lists/christmas-lights-walk/walk/edit/rename/",
            data={"name": "Holiday Windows Walk"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("renamed=", response.location)

        with self.app.app_context():
            conn     = db.connect_standalone(self.db_path)
            original = conn.execute("SELECT name, slug FROM lists WHERE id = ?", (self.list_id,)).fetchone()
            draft    = conn.execute("SELECT name FROM lists WHERE draft_of = ?", (self.list_id,)).fetchone()
            conn.close()

        self.assertEqual(original["name"], "Holiday Windows Walk")
        self.assertEqual(original["slug"], "christmas-lights-walk")
        self.assertEqual(draft["name"], "Holiday Windows Walk (draft)")

        page = self.client.get("/lists/christmas-lights-walk/walk/edit/?renamed=Holiday+Windows+Walk")
        self.assertIn(b"Renamed to Holiday Windows Walk.", page.data)

    def test_rename_rejects_a_name_already_in_use_and_shows_why(self) -> None:
        """
        A clashing name leaves the walk alone and puts the reason on the editor

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('Taken Name', 'taken-name', 'saved_list')"
            )
            conn.commit()
            conn.close()

        self._login()
        response = self.client.post(
            "/lists/christmas-lights-walk/walk/edit/rename/",
            data={"name": "Taken Name"},
            follow_redirects=True,
        )
        self.assertIn(b"You already have a list called", response.data)

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            name = conn.execute("SELECT name FROM lists WHERE id = ?", (self.list_id,)).fetchone()["name"]
            conn.close()

        self.assertEqual(name, "Christmas Lights Walk")

    def test_rename_refuses_a_chat_role_session(self) -> None:
        """
        Only an admin can rename a walk

        Args:
            None

        Returns:
            None
        """

        self._login("chat")
        self.client.post(
            "/lists/christmas-lights-walk/walk/edit/rename/",
            data={"name": "Sneaky Name"},
        )

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            name = conn.execute("SELECT name FROM lists WHERE id = ?", (self.list_id,)).fetchone()["name"]
            conn.close()

        self.assertEqual(name, "Christmas Lights Walk")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()