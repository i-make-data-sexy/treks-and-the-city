# ========================================================================
#   About This File
# ========================================================================

"""
The walk pages at /walks/<slug>/: the public view, the editor saving
straight into the walk, renaming with URL redirects, and saving a copy.

Doesn't re-cover log_picks()/quick_saves.add() themselves (searching
Google and resolving a pick into the library); test_quick_add.py and
test_quick_add_search.py already do.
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
    Viewing, editing, renaming, and copying a walk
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

    def _query(self, sql: str, args: tuple = ()) -> list:
        """
        Runs one read against the test database

        Args:
            sql (str): The query
            args (tuple): Its parameters

        Returns:
            list: The rows, as dicts
        """

        with self.app.app_context():
            conn = db.connect_standalone(self.db_path)
            rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
            conn.close()
            return rows

    def _positions(self, list_id: int) -> dict:
        """
        Reads each stop's position on a list

        Args:
            list_id (int): The list row id

        Returns:
            dict: {place_id: position}
        """

        return {r["place_id"]: r["position"] for r in self._query(
            "SELECT place_id, position FROM place_lists WHERE list_id = ?", (list_id,)
        )}

    def test_public_walk_page_needs_no_login(self) -> None:
        """
        A logged-out visitor can see the walk at its /walks/ URL

        Args:
            None

        Returns:
            None
        """

        response = self.client.get("/walks/christmas-lights-walk/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Christmas Lights Walk", response.data)

    def test_old_walk_urls_redirect_to_walks(self) -> None:
        """
        The old /lists/<slug>/walk/ and editor URLs forward to their /walks/ homes

        Args:
            None

        Returns:
            None
        """

        view = self.client.get("/lists/christmas-lights-walk/walk/")
        self.assertEqual(view.status_code, 301)
        self.assertTrue(view.location.endswith("/walks/christmas-lights-walk/"))

        self._login()
        edit = self.client.get("/lists/christmas-lights-walk/walk/edit/")
        self.assertEqual(edit.status_code, 301)
        self.assertTrue(edit.location.endswith("/walks/christmas-lights-walk/edit/"))

    def test_editor_redirects_a_logged_out_visitor(self) -> None:
        """
        The editor is behind the admin login

        Args:
            None

        Returns:
            None
        """

        response = self.client.get("/walks/christmas-lights-walk/edit/")
        self.assertEqual(response.status_code, 302)

    def test_editor_refuses_a_chat_role_session(self) -> None:
        """
        A chat-only session cannot open the editor

        Args:
            None

        Returns:
            None
        """

        self._login("chat")
        response = self.client.get("/walks/christmas-lights-walk/edit/")
        self.assertNotEqual(response.status_code, 200)

    def test_opening_the_editor_creates_no_copy(self) -> None:
        """
        Opening the editor works on the walk itself, so no new list appears

        Args:
            None

        Returns:
            None
        """

        self._login()
        before = self._query("SELECT COUNT(*) AS n FROM lists")[0]["n"]

        response = self.client.get("/walks/christmas-lights-walk/edit/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM lists")[0]["n"], before)

    def test_reorder_saves_straight_into_the_walk(self) -> None:
        """
        A new stop order lands on the walk's own positions

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/reorder/",
            json={"place_ids": [self.place_b, self.place_a]},
        )
        self.assertEqual(response.status_code, 200)

        positions = self._positions(self.list_id)
        self.assertLess(positions[self.place_b], positions[self.place_a])

    def test_remove_drops_a_stop_from_the_walk_but_keeps_the_place(self) -> None:
        """
        Removing a stop takes it off the walk without deleting the place

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/remove/",
            json={"place_id": self.place_a},
        )
        self.assertEqual(response.status_code, 200)

        self.assertNotIn(self.place_a, self._positions(self.list_id))
        self.assertEqual(len(self._query("SELECT id FROM places WHERE id = ?", (self.place_a,))), 1)

    def test_description_saves_straight_into_the_walk(self) -> None:
        """
        The intro saves onto the walk and shows on its public page

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/description/",
            data={"description": "See the windows on Fifth Avenue."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("saved=description", response.location)

        row = self._query("SELECT description FROM lists WHERE id = ?", (self.list_id,))[0]
        self.assertEqual(row["description"], "See the windows on Fifth Avenue.")
        self.assertIn(b"See the windows on Fifth Avenue.", self.client.get("/walks/christmas-lights-walk/").data)

    def test_rename_moves_the_url_and_the_old_one_forwards(self) -> None:
        """
        Renaming re-derives the slug from the new name, and every old URL forwards to it

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/rename/",
            data={"name": "Holiday Windows Walk"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/walks/holiday-windows-walk/edit/", response.location)

        row = self._query("SELECT name, slug FROM lists WHERE id = ?", (self.list_id,))[0]
        self.assertEqual(row["name"], "Holiday Windows Walk")
        self.assertEqual(row["slug"], "holiday-windows-walk")

        old_walk = self.client.get("/walks/christmas-lights-walk/")
        self.assertEqual(old_walk.status_code, 301)
        self.assertTrue(old_walk.location.endswith("/walks/holiday-windows-walk/"))

        old_list = self.client.get("/lists/christmas-lights-walk/")
        self.assertEqual(old_list.status_code, 301)
        self.assertTrue(old_list.location.endswith("/lists/holiday-windows-walk/"))

        legacy = self.client.get("/lists/christmas-lights-walk/walk/", follow_redirects=True)
        self.assertEqual(legacy.status_code, 200)
        self.assertIn(b"Holiday Windows Walk", legacy.data)

    def test_renaming_back_reclaims_the_old_url(self) -> None:
        """
        A walk renamed away and back serves its first URL directly again

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/walks/christmas-lights-walk/edit/rename/", data={"name": "Holiday Windows Walk"})
        self.client.post("/walks/holiday-windows-walk/edit/rename/", data={"name": "Christmas Lights Walk"})

        self.assertEqual(self.client.get("/walks/christmas-lights-walk/").status_code, 200)

        forward = self.client.get("/walks/holiday-windows-walk/")
        self.assertEqual(forward.status_code, 301)
        self.assertTrue(forward.location.endswith("/walks/christmas-lights-walk/"))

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
            "/walks/christmas-lights-walk/edit/rename/",
            data={"name": "Taken Name"},
            follow_redirects=True,
        )
        self.assertIn(b"You already have a list called", response.data)

        row = self._query("SELECT name, slug FROM lists WHERE id = ?", (self.list_id,))[0]
        self.assertEqual(row["name"], "Christmas Lights Walk")
        self.assertEqual(row["slug"], "christmas-lights-walk")

    def test_rename_refuses_a_chat_role_session(self) -> None:
        """
        Only an admin can rename a walk

        Args:
            None

        Returns:
            None
        """

        self._login("chat")
        self.client.post("/walks/christmas-lights-walk/edit/rename/", data={"name": "Sneaky Name"})

        row = self._query("SELECT name FROM lists WHERE id = ?", (self.list_id,))[0]
        self.assertEqual(row["name"], "Christmas Lights Walk")

    def test_copy_makes_a_separate_walk_with_the_same_stops_and_order(self) -> None:
        """
        Saving a copy gives a new walk with the same stops, order, and intro, and leaves the original alone

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/walks/christmas-lights-walk/edit/description/", data={"description": "Lights!"})
        self.client.post(
            "/walks/christmas-lights-walk/edit/reorder/",
            json={"place_ids": [self.place_b, self.place_a]},
        )

        response = self.client.post("/walks/christmas-lights-walk/edit/copy/", data={"name": "Short Lights Walk"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/walks/short-lights-walk/edit/", response.location)

        copy = self._query("SELECT id, description FROM lists WHERE name = 'Short Lights Walk'")[0]
        self.assertEqual(copy["description"], "Lights!")
        self.assertEqual(self._positions(copy["id"]), self._positions(self.list_id))

        self.client.post("/walks/short-lights-walk/edit/remove/", json={"place_id": self.place_a})
        self.assertIn(self.place_a, self._positions(self.list_id))

    def test_copy_rejects_a_name_already_in_use(self) -> None:
        """
        A copy can't take a name another list already has

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/copy/",
            data={"name": "Christmas Lights Walk"},
            follow_redirects=True,
        )
        self.assertIn(b"You already have a list called", response.data)
        self.assertEqual(len(self._query("SELECT id FROM lists")), 1)

    def test_walks_page_lists_only_walks_switched_on(self) -> None:
        """
        The Walks page shows a list only once its switch is on, with its stop count

        Args:
            None

        Returns:
            None
        """

        page = self.client.get("/walks/")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b"Christmas Lights Walk", page.data)

        self._login()
        response = self.client.post("/walks/christmas-lights-walk/edit/visibility/", data={"on": "1"})
        self.assertIn("saved=shown", response.location)

        with self.client.session_transaction() as sess:
            sess.clear()

        page = self.client.get("/walks/")
        self.assertIn(b"Christmas Lights Walk", page.data)
        self.assertIn(b"2 stops", page.data)

    def test_switch_off_takes_a_walk_off_the_walks_page(self) -> None:
        """
        Switching off removes the walk from the Walks page but its own page still loads

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/walks/christmas-lights-walk/edit/visibility/", data={"on": "1"})
        response = self.client.post("/walks/christmas-lights-walk/edit/visibility/", data={})
        self.assertIn("saved=hidden", response.location)

        self.assertNotIn(b"Christmas Lights Walk", self.client.get("/walks/").data)
        self.assertEqual(self.client.get("/walks/christmas-lights-walk/").status_code, 200)

    def test_switch_refuses_a_chat_role_session(self) -> None:
        """
        Only an admin can put a walk on the Walks page

        Args:
            None

        Returns:
            None
        """

        self._login("chat")
        self.client.post("/walks/christmas-lights-walk/edit/visibility/", data={"on": "1"})

        row = self._query("SELECT is_walk FROM lists WHERE id = ?", (self.list_id,))[0]
        self.assertEqual(row["is_walk"], 0)

    def test_a_copy_starts_on_the_walks_page(self) -> None:
        """
        Saving a copy puts the copy on the Walks page

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/walks/christmas-lights-walk/edit/copy/", data={"name": "Short Lights Walk"})

        self.assertIn(b"Short Lights Walk", self.client.get("/walks/").data)

    def test_walk_page_links_back_to_all_walks_when_on_the_walks_page(self) -> None:
        """
        A walk on the Walks page links back to it; one that isn't does not

        Args:
            None

        Returns:
            None
        """

        self.assertNotIn(b"All walks", self.client.get("/walks/christmas-lights-walk/").data)

        self._login()
        self.client.post("/walks/christmas-lights-walk/edit/visibility/", data={"on": "1"})

        self.assertIn(b"All walks", self.client.get("/walks/christmas-lights-walk/").data)

    def test_menu_has_a_walks_link_for_both_roles(self) -> None:
        """
        The hamburger menu offers Walks to an admin and to a chat-only session

        Args:
            None

        Returns:
            None
        """

        for role in ("admin", "chat"):
            self._login(role)
            page = self.client.get("/walks/")
            self.assertIn(b'<span class="manage-text">Walks</span>', page.data, role)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()