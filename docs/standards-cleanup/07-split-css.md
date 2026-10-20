# Step 7: Split the CSS

Branch: `standards-split-css`

## Background

The standard caps a stylesheet at 800 lines. Two of the four are over it (counted 2026-10-20, before step F1 reformats them):

| File | Lines |
|---|---|
| `static/css/app.css` | 5,952 |
| `static/css/chat.css` | 946 |
| `static/css/components.css` | 198 |
| `static/css/variables.css` | 138 |

Two things make this split touch more than the CSS:

- The service worker precaches the shell by file name. `static/js/sw.js` lists `static/css/variables.css` and `static/css/app.css` in `SHELL_ASSETS`. Once `app.css` is split, that list has to name the new files, and `CACHE_NAME` has to go from `treks-v8` to `treks-v9` so phones that installed the app pick up the new list.
- The base template links the stylesheets, and cascade order matters. The new `<link>` tags go in the order the rules sat in `app.css`, so no rule moves past one it used to follow.

## The changes

1. Split `app.css` by concern into files of 800 lines or fewer, keeping every rule in its original order across the files: base (reset, body, type, links, buttons), layout (the v2 wrapper, header, footer), components the pages share (cards, chips, pills, badges, the options menu), the map, the filters and search, quick add and tagging, the detail pages, and the responsive block. Name the files for what they hold, and keep `variables.css` and `components.css` as they are or fold `components.css` into the components file if that reads better.
2. Split `chat.css` the same way, into the chat page's layout and its message components.
3. Link the new files in the base template (and the chat template) in cascade order, each through the app's static versioning helper.
4. Update `SHELL_ASSETS` in `sw.js` to the new file names, and bump `CACHE_NAME` to `treks-v9`.
5. Re-run `format_css.py` on every new file, and give each its own About This File section.

The samples are `static/css/app.css` and its replacement files for CSS (the split that carries the step), `templates/main/base.html` for the templates (the link order, at the path step 4 moved it to), and `static/js/sw.js` for JavaScript (a single file, so it is its own sample).

## Proving it

- The concatenation of the new files, in link order, equals the old file once whitespace and comments are stripped (`verify_equivalent.py css` against a concatenation).
- `scripts/screenshot-diff/run.sh main standards-split-css` reports no changed pixels, signed in and signed out.
- The browser test passes, and a fresh browser profile installs the service worker as `treks-v9` and caches every listed file (no 404 in the install).
- A test fails on any tracked CSS file of more than 800 lines.

## Done when

No CSS file runs to more than 800 lines, the screenshot diff shows no change, the service worker installs cleanly, and every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit. The old `treks-v8` worker reinstalls from the reverted `sw.js` since a revert to a byte-different file triggers an update too.

## Paste-ready prompt: build and stage

```
Run step 7 (split the CSS) of the Treks and the City standards cleanup,
following docs/standards-cleanup/07-split-css.md exactly. Read
docs/standards-cleanup/README.md first.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 6 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-split-css. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline.
3. Sample-file review gate (CSS): split static/css/app.css per the step
   file and prove the concatenation is equivalent. Give me a clickable link
   to each new file, a short summary of what went where and why, and the
   git diff command, then STOP until I approve. Then split chat.css.
4. Sample-file review gate (HTML): update the base template's links in
   cascade order. Give me a clickable link, a short summary, and the git
   diff command, then STOP until I approve. Then update the chat template.
5. Sample-file review gate (JavaScript): update SHELL_ASSETS in
   static/js/sw.js and bump CACHE_NAME to treks-v9. Give me a clickable
   link, a short summary, and the git diff command, then STOP until I
   approve.
6. Add the 800-line test. Prove it: the concatenation check, the
   screenshot diff, the browser test, a clean service-worker install in a
   fresh profile, the full suite, and check_format.py and check_style.py
   on every changed file, each gated on its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-split-css
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/07-split-css.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 7 report. It needs no edits.

```
Ship step 7 (split the CSS) of the Treks and the City standards cleanup
to production, following docs/standards-cleanup/07-split-css.md and the
rules in docs/standards-cleanup/README.md. This is my go-ahead for step 7
only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-split-css and confirm it
   passes, gating on the exit code.
2. Merge standards-split-css to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R), and on my phone to close
   and reopen the installed app once, so the treks-v9 worker takes over.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 7 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step 7B, whose prompt is at
   the bottom of docs/standards-cleanup/07b-split-javascript.md.
```
