# Step 4: Root Files and Folder Layout

Branch: `standards-root-files`

## Decisions this step reads

Decisions 21 (the runtime-written `taxonomy.json`), 22 (server clutter and logs), and 23 (the documents at the root), from `docs/standards-cleanup/README.md`. Stop if any is blank.

## Background

The baseline keeps only `app.py`, `wsgi.py`, the requirements files, `pytest.ini`, `.env.example`, and dotfiles at the root, with every other Python module in `services/` and the templates and static files in root folders of their own, the way AI Strategy's `leaderboard_assistant` is laid out. Checked on 2026-10-20:

- Tracked at the root: `.env.example`, `.gitignore`, `CLAUDE.md`, `DEPLOY.md`, `README.md`, `app.py`, `config.py`, `kickoff-google-enrichment.md`, `requirements.txt`, `taxonomy.json`, and `wsgi.py`.
- `config.py` belongs in `services/`.
- `kickoff-google-enrichment.md` is a pasted kickoff prompt from commit 4117903.
- `taxonomy.json` is read at boot through `app.root_path` and rewritten by the admin tag screens (add, rename, delete, reseed, in `services/tags.py:155`, `219`, and `264`). On the servers that means the app writes into a tracked file in its own git checkout, so a tag edit on production would make the next `scripts/deploy.py` pull fail, and staging and production can hold different taxonomies while sharing one database.
- The templates live inside the blueprint packages (`blueprints/main/templates/main/`, `blueprints/auth/templates/auth/`, `blueprints/chat/templates/chat/`), so each blueprint package mixes Python with templates. There are 48 template files.
- `DEPLOY.md` is the generic template. It describes PostgreSQL and Firebase, while this app runs SQLite and Authlib Google Sign-In, and it labels ports 8027 and 8028 "reserved, unused" though both are live. It also gives manual deploy steps that `CLAUDE.md` forbids in favor of `scripts/deploy.py`.
- On the servers (untracked, so git never sees it):
  - Staging's `data/backups/` holds 200 database copies (694 MB, 2026-09-03 to 2026-10-04), production's holds 3 (14 MB), written by `scripts/deploy.py` before each restart and never pruned.
  - `~/apps/shared/treks-and-the-city/` holds 20 copies in `backups/` (2026-09-06 to 2026-10-10) and `places.db.bak-before-link-sweep-20261004-131958`.
  - Production holds `data/manual_backups/places.db.pre-carryover-20260901-154423` (2.6 MB, untracked) and the stale `data/places.db-shm` and `data/places.db-wal` from before the database moved to the shared folder.
  - Production's `logs/access.log` is 36.5 MB, 142,285 lines since 2026-09-01, never rotated. No logrotate rule mentions this app.
  - The nightly backup already covers the shared database, the chat database, the `.env`, and the shared `list_selections.json`, keeping 3 copies on the server and a dated set offsite, so the ad hoc copies are not the only backup.

## The changes

1. Move `config.py` to `services/config.py` and update every import (app, wsgi, tests, scripts).
2. Move the templates to `templates/main/`, `templates/auth/`, and `templates/chat/` at the root, keeping every template name the code passes to `render_template` the same, and point the app's template folder there.
3. Per decision 21a, keep the tracked `taxonomy.json` as the seed, moved to `data/taxonomy.json`, and have the admin tag screens read and write a live copy beside the database (the shared folder on the servers, `data/` locally), seeded from the tracked file when the live copy is missing, the way `services/lists.py` already handles the list selections. On first boot on each server, the live copy starts from the seed, so confirm the tag shelves match before and after.
4. Per decision 23a, keep `README.md`, `CLAUDE.md`, and `DEPLOY.md` at the root, allowlisted in the guard test, delete `kickoff-google-enrichment.md` (it stays in git history), and rewrite `DEPLOY.md` to match this app (SQLite, Authlib, the shared database, `scripts/deploy.py`, ports 8027 and 8028 in use).
5. Add the root guard test (fails on any root file outside the allowlist) and the layout test (fails on a `.py` file under `templates/` or `static/`, or a template inside a Python package).
6. Per decision 22a, have `scripts/deploy.py` keep only the newest 5 pre-deploy copies in each checkout's `data/backups/`, delete the shared copies older than the nightly backups, `places.db.bak-before-link-sweep-20261004-131958`, production's `data/manual_backups/`, and its stale `data/places.db-shm` and `-wal`, and add `/etc/logrotate.d/treks-and-the-city` rotating both checkouts' `logs/*.log` and keeping 365 rotations. The logrotate rule gets a row in the PCI change log.
7. Re-run step 0's Dropbox ignore commands since the moves create new `__pycache__` folders.

