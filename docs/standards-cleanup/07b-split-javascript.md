# Step 7B: Split the JavaScript

Branch: `standards-split-js`

Not in the baseline. The audit's largest finding is a 6,556-line `static/js/app.js`, and every step after this one (the inline-code move, the policy, the design rules) has to find its way around that file. This step is placed with the other structure work, right after the CSS split.

## Decisions this step reads

Decision 24 (how to split the scripts), from `docs/standards-cleanup/README.md`. Stop if it is blank.

## Background

Measured on 2026-10-20:

| File | Lines |
|---|---|
| `static/js/app.js` | 6,556 |
| `static/js/chat.js` | 1,089 |
| `static/js/sw.js` | 170 |
| `static/js/link-shortcut.js` | 168 |

`app.js` is already a chain of self-contained sections, each an immediately invoked function under its own banner: the near-me location flow, the sliders, the options panel, the tag chips, the tag shelf summary, the map (from line 2350), the card modal, search this area, and more. They share state through the DOM and a few `window` properties rather than through one closure, which is what makes a split by file safe.

The base template loads Leaflet and mark.js from cdnjs, then `app.js`, then `link-shortcut.js`. The service worker precaches `static/js/app.js` by name in `SHELL_ASSETS`.

## The changes

Under decision 24a:

1. Split `app.js` into plain script files of 1,000 lines or fewer, along its existing section banners, keeping every section in its original order across the files (for example `map.js`, `filters.js`, `options-panel.js`, `near-me.js`, `tagging.js`, `cards.js`). No section is rewritten, and no build step is added.
2. Load the new files from the base template in that same order, each with `defer` only if `app.js` had it, through the static versioning helper.
3. Split `chat.js` the same way if it still runs to more than 1,000 lines once step F2 has formatted it.
4. Update `SHELL_ASSETS` in `sw.js` to the new file names and bump `CACHE_NAME` to the next version after step 7's.
5. Each new file gets its own About This File section and passes `check_format.py`.

The samples are `static/js/app.js` and its replacement files for JavaScript, and `templates/main/base.html` for the templates (the script order).

## Proving it

- The new files, concatenated in load order, equal the old `app.js` once whitespace and comments are stripped (`verify_equivalent.py js` against a concatenation), and `node --check` passes on each.
- The browser test passes, and a browser walk of the home page, a list page, a place page, quick add, and the chat page logs no console errors.
- `scripts/screenshot-diff/run.sh main standards-split-js` reports no changed pixels.
- A fresh browser profile installs the service worker cleanly, with no 404 in the install.
- A test fails on any tracked JavaScript file of more than 1,000 lines.

## Done when

No script runs to more than 1,000 lines, the concatenation is equivalent, the browser test and walk pass, the service worker installs cleanly, and every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit.

## Paste-ready prompt: build and stage

```
Run step 7B (split the JavaScript) of the Treks and the City standards
cleanup, following docs/standards-cleanup/07b-split-javascript.md
exactly. Read docs/standards-cleanup/README.md first. Decision 24
applies; stop if it is blank, and if it is c, mark the step skipped and
stop.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 7 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-split-js. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline.
3. Sample-file review gate (JavaScript): split static/js/app.js along its
   section banners per the step file and prove the concatenation is
   equivalent. Give me a clickable link to each new file, a short summary
   of what went where, and the git diff command, then STOP until I
   approve. Then do chat.js if it runs to more than 1,000 lines, and sw.js.
4. Sample-file review gate (HTML): load the new scripts from
   templates/main/base.html in order. Give me a clickable link, a short
   summary, and the git diff command, then STOP until I approve.
5. Add the 1,000-line test. Prove it: the concatenation check, node
   --check, the browser test and walk, the screenshot diff, a clean
   service-worker install, the full suite, and check_format.py and
   check_style.py on every changed file, each gated on its exit code.
6. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-split-js
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
7. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/07b-split-javascript.md as a lettered to-do,
rather than pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 7B report. It needs no edits.

```
Ship step 7B (split the JavaScript) of the Treks and the City standards
cleanup to production, following
docs/standards-cleanup/07b-split-javascript.md and the rules in
docs/standards-cleanup/README.md. This is my go-ahead for step 7B only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-split-js and confirm it
   passes, gating on the exit code.
2. Merge standards-split-js to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R), and on my phone to close
   and reopen the installed app once, so the new worker takes over.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 7B done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step 8, whose prompt is at
   the bottom of docs/standards-cleanup/08-design-tokens.md.
```
