# Step 1: Tests

Branch: `standards-tests`

Every later step leans on this suite to prove it changed nothing, so it comes first. Follow `~/.claude/rules/coding/add-smoke-tests.md`.

## Decisions this step reads

Decision 2 (the bug the revert-and-fail proof uses) and decision 3 (the browser test and the screenshot harness), from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Measured on 2026-10-20:

- 26 test modules, 16,189 lines, 559 tests, all written as `unittest` classes and run with pytest. The largest are `tests/test_chat.py` (3,305 lines) and `tests/test_quick_add.py` (2,990).
- 558 pass and 1 fails: `tests/test_tag_review_queue.py::TagPlaceCommitButtonTest::test_commit_button_links_to_the_next_place_in_the_queue` (line 423). The word "Commit" is no longer in the rendered `/listing/bare-apple-cafe/edit`, so either the template lost the button or the test kept an old label. A full run takes about 9.5 minutes.
- There is no `conftest.py` and no `pytest.ini`. Every module inserts the repo root into `sys.path` and imports `create_app` from `app`.
- The import-time trap: importing `app` runs `app = create_app()` at module level against `.env`'s `DATABASE_PATH` (locally `data/places.db`, your real library). That boot backs the database up, runs the schema setup, seeds the tags, and restores the list selections, on the live file, every time the suite starts. Nothing isolates it, which is also why `data/backups/` holds 20 copies (95 MB).
- 71 URL rules. The route list in the README groups them by who may reach them: public, signed in (either role), and admin.
- No browser test, no Playwright test, no screenshot harness, and no CSP walk. Playwright 1.62.0 is installed in the local venv but listed in no requirements file (step 3 lists it).

## The changes

1. `pytest.ini`, with `testpaths = tests`, a `browser` marker that is skipped unless asked for (`-m browser`), and the test-file pattern the modules use.
2. `tests/conftest.py`, which sets `DATABASE_PATH` and `CHAT_DB_PATH` to fresh copies in a pytest temp folder, a fixed test `SECRET_KEY`, and `FLASK_ENV=testing` (or whatever config the app uses for tests), all before anything imports `app`. Copy the database from a small seeded fixture, never from `data/places.db`. Prove it: `data/places.db` and `data/backups/` have the same modification time and file count before and after a full run.
3. Find why the "Commit" test fails. If the template lost the button, that is a bug, so tell Annie before changing anything. If the label changed on purpose, update the test.
4. Route coverage. List every URL rule no test requests, and add a test for each: public pages return 200, signed-in pages redirect an anonymous visitor to the login, and every admin endpoint refuses both an anonymous visitor and the non-admin role. Lock in today's behavior of `/capture/` (public, writes to the Inbox list), which step 2 changes, so that change shows up as a deliberate test edit.
5. Per decision 3a, an opt-in Playwright test (`-m browser`) that loads the map signed in and signed out, opens a card, applies a filter, and fails on any console error, and `scripts/screenshot-diff/run.sh <base> <branch>`, copied from AI Timeline's harness for a database app (`~/Dropbox/Annielytics/Code/Python/AI Timeline/scripts/screenshot-diff/`). It seeds SQLite from the fixture, captures every page signed in and signed out at 375, 768, 1024, and 1440 wide, and diffs the two refs. Every later step uses it.
6. The revert-and-fail proof, per decision 2a, uses deleted listings coming back after a sync (the keep-deleted-listings and tombstone fixes). Add a test that a deleted listing stays deleted through a sync, then revert the fix on a scratch branch, show the new test failing, and restore it.

The samples are `tests/conftest.py` for Python (the isolation every other test depends on) and `scripts/screenshot-diff/run.sh` for the shell script.

## Done when

`venv/bin/python3 -m pytest` passes with no failures, `venv/bin/python3 -m pytest -m browser` passes, the live `data/places.db` is untouched by a run, every URL rule has a test, the screenshot harness reports `main` against itself as identical, and the revert-and-fail proof works.

## Rollback

Revert the merge commit. Tests change no app behavior.

## Paste-ready prompt: build and stage

```
Run step 1 (tests) of the Treks and the City standards cleanup, following
docs/standards-cleanup/01-tests.md exactly. Read
docs/standards-cleanup/README.md, CLAUDE.md, and
~/.claude/rules/coding/add-smoke-tests.md first. Decisions 2 and
3 apply; stop if either is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 0 is done (marked in the README). Branch off an
   up-to-date main as standards-tests. Never work on main.
2. Before running anything, note the modification time and file count of
   data/places.db and data/backups/. Do not run the suite until the
   conftest isolation exists since importing app writes to the live
   database.
3. Sample-file review gate (Python and pytest.ini): write pytest.ini and
   tests/conftest.py per the step file, then run the suite and prove
   data/places.db and data/backups/ did not change. Give me a clickable
   link to tests/conftest.py, a short summary, the pass and fail counts,
   and the git diff command, then STOP until I approve.
4. Find why the Commit test fails. If the template lost the button, tell
   me and STOP. If the label changed on purpose, update the test.
5. Add the route coverage tests and the /capture/ lock-in, a commit per
   area.
6. Sample-file review gate (shell): build scripts/screenshot-diff/run.sh
   from AI Timeline's harness per decision 3a, and show that main
   against main comes back identical. Give me a clickable link, a short
   summary, and the git diff command, then STOP until I approve. Then add
   the browser test.
7. Do the revert-and-fail proof per decision 2a (a deleted listing
   coming back after a sync) and paste both runs.
8. Run the full suite and the browser test, and check_style.py on every
   new file, each gated on its exit code.
9. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-tests
   (never by hand), and run the staging health check from the README
   against 127.0.0.1:8027.
10. Report what you verified and how, and STOP. Do not merge to main or
    touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/01-tests.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 1 report. It needs no edits.

```
Ship step 1 (tests) of the Treks and the City standards cleanup to
production, following docs/standards-cleanup/01-tests.md and the rules in
docs/standards-cleanup/README.md. This is my go-ahead for step 1 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-tests and confirm it
   passes, gating on the exit code.
2. Merge standards-tests to main and push.
3. Both server checkouts show the tracked .env.example as deleted, which
   would block any later pull that changes it. In ~/apps/treks-and-the-city
   and ~/apps/staging/treks-and-the-city, run
   git checkout -- .env.example and confirm git status shows it restored.
4. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 1 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Tell me the next step is step 2, whose prompt is at the bottom of
   docs/standards-cleanup/02-security.md.
```