The samples are `app.py` for Python (where the config import and the template folder change) and `templates/main/base.html` for the templates (the first file moved, to show the render name is unchanged).

## Done when

The root guard test fails on any other root file, the layout test fails on a `.py` file under `static/` or `templates/`, every page renders the same through the test client, the full suite and browser test pass, and every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit. Server tidying under 22 deletes only copies the nightly backup already holds, and the logrotate rule is removed with `sudo rm /etc/logrotate.d/treks-and-the-city`, logged in the PCI sheet.

## Paste-ready prompt: build and stage

```
Run step 4 (root files and folder layout) of the Treks and the City
standards cleanup, following docs/standards-cleanup/04-root-files.md
exactly. Read docs/standards-cleanup/README.md and CLAUDE.md first.
Decisions 21a, 22a, and 23a apply.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 3 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-root-files. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Render every page through the
   test client, signed in and signed out, into the session scratchpad.
3. Sample-file review gate (Python): move config.py to services/config.py
   and point the template folder at the root templates/ folder in app.py.
   Give me a clickable link to app.py, a short summary, and the git diff
   command, then STOP until I approve. Then update every other import.
4. Sample-file review gate (HTML): move templates/main/base.html first
   and prove its render is unchanged. Give me a clickable link, a short
   summary, and the git diff command, then STOP until I approve. Then move
   the rest.
5. Apply decision 21a and add the root guard and layout tests, a
   commit each. Sample-file review gate (Markdown): per decision 23a,
   rewrite DEPLOY.md for this app and delete kickoff-google-enrichment.md.
   Give me a clickable link to DEPLOY.md, a short summary, and the git
   diff command, then STOP until I approve. The pre-deploy pruning in
   scripts/deploy.py is Python, so it follows the app.py sample.
6. Re-render every page and compare against step 2, and run the full
   suite, the browser test, and check_format.py and check_style.py on every
   changed file, each gated on its exit code. Re-run step 0's Dropbox
   ignore commands.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-root-files
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
8. Per decision 22a, list exactly what you will delete on the
   staging server and its size, and STOP until I approve. Then delete it,
   add the logrotate rule, run
   sudo logrotate -d /etc/logrotate.d/treks-and-the-city, and write the PCI
   change-log row into the Google Sheet, reading it back.
9. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/04-root-files.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 4 report. It needs no edits.

```
Ship step 4 (root files and folder layout) of the Treks and the City
standards cleanup to production, following
docs/standards-cleanup/04-root-files.md and the rules in
docs/standards-cleanup/README.md. This is my go-ahead for step 4 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-root-files and confirm it
   passes, gating on the exit code.
2. Merge standards-root-files to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
   Confirm the tag shelves still show every tag.
4. Per decision 22a, list exactly what you will delete on
   production and in the shared folder and its size, and wait for my
   go-ahead. Then delete it, and write the PCI change-log row for any
   logrotate change into the Google Sheet, reading it back.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 4 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Tell me the next step is step 6, whose prompt is at the bottom of
   docs/standards-cleanup/06-comment-style.md.
```
