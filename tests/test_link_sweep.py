# ========================================================================
#   About This File
# ========================================================================

"""
Tests the link-sweep admin screen: proposing, reviewing, and applying
the rewrite of a note's bare address into a [label](url) link.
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



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app                 import create_app
from services.config     import Config
from services.db         import get_db
from services.link_sweep import apply_link_sweep, find_sweep_candidates
from services.link_text  import propose_link_sweep



# ========================================================================
#   Fakes
# ========================================================================

class TestingConfig(Config):
    TESTING       = True
    DATABASE_PATH = None

    WTF_CSRF_ENABLED = False



# ========================================================================
#   Proposing Link Rewrites
# ========================================================================

class ProposeLinkSweepTest(unittest.TestCase):
    """propose_link_sweep() is a pure function, so these need no database."""

    def test_a_labeled_address_keeps_the_label_and_drops_the_colon(self) -> None:
        """
        "Reel: https://..." becomes "Reel [here](https://...)." with a period added

        Args:
            None

        Returns:
            None
        """

        after, changed, urls = propose_link_sweep("Reel: https://example.com/x")
        self.assertTrue(changed)
        self.assertEqual(after, "Reel [here](https://example.com/x).")
        self.assertEqual(urls, ["https://example.com/x"])

    def test_a_label_inside_parens_keeps_the_parens(self) -> None:
        """
        "(pic: https://...)" becomes "(pic [here](https://...))"

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep(
            "Great spot (pic: https://example.com/x).")
        self.assertTrue(changed)
        self.assertEqual(after, "Great spot (pic [here](https://example.com/x)).")

    def test_an_unlabeled_address_is_wrapped_in_place(self) -> None:
        """
        A bare address with no "Label: " lead-in just gets wrapped where it stood

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep("https://example.com/x")
        self.assertTrue(changed)
        self.assertEqual(after, "[here](https://example.com/x).")

    def test_an_unlabeled_reel_domain_address_is_labeled_reel(self) -> None:
        """
        An unlabeled Instagram or Facebook address gets "Reel" as its label

        Args:
            None

        Returns:
            None
        """

        for url in (
            "https://www.instagram.com/reel/abc123/",
            "https://www.facebook.com/share/r/abc123/",
        ):
            after, changed, _ = propose_link_sweep(url)
            self.assertTrue(changed)
            self.assertEqual(after, "Reel [here](%s)." % url)

    def test_an_unlabeled_non_reel_domain_address_stays_bare(self) -> None:
        """
        An unlabeled address on a platform that isn't clearly reels isn't guessed at

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep("https://www.timeout.com/x")
        self.assertTrue(changed)
        self.assertEqual(after, "[here](https://www.timeout.com/x).")

    def test_a_trailing_link_with_more_text_after_it_gets_no_period(self) -> None:
        """
        A period is only added when the link is the last thing in the note

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep(
            "Reel: https://example.com/x and more to say after it")
        self.assertEqual(
            after, "Reel [here](https://example.com/x) and more to say after it")

    def test_an_already_written_link_missing_its_period_gets_one(self) -> None:
        """
        Even a note with no bare address at all gets a period if it ends on a bare link

        Args:
            None

        Returns:
            None
        """

        after, changed, urls = propose_link_sweep("[Video](https://example.com/y)")
        self.assertTrue(changed)
        self.assertEqual(after, "[Video](https://example.com/y).")
        self.assertEqual(urls, [])

    def test_a_label_already_ending_in_here_is_not_doubled(self) -> None:
        """
        A label already ending in "here" links that word instead of adding another

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep("Instructions here: https://example.com/x")
        self.assertEqual(after, "Instructions [here](https://example.com/x).")

    def test_a_long_run_of_prose_before_a_colon_is_not_treated_as_a_label(self) -> None:
        """
        A sentence that happens to end in a colon doesn't get swallowed as the label

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep(
            "Friend highly recommended this cafe by Bryant Park"
            " (pic: https://example.com/x).")
        self.assertTrue(changed)
        self.assertEqual(
            after,
            "Friend highly recommended this cafe by Bryant Park"
            " (pic [here](https://example.com/x)).",
        )

    def test_trailing_sentence_punctuation_stays_outside_the_link(self) -> None:
        """
        The period ending the sentence is not swept into the address

        Args:
            None

        Returns:
            None
        """

        after, changed, urls = propose_link_sweep("Video: https://example.com/x.")
        self.assertEqual(after, "Video [here](https://example.com/x).")
        self.assertEqual(urls, ["https://example.com/x"])

    def test_multiple_addresses_in_one_note_are_each_rewritten(self) -> None:
        """
        A note with two bare addresses gets both of them linked

        Args:
            None

        Returns:
            None
        """

        after, changed, urls = propose_link_sweep(
            "Mango sticky rice: https://a.example.com/x\n\nhttps://b.example.com/y")
        self.assertTrue(changed)
        self.assertEqual(
            after,
            "Mango sticky rice [here](https://a.example.com/x)."
            "\n\n[here](https://b.example.com/y).",
        )
        self.assertEqual(urls, ["https://a.example.com/x", "https://b.example.com/y"])

    def test_a_reels_label_with_two_stacked_addresses_merges_into_one_sentence(self) -> None:
        """
        Reels plus two stacked addresses becomes one sentence

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep(
            "Reels:\nhttps://www.instagram.com/reel/aaa/"
            "\n\nhttps://www.instagram.com/reel/bbb/")
        self.assertEqual(
            after,
            "Reel [here](https://www.instagram.com/reel/aaa/) and "
            "[here](https://www.instagram.com/reel/bbb/).",
        )

    def test_a_redundant_single_address_label_is_dropped(self) -> None:
        """
        "Reel:" above a single now-"Reel here."-labeled address is dropped, not doubled

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep(
            "Reel:\nhttps://www.instagram.com/reel/aaa/")
        self.assertEqual(after, "Reel [here](https://www.instagram.com/reel/aaa/).")

    def test_a_reel_run_on_windows_line_endings_merges_and_keeps_the_paragraph_break(self) -> None:
        """
        A note with \\r\\n line endings merges its "Reels:" run and keeps its lead-in sentence

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep(
            "Fun spot with games and a DJ on Thursdays. \r\n\r\n"
            "Reels: \r\nhttps://www.facebook.com/reel/aaa\r\n"
            "https://www.facebook.com/reel/bbb")
        self.assertEqual(
            after,
            "Fun spot with games and a DJ on Thursdays. \r\n\r\n"
            "Reel [here](https://www.facebook.com/reel/aaa) and "
            "[here](https://www.facebook.com/reel/bbb).",
        )

    def test_an_already_written_link_is_left_exactly_as_it_is(self) -> None:
        """
        A [label](url) link the Ctrl-K editor already wrote doesn't get touched

        Args:
            None

        Returns:
            None
        """

        text = "Adapted from [King Arthur](https://example.com/x)."
        after, changed, urls = propose_link_sweep(text)
        self.assertFalse(changed)
        self.assertEqual(after, text)
        self.assertEqual(urls, [])

    def test_a_mention_is_left_alone(self) -> None:
        """
        An @handle isn't mistaken for something to rewrite

        Args:
            None

        Returns:
            None
        """

        after, changed, _ = propose_link_sweep("Credit @some.handle for the spot.")
        self.assertFalse(changed)
        self.assertEqual(after, "Credit @some.handle for the spot.")

    def test_empty_notes_propose_nothing(self) -> None:
        """
        A blank or missing note has nothing to sweep

        Args:
            None

        Returns:
            None
        """

        for value in (None, ""):
            after, changed, urls = propose_link_sweep(value)
            self.assertFalse(changed)
            self.assertEqual(urls, [])

    def test_a_reel_link_before_a_blank_line_gets_a_period_too(self) -> None:
        """
        A link isn't only "trailing" at the very end of the whole note

        Args:
            None

        Returns:
            None
        """

        after, changed, urls = propose_link_sweep(
            "https://www.instagram.com/reel/C7428OuvqZv/ \n\n"
            "Welcome to Mercer Labs."
        )
        self.assertTrue(changed)
        self.assertEqual(
            after,
            "Reel [here](https://www.instagram.com/reel/C7428OuvqZv/)."
            "\n\nWelcome to Mercer Labs.",
        )
        self.assertEqual(urls, ["https://www.instagram.com/reel/C7428OuvqZv/"])

    def test_a_link_mid_sentence_does_not_get_a_period(self) -> None:
        """
        A link with more text right after it on the same line is untouched

        Args:
            None

        Returns:
            None
        """

        text = "Reel: https://www.instagram.com/reel/abc/ Press R in the elevator."
        after, changed, _ = propose_link_sweep(text)
        self.assertEqual(
            after,
            "Reel [here](https://www.instagram.com/reel/abc/) Press R in the elevator.",
        )



