# Step 9: Inline Code

Branch: `standards-inline-code`

Every executable script and every style in the templates moves to a file, so step 10's policy can forbid inline code outright.

## Background

Counted on 2026-10-20 across the 47 templates (paths as they stood before step 4 moved them to `templates/`):

| Kind | Count | Where |
|---|---|---|
| `<style>` blocks | 0 | |
| `on*=` handlers | 0 | |
| Executable `<script>` blocks | 1 | `main/link_sweep.html`, an 84-line function (lines 131 to 214) that runs the link sweep dashboard |
| `style=` attributes | 2 | `main/_star_rating.html:11` sets `--fill` from the Google rating, and `main/tag_place.html:23` sets a progress bar's width |
| Data scripts | 6 | `type="application/json"` in `map.html` (3), `list_detail.html`, and `chat.html`, and `application/ld+json` in `map.html` and `place.html` |

Data scripts are not executed, so they stay. Both `style=` attributes carry a value from the server, which a policy without `'unsafe-inline'` in `style-src` blocks, so each moves to a data attribute that a script applies through the CSSOM (`element.style.setProperty`), which a policy allows.

No template compiles JSX in the browser or loads a development build. The external scripts are Leaflet 1.9.4 and mark.js 8.11.1 from cdnjs, both minified releases.

## The changes

1. Move the link sweep script to `static/js/link-sweep.js`, loaded only on that page through the static versioning helper, with any server values it read from Jinja passed in a JSON data script or data attributes.
2. Replace the two `style=` attributes with `data-fill` and `data-percent`, and set the properties from a small shared script.
3. Add a test that fails on any `<style>` block, `style=` attribute, `on*=` attribute, or `<script>` without `src` whose type is not JSON or JSON-LD, in any template.

The samples are `templates/main/link_sweep.html` for the templates, `static/js/link-sweep.js` for JavaScript, and the new test for Python.

## Done when

The test fails when any inline code is added back, the link sweep dashboard, the star ratings, and the tagging progress bar look and work as before (screenshot diff and browser test), and every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit.

## Paste-ready prompt: build and stage

```
Run step 9 (inline code) of the Treks and the City standards cleanup,
following docs/standards-cleanup/09-inline-code.md exactly. Read
docs/standards-cleanup/README.md first.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 8 (or 8B, if decision 25 chose it) is merged and
   live (marked done in the README). Branch off an up-to-date main as
   standards-inline-code. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline.
3. Sample-file review gate (JavaScript): move the link sweep script to
   static/js/link-sweep.js. Give me a clickable link, a short summary, and
   the git diff command, then STOP until I approve.
4. Sample-file review gate (HTML): update templates/main/link_sweep.html
   to load it. Give me a clickable link, a short summary, and the git diff
   command, then STOP until I approve. Then replace the two style=
   attributes.
5. Sample-file review gate (Python): add the inline-code test and show it
   failing on a planted style= attribute. Give me a clickable link, a
   short summary, and the git diff command, then STOP until I approve.
6. Prove it: the screenshot diff, the browser test (open the link sweep
   dashboard signed in as admin, a place with a star rating, and the
   tagging queue), the full suite, and check_format.py and check_style.py
   on every changed file, each gated on its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-inline-code
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/09-inline-code.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 9 report. It needs no edits.

```
Ship step 9 (inline code) of the Treks and the City standards cleanup to
production, following docs/standards-cleanup/09-inline-code.md and the
rules in docs/standards-cleanup/README.md. This is my go-ahead for step 9
only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-inline-code and confirm it
   passes, gating on the exit code.
2. Merge standards-inline-code to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
5. Mark step 9 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
6. Give me https://www.annielytics.com/tools/treks-and-the-city/admin/link-sweep/
   to spot-check. Then tell me the next step is step 10, whose prompt is
   at the bottom of docs/standards-cleanup/10-csp.md.
```
