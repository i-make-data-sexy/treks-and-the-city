"""
Regression guard for the "remove a listing" flow.

2026-08-31: removing a place used to only soft-exclude it (excluded=1
on the same row, reversible from the map's "Review removed" pane).
Annie asked for a deliberate remove/delete click to delete the row for
good instead -- the tagging screen's "Remove listing" button, a
listing/detail card's trash icon, and both the single and bulk
"Remove" actions on the /closures/ screen -- while the map's bulk
"Exclude all shown" / polygon-select tool stays reversible, since it's
a working-selection tool rather than a "remove this listing" action.

The map's (and No Pin's) own single-card trash icon was first built as
a client-side fetch against its own JSON endpoint, but that let a
"successful" removal (the card visibly disappearing) not actually
persist -- Annie caught it reappearing on a refresh. It's a real
<form> now, submitting to the same tagging.exclude_place route as the
listing/detail cards, so it goes through the exact POST + redirect
that /closures/ already proved reliable. This pins the whole split
down so a future change can't quietly blur it back together.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import db


class TestingConfig(Config):
    """
    Config for an isolated, throwaway database per test run.

    A fresh temp file rather than the real data/places.db -- this suite
    must never touch the app's actual library.
    """

    TESTING = True
    DATABASE_PATH = None  # set per-test, before create_app() runs


def _seed_place(conn, name, list_id, excluded=False, business_status=None):
    """
    Inserts one place attached to a list.

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): Place name
        list_id (int): The list row to attach it to
        excluded (bool): Whether to seed it already soft-excluded, for
            the legacy-restore case
        business_status (str): OPERATIONAL/CLOSED_TEMPORARILY/
            CLOSED_PERMANENTLY, for the closures-screen cases

    Returns:
        int: The new place's id
    """
    slug = name.lower().replace(" ", "-")
    cur = conn.execute(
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


class PermanentRemoveTest(unittest.TestCase):
    """
    Asserts which "remove" surfaces delete the row outright, and which
    one deliberately still doesn't.
    """

    def setUp(self):
        # A fresh temp file per test -- create_app() runs the schema
        # and default seeding against it on boot, same as a real clone.
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)  # let sqlite create it fresh
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        # Every route this suite exercises now sits behind the one
        # account (see services/auth.py). Setting the session key
        # directly is the standard Flask-testing shortcut for "already
        # logged in" -- it skips the login form entirely, which keeps
        # this suite decoupled from the actual credentials.
        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

        with self.app.app_context():
            conn = db.connect_standalone(path)
            cur = conn.execute(
                "INSERT INTO lists (name, kind) VALUES ('Test List', 'saved_list')"
            )
            self.list_id = cur.lastrowid
            conn.commit()
            conn.close()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _seed(self, name, **kwargs):
        conn = db.connect_standalone(self.db_path)
        place_id = _seed_place(conn, name, self.list_id, **kwargs)
        conn.close()
        return place_id

    def _place_row(self, place_id):
        conn = db.connect_standalone(self.db_path)
        row = conn.execute(
            "SELECT * FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        conn.close()
        return row

    def _place_exists(self, place_id):
        return self._place_row(place_id) is not None

    # -- tagging.exclude_place, the route the tagging screen, the
    #    listing cards, and the standalone detail page all share --

    def test_exclude_place_deletes_the_row(self):
        place_id = self._seed("Gone For Good")

        resp = self.client.post(
            f"/places/{place_id}/exclude/", data={"excluded": "1"}
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(place_id))

    def test_exclude_place_restore_only_unexcludes_a_legacy_row(self):
        # Only reachable for a place some earlier action (e.g. the
        # bulk tool below) left soft-excluded -- restoring it must
        # still just flip the flag back, not resurrect a deleted row.
        place_id = self._seed("Old Style Removed", excluded=True)

        resp = self.client.post(
            f"/places/{place_id}/exclude/", data={"excluded": "0"}
        )

        self.assertEqual(resp.status_code, 302)
        row = self._place_row(place_id)
        self.assertIsNotNone(row)
        self.assertEqual(row["excluded"], 0)

    # -- /closures/remove/, both the single "Remove this one" and the
    #    bulk "Remove all N" by scope --

    def test_closures_remove_one_deletes_the_row(self):
        place_id = self._seed(
            "Shuttered Diner", business_status="CLOSED_PERMANENTLY"
        )

        resp = self.client.post(
            "/closures/remove/", data={"place_id": str(place_id)}
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(place_id))

    def test_closures_remove_all_deletes_every_row_in_scope(self):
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

    def test_exclude_place_redirects_to_the_next_param_when_given(self):
        # The map/No Pin trash icon (and the listing/detail cards)
        # submit their own current URL as "next" so a remove lands you
        # back where you were, not on the tagging screen's "next
        # untagged place" flow that's only meant for that one caller.
        place_id = self._seed("Sent Back To The Map")

        resp = self.client.post(
            f"/places/{place_id}/exclude/",
            data={"excluded": "1", "next": "/?list=nyc-restaurants"},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/?list=nyc-restaurants")
        self.assertFalse(self._place_exists(place_id))

    # -- /api/places/exclude/, the map's bulk "Exclude all shown" /
    #    polygon-select tool, deliberately left alone --

    def test_bulk_exclude_endpoint_stays_reversible(self):
        place_id = self._seed("Still Reversible")

        resp = self.client.post(
            "/api/places/exclude/", json={"ids": [place_id], "excluded": True}
        )

        self.assertEqual(resp.status_code, 200)
        row = self._place_row(place_id)
        self.assertIsNotNone(row)
        self.assertEqual(row["excluded"], 1)

    # -- tagging.remove_selected, the No Pin screen's "Select all" +
    #    "Remove selected" bulk action, added 2026-09-04 --

    def test_remove_selected_deletes_every_checked_row(self):
        first = self._seed("Bulk Remove One")
        second = self._seed("Bulk Remove Two")

        resp = self.client.post(
            "/places/remove-selected/",
            data={"place_id": [str(first), str(second)]},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(first))
        self.assertFalse(self._place_exists(second))

    def test_remove_selected_leaves_unchecked_rows_alone(self):
        # Only what was actually ticked goes -- a bulk action that
        # quietly took the whole page with it would be worse than the
        # bug it replaced.
        checked = self._seed("Checked For Removal")
        untouched = self._seed("Never Selected")

        self.client.post(
            "/places/remove-selected/", data={"place_id": [str(checked)]}
        )

        self.assertFalse(self._place_exists(checked))
        self.assertTrue(self._place_exists(untouched))

    def test_remove_selected_with_nothing_checked_is_a_noop(self):
        place_id = self._seed("Nothing Ticked")

        resp = self.client.post("/places/remove-selected/", data={})

        self.assertEqual(resp.status_code, 302)
        self.assertTrue(self._place_exists(place_id))

    def test_remove_selected_ignores_garbage_ids_but_still_deletes_the_valid_ones(self):
        # A malformed value in the list (a spoofed field, a stray
        # non-numeric string) must not 500 the whole request or block
        # the real ids alongside it.
        place_id = self._seed("Valid Alongside Garbage")

        resp = self.client.post(
            "/places/remove-selected/",
            data={"place_id": ["not-a-number", str(place_id), ""]},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self._place_exists(place_id))

    def test_remove_selected_redirects_to_the_next_param_with_a_count(self):
        place_id = self._seed("Bulk Removed From No Pin")

        resp = self.client.post(
            "/places/remove-selected/",
            data={"place_id": [str(place_id)], "next": "/admin/no-pin/"},
        )

        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/admin/no-pin/?removed=1")

    def test_remove_selected_requires_login(self):
        # Every route on this blueprint is gated in before_request except
        # a small public allowlist -- confirm this one wasn't (accidentally
        # or otherwise) added to it.
        place_id = self._seed("Should Stay Protected")

        anonymous = self.app.test_client()
        resp = anonymous.post(
            "/places/remove-selected/", data={"place_id": [str(place_id)]}
        )

        self.assertNotEqual(resp.status_code, 200)
        self.assertTrue(self._place_exists(place_id))


if __name__ == "__main__":
    unittest.main()
