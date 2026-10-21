"""
Covers Quick Add, which logs a pasted Google Maps link and then resolves
and files it later, distinct from capture()'s immediate share-sheet
write. Follows tests/test_auth.py's pattern.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from config import Config
from services import quick_saves
from services.db import get_db
from services.suggest import suggest_from_text
from services import importers, tags as tags_module
from services.tags import group_tag_list


class TestingConfig(Config):
    TESTING = True
    DATABASE_PATH = None

    WTF_CSRF_ENABLED = False

    # Empty on purpose. Config reads this from the environment, so a real
    # key in the developer's own .env would otherwise reach the add flow
    # and make live Google Places calls (and spend real quota) on every
    # test run. Blank makes enrich_added_place() stop after its free
    # step; the tests that exercise the paid step stub the resolver.
    GOOGLE_MAPS_API_KEY = ""


class QuickAddTestBase(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temporary database file and a test client for each test

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config = type("TestConfigInstance", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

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

    def _login(self, role="admin") -> None:
        """
        Puts a role into the test client's session so requests count as logged in

        Args:
            role (str): The role to store in the session

        Returns:
            None
        """
        with self.client.session_transaction() as sess:
            sess["role"] = role


class QuickAddAuthTest(QuickAddTestBase):

    def test_page_redirects_when_logged_out(self) -> None:
        """
        Redirects the Quick Add page to the login screen when logged out

        Args:
            None

        Returns:
            None
        """
        resp = self.client.get("/manage/quick-add/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_page_loads_once_logged_in(self) -> None:
        """
        Loads the Quick Add page once logged in

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.get("/manage/quick-add/")
        self.assertEqual(resp.status_code, 200)

    def test_nav_shows_add_a_listing_link_once_logged_in(self) -> None:
        """
        Shows the Add a listing link in the nav once logged in

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Add a listing", html)


class LogSaveTest(QuickAddTestBase):

    def test_posting_the_capture_form_logs_a_pending_save(self) -> None:
        """
        Logs a pending save with the URL name, list hint, and note when the capture form is posted

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post("/manage/quick-add/", data={
            "maps_url": "https://www.google.com/maps/place/Blue+Bottle+Coffee/",
            "list_hint": "Coffee",
            "note": "try the cortado",
        })
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            rows = quick_saves.pending_saves(get_db())
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["resolved_name"], "Blue Bottle Coffee")
            self.assertEqual(rows[0]["list_hint"], "Coffee")
            self.assertEqual(rows[0]["note"], "try the cortado")
            self.assertEqual(rows[0]["status"], "pending")

    def test_blank_url_logs_nothing(self) -> None:
        """
        Logs nothing when the posted Maps URL is blank

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.post("/manage/quick-add/", data={"maps_url": "  "})

        with self.app.app_context():
            self.assertEqual(quick_saves.pending_count(get_db()), 0)

    def test_pending_count_feeds_the_nav_badge(self) -> None:
        """
        Feeds the pending save count into the nav badge

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(get_db(), "https://maps.google.com/?q=Some+Place")

        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("nav-badge", html)


