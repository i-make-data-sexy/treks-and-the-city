# ========================================================================
#   About This File
# ========================================================================

"""
Guards against regressions in the "remove a listing" flow.

A deliberate remove/delete click deletes the row for good: the
tagging screen's "Remove listing" button, a listing/detail card's
trash icon, and both the single and bulk "Remove" actions on the
/closures/ screen. The map's bulk "Exclude all shown" / polygon-select
tool stays reversible (excluded=1 on the row, restorable from the
map's "Review removed" pane), since it's a working-selection tool
rather than a "remove this listing" action.

The map's (and No Pin's) own single-card trash icon is a real
<form>, submitting to the same tagging.exclude_place route as the
listing/detail cards, so it goes through the exact POST + redirect
that /closures/ already relies on. This pins the whole split down so
a future change can't quietly blur it back together.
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
from services        import db



# ========================================================================
#   Test Config
# ========================================================================

class TestingConfig(Config):
    """
    Provides config for an isolated, throwaway database per test run.
    """

    TESTING       = True
    DATABASE_PATH = None    # Set per-test, before create_app() runs

    WTF_CSRF_ENABLED = False



# ========================================================================
#   Fixtures
# ========================================================================

def _seed_place(
    conn:            sqlite3.Connection,
    name:            str,
    list_id:         int,
    excluded:        bool       = False,
    business_status: str | None = None,
) -> int:
    """
    Inserts one place attached to a list

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): Place name
        list_id (int): The list row to attach it to
        excluded (bool): Whether to seed it already soft-excluded, for the legacy-restore case
        business_status (str | None): OPERATIONAL, CLOSED_TEMPORARILY, or CLOSED_PERMANENTLY, for the closures-screen cases

    Returns:
        int: The new place's id
    """

    slug = name.lower().replace(" ", "-")
    cur  = conn.execute(
        """
        INSERT INTO places (name, slug, excluded, business_status, review_status)
        VALUES (?, ?, ?, ?, 'accepted')
        """,
        (name, slug, int(excluded), business_status),
    )
    place_id = cur.lastrowid
    conn.execute(
        "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
        (place_id, list_id),
    )
    conn.commit()
    return place_id



# ========================================================================
#   Permanent Remove
# ========================================================================

class PermanentRemoveTest(unittest.TestCase):
    """
    Which remove actions delete the row outright and which do not
    """

    def setUp(self) -> None:
        """
        Builds a fresh temp database and logged-in test client, then seeds one list for the tests to attach places to

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # Let sqlite create it fresh
        self.db_path = path

        config      = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur  = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            )
            self.list_id = cur.lastrowid
            conn.commit()
            conn.close()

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

    def _seed(self, name: str, **kwargs: object) -> int:
        """
        Seeds one place on the test list using its own connection

        Args:
            name (str): Place name
            **kwargs (dict): Extra options passed through to _seed_place, such as excluded or business_status

        Returns:
            int: The new place's id
        """

        conn     = db.connect_standalone(self.db_path)
        place_id = _seed_place(conn, name, self.list_id, **kwargs)
        conn.close()
        return place_id

    def _place_row(self, place_id: int) -> sqlite3.Row | None:
        """
        Fetches a place row straight from the test database

        Args:
            place_id (int): The place to look up

        Returns:
            sqlite3.Row | None: The matching row, or None when it does not exist
        """

        conn = db.connect_standalone(self.db_path)
        row  = conn.execute(
            "SELECT * FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        conn.close()
        return row

    def _place_exists(self, place_id: int) -> bool:
        """
        Checks whether a place row is still in the test database

        Args:
            place_id (int): The place to look up

        Returns:
            bool: True when the row exists
        """

        return self._place_row(place_id) is not None

    def test_exclude_place_deletes_the_row(self) -> None:
        """
        Confirms removing a place through the exclude route deletes its row outright

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Gone For Good")

        resp = self.client.post(
            f"/places/{place_id}/exclude/", data={"excluded": "1"}
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(place_id))

    def test_exclude_place_restore_only_unexcludes_a_legacy_row(self) -> None:
        """
        Confirms restoring a legacy soft-excluded place only clears its excluded flag

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Old Style Removed", excluded=True)

        resp = self.client.post(
            f"/places/{place_id}/exclude/", data={"excluded": "0"}
        )

        self.assertEqual(resp.status_code, 302)
        row = self._place_row(place_id)
        self.assertIsNotNone(row)
        self.assertEqual(row["excluded"], 0)

    def test_closures_remove_one_deletes_the_row(self) -> None:
        """
        Confirms removing one place from the closures screen deletes its row

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed(
            "Shuttered Diner", business_status="CLOSED_PERMANENTLY"
        )

        resp = self.client.post(
            "/closures/remove/", data={"place_id": str(place_id)}
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(place_id))

    def test_closures_remove_all_deletes_every_row_in_scope(self) -> None:
        """
        Confirms the closures remove-all action deletes every place in the chosen scope and leaves the others

        Args:
            None

        Returns:
            None
        """

        permanent_id = self._seed(
            "Gone Permanently", business_status="CLOSED_PERMANENTLY"
        )
        temporary_id = self._seed(
            "Shut For Now", business_status="CLOSED_TEMPORARILY"
        )

        resp = self.client.post("/closures/remove/", data={"scope": "permanent"})

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(permanent_id))
        self.assertTrue(self._place_exists(temporary_id))

    def test_exclude_place_redirects_to_the_next_param_when_given(self) -> None:
        """
        Confirms removing a place redirects to the submitted next URL and deletes the row

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Sent Back To The Map")

        resp = self.client.post(
            f"/places/{place_id}/exclude/",
            data={"excluded": "1", "next": "/?list=nyc-restaurants"},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/?list=nyc-restaurants")
        self.assertFalse(self._place_exists(place_id))

    def test_bulk_exclude_endpoint_stays_reversible(self) -> None:
        """
        Confirms the bulk exclude API only flags places as excluded and keeps their rows

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Still Reversible")

        resp = self.client.post(
            "/api/places/exclude/", json={"ids": [place_id], "excluded": True}
        )

        self.assertEqual(resp.status_code, 200)
        row = self._place_row(place_id)
        self.assertIsNotNone(row)
        self.assertEqual(row["excluded"], 1)

    def test_remove_selected_deletes_every_checked_row(self) -> None:
        """
        Confirms remove-selected deletes every place that was checked

        Args:
            None

        Returns:
            None
        """

        first  = self._seed("Bulk Remove One")
        second = self._seed("Bulk Remove Two")

        resp = self.client.post(
            "/places/remove-selected/",
            data={"place_id": [str(first), str(second)]},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(first))
        self.assertFalse(self._place_exists(second))

    def test_remove_selected_leaves_unchecked_rows_alone(self) -> None:
        """
        Confirms remove-selected leaves places that were not checked in place

        Args:
            None

        Returns:
            None
        """

        checked   = self._seed("Checked For Removal")
        untouched = self._seed("Never Selected")

        self.client.post(
            "/places/remove-selected/", data={"place_id": [str(checked)]}
        )

        self.assertFalse(self._place_exists(checked))
        self.assertTrue(self._place_exists(untouched))

    def test_remove_selected_with_nothing_checked_is_a_noop(self) -> None:
        """
        Confirms remove-selected with no checked places redirects and deletes nothing

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Nothing Ticked")

        resp = self.client.post("/places/remove-selected/", data={})

        self.assertEqual(resp.status_code, 302)
        self.assertTrue(self._place_exists(place_id))

    def test_remove_selected_ignores_garbage_ids_but_still_deletes_the_valid_ones(self) -> None:
        """
        Confirms malformed ids in a remove-selected request are skipped while valid ids are still deleted

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Valid Alongside Garbage")

        resp = self.client.post(
            "/places/remove-selected/",
            data={"place_id": ["not-a-number", str(place_id), ""]},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(place_id))

    def test_remove_selected_redirects_to_the_next_param_with_a_count(self) -> None:
        """
        Confirms remove-selected redirects to the next URL with a removed count appended

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Bulk Removed From No Pin")

        resp = self.client.post(
            "/places/remove-selected/",
            data={"place_id": [str(place_id)], "next": "/admin/no-pin/"},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/admin/no-pin/?removed=1")

    def test_remove_selected_requires_login(self) -> None:
        """
        Confirms an anonymous client cannot use remove-selected and the place stays in the database

        Args:
            None

        Returns:
            None
        """

        place_id = self._seed("Should Stay Protected")

        anonymous = self.app.test_client()
        resp      = anonymous.post(
            "/places/remove-selected/", data={"place_id": [str(place_id)]}
        )

        self.assertNotEqual(resp.status_code, 200)
        self.assertTrue(self._place_exists(place_id))



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()