# ========================================================================
#   Sweeping the Database
# ========================================================================

class SweepDatabaseTest(unittest.TestCase):

    def setUp(self) -> None:
        """
        Creates a temporary database with a few places before each test

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config   = type("C", (TestingConfig,), {"DATABASE_PATH": path})
        self.app = create_app(config)

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, note) VALUES "
                "('Bare Link Spot', 'bare-link-spot', 'Reel: https://example.com/x'),"
                "('Already Linked Spot', 'already-linked-spot',"
                " '[Video](https://example.com/y).'),"
                "('No Note Spot', 'no-note-spot', NULL)")
            conn.commit()
            self.bare_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'bare-link-spot'").fetchone()["id"]
            self.linked_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'already-linked-spot'").fetchone()["id"]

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

    def test_find_sweep_candidates_only_returns_places_with_a_bare_address(self) -> None:
        """
        A place whose note already has a written link or no note doesn't show up

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            candidates = find_sweep_candidates(get_db())
            slugs      = [c["slug"] for c in candidates]
            self.assertIn("bare-link-spot", slugs)
            self.assertNotIn("already-linked-spot", slugs)
            self.assertNotIn("no-note-spot", slugs)

    def test_apply_link_sweep_writes_the_rewritten_note(self) -> None:
        """
        Checking a row and applying it saves the proposed text, not the original

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn    = get_db()
            updated = apply_link_sweep(conn, [self.bare_id])
            self.assertEqual(updated, 1)

            row = conn.execute(
                "SELECT note FROM places WHERE id = ?", (self.bare_id,)).fetchone()
            self.assertEqual(row["note"], "Reel [here](https://example.com/x).")

    def test_apply_link_sweep_skips_a_place_with_nothing_to_rewrite(self) -> None:
        """
        Checking an already-linked note's place (however it got checked) changes nothing

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn   = get_db()
            before = conn.execute(
                "SELECT note FROM places WHERE id = ?", (self.linked_id,)).fetchone()["note"]

            updated = apply_link_sweep(conn, [self.linked_id])
            self.assertEqual(updated, 0)

            after = conn.execute(
                "SELECT note FROM places WHERE id = ?", (self.linked_id,)).fetchone()["note"]
            self.assertEqual(after, before)

    def test_applying_a_rewritten_note_drops_it_from_the_next_sweep(self) -> None:
        """
        A note the sweep just rewrote no longer shows up as a candidate

        Args:
            None

        Returns:
            None
        """

        with self.app.app_context():
            conn = get_db()
            apply_link_sweep(conn, [self.bare_id])
            candidates = find_sweep_candidates(conn)
            self.assertNotIn("bare-link-spot", [c["slug"] for c in candidates])