class AddAndDiscardTest(QuickAddTestBase):

    def setUp(self) -> None:
        """
        Logs one pending save with a list hint before each test

        Args:
            None

        Returns:
            None
        """
        super().setUp()
        with self.app.app_context():
            self.save_id = quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/place/Test+Place/@40.73,-73.99,17z"
                "/data=!3m1!4b1!4m6!3m5!1s0x0:0x123!8m2!3d40.73!4d-73.99",
                list_hint="Weekend Plans",
            )

    def test_adding_creates_a_place_and_links_the_new_list(self) -> None:
        """
        Creates the place, links it to the new list, and marks the save as added when a save is added

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post(
            f"/manage/quick-add/{self.save_id}/add/",
            data={"list_name": "Weekend Plans", "note": ""},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn("add_error", resp.headers.get("Location", ""))

        with self.app.app_context():
            conn = get_db()
            place = conn.execute(
                "SELECT * FROM places WHERE name = 'Test Place'"
            ).fetchone()
            self.assertIsNotNone(place)
            self.assertAlmostEqual(place["lat"], 40.73, places=2)

            linked = conn.execute(
                "SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
                " WHERE pl.place_id = ? AND l.name = 'Weekend Plans'",
                (place["id"],),
            ).fetchone()
            self.assertIsNotNone(linked)

            row = conn.execute(
                "SELECT status, added_place_id FROM quick_saves WHERE id = ?",
                (self.save_id,),
            ).fetchone()
            self.assertEqual(row["status"], "added")
            self.assertEqual(row["added_place_id"], place["id"])

    def test_added_save_drops_out_of_pending(self) -> None:
        """
        Drops a save out of the pending count once it is added

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.post(
            f"/manage/quick-add/{self.save_id}/add/",
            data={"list_name": "Weekend Plans"},
        )

        with self.app.app_context():
            self.assertEqual(quick_saves.pending_count(get_db()), 0)

    def test_add_with_no_list_chosen_is_an_error_not_a_write(self) -> None:
        """
        Redirects with an error and writes nothing when a save is added without a list

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post(f"/manage/quick-add/{self.save_id}/add/", data={})
        self.assertEqual(resp.status_code, 302)
        self.assertIn("add_error", resp.headers["Location"])

        with self.app.app_context():
            self.assertEqual(quick_saves.pending_count(get_db()), 1)

    def test_adding_a_name_only_link_still_creates_the_place(self) -> None:
        """
        Creates the place from just its name when the link carries no id, cid, or coordinate

        A link trimmed down to /maps/place/Some+Name/ with no @lat,lng
        and no data= blob -- the shape a mobile share sheet or a pasted
        chat message often leaves -- used to be turned away here with
        "Could not find a place, a coordinate, or an id in that link"
        even though the name was right there in the URL's own text.

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            name_only_save_id = quick_saves.log_save(
                get_db(), "https://www.google.com/maps/place/Name+Only+Diner/",
            )

        resp = self.client.post(
            f"/manage/quick-add/{name_only_save_id}/add/",
            data={"list_name": "Weekend Plans", "note": ""},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn("add_error", resp.headers.get("Location", ""))

        with self.app.app_context():
            conn = get_db()
            place = conn.execute(
                "SELECT * FROM places WHERE name = 'Name Only Diner'"
            ).fetchone()
            self.assertIsNotNone(place)
            self.assertIsNone(place["lat"])

            row = conn.execute(
                "SELECT status, added_place_id FROM quick_saves WHERE id = ?",
                (name_only_save_id,),
            ).fetchone()
            self.assertEqual(row["status"], "added")
            self.assertEqual(row["added_place_id"], place["id"])

    def test_discard_removes_the_pending_row_without_creating_a_place(self) -> None:
        """
        Removes the pending row without creating a place when a save is discarded

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post(f"/manage/quick-add/{self.save_id}/discard/")
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            conn = get_db()
            self.assertEqual(quick_saves.pending_count(conn), 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM places").fetchone()[0], 0
            )

    def test_add_and_discard_require_login(self) -> None:
        """
        Redirects both the add and discard actions to the login screen when logged out

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post(f"/manage/quick-add/{self.save_id}/add/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

        resp = self.client.post(f"/manage/quick-add/{self.save_id}/discard/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])


class SuggestedTagsTest(QuickAddTestBase):

    def test_suggest_from_text_reads_name_note_and_list_hint(self) -> None:
        """
        Suggests tags from the place name, note, and list hint together

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            suggestions = suggest_from_text(
                get_db(), name="Blue Bottle Coffee",
                note="try the cortado", list_hint="Coffee Spots",
            )
        slugs = {s["slug"] for s in suggestions}
        self.assertIn("caffeine", slugs)

    def test_suggest_from_text_with_nothing_to_go_on_suggests_nothing(self) -> None:
        """
        Suggests no tags when no text is given

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            suggestions = suggest_from_text(get_db())
        self.assertEqual(suggestions, [])

    def test_group_tag_list_buckets_by_taxonomy_group_and_drops_empty_groups(self) -> None:
        """
        Buckets suggested tags by taxonomy group and leaves out groups with no tags

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            suggestions = suggest_from_text(conn, name="Blue Bottle Coffee Bar")
            groups = group_tag_list(conn, suggestions)

        # Real place names collide with more than one keyword all the
        # time (see the "coffee" + "bar" test above), so this fixture
        # deliberately spans two groups to prove grouping, not just
        # single-group passthrough
        group_slugs = {g["slug"] for g in groups}
        self.assertTrue(group_slugs)
        for group in groups:
            self.assertTrue(group["tags"], f"group {group['slug']} rendered with nothing in it")
            for tag in group["tags"]:
                # The suggestion's own data (reason) rides along, merged
                # onto the vocabulary's tag dict (name, slug, color)
                self.assertIn("reason", tag)

    def test_group_tag_list_with_no_tags_returns_no_groups(self) -> None:
        """
        Returns no groups when the tag list is empty

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            self.assertEqual(group_tag_list(get_db(), []), [])

    def test_a_waiting_row_shows_suggested_tag_chips_guessed_from_its_text(self) -> None:
        """
        Shows unchecked, grouped, guess-marked tag chips on a waiting row based on its text

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(), "https://www.google.com/maps/place/Blue+Bottle+Coffee/",
                list_hint="Coffee Spots",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        # "coffee" in the list hint is enough on its own to guess caffeine,
        # even with no note and before the place is resolved at all
        self.assertIn('value="caffeine"', html)
        # Grouped and colored the same way the tagging screen's own
        # shelves are (tag_place.html), so caffeine sits in the "what you
        # do" group, styled c-green
        self.assertIn('class="tag-shelf c-green"', html)
        # The guessed one is marked as a guess, so it stands out from the
        # rest of the vocabulary rendered alongside it
        self.assertIn('class="tag-chip is-checkbox is-suggested"', html)
        self.assertIn('value="caffeine" data-suggested', html)
        # Unchecked, since a guess never applies itself
        self.assertNotIn('value="caffeine" checked', html)

    def test_a_waiting_row_hides_suggested_tags_for_the_chat_role(self) -> None:
        """
        Hides suggested tag chips on a waiting row for the chat role

        Args:
            None

        Returns:
            None
        """
        self._login(role="chat")
        with self.app.app_context():
            quick_saves.log_save(
                get_db(), "https://www.google.com/maps/place/Blue+Bottle+Coffee/",
                list_hint="Coffee Spots",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertNotIn('value="caffeine"', html)
        self.assertNotIn("tag-shelf", html)
        self.assertNotIn("tag-chip", html)

    def test_checking_a_suggested_tag_applies_it_once_the_place_is_added(self) -> None:
        """
        Applies a checked suggested tag once the place is added

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            save_id = quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/place/Blue+Bottle+Coffee/@40.73,-73.99,17z",
            )

        resp = self.client.post(f"/manage/quick-add/{save_id}/add/", data={
            "list_name": "Coffee Spots", "tags": ["caffeine"],
        })
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            applied = {
                row["slug"] for row in get_db().execute(
                    "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                    " JOIN places p ON p.id = pt.place_id WHERE p.name = 'Blue Bottle Coffee'"
                )
            }
            self.assertIn("caffeine", applied)

    def test_an_unchecked_suggestion_is_never_applied(self) -> None:
        """
        Applies no tags when the suggestions are left unchecked

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            save_id = quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/place/Blue+Bottle+Coffee/@40.73,-73.99,17z",
            )

        self.client.post(f"/manage/quick-add/{save_id}/add/", data={"list_name": "Coffee Spots"})

        with self.app.app_context():
            count = get_db().execute(
                "SELECT COUNT(*) FROM place_tags pt JOIN places p ON p.id = pt.place_id"
                " WHERE p.name = 'Blue Bottle Coffee'"
            ).fetchone()[0]
            self.assertEqual(count, 0)

    def test_a_resave_row_shows_suggested_tags_from_the_real_place_row(self) -> None:
        """
        Shows suggested tags on a resave row from the real place and applies a checked one through the apply-tags route

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, note) "
                "VALUES ('The Coffee Bar', 'the-coffee-bar', 'gplace-9', '')"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'the-coffee-bar'"
            ).fetchone()["id"]
            conn.commit()
            save_id = quick_saves.log_already_added(
                conn, "https://www.google.com/maps/search/?api=1&query=The+Coffee+Bar",
                place_id, "The Coffee Bar",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn('value="caffeine"', html)
        self.assertIn(f"/manage/quick-add/{save_id}/apply-tags/", html)

        resp = self.client.post(f"/manage/quick-add/{save_id}/apply-tags/", data={"tags": ["caffeine"]})
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            applied = {
                row["slug"] for row in get_db().execute(
                    "SELECT t.slug FROM place_tags pt JOIN tags t ON t.id = pt.tag_id"
                    " WHERE pt.place_id = ?", (place_id,)
                )
            }
            self.assertIn("caffeine", applied)

    def test_a_resave_row_hides_suggested_tags_and_the_apply_form_for_the_chat_role(self) -> None:
        """
        Hides suggested tags and the apply-tags form on a resave row for the chat role

        Args:
            None

        Returns:
            None
        """
        self._login(role="chat")
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, note) "
                "VALUES ('The Coffee Bar', 'the-coffee-bar', 'gplace-9', '')"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'the-coffee-bar'"
            ).fetchone()["id"]
            conn.commit()
            save_id = quick_saves.log_already_added(
                conn, "https://www.google.com/maps/search/?api=1&query=The+Coffee+Bar",
                place_id, "The Coffee Bar",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertNotIn('value="caffeine"', html)
        self.assertNotIn(f"/manage/quick-add/{save_id}/apply-tags/", html)

    def test_apply_tags_requires_login(self) -> None:
        """
        Redirects the apply-tags route to the login screen when logged out

        Args:
            None

        Returns:
            None
        """
        resp = self.client.post("/manage/quick-add/1/apply-tags/", data={"tags": ["caffeine"]})
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_apply_all_button_shows_once_more_than_one_tag_is_suggested(self) -> None:
        """
        Shows the apply-all button once more than one tag is suggested

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            # "coffee shop" reads as both caffeine and, via the combo-venue
            # exception, a real shop, so two suggestions come from one save
            quick_saves.log_save(
                get_db(), "https://www.google.com/maps/place/The+Coffee+Bookshop/",
                list_hint="Coffee Spots",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertGreaterEqual(html.count('value="caffeine"') + html.count('value="shop"'), 2)
        self.assertIn("data-check-all-tags", html)

    def test_apply_all_button_is_absent_with_only_one_suggestion(self) -> None:
        """
        Leaves out the apply-all button when only one tag is suggested

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            # A name with no keyword collisions at all, so
            # outdoor_seating (not yet applied, because this bypasses the
            # chat-add flow that would have applied it automatically)
            # is the one and only suggestion
            conn.execute(
                "INSERT INTO places (name, slug, place_id, note, outdoor_seating) "
                "VALUES ('Zzqx Newplace', 'zzqx-newplace', 'gplace-solo', '', 1)"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'zzqx-newplace'"
            ).fetchone()["id"]
            conn.commit()
            quick_saves.log_already_added(
                conn, "https://www.google.com/maps/search/?api=1&query=Zzqx+Newplace",
                place_id, "Zzqx Newplace",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn('value="outdoor-seating"', html)
        self.assertNotIn("data-check-all-tags", html)

    def test_apply_all_checks_every_box_in_its_own_form_only(self) -> None:
        """
        Places the apply-all button and the tag checkboxes inside the same form so the client-side scoping works

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(), "https://www.google.com/maps/place/The+Coffee+Bookshop/",
                list_hint="Coffee Spots",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        form_start = html.index("quick-save-add-form")
        button_pos = html.index("data-check-all-tags")
        form_end = html.index("</form>", form_start)
        self.assertTrue(form_start < button_pos < form_end)


class AlreadyAddedReminderTest(QuickAddTestBase):

    def test_a_reminder_row_shows_in_the_resave_section_not_waiting(self) -> None:
        """
        Shows an already-added reminder in the resave section instead of the waiting section

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, note) "
                "VALUES ('Zip Line Park', 'zip-line-park', 'gplace-1', '')"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'zip-line-park'"
            ).fetchone()["id"]
            conn.commit()
            quick_saves.log_already_added(
                conn, "https://www.google.com/maps/search/?api=1&query=Zip+Line+Park"
                      "&query_place_id=gplace-1",
                place_id, "Zip Line Park", list_hint="Adrenaline",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("Still needs saving on Google Maps", html)
        self.assertIn("Zip Line Park", html)
        self.assertIn("Mark saved on Maps", html)
        # Not in the Waiting/add-flow section, because it has nothing to add
        # and is already in the app
        self.assertNotIn('name="list_name"', html.split("Still needs saving")[0])

    def test_discard_dismisses_a_reminder_row_the_same_as_a_plain_pending_one(self) -> None:
        """
        Dismisses a reminder row on discard without touching the place itself

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, note) "
                "VALUES ('Loop Park', 'loop-park', 'gplace-2', '')"
            )
            place_id = conn.execute("SELECT id FROM places WHERE slug = 'loop-park'").fetchone()["id"]
            conn.commit()
            save_id = quick_saves.log_already_added(
                conn, "https://www.google.com/maps/search/?api=1&query=Loop+Park",
                place_id, "Loop Park",
            )

        resp = self.client.post(f"/manage/quick-add/{save_id}/discard/")
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            self.assertEqual(quick_saves.pending_count(get_db()), 0)
            # Dismissing the reminder never touches the place itself
            self.assertEqual(
                get_db().execute("SELECT COUNT(*) FROM places").fetchone()[0], 1
            )


class ParseMapsUrlNameTest(unittest.TestCase):
    """
    Covers the /maps/search/?api=1&query=... shape, which
    importers.google_maps_search_url() itself builds. The chatbot's
    "Send to Quick Add" writes exactly this, so a name needs to come back
    out of it or the row shows up "Untitled" (the bug the screenshot
    caught).
    """

    def test_extracts_the_name_from_a_search_query_link(self) -> None:
        """
        Extracts the name and place id from a search query link

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url(
            "https://www.google.com/maps/search/?api=1&query=Birria-Landia"
            "&query_place_id=ChIJabc123"
        )
        self.assertEqual(parsed["name"], "Birria-Landia")
        self.assertEqual(parsed["place_id"], "ChIJabc123")

    def test_a_bare_coordinate_query_is_not_mistaken_for_a_name(self) -> None:
        """
        Returns no name when the search query is a bare coordinate

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url(
            "https://www.google.com/maps/search/?api=1&query=40.73,-73.99"
        )
        self.assertIsNone(parsed["name"])

    def test_the_place_path_shape_still_wins_when_both_are_present(self) -> None:
        """
        Prefers the place path name over the query name when both are present

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url(
            "https://www.google.com/maps/place/Path+Name/?query=Query+Name"
        )
        self.assertEqual(parsed["name"], "Path Name")


class ResolveMapsUrlTest(unittest.TestCase):
    """Exercises the extracted resolver.resolve_maps_url() helper."""

    def test_a_direct_link_needs_no_network_call(self) -> None:
        """
        Resolves a direct place link without a network call

        Args:
            None

        Returns:
            None
        """
        from services.resolver import resolve_maps_url

        parsed, resolved_url = resolve_maps_url(
            "https://www.google.com/maps/place/Test+Place/@1.0,2.0,17z"
        )
        self.assertEqual(parsed["lat"], 1.0)
        self.assertEqual(parsed["lng"], 2.0)
        self.assertEqual(resolved_url, "https://www.google.com/maps/place/Test+Place/@1.0,2.0,17z")

    def test_empty_url_returns_all_none(self) -> None:
        """
        Returns all None values for an empty URL

        Args:
            None

        Returns:
            None
        """
        from services.resolver import resolve_maps_url

        parsed, resolved_url = resolve_maps_url(None)
        self.assertIsNone(parsed["lat"])
        self.assertIsNone(resolved_url)


class LocationHintTest(unittest.TestCase):
    """
    Exercises the free, coordinate-only location hint Quick Add
    shows in place of a real address (2026-09-05). See
    quick_saves.location_hint() and pending_location().
    """

    def test_no_coordinate_returns_none(self) -> None:
        """
        Returns None when there is no coordinate

        Args:
            None

        Returns:
            None
        """
        self.assertIsNone(quick_saves.location_hint(None, None))

    def test_a_manhattan_coordinate_reads_as_manhattan(self) -> None:
        """
        Reads a Manhattan coordinate as in Manhattan

        Args:
            None

        Returns:
            None
        """
        hint = quick_saves.location_hint(40.7484, -73.9857)
        self.assertTrue(hint["in_manhattan"])

    def test_a_far_away_coordinate_reads_as_not_manhattan(self) -> None:
        """
        Reads a far away coordinate as not in Manhattan

        Args:
            None

        Returns:
            None
        """
        hint = quick_saves.location_hint(34.0522, -118.2437)
        self.assertFalse(hint["in_manhattan"])

    def test_the_other_boroughs_do_not_read_as_manhattan(self) -> None:
        """
        Reads coordinates near Manhattan in the other boroughs and New Jersey as not in Manhattan

        Args:
            None

        Returns:
            None
        """
        for name, lat, lng in [
            ("Astoria Park, Queens", 40.7794, -73.9229),
            ("Long Island City, Queens", 40.7447, -73.9485),
            ("Williamsburg, Brooklyn", 40.7143, -73.9613),
            ("Brooklyn Bridge Park", 40.7003, -73.9967),
            ("Yankee Stadium, the Bronx", 40.8296, -73.9262),
            ("Hoboken, New Jersey", 40.7440, -74.0324),
        ]:
            with self.subTest(place=name):
                self.assertFalse(quick_saves.location_hint(lat, lng)["in_manhattan"])

    def test_the_boroughs_other_pieces_read_as_manhattan_too(self) -> None:
        """
        Reads the other pieces of the Manhattan county, such as Roosevelt Island, Wards Island, and Governors Island, as in Manhattan

        Args:
            None

        Returns:
            None
        """
        for name, lat, lng in [
            ("Roosevelt Island tram station", 40.7574, -73.9540),
            ("Roosevelt Island subway", 40.7592, -73.9531),
            ("Cornell Tech", 40.7554, -73.9560),
            ("Four Freedoms Park", 40.7497, -73.9578),
            ("Lighthouse Park", 40.7708, -73.9433),
            ("Randalls Island Park", 40.7930, -73.9210),
            ("Icahn Stadium", 40.7930, -73.9260),
            ("Wards Island Park", 40.7880, -73.9250),
            ("Governors Island", 40.6895, -74.0165),
            ("the Statue of Liberty", 40.6892, -74.0445),
            ("Ellis Island", 40.6995, -74.0397),
            ("Marble Hill", 40.8762, -73.9100),
        ]:
            with self.subTest(place=name):
                self.assertTrue(quick_saves.location_hint(lat, lng)["in_manhattan"])

    def test_the_shores_across_from_those_pieces_still_are_not(self) -> None:
        """
        Reads the shores across from those island pieces in Queens, the Bronx, Brooklyn, and New Jersey as not in Manhattan

        Args:
            None

        Returns:
            None
        """
        for name, lat, lng in [
            ("Socrates Sculpture Park, Queens", 40.7684, -73.9366),
            ("Gantry Plaza, Long Island City", 40.7470, -73.9583),
            ("Sunnyside, Queens", 40.7430, -73.9200),
            ("Mott Haven, the Bronx", 40.8090, -73.9230),
            ("Kingsbridge, the Bronx", 40.8790, -73.9020),
            ("Van Cortlandt Park, the Bronx", 40.8900, -73.8960),
            ("Red Hook, Brooklyn", 40.6760, -74.0100),
            ("Liberty State Park, New Jersey", 40.7050, -74.0550),
        ]:
            with self.subTest(place=name):
                self.assertFalse(quick_saves.location_hint(lat, lng)["in_manhattan"])

    def test_manhattan_itself_reads_as_manhattan_end_to_end(self) -> None:
        """
        Reads places along the whole length of the island, from the Battery to Inwood Hill Park, as in Manhattan

        Args:
            None

        Returns:
            None
        """
        for name, lat, lng in [
            ("the Battery", 40.7033, -74.0170),
            ("Wall Street", 40.7074, -74.0113),
            ("Chelsea Market", 40.7425, -74.0061),
            ("Grand Central", 40.7527, -73.9772),
            ("Times Square", 40.7580, -73.9855),
            ("Central Park", 40.7736, -73.9712),
            ("Columbia University", 40.8075, -73.9626),
            ("Harlem, 125th and Lenox", 40.8090, -73.9460),
            ("the Cloisters", 40.8649, -73.9319),
            ("Inwood Hill Park", 40.8712, -73.9257),
        ]:
            with self.subTest(place=name):
                self.assertTrue(quick_saves.location_hint(lat, lng)["in_manhattan"])

    def test_pending_location_reads_coordinates_from_a_direct_link_with_no_network_call(self) -> None:
        """
        Reads coordinates from a direct link without a network call

        Args:
            None

        Returns:
            None
        """
        lat, lng = quick_saves.pending_location(
            "https://www.google.com/maps/place/Test+Place/@40.7484,-73.9857,17z"
        )
        self.assertEqual(lat, 40.7484)
        self.assertEqual(lng, -73.9857)

    def test_pending_location_with_no_coordinate_in_the_link_returns_none(self) -> None:
        """
        Returns no coordinates when the link carries none

        Args:
            None

        Returns:
            None
        """
        lat, lng = quick_saves.pending_location(
            "https://www.google.com/maps/search/?api=1&query=Some+Place"
        )
        self.assertIsNone(lat)
        self.assertIsNone(lng)

    def test_pending_location_with_an_empty_url_returns_none(self) -> None:
        """
        Returns no coordinates for an empty URL

        Args:
            None

        Returns:
            None
        """
        lat, lng = quick_saves.pending_location("")
        self.assertIsNone(lat)
        self.assertIsNone(lng)


class QuickAddLocationDisplayTest(QuickAddTestBase):
    """
    Confirms the Quick Add screen itself shows the right thing per row, with
    a real address when one already exists, the free rough hint when it
    doesn't, and nothing when neither is known yet.
    """

    def test_a_waiting_row_with_embedded_coordinates_shows_the_hint(self) -> None:
        """
        Shows the location hint on a waiting row whose link embeds coordinates

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/place/Test+Spot/@40.7484,-73.9857,17z",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("In Manhattan", html)

    def test_a_waiting_row_far_from_manhattan_shows_the_outside_hint(self) -> None:
        """
        Shows the outside-Manhattan hint on a waiting row far from the island

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/place/LA+Spot/@34.0522,-118.2437,17z",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("Outside Manhattan", html)

    def test_a_waiting_row_with_no_coordinate_shows_no_hint_at_all(self) -> None:
        """
        Shows no location hint on a waiting row whose link has no coordinate

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/search/?api=1&query=Some+Place",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertNotIn("In Manhattan", html)
        self.assertNotIn("Outside Manhattan", html)

    def test_a_resave_row_with_a_real_address_shows_it_instead_of_the_hint(self) -> None:
        """
        Shows the real address instead of the hint on a resave row that has one

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, address, lat, lng) "
                "VALUES ('Real Address Place', 'real-address-place', 'gplace-addr',"
                " '123 Main St, New York, NY', 40.75, -73.98)"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'real-address-place'"
            ).fetchone()["id"]
            conn.commit()
            quick_saves.log_already_added(
                conn,
                "https://www.google.com/maps/search/?api=1&query=Real+Address+Place",
                place_id, "Real Address Place",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("123 Main St, New York, NY", html)
        self.assertNotIn("In Manhattan", html)

    def test_a_resave_row_with_no_address_yet_falls_back_to_the_hint(self) -> None:
        """
        Falls back to the coordinate hint on a resave row with no address yet

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, lat, lng) "
                "VALUES ('Not Yet Enriched', 'not-yet-enriched', 'gplace-noaddr',"
                " 40.7484, -73.9857)"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'not-yet-enriched'"
            ).fetchone()["id"]
            conn.commit()
            quick_saves.log_already_added(
                conn,
                "https://www.google.com/maps/search/?api=1&query=Not+Yet+Enriched",
                place_id, "Not Yet Enriched",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("In Manhattan", html)

    def test_a_resave_row_with_neither_address_nor_coordinate_shows_nothing(self) -> None:
        """
        Shows no location text on a resave row with neither an address nor a coordinate

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id) "
                "VALUES ('Totally Unresolved', 'totally-unresolved', 'gplace-none')"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'totally-unresolved'"
            ).fetchone()["id"]
            conn.commit()
            quick_saves.log_already_added(
                conn,
                "https://www.google.com/maps/search/?api=1&query=Totally+Unresolved",
                place_id, "Totally Unresolved",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertNotIn("In Manhattan", html)
        self.assertNotIn("Outside Manhattan", html)


class FetchPreviewTest(unittest.TestCase):
    """
    Exercises fetch_preview(), which turns "paste a link" into "see the
    real place", directly, without a database or a logged-in request,
    the same way ResolveMapsUrlTest does for the free step it builds on.
    """

    FAKE_RESULT = {
        "status": "ok",
        "name": "Levain Bakery",
        "rating": 4.6,
        "rating_count": 2341,
        "address": "167 W 74th St, New York, NY 10023",
        "primary_type_label": "Bakery",
        "price_level": 2,
    }

    def test_a_link_with_nothing_to_go_on_needs_no_key_at_all(self) -> None:
        """
        Returns a preview without using the API key when the link gives nothing to look up

        Args:
            None

        Returns:
            None
        """
        from services.quick_saves import fetch_preview

        preview = fetch_preview("https://maps.google.com/", "a-key")
        self.assertEqual(preview["status"], "no_link")

    def test_no_key_configured_stops_after_the_free_step(self) -> None:
        """
        Stops after the free URL parse when no API key is configured

        Args:
            None

        Returns:
            None
        """
        from services.quick_saves import fetch_preview

        preview = fetch_preview(
            "https://www.google.com/maps/place/Levain+Bakery/@40.78,-73.98,17z", "",
        )
        self.assertEqual(preview["status"], "no_key")
        # The free parse still ran, giving a name from the URL's own text,
        # even with nothing to look up further
        self.assertEqual(preview["name"], "Levain Bakery")

    def test_a_place_id_link_is_asked_about_directly(self) -> None:
        """
        Looks up the place directly by id when the link carries a place id

        Args:
            None

        Returns:
            None
        """
        from services import resolver
        from services.quick_saves import fetch_preview

        calls = []
        original = resolver.fetch_richest_details
        resolver.fetch_richest_details = (
            lambda session, key, gid, name=None, lat=None, lng=None, timeout=20:
            (calls.append(gid), (self.FAKE_RESULT, gid))[1]
        )
        try:
            preview = fetch_preview(
                "https://www.google.com/maps/search/?api=1&query=Levain"
                "&query_place_id=ChIJlevain", "test-not-a-real-key",
            )
        finally:
            resolver.fetch_richest_details = original

        self.assertEqual(calls, ["ChIJlevain"])
        self.assertEqual(preview["status"], "ok")
        self.assertEqual(preview["place_id"], "ChIJlevain")
        self.assertEqual(preview["name"], "Levain Bakery")
        self.assertEqual(preview["rating"], 4.6)
        self.assertEqual(preview["rating_count"], 2341)
        self.assertEqual(preview["address"], "167 W 74th St, New York, NY 10023")
        self.assertEqual(preview["primary_type_label"], "Bakery")

    def test_a_link_with_only_a_name_falls_back_to_a_text_search(self) -> None:
        """
        Falls back to a text search when the link carries only a name

        Args:
            None

        Returns:
            None
        """
        from services import resolver
        from services.quick_saves import fetch_preview

        searched = []
        original = resolver.lookup
        resolver.lookup = (
            lambda session, key, name, bias_to_nyc=True, timeout=20:
            (searched.append(name), {**self.FAKE_RESULT, "place_id": "ChIJlevain2"})[1]
        )
        try:
            preview = fetch_preview(
                "https://www.google.com/maps/place/Levain+Bakery/@40.78,-73.98,17z",
                "test-not-a-real-key",
            )
        finally:
            resolver.lookup = original

        self.assertEqual(searched, ["Levain Bakery"])
        self.assertEqual(preview["status"], "ok")
        self.assertEqual(preview["place_id"], "ChIJlevain2")
        self.assertEqual(preview["rating"], 4.6)

    def test_a_failed_lookup_never_raises_it_just_says_so(self) -> None:
        """
        Reports a failed lookup in the preview instead of raising

        Args:
            None

        Returns:
            None
        """
        from services import resolver
        from services.quick_saves import fetch_preview

        original = resolver.lookup
        resolver.lookup = (
            lambda session, key, name, bias_to_nyc=True, timeout=20:
            {"status": "not_found"}
        )
        try:
            preview = fetch_preview(
                "https://www.google.com/maps/place/Nowhere/@40.78,-73.98,17z",
                "test-not-a-real-key",
            )
        finally:
            resolver.lookup = original

        self.assertEqual(preview["status"], "not_found")


class PreviewOnTheScreenTest(QuickAddTestBase):
    """
    Confirms that the paste form runs the real lookup right away (see
    fetch_preview), instead of leaving the row "Untitled" until Add
    time, that the Waiting card actually shows what came back, and that
    pasting a link lands you on that exact card.
    """

    FAKE_RESULT = {
        "status": "ok",
        "name": "Levain Bakery",
        "rating": 4.6,
        "rating_count": 2341,
        "address": "167 W 74th St, New York, NY 10023",
        "primary_type_label": "Bakery",
    }

    WITH_ID_URL = ("https://www.google.com/maps/search/?api=1"
                  "&query=Astoria+Park&query_place_id=ChIJtestplaceid")

    def _paste(self, url):
        """
        Posts a Maps URL to the capture form with the place lookup stubbed out and the API key set

        Args:
            url (str): The Maps URL to paste

        Returns:
            flask.wrappers.Response: The response from the capture form post
        """
        from services import resolver

        original = resolver.lookup
        resolver.lookup = (
            lambda session, key, name, bias_to_nyc=True, timeout=20: self.FAKE_RESULT
        )
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-not-a-real-key"
        try:
            return self.client.post("/manage/quick-add/", data={"maps_url": url})
        finally:
            resolver.lookup = original

    def test_pasting_a_link_redirects_with_that_saves_own_added_param(self) -> None:
        """
        Redirects to the Quick Add page with the new save's own added query parameter after a paste

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self._paste(
            "https://www.google.com/maps/place/Levain+Bakery/@40.78,-73.98,17z"
        )
        with self.app.app_context():
            save_id = get_db().execute(
                "SELECT id FROM quick_saves ORDER BY id DESC LIMIT 1"
            ).fetchone()["id"]

        self.assertIn("?added=%d" % save_id, resp.headers["Location"])
        self.assertNotIn("#", resp.headers["Location"])

    def test_a_blank_paste_redirects_with_no_added_param_at_all(self) -> None:
        """
        Redirects with no added parameter after a blank paste

        Args:
            None

        Returns:
            None
        """
        self._login()
        resp = self.client.post("/manage/quick-add/", data={"maps_url": ""})
        self.assertNotIn("added", resp.headers["Location"])

    def test_the_real_name_shows_up_instead_of_untitled(self) -> None:
        """
        Shows the looked-up place name instead of the untitled label

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._paste(
            "https://www.google.com/maps/place/Levain+Bakery/@40.78,-73.98,17z"
        )
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("Levain Bakery", html)
        self.assertNotIn("Untitled -- open the link to see what it is", html)

    def test_the_rating_review_count_and_address_all_show_up(self) -> None:
        """
        Shows the rating, review count, and address from the lookup on the card

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._paste(
            "https://www.google.com/maps/place/Levain+Bakery/@40.78,-73.98,17z"
        )
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("4.6", html)
        self.assertIn("2,341", html)
        self.assertIn("Bakery", html)
        self.assertIn("167 W 74th St, New York, NY 10023", html)

    def test_the_card_carries_its_own_anchor_id(self) -> None:
        """
        Gives each card its own anchor id

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._paste(
            "https://www.google.com/maps/place/Levain+Bakery/@40.78,-73.98,17z"
        )
        with self.app.app_context():
            save_id = get_db().execute(
                "SELECT id FROM quick_saves ORDER BY id DESC LIMIT 1"
            ).fetchone()["id"]

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn('id="save-%d"' % save_id, html)

    def test_no_key_configured_falls_back_to_the_free_coordinate_hint(self) -> None:
        """
        Falls back to the free coordinate hint when no API key is configured

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(),
                "https://www.google.com/maps/place/Test+Spot/@40.7484,-73.9857,17z",
            )
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("In Manhattan", html)

    def test_a_missed_lookup_with_no_coordinate_either_says_so(self) -> None:
        """
        Says outright that the lookup did not happen when there is no key and no coordinate

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(), "https://www.google.com/maps/search/?api=1&query=Some+Place",
            )
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("Couldn't look this place up", html)

    def test_a_resave_row_shows_its_rating_when_google_already_answered(self) -> None:
        """
        Shows the rating on a resave row whose place already has Google details

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id, rating, rating_count,"
                "                    primary_type_label, details_fetched_at) "
                "VALUES ('Enriched Place', 'enriched-place', 'gplace-rated',"
                "        4.8, 512, 'Park', datetime('now'))"
            )
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'enriched-place'"
            ).fetchone()["id"]
            conn.commit()
            quick_saves.log_already_added(
                conn,
                "https://www.google.com/maps/search/?api=1&query=Enriched+Place",
                place_id, "Enriched Place",
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)
        self.assertIn("4.8", html)
        self.assertIn("512", html)
        self.assertIn("Park", html)

    def test_the_plain_success_notice_says_what_got_added(self) -> None:
        """
        Shows a plain success notice naming what was added

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            save_id = quick_saves.log_save(get_db(), self.WITH_ID_URL)
        self._login()
        resp = self.client.post(
            "/manage/quick-add/%d/add/" % save_id, data={"list_name": "NYC Sledding"},
        )
        self.assertIn("Added", resp.headers["Location"])


