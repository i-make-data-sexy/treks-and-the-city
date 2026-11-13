# ========================================================================
#   About This File
# ========================================================================

"""
Walks at /walks/: the Walks page, each walk's public page, and the
editor saving straight into the walk, with walks kept apart from lists.

Doesn't re-cover log_picks()/quick_saves.add() themselves (searching
Google and resolving a pick into the library); test_quick_add.py and
test_quick_add_search.py already do.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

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
#   Walks
# ========================================================================

class WalkTest(unittest.TestCase):
    """
    The Walks page, a walk's page, and its editor
    """

    def setUp(self) -> None:
        """
        Boots the app against a fresh database seeded with a two-stop walk and one list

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

            self.place_a = conn.execute(
                "INSERT INTO places (name, slug, place_id, lat, lng, review_status)"
                " VALUES ('Rockefeller Center Tree', 'rockefeller-center-tree', 'gid-rock',"
                "         40.7587, -73.9787, 'accepted')"
            ).lastrowid
            self.place_b = conn.execute(
                "INSERT INTO places (name, slug, place_id, lat, lng, review_status)"
                " VALUES ('Grand Central Terminal', 'grand-central-terminal', 'gid-gct',"
                "         40.7527, -73.9772, 'accepted')"
            ).lastrowid

            self.list_id = conn.execute(
                "INSERT INTO lists (name, slug, kind) VALUES ('NYC Sights', 'nyc-sights', 'saved_list')"
            ).lastrowid
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)", (self.place_a, self.list_id)
            )

            self.walk_id = conn.execute(
                "INSERT INTO walks (name, slug) VALUES ('Christmas Lights Walk', 'christmas-lights-walk')"
            ).lastrowid
            conn.execute(
                "INSERT INTO walk_stops (walk_id, place_id, position) VALUES (?, ?, 0), (?, ?, 1)",
                (self.walk_id, self.place_a, self.walk_id, self.place_b),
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

    def _write(self, sql: str, args: tuple = ()) -> int:
        """
        Runs one write against the test database

        Args:
            sql (str): The statement
            args (tuple): Its parameters

        Returns:
            int: The new row id
        """

        with self.app.app_context():
            conn   = db.connect_standalone(self.db_path)
            row_id = conn.execute(sql, args).lastrowid
            conn.commit()
            conn.close()
            return row_id

    def _positions(self, walk_id: int) -> dict:
        """
        Reads each stop's position on a walk

        Args:
            walk_id (int): The walk row id

        Returns:
            dict: {place_id: position}
        """

        return {r["place_id"]: r["position"] for r in self._query(
            "SELECT place_id, position FROM walk_stops WHERE walk_id = ?", (walk_id,)
        )}

    def _pending_pick(self, google_id: str) -> int:
        """
        Logs a search pick the way the add-a-stop search does

        Args:
            google_id (str): The picked place's Google id

        Returns:
            int: The quick_saves row id
        """

        return self._write(
            "INSERT INTO quick_saves (maps_url, preview_json) VALUES (?, ?)",
            ("https://www.google.com/maps/search/?api=1&query=x&query_place_id=" + google_id,
             json.dumps({"place_id": google_id, "name": "Somewhere"})),
        )

    def test_walks_page_lists_every_walk_without_login(self) -> None:
        """
        The Walks page shows each walk with its stop count, no switch needed

        Args:
            None

        Returns:
            None
        """

        page = self.client.get("/walks/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Christmas Lights Walk", page.data)
        self.assertIn(b"2 stops", page.data)
        self.assertNotIn(b"Start a new walk", page.data)

    def test_walk_page_needs_no_login_and_links_back(self) -> None:
        """
        A logged-out visitor sees the walk and a link back to all walks

        Args:
            None

        Returns:
            None
        """

        page = self.client.get("/walks/christmas-lights-walk/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Christmas Lights Walk", page.data)
        self.assertIn(b"All walks", page.data)

    def test_a_walk_is_not_a_list(self) -> None:
        """
        A walk never appears among the lists, and a list has no walk page

        Args:
            None

        Returns:
            None
        """

        self._login()
        lists_page = self.client.get("/lists/")
        self.assertNotIn(b"Christmas Lights Walk", lists_page.data)
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM lists")[0]["n"], 1)

        missing = self.client.get("/walks/nyc-sights/")
        self.assertEqual(missing.status_code, 302)
        self.assertTrue(missing.location.endswith("/walks/"))

    def test_old_list_walk_urls_forward(self) -> None:
        """
        An old /lists/<slug>/walk/ URL goes to the walk with that slug, else to the list

        Args:
            None

        Returns:
            None
        """

        walk = self.client.get("/lists/christmas-lights-walk/walk/")
        self.assertEqual(walk.status_code, 301)
        self.assertTrue(walk.location.endswith("/walks/christmas-lights-walk/"))

        lst = self.client.get("/lists/nyc-sights/walk/")
        self.assertEqual(lst.status_code, 301)
        self.assertTrue(lst.location.endswith("/lists/nyc-sights/"))

    def test_editor_is_admin_only(self) -> None:
        """
        A logged-out visitor is sent to log in, and a chat session is refused

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(self.client.get("/walks/christmas-lights-walk/edit/").status_code, 302)

        self._login("chat")
        self.assertNotEqual(self.client.get("/walks/christmas-lights-walk/edit/").status_code, 200)
        self.client.post("/walks/new/", data={"name": "Sneaky Walk"})
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM walks")[0]["n"], 1)

    def test_starting_a_walk_opens_its_editor(self) -> None:
        """
        A new walk gets its own URL from its name and opens empty in the editor

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.assertIn(b"Start a new walk", self.client.get("/walks/").data)

        response = self.client.post("/walks/new/", data={"name": "Brooklyn Bridge Walk"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/walks/brooklyn-bridge-walk/edit/"))

        editor = self.client.get("/walks/brooklyn-bridge-walk/edit/")
        self.assertEqual(editor.status_code, 200)
        self.assertIn(b"NYC Sights", editor.data)

    def test_starting_a_walk_rejects_a_taken_name_and_reserves_new(self) -> None:
        """
        A second walk can't reuse a name, and one called New doesn't take /walks/new/

        Args:
            None

        Returns:
            None
        """

        self._login()
        taken = self.client.post("/walks/new/", data={"name": "christmas lights walk"}, follow_redirects=True)
        self.assertIn(b"You already have a walk called", taken.data)

        self.client.post("/walks/new/", data={"name": "New"})
        self.assertEqual(self._query("SELECT slug FROM walks WHERE name = 'New'")[0]["slug"], "new-2")

    def test_reorder_and_remove_save_straight_into_the_walk(self) -> None:
        """
        A new order lands on the walk, and a removed stop leaves the place in the library

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post(
            "/walks/christmas-lights-walk/edit/reorder/",
            json={"place_ids": [self.place_b, self.place_a]},
        )
        positions = self._positions(self.walk_id)
        self.assertLess(positions[self.place_b], positions[self.place_a])

        self.client.post("/walks/christmas-lights-walk/edit/remove/", json={"place_id": self.place_a})
        self.assertNotIn(self.place_a, self._positions(self.walk_id))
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
        self.client.post(
            "/walks/christmas-lights-walk/edit/description/",
            data={"description": "See the windows on Fifth Avenue."},
        )

        self.assertIn(b"See the windows on Fifth Avenue.", self.client.get("/walks/christmas-lights-walk/").data)
        self.assertIn(b"See the windows on Fifth Avenue.", self.client.get("/walks/").data)

    def test_rename_moves_the_url_and_the_old_one_forwards(self) -> None:
        """
        Renaming re-derives the slug from the new name, and the old URL forwards to it

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/rename/", data={"name": "Holiday Windows Walk"}
        )
        self.assertTrue(response.location.endswith("/walks/holiday-windows-walk/edit/?saved=name"))

        old = self.client.get("/walks/christmas-lights-walk/")
        self.assertEqual(old.status_code, 301)
        self.assertTrue(old.location.endswith("/walks/holiday-windows-walk/"))

        legacy = self.client.get("/lists/christmas-lights-walk/walk/", follow_redirects=True)
        self.assertIn(b"Holiday Windows Walk", legacy.data)

        self.client.post("/walks/holiday-windows-walk/edit/rename/", data={"name": "Christmas Lights Walk"})
        self.assertEqual(self.client.get("/walks/christmas-lights-walk/").status_code, 200)

    def test_rename_rejects_a_taken_name_and_shows_why(self) -> None:
        """
        A clashing name leaves the walk alone and puts the reason on the editor

        Args:
            None

        Returns:
            None
        """

        self._write("INSERT INTO walks (name, slug) VALUES ('Taken Walk', 'taken-walk')")

        self._login()
        response = self.client.post(
            "/walks/christmas-lights-walk/edit/rename/", data={"name": "Taken Walk"}, follow_redirects=True
        )
        self.assertIn(b"You already have a walk called", response.data)
        self.assertEqual(
            self._query("SELECT name FROM walks WHERE id = ?", (self.walk_id,))[0]["name"],
            "Christmas Lights Walk",
        )

    def test_copy_makes_a_separate_walk_with_the_same_stops_and_order(self) -> None:
        """
        A copy gets the same stops, order, and intro, and editing it leaves the original alone

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/walks/christmas-lights-walk/edit/description/", data={"description": "Lights!"})

        response = self.client.post("/walks/christmas-lights-walk/edit/copy/", data={"name": "Short Lights Walk"})
        self.assertTrue(response.location.endswith("/walks/short-lights-walk/edit/?saved=copy"))

        copy = self._query("SELECT id, description FROM walks WHERE name = 'Short Lights Walk'")[0]
        self.assertEqual(copy["description"], "Lights!")
        self.assertEqual(self._positions(copy["id"]), self._positions(self.walk_id))

        self.client.post("/walks/short-lights-walk/edit/remove/", json={"place_id": self.place_a})
        self.assertIn(self.place_a, self._positions(self.walk_id))

    def test_delete_removes_the_walk_but_keeps_its_places(self) -> None:
        """
        Deleting a walk takes it off the Walks page and leaves its places in the library

        Args:
            None

        Returns:
            None
        """

        self._login()
        response = self.client.post("/walks/christmas-lights-walk/edit/delete/")
        self.assertTrue(response.location.endswith("/walks/"))

        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM walks")[0]["n"], 0)
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM walk_stops")[0]["n"], 0)
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM places")[0]["n"], 2)

    def test_a_place_already_in_the_library_joins_without_touching_lists(self) -> None:
        """
        Adding a stop the library already has puts it on the walk and changes no list

        Args:
            None

        Returns:
            None
        """

        self._write("DELETE FROM walk_stops WHERE place_id = ?", (self.place_b,))
        save_id = self._pending_pick("gid-gct")

        self._login()
        response = self.client.post("/walks/christmas-lights-walk/edit/commit/", json={"save_id": save_id})
        self.assertEqual(response.status_code, 200)

        self.assertEqual(self._positions(self.walk_id)[self.place_b], 1)
        self.assertEqual(self._query("SELECT COUNT(*) AS n FROM place_lists")[0]["n"], 1)

    def test_a_new_place_needs_a_list_to_live_in(self) -> None:
        """
        A place new to the library is refused without a list, and filed under the chosen one

        Args:
            None

        Returns:
            None
        """

        save_id = self._pending_pick("gid-brand-new")

        self._login()
        refused = self.client.post("/walks/christmas-lights-walk/edit/commit/", json={"save_id": save_id})
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Choose a list", refused.get_json()["error"])

        new_place = self._write(
            "INSERT INTO places (name, slug, review_status) VALUES ('Bryant Park', 'bryant-park', 'accepted')"
        )
        with mock.patch("services.quick_saves.add", return_value={"status": "ok", "place_id": new_place}) as add:
            added = self.client.post(
                "/walks/christmas-lights-walk/edit/commit/",
                json={"save_id": save_id, "list_id": str(self.list_id)},
            )

        self.assertEqual(added.status_code, 200)
        self.assertEqual(add.call_args.args[2], [self.list_id])
        self.assertEqual(self._positions(self.walk_id)[new_place], 2)

    def test_renaming_a_list_moves_its_url(self) -> None:
        """
        A renamed list's old URL forwards to its new one

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/lists/nyc-sights/edit/", data={"name": "NYC Landmarks"})

        old = self.client.get("/lists/nyc-sights/")
        self.assertEqual(old.status_code, 301)
        self.assertTrue(old.location.endswith("/lists/nyc-landmarks/"))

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