# ========================================================================
#   Link Sweep Route
# ========================================================================

class LinkSweepRouteTest(unittest.TestCase):

    def setUp(self) -> None:
        """
        Builds a temp database, admin client, and one place with a bare address

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        config      = type("C", (TestingConfig,), {"DATABASE_PATH": path})
        self.app    = create_app(config)
        self.client = self.app.test_client()

        with self.app.app_context():
            conn = get_db()
            conn.execute(
                "INSERT INTO places (name, slug, note) VALUES "
                "('Bare Link Spot', 'bare-link-spot', 'Reel: https://example.com/x')")
            conn.commit()
            self.place_id = conn.execute(
                "SELECT id FROM places WHERE slug = 'bare-link-spot'").fetchone()["id"]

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

    def _login(self) -> None:
        """
        Puts an admin role into the test client's session

        Args:
            None

        Returns:
            None
        """

        with self.client.session_transaction() as sess:
            sess["role"] = "admin"

    def test_the_review_screen_redirects_when_logged_out(self) -> None:
        """
        The sweep screen is behind the admin role like every other management route

        Args:
            None

        Returns:
            None
        """

        resp = self.client.get("/admin/link-sweep/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.headers["Location"])

    def test_the_review_screen_shows_the_proposed_rewrite(self) -> None:
        """
        Once signed in, the screen lists the place and its before/after text

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp = self.client.get("/admin/link-sweep/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Bare Link Spot", html)
        self.assertIn("Reel", html)
        self.assertIn("https://example.com/x", html)

    def test_submitting_the_form_rewrites_the_checked_note(self) -> None:
        """
        Posting the place id actually saves the rewritten note

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp = self.client.post(
            "/admin/link-sweep/apply",
            data={"place_id": [str(self.place_id)]},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("updated=1", resp.headers["Location"])

        with self.app.app_context():
            conn = get_db()
            row  = conn.execute(
                "SELECT note FROM places WHERE id = ?", (self.place_id,)).fetchone()
            self.assertEqual(row["note"], "Reel [here](https://example.com/x).")

    def test_submitting_with_nothing_checked_changes_nothing(self) -> None:
        """
        An empty submission is a no-op, not an error

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp = self.client.post("/admin/link-sweep/apply", data={})
        self.assertEqual(resp.status_code, 302)
        self.assertIn("updated=0", resp.headers["Location"])

    def test_qa_box_hides_an_applied_note_and_unhide_all_brings_it_back(self) -> None:
        """
        Ticking QA hides the row without touching the note; Unhide all restores it

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/admin/link-sweep/apply",
                         data={"place_id": [str(self.place_id)]})

        html = self.client.get("/admin/link-sweep/").get_data(as_text=True)
        self.assertIn("Bare Link Spot", html)
        self.assertIn("data-sweep-qa", html)

        resp = self.client.post("/admin/link-sweep/qa/%d" % self.place_id)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True})

        html = self.client.get("/admin/link-sweep/").get_data(as_text=True)
        self.assertNotIn("Bare Link Spot", html)
        self.assertIn("1</span> verified and hidden", html)

        with self.app.app_context():
            note = get_db().execute(
                "SELECT note FROM places WHERE id = ?", (self.place_id,)).fetchone()["note"]
            self.assertEqual(note, "Reel [here](https://example.com/x).")

        resp = self.client.post("/admin/link-sweep/unhide")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("unhidden=1", resp.headers["Location"])

        html = self.client.get("/admin/link-sweep/").get_data(as_text=True)
        self.assertIn("Bare Link Spot", html)

    def test_qa_on_a_missing_place_reports_not_found(self) -> None:
        """
        A QA post for a place id that doesn't exist answers 404, not a crash

        Args:
            None

        Returns:
            None
        """

        self._login()
        resp = self.client.post("/admin/link-sweep/qa/999999")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json(), {"ok": False})

    def test_applied_rows_show_the_pre_sweep_text_as_before(self) -> None:
        """
        Once applied, the row's Before column is the note as it read pre-sweep

        Args:
            None

        Returns:
            None
        """

        self._login()
        self.client.post("/admin/link-sweep/apply",
                         data={"place_id": [str(self.place_id)]})
        with self.app.app_context():
            row = get_db().execute(
                "SELECT link_sweep_before FROM places WHERE id = ?",
                (self.place_id,)).fetchone()
            self.assertEqual(row["link_sweep_before"], "Reel: https://example.com/x")



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()