class NavMenuDepthTest(QuickAddTestBase):
    """
    Checks that Add a listing lives inside the "Listings" flyout, first,
    alongside the other listing-maintenance rows, reached by Manage ->
    Listings -> Add a listing (a brief top-level promotion on 2026-09-08 was
    reverted the same day, back to this nesting).
    """

    def test_add_a_listing_is_inside_the_manage_listings_flyout(self) -> None:
        """
        Places the Add a listing link first inside the Listings flyout

        Args:
            None

        Returns:
            None
        """
        self._login(role="admin")
        html = self.client.get("/").get_data(as_text=True)

        submenu = html.split('id="manage-submenu-listings"')[1].split("</div>")[0]
        self.assertIn("Add a listing", submenu)
        self.assertLess(submenu.index("Add a listing"), submenu.index("Review matches"))


class NoteFieldTest(QuickAddTestBase):
    """
    Covers notes, which are prose, often a couple of paragraphs (where
    you heard about a place, what to order). Both note fields were
    single-line inputs capped at 240 characters, which showed about six
    words of one and made a saved note unreadable on the Waiting card.
    """

    LONG_NOTE = (
        "This hill was flagged by an Instagram post as good for sledding.\r\n"
        "\r\n"
        "Second paragraph, on purpose. The north slope by the running track "
        "is the one the post means, and it gets crowded the morning after "
        "any real snowfall, so go early or bring patience. More than two "
        "hundred and forty characters of it, too, since that was the cap "
        "the old single-line note field carried."
    )

    def test_the_capture_form_note_is_a_textarea_with_no_length_cap(self) -> None:
        """
        Renders the capture form note as a textarea with no length cap

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn('<textarea name="note"', html)
        self.assertNotIn('<input type="text" name="note"', html)

    def test_the_waiting_card_note_is_a_textarea_holding_the_saved_note(self) -> None:
        """
        Renders the waiting card note as a textarea holding the whole saved note

        Args:
            None

        Returns:
            None
        """
        self._login()
        with self.app.app_context():
            quick_saves.log_save(
                get_db(), "https://www.google.com/maps/place/Astoria+Park/",
                list_hint="NYC Sledding", note=self.LONG_NOTE,
            )

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        # The whole note sits inside the textarea, not truncated into a
        # value="" attribute on a single-line input
        self.assertIn("<textarea", html)
        self.assertIn("Second paragraph, on purpose.", html)
        self.assertNotIn('name="note" placeholder="note" value=', html)

    def test_a_multi_paragraph_note_survives_capture_and_add(self) -> None:
        """
        Keeps a multi-paragraph note intact through capture and add, with an edit on the card winning

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.post("/manage/quick-add/", data={
            "maps_url": "https://www.google.com/maps/place/Astoria+Park/"
                        "@40.7794,-73.9229,16z",
            "list_hint": "NYC Sledding",
            "note": self.LONG_NOTE,
        })

        with self.app.app_context():
            conn = get_db()
            row = quick_saves.pending_saves(conn)[0]
            self.assertEqual(row["note"], self.LONG_NOTE)
            self.assertGreater(len(row["note"]), 240)

        # And again through Add, where a note edited on the card wins
        with self.app.app_context():
            save_id = quick_saves.pending_saves(get_db())[0]["id"]

        edited = self.LONG_NOTE + "\r\n\r\nEdited on the card."
        self.client.post(
            "/manage/quick-add/%d/add/" % save_id,
            data={"list_name": "NYC Sledding", "note": edited},
        )

        with self.app.app_context():
            note = get_db().execute(
                "SELECT note FROM places ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]

        self.assertEqual(note, edited)
        # Blank lines are what make it paragraphs rather than one block
        self.assertIn("\r\n\r\n", note)


class WholeVocabularyTest(QuickAddTestBase):
    """
    Checks that a card offers every tag, not just the two or three a
    keyword guess happened to turn up. Guessing from a pasted link's text
    alone is thin (a note saying "good for sledding" never reached the
    sledding hill tag), and anything the guess missed used to be unreachable
    until after the place was added.
    """

    # The coordinates matter only for the Add test below, since resolve_maps_url
    # needs a place id or a coordinate in the link to write a place at all
    URL = "https://www.google.com/maps/place/Blue+Bottle+Coffee/@40.73,-73.99,17z"

    def _log_one(self, **kwargs):
        """
        Logs one pending save for the class's test URL

        Args:
            **kwargs (dict): Extra fields passed through to log_save, such as list_hint or note

        Returns:
            int: The id of the new save
        """
        with self.app.app_context():
            return quick_saves.log_save(get_db(), self.URL, **kwargs)

    def test_a_waiting_row_offers_every_tag_in_the_taxonomy(self) -> None:
        """
        Offers every tag in the taxonomy on a waiting row

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._log_one(list_hint="Coffee Spots")

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        with self.app.app_context():
            every_slug = [t["slug"] for t in tags_module.all_tags(get_db())]

        self.assertGreater(len(every_slug), 10)
        for slug in every_slug:
            self.assertIn('value="%s"' % slug, html)

    def test_only_the_guessed_ones_are_marked_as_suggestions(self) -> None:
        """
        Marks only the guessed tags as suggestions

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._log_one(list_hint="Coffee Spots")

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        # "coffee" guesses caffeine, and nothing guesses alcohol, so one
        # carries the marker and the other is a plain box beside it
        self.assertIn('value="caffeine" data-suggested', html)
        self.assertIn('value="alcohol">', html)
        self.assertNotIn('value="alcohol" data-suggested', html)

    def test_a_tag_the_guess_never_found_still_applies_on_add(self) -> None:
        """
        Applies a tag the guess never suggested when it is checked on add

        Args:
            None

        Returns:
            None
        """
        self._login()
        save_id = self._log_one(list_hint="Coffee Spots")

        # Nothing about "Blue Bottle Coffee" suggests a sledding hill
        self.client.post("/manage/quick-add/%d/add/" % save_id, data={
            "list_name": "Coffee Spots",
            "tags": ["sledding-hill"],
        })

        with self.app.app_context():
            conn = get_db()
            place_id = conn.execute(
                "SELECT id FROM places ORDER BY id DESC LIMIT 1").fetchone()[0]
            applied = [t["slug"] for t in tags_module.tags_for_place(conn, place_id)]

        self.assertIn("sledding-hill", applied)

    def test_the_chat_role_still_sees_no_tags_at_all(self) -> None:
        """
        Shows no tags to the chat role

        Args:
            None

        Returns:
            None
        """
        self._login(role="chat")
        self._log_one(list_hint="Coffee Spots")

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertNotIn("tag-shelf", html)
        self.assertNotIn("tag-chip", html)
        self.assertNotIn('value="caffeine"', html)


class FoldedTagsTest(QuickAddTestBase):
    """
    Covers the vocabulary folding away. Forty-odd chips per card buried the list,
    the note, and the Add button under a page of pills, so the shelves
    sit behind a summary that says how many tags were guessed.
    """

    # Coordinates so add() can actually resolve and write a place; the
    # name is what the keyword guess reads
    URL = ("https://www.google.com/maps/place/Blue+Bottle+Coffee/"
           "@40.73,-73.99,17z")
    # Nothing in this one hits a keyword, so it guesses no tags at all.
    # ("Pier 17" would not do, because the guesser reads "pier" as near water,
    # the same way it reads "park" and "coffee".)
    URL_NO_HINTS = ("https://www.google.com/maps/place/Grand+Central+Terminal/"
                    "@40.7527,-73.9772,17z")

    def _log_one(self, url=None, **kwargs):
        """
        Logs one pending save for a URL, defaulting to the class's test URL

        Args:
            url (str): The Maps URL to log, or None for the class default
            **kwargs (dict): Extra fields passed through to log_save, such as list_hint or note

        Returns:
            int: The id of the new save
        """
        with self.app.app_context():
            return quick_saves.log_save(get_db(), url or self.URL, **kwargs)

    def test_the_shelves_sit_inside_a_closed_fold(self) -> None:
        """
        Places the tag shelves inside a fold that starts closed

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._log_one(list_hint="Coffee Spots")

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn('<details class="quick-save-tag-box">', html)
        # No open attribute, so it arrives folded away
        self.assertNotIn('class="quick-save-tag-box" open', html)
        # And the chips are still in the page, just inside the fold.
        # A <details> hides its contents, it does not drop them, which is
        # what lets a tag ticked and then folded back up still submit.
        self.assertIn('value="caffeine"', html)

    def test_the_summary_counts_what_was_guessed(self) -> None:
        """
        Shows the count of guessed tags in the fold summary

        Args:
            None

        Returns:
            None
        """
        self._login()
        self._log_one(list_hint="Coffee Spots")

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn("suggested", html)
        self.assertRegex(html, r"1\s*suggested")

    def test_the_summary_says_optional_when_nothing_was_guessed(self) -> None:
        """
        Marks the fold summary as optional when nothing was guessed

        Args:
            None

        Returns:
            None
        """
        self._login()
        # A name with no keyword in it, and no list hint or note either,
        # so the guess finds nothing to suggest
        self._log_one(url=self.URL_NO_HINTS)

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn("optional</span>", html)
        self.assertNotIn("suggested</span>", html)

    def test_a_tag_ticked_inside_the_fold_still_applies(self) -> None:
        """
        Applies tags ticked inside the fold when the place is added

        Args:
            None

        Returns:
            None
        """
        save_id = self._log_one(list_hint="Coffee Spots")
        self._login()

        self.client.post("/manage/quick-add/%d/add/" % save_id, data={
            "list_name": "Coffee Spots",
            "tags": ["caffeine", "sledding-hill"],
        })

        with self.app.app_context():
            conn = get_db()
            place_id = conn.execute(
                "SELECT id FROM places ORDER BY id DESC LIMIT 1").fetchone()[0]
            applied = sorted(
                t["slug"] for t in tags_module.tags_for_place(conn, place_id))

        self.assertEqual(applied, ["caffeine", "sledding-hill"])


class MarkedGroupsTest(unittest.TestCase):
    """
    Exercises tags.grouped_tags_marked() itself, which returns the whole
    vocabulary with the guessed ones flagged.
    """

    def setUp(self) -> None:
        """
        Builds a temporary database file and an app for each test

        Args:
            None

        Returns:
            None
        """
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path
        config = type("C", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)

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

    def test_every_tag_comes_back_even_with_no_suggestions(self) -> None:
        """
        Returns every tag in the marked groups even when there are no suggestions

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            groups = tags_module.grouped_tags_marked(conn, [])
            marked = [t for g in groups for t in g["tags"]]

            self.assertEqual(len(marked), len(tags_module.all_tags(conn)))
            self.assertTrue(all(t["suggested"] is False for t in marked))

    def test_a_suggestion_carries_its_flag_and_reason_through(self) -> None:
        """
        Carries a suggestion's flag and reason through to its tag in the marked groups

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            groups = tags_module.grouped_tags_marked(
                get_db(), [{"slug": "caffeine", "reason": "it is a cafe"}]
            )
            by_slug = {t["slug"]: t for g in groups for t in g["tags"]}

        self.assertTrue(by_slug["caffeine"]["suggested"])
        self.assertEqual(by_slug["caffeine"]["reason"], "it is a cafe")
        self.assertFalse(by_slug["alcohol"]["suggested"])

    def test_a_place_id_marks_the_tags_that_place_already_has(self) -> None:
        """
        Marks the tags a place already has when its id is passed to the marked groups

        Args:
            None

        Returns:
            None
        """
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug) VALUES ('Somewhere', 'somewhere')")
            conn.commit()
            place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'somewhere'").fetchone()[0]

            list_id = importers.upsert_list(conn, "Somewhere List", "saved_list", "test")
            conn.execute(
                "INSERT INTO place_lists (place_id, list_id) VALUES (?, ?)",
                (place_id, list_id))
            conn.commit()

            tags_module.apply_tag(conn, place_id, "nature")

            groups = tags_module.grouped_tags_marked(conn, [], place_id=place_id)
            by_slug = {t["slug"]: t for g in groups for t in g["tags"]}

        self.assertTrue(by_slug["nature"]["applied"])
        self.assertFalse(by_slug["alcohol"]["applied"])


class SeveralListsTest(QuickAddTestBase):
    """
    Covers filing a place onto more than one list as it is added. It used
    to take one list, so putting a sledding hill on both "NYC Sledding"
    and "NYC for Kids" meant adding it, then going back to find it again.
    """

    URL = "https://www.google.com/maps/place/Astoria+Park/@40.7794,-73.9229,16z"

    def _pending(self):
        """
        Logs one pending save with a list hint

        Args:
            None

        Returns:
            int: The id of the new save
        """
        with self.app.app_context():
            return quick_saves.log_save(get_db(), self.URL, list_hint="NYC Sledding")

    def _lists_for_newest_place(self):
        """
        Reads the names of the lists the newest place belongs to

        Args:
            None

        Returns:
            list: List names in alphabetical order
        """
        with self.app.app_context():
            conn = get_db()
            place_id = conn.execute(
                "SELECT id FROM places ORDER BY id DESC LIMIT 1").fetchone()[0]
            return [r["name"] for r in conn.execute(
                "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
                " WHERE pl.place_id = ? ORDER BY l.name", (place_id,))]

    def test_every_list_named_gets_the_place(self) -> None:
        """
        Adds the place to every list named on the add form

        Args:
            None

        Returns:
            None
        """
        save_id = self._pending()
        self._login()

        self.client.post("/manage/quick-add/%d/add/" % save_id, data={
            "list_name": ["NYC Sledding", "NYC for Kids", "Winter Fun"],
        })

        self.assertEqual(
            self._lists_for_newest_place(),
            ["NYC Sledding", "NYC for Kids", "Winter Fun"],
        )

    def test_one_list_still_works_exactly_as_before(self) -> None:
        """
        Adds the place to the single named list the same way as before

        Args:
            None

        Returns:
            None
        """
        save_id = self._pending()
        self._login()

        self.client.post("/manage/quick-add/%d/add/" % save_id,
                         data={"list_name": "NYC Sledding"})

        self.assertEqual(self._lists_for_newest_place(), ["NYC Sledding"])

    def test_naming_the_same_list_twice_does_not_make_a_second_one(self) -> None:
        """
        Creates only one list when the same name is given twice with different capitalization

        Args:
            None

        Returns:
            None
        """
        save_id = self._pending()
        self._login()

        # Same list, different capitalisation, a near-certainty when
        # you are typing the second box from memory
        self.client.post("/manage/quick-add/%d/add/" % save_id, data={
            "list_name": ["NYC Sledding", "nyc sledding", "NYC Sledding"],
        })

        self.assertEqual(self._lists_for_newest_place(), ["NYC Sledding"])
        with self.app.app_context():
            rows = get_db().execute(
                "SELECT COUNT(*) FROM lists WHERE lower(name) = 'nyc sledding'"
            ).fetchone()[0]
        self.assertEqual(rows, 1)

    def test_a_blank_extra_box_is_ignored_rather_than_named(self) -> None:
        """
        Ignores blank extra list boxes instead of creating an empty list

        Args:
            None

        Returns:
            None
        """
        save_id = self._pending()
        self._login()

        self.client.post("/manage/quick-add/%d/add/" % save_id, data={
            "list_name": ["NYC Sledding", "   ", ""],
        })

        self.assertEqual(self._lists_for_newest_place(), ["NYC Sledding"])
        with self.app.app_context():
            blanks = get_db().execute(
                "SELECT COUNT(*) FROM lists WHERE trim(name) = ''").fetchone()[0]
        self.assertEqual(blanks, 0)

    def test_naming_no_list_at_all_is_still_an_error(self) -> None:
        """
        Redirects with an error when no list is named in any box

        Args:
            None

        Returns:
            None
        """
        save_id = self._pending()
        self._login()

        resp = self.client.post("/manage/quick-add/%d/add/" % save_id,
                                data={"list_name": ["", "  "]})

        self.assertEqual(resp.status_code, 302)
        self.assertIn("add_error", resp.headers["Location"])
        with self.app.app_context():
            self.assertEqual(quick_saves.pending_count(get_db()), 1)

    def test_the_card_offers_a_way_to_name_another_list(self) -> None:
        """
        Offers a control on the card to name another list

        Args:
            None

        Returns:
            None
        """
        self._pending()
        self._login()

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn("data-list-picker", html)
        self.assertIn("data-list-picker-add", html)
        self.assertIn('name="list_name"', html)

    def test_the_finishing_button_says_what_it_does(self) -> None:
        """
        Labels the finishing button so it reads as adding the listing rather than the tags

        Args:
            None

        Returns:
            None
        """
        self._pending()
        self._login()

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn("Add to my library", html)
        self.assertNotIn(">Add</button>", html)


class EnrichOnAddTest(QuickAddTestBase):
    """
    Covers a place added from a pasted link, which arrives with its pin
    confirmed and Google's own facts already on it. Before, it got the name, the link,
    and whatever coordinates the link's text carried, and nothing else, so
    it read "no confirmed location yet" and sat in the No Pin queue
    waiting on an approval pass for something that was never uncertain.
    """

    WITH_PIN = ("https://www.google.com/maps/place/Astoria+Park/"
                "@40.7794,-73.9229,16z")
    WITH_PLACE_ID = ("https://www.google.com/maps/search/?api=1"
                     "&query=Astoria+Park&query_place_id=ChIJtestplaceid")

    FAKE_DETAILS = {
        "status": "ok",
        "place_id": "ChIJtestplaceid",
        "name": "Astoria Park",
        "address": "19th St & 23rd Dr, Queens, NY 11105",
        "lat": 40.7794,
        "lng": -73.9229,
        "rating": 4.7,
        "rating_count": 9001,
        "primary_type_label": "Park",
    }

    def _add(self, url, **form):
        """
        Logs a save for a URL, adds it through the add route, and reads back the newest place

        Args:
            url (str): The Maps URL to log and add
            **form (dict): Extra form fields that override the defaults

        Returns:
            dict: The newest place row as a dict
        """
        with self.app.app_context():
            save_id = quick_saves.log_save(get_db(), url)
        self._login()
        data = {"list_name": "NYC Sledding"}
        data.update(form)
        self.client.post("/manage/quick-add/%d/add/" % save_id, data=data)

        with self.app.app_context():
            return dict(get_db().execute(
                "SELECT * FROM places ORDER BY id DESC LIMIT 1").fetchone())

    def test_a_pasted_pin_becomes_a_confirmed_location(self) -> None:
        """
        Turns a pasted pin into a confirmed location on the added place

        Args:
            None

        Returns:
            None
        """
        place = self._add(self.WITH_PIN)

        self.assertEqual(place["lat"], 40.7794)
        self.assertEqual(place["lng"], -73.9229)
        self.assertEqual(place["review_status"], "accepted")

    def test_that_costs_nothing_when_no_key_is_configured(self) -> None:
        """
        Makes no Google call when no API key is configured

        Args:
            None

        Returns:
            None
        """
        place = self._add(self.WITH_PIN)

        self.assertEqual(place["review_status"], "accepted")
        self.assertIsNone(place["details_fetched_at"])

    def test_googles_own_facts_land_on_the_place_when_a_key_exists(self) -> None:
        """
        Writes Google's own facts onto the place when a key exists

        Args:
            None

        Returns:
            None
        """
        from services import resolver

        calls = []
        original = resolver.fetch_place_details
        resolver.fetch_place_details = (
            lambda session, key, gid, timeout=20:
            (calls.append(gid), self.FAKE_DETAILS)[1]
        )
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-not-a-real-key"
        try:
            place = self._add(self.WITH_PLACE_ID)
        finally:
            resolver.fetch_place_details = original

        self.assertEqual(calls, ["ChIJtestplaceid"])
        self.assertEqual(place["address"], "19th St & 23rd Dr, Queens, NY 11105")
        self.assertEqual(place["rating"], 4.7)
        self.assertEqual(place["primary_type_label"], "Park")
        self.assertIsNotNone(place["details_fetched_at"])
        self.assertEqual(place["review_status"], "accepted")

    def test_a_link_with_no_place_id_falls_back_to_a_text_search(self) -> None:
        """
        Falls back to a text search when the link carries no place id

        Args:
            None

        Returns:
            None
        """
        from services import resolver

        searched = []
        original = resolver.lookup
        resolver.lookup = (
            lambda session, key, name, bias_to_nyc=True, timeout=20:
            (searched.append(name), self.FAKE_DETAILS)[1]
        )
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-not-a-real-key"
        try:
            place = self._add(self.WITH_PIN)
        finally:
            resolver.lookup = original

        self.assertEqual(searched, ["Astoria Park"])
        self.assertEqual(place["address"], "19th St & 23rd Dr, Queens, NY 11105")
        self.assertEqual(place["place_id"], "ChIJtestplaceid")

    def test_a_place_you_already_have_is_called_out_not_swallowed(self) -> None:
        """
        Reports it out loud when Google returns the id of a place already saved instead of leaving a second copy

        Args:
            None

        Returns:
            None
        """
        from services import resolver

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, place_id) VALUES"
                " ('Astoria Park - South Hill', 'astoria-park-south-hill',"
                "  'ChIJtestplaceid')")
            conn.commit()

        original = resolver.lookup
        resolver.lookup = (
            lambda session, key, name, bias_to_nyc=True, timeout=20:
            self.FAKE_DETAILS
        )
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-not-a-real-key"
        try:
            with self.app.app_context():
                save_id = quick_saves.log_save(get_db(), self.WITH_PIN)
            self._login()
            resp = self.client.post("/manage/quick-add/%d/add/" % save_id,
                                    data={"list_name": "NYC Sledding"})
        finally:
            resolver.lookup = original

        self.assertIn("add_notice", resp.headers["Location"])
        self.assertIn("South+Hill", resp.headers["Location"])

        # The add still stands, and the existing row keeps the id
        with self.app.app_context():
            rows = get_db().execute(
                "SELECT name, place_id FROM places ORDER BY id").fetchall()
        by_name = {r["name"]: r["place_id"] for r in rows}
        self.assertEqual(by_name["Astoria Park - South Hill"], "ChIJtestplaceid")
        self.assertIsNone(by_name["Astoria Park"])

    def test_a_failed_google_call_never_costs_you_the_add(self) -> None:
        """
        Still adds the place from the link when the Google call fails

        Args:
            None

        Returns:
            None
        """
        from services import resolver

        original = resolver.lookup
        resolver.lookup = (
            lambda session, key, name, bias_to_nyc=True, timeout=20:
            {"status": "error", "detail": "boom"}
        )
        self.app.config["GOOGLE_MAPS_API_KEY"] = "test-not-a-real-key"
        try:
            place = self._add(self.WITH_PIN)
        finally:
            resolver.lookup = original

        # Added, pinned from the link, just without Google's extras, which
        # the ordinary backfill still catches up later
        self.assertEqual(place["name"], "Astoria Park")
        self.assertEqual(place["review_status"], "accepted")
        self.assertIsNone(place["address"])
        with self.app.app_context():
            self.assertEqual(quick_saves.pending_count(get_db()), 0)


class ListHintPackingTest(unittest.TestCase):
    """
    Covers several list names typed at capture, stored in one column. See
    quick_saves.pack_list_hints().
    """

    def test_one_name_is_stored_as_itself(self) -> None:
        """
        Stores a single list name as itself

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(quick_saves.pack_list_hints("NYC Sledding"), "NYC Sledding")

    def test_several_names_are_stored_one_per_line(self) -> None:
        """
        Stores several list names one per line

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(
            quick_saves.pack_list_hints(["NYC Sledding", "NYC for Kids"]),
            "NYC Sledding\nNYC for Kids",
        )

    def test_blanks_and_repeats_are_dropped(self) -> None:
        """
        Drops blank and repeated list names when packing

        Args:
            None

        Returns:
            None
        """
        self.assertEqual(
            quick_saves.pack_list_hints(["NYC Sledding", "  ", "nyc sledding", ""]),
            "NYC Sledding",
        )

    def test_nothing_at_all_stores_nothing(self) -> None:
        """
        Stores nothing when there are no list names

        Args:
            None

        Returns:
            None
        """
        self.assertIsNone(quick_saves.pack_list_hints(None))
        self.assertIsNone(quick_saves.pack_list_hints([]))
        self.assertIsNone(quick_saves.pack_list_hints(["   "]))

    def test_it_reads_back_as_a_plain_list(self) -> None:
        """
        Reads packed list names back as a plain list

        Args:
            None

        Returns:
            None
        """
        packed = quick_saves.pack_list_hints(["NYC Sledding", "NYC for Kids"])
        self.assertEqual(
            quick_saves.unpack_list_hints(packed),
            ["NYC Sledding", "NYC for Kids"],
        )
        self.assertEqual(quick_saves.unpack_list_hints(None), [])


class CaptureWithSeveralListsTest(QuickAddTestBase):
    """
    Covers the capture bar at the top of the screen, which takes several
    lists too, so a save arrives already knowing every list it belongs on.
    """

    URL = "https://www.google.com/maps/place/Astoria+Park/@40.7794,-73.9229,16z"

    def test_the_capture_bar_offers_a_dropdown_to_name_several_lists(self) -> None:
        """
        Offers a dropdown on the capture bar that can tick off more than one list

        Args:
            None

        Returns:
            None
        """
        self._login()
        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn('name="list_hint"', html)
        # The same control the card's own list field uses
        self.assertIn("data-list-picker", html)
        self.assertIn("data-list-picker-add", html)

    def test_every_list_typed_at_capture_is_kept(self) -> None:
        """
        Keeps every list typed at capture

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.post("/manage/quick-add/", data={
            "maps_url": self.URL,
            "list_hint": ["NYC Sledding", "NYC for Kids"],
        })

        with self.app.app_context():
            row = quick_saves.pending_saves(get_db())[0]

        self.assertEqual(
            quick_saves.unpack_list_hints(row["list_hint"]),
            ["NYC Sledding", "NYC for Kids"],
        )

    def test_each_one_prefills_checked_on_the_card(self) -> None:
        """
        Prefills each captured list as a checked row on the card

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.post("/manage/quick-add/", data={
            "maps_url": self.URL,
            "list_hint": ["NYC Sledding", "NYC for Kids"],
        })

        html = self.client.get("/manage/quick-add/").get_data(as_text=True)

        self.assertIn('name="list_name" value="NYC Sledding" checked', html)
        self.assertIn('name="list_name" value="NYC for Kids" checked', html)

    def test_they_all_get_the_place_when_it_is_added(self) -> None:
        """
        Adds the place to every captured list when the card is added as prefilled

        Args:
            None

        Returns:
            None
        """
        self._login()
        self.client.post("/manage/quick-add/", data={
            "maps_url": self.URL,
            "list_hint": ["NYC Sledding", "NYC for Kids"],
        })

        with self.app.app_context():
            save_id = quick_saves.pending_saves(get_db())[0]["id"]

        # Straight through with whatever the card prefilled
        self.client.post("/manage/quick-add/%d/add/" % save_id, data={
            "list_name": ["NYC Sledding", "NYC for Kids"],
        })

        with self.app.app_context():
            conn = get_db()
            place_id = conn.execute(
                "SELECT id FROM places ORDER BY id DESC LIMIT 1").fetchone()[0]
            names = [r["name"] for r in conn.execute(
                "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
                " WHERE pl.place_id = ? ORDER BY l.name", (place_id,))]

        self.assertEqual(names, ["NYC Sledding", "NYC for Kids"])


# A Google Maps place link carries two different coordinates, and reading
# the wrong one moved a real listing 14 km. Forest Park's link, copied
# from the address bar while the map was zoomed out to the whole city,
# carries @40.7830637,-73.9784255 (the viewport centre, in Manhattan) and
# !3d40.7041875!4d-73.8420625 (the park itself, in Queens).
FOREST_PARK_URL = (
    "https://www.google.com/maps/place/Forest+Park/@40.7830637,-73.9784255,21709m"
    "/data=!3m1!1e3!4m10!1m2!2m1!1sforest+Park!3m6"
    "!1s0x89c25e0f390fb297:0x1846f5d94af4b14e!8m2!3d40.7041875!4d-73.8420625"
)


class MapsUrlCoordinatesTest(unittest.TestCase):
    """
    Covers which of a maps link's two coordinate pairs becomes the pin. See
    importers.parse_maps_url and the FOREST_PARK_URL note above.
    """

    def test_the_places_own_coordinates_beat_the_map_viewport(self) -> None:
        """
        Prefers the place's own coordinates over the map viewport pair

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url(FOREST_PARK_URL)
        self.assertAlmostEqual(parsed["lat"], 40.7041875)
        self.assertAlmostEqual(parsed["lng"], -73.8420625)

    def test_the_viewport_is_still_used_when_it_is_all_there_is(self) -> None:
        """
        Uses the viewport pair when it is the only coordinate in the link

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url("https://www.google.com/maps/place/Somewhere/@1.5,2.5,17z")
        self.assertAlmostEqual(parsed["lat"], 1.5)
        self.assertAlmostEqual(parsed["lng"], 2.5)


class DataBlobEntityTest(unittest.TestCase):
    """
    Covers which of the several things a /data= blob names is the one you
    picked. Google lists the context first and the place last, and
    reading the first gave two places the wrong identity outright. Both
    expected answers below were confirmed against Google Place Details.
    """

    # Astoria Park, with "South Hill" (a hill inside the park) listed
    # ahead of the park itself
    ASTORIA_URL = (
        "https://www.google.com/maps/place/Astoria+Park/@40.7812964,-73.9211907,237m"
        "/data=!3m1!1e3!4m14!1m7!3m6!1s0x89c25ff374f3a189:0xe6a9b58999be87df"
        "!2sSouth+Hill!8m2!3d40.7803863!4d-73.9214069!16s%2Fg%2F11kkwd362j"
        "!3m5!1s0x89c25f5a5ba73285:0x6b41f887be24bcc9!8m2!3d40.7785364!4d-73.9228336"
    )

    # A hotel, with the street address it stands on listed ahead of it
    HOTEL_URL = (
        "https://www.google.com/maps/place/Fairfield/@40.7522547,-73.9951256,17z"
        "/data=!4m18!1m8!3m7!1s0x89c259b204192611:0x1b3aacb32a6a5de3"
        "!2s325+W+33rd+St,+New+York,+NY+10001!3b1!8m2!3d40.7522547!4d-73.9951256"
        "!16s/g/11b8vftfp2!3m8!1s0x89c259b206a020f3:0x1bc010494a484f2f"
        "!5m2!4m1!1i2!8m2!3d40.7522536!4d-73.9950612!16s/g/11y0lm3jg"
    )

    def test_the_pin_comes_from_the_place_not_the_area_inside_it(self) -> None:
        """
        Takes the pin from the place itself instead of an area listed inside it

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url(self.ASTORIA_URL)
        self.assertAlmostEqual(parsed["lat"], 40.7785364)
        self.assertAlmostEqual(parsed["lng"], -73.9228336)

    def test_the_cid_comes_from_the_place_not_the_area_inside_it(self) -> None:
        """
        Takes the cid from the place itself instead of an area listed inside it

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        # 16621015502382073823 is South Hill, which this link listed first
        self.assertEqual(parse_maps_url(self.ASTORIA_URL)["cid"],
                         "7728731697438833865")

    def test_the_cid_comes_from_the_place_not_its_street_address(self) -> None:
        """
        Takes the cid from the place itself instead of its street address

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        # 1962070473184009699 is "325 W 33rd St", listed first here
        self.assertEqual(parse_maps_url(self.HOTEL_URL)["cid"],
                         "1999616141517410095")

    def test_a_link_naming_one_thing_is_unaffected(self) -> None:
        """
        Leaves a link that names only one thing unchanged

        Args:
            None

        Returns:
            None
        """
        from services.importers import parse_maps_url

        parsed = parse_maps_url(FOREST_PARK_URL)
        self.assertEqual(parsed["cid"], "1749355818894274894")
        self.assertAlmostEqual(parsed["lat"], 40.7041875)


class ReAddingAPlaceYouAlreadyHaveTest(QuickAddTestBase):
    """
    Covers pasting a link for a place already in the library. It matches
    on the cid both links carry, so nothing new is created, which used to read
    as "the add did nothing" while quietly rewriting the place that was
    already there (2026-09-06).
    """

    def setUp(self) -> None:
        """
        Seeds an existing accepted place with a summary and a search index row before each test

        Args:
            None

        Returns:
            None
        """
        super().setUp()
        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, cid, lat, lng, review_status)"
                " VALUES ('Forest Park', 'forest-park', '1749355818894274894',"
                "         40.7041875, -73.8420625, 'accepted')"
            )
            self.place_id = conn.execute(
                "SELECT id FROM places WHERE name = 'Forest Park'").fetchone()["id"]
            # The real source of truth for a summary. See
            # google_details.sync_place_search_text(), which reads it
            # from here (not from whatever places_fts already holds) on
            # every reindex
            conn.execute(
                "INSERT INTO enrichment (place_id, summary) VALUES (?, ?)",
                (self.place_id, "a big park in Queens"),
            )
            conn.execute(
                "INSERT INTO places_fts (rowid, name, note, summary, google_text)"
                " VALUES (?, 'Forest Park', '', 'a big park in Queens', '')",
                (self.place_id,),
            )
            conn.commit()

    def _add(self, url):
        """
        Logs a save for a URL and posts it to the add route

        Args:
            url (str): The Maps URL to log and add

        Returns:
            flask.wrappers.Response: The response from the add post
        """
        self._login()
        with self.app.app_context():
            save_id = quick_saves.log_save(get_db(), url, list_hint="NYC Parks")
        return self.client.post("/manage/quick-add/%d/add/" % save_id,
                                data={"list_name": "NYC Parks"})

    def test_no_second_copy_is_created(self) -> None:
        """
        Creates no second copy when a place you already have is re-added

        Args:
            None

        Returns:
            None
        """
        self._add(FOREST_PARK_URL)

        with self.app.app_context():
            count = get_db().execute("SELECT COUNT(*) FROM places").fetchone()[0]
        self.assertEqual(count, 1)

    def test_the_screen_says_it_was_already_there(self) -> None:
        """
        Tells the user the place was already saved

        Args:
            None

        Returns:
            None
        """
        resp = self._add(FOREST_PARK_URL)

        # unquote_plus, not unquote, because the query string spells spaces "+"
        from urllib.parse import unquote_plus
        self.assertIn("Already in your library", unquote_plus(resp.headers["Location"]))

    def test_the_list_still_lands_on_the_place_you_already_had(self) -> None:
        """
        Adds the list to the place you already had

        Args:
            None

        Returns:
            None
        """
        self._add(FOREST_PARK_URL)

        with self.app.app_context():
            names = [r["name"] for r in get_db().execute(
                "SELECT l.name FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
                " WHERE pl.place_id = ?", (self.place_id,))]
        self.assertEqual(names, ["NYC Parks"])

    def test_the_pasted_links_pin_wins_on_a_re_add(self) -> None:
        """
        Refreshes the place from the pasted link on a re-add without wrecking its coordinates

        Args:
            None

        Returns:
            None
        """
        self._add(FOREST_PARK_URL)

        with self.app.app_context():
            place = get_db().execute(
                "SELECT lat, lng, review_status FROM places WHERE id = ?",
                (self.place_id,)).fetchone()

        self.assertAlmostEqual(place["lat"], 40.7041875)
        self.assertAlmostEqual(place["lng"], -73.8420625)
        self.assertEqual(place["review_status"], "accepted")

    def test_a_bare_cid_link_does_not_wipe_the_name_out_of_search(self) -> None:
        """
        Keeps the name and summary in the search index when a bare cid link is re-added

        Args:
            None

        Returns:
            None
        """
        self._add("https://www.google.com/maps?cid=1749355818894274894")

        with self.app.app_context():
            row = get_db().execute(
                "SELECT name, summary FROM places_fts WHERE rowid = ?",
                (self.place_id,)).fetchone()
            hits = [r[0] for r in get_db().execute(
                "SELECT rowid FROM places_fts WHERE places_fts MATCH 'Forest Park'")]

        self.assertEqual(row["name"], "Forest Park")
        self.assertIn(self.place_id, hits)
        # sync_place_search_text() reads the summary from the enrichment
        # table on every reindex, so it survives rather than getting
        # blanked
        self.assertEqual(row["summary"], "a big park in Queens")


if __name__ == "__main__":
    unittest.main()
