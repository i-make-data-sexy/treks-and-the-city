# Step 13: URL Prefix

Branch: `standards-url-prefix`

This step goes last because it is the one most able to break a ranked URL without any error to show for it. Every URL must answer exactly as it did before, apart from the canonical changes decision 32 approves.

## Decisions this step reads

Decision 32 (canonical tags) and decision 33 (the dead nginx headers), from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

The app is mounted at `/tools/treks-and-the-city/` on both servers. Checked on 2026-10-20:

1. Gunicorn's `SCRIPT_NAME`. Both systemd units set `Environment="SCRIPT_NAME=/tools/treks-and-the-city"`, so gunicorn strips the prefix before Flask sees the path, routes are registered bare, and `url_for` and `request.script_root` put it back. This is the one mechanism doing the work. A request to the bare port root answers 500 by design, and those `ConfigurationProblem` lines make up most of production's 157 error-log entries.
2. nginx sends `X-Forwarded-Prefix /tools/treks-and-the-city` and `X-Script-Name /tools/treks-and-the-city` in the main location of both `/etc/nginx/sites-available/annielytics.conf` (lines 458 to 479) and `/etc/nginx/sites-available/staging.annielytics.conf` (lines 274 to 318, plus the `manifest.webmanifest` block). Nothing reads either one since the app wires in no `ProxyFix`. The x-script-name-sweep skill covers removing `X-Script-Name`.
3. `config.py` (`services/config.py` after step 4) defines `APPLICATION_ROOT` from the environment with a default of `/`, and neither server `.env` sets it, so it does nothing.
4. The literal prefix appears in no code that builds a URL. It is in comments (`app.py`, `services/auth.py`, `static/js/app.js`, `map.html`), the Google OAuth callback notes in `.env.example`, and the smoke test in `scripts/deploy.py`, which has to name it.
5. The page scripts read the prefix from `<meta name="app-prefix" content="{{ request.script_root }}">`, and the service worker derives it from its registration scope. Both follow `SCRIPT_NAME`, so they need no change.

Canonical tags and robots, from `canonical_url()` in `app.py` and the base template:

- Every page builds its canonical from its own endpoint and path parameters, always `https`, from the request's Host. The filtered search page passes its lists and tags, and drops the page number, viewport, and near-me point.
- The 404 page already empties the canonical block and sets `noindex, follow` (`404.html:16-17`), but its `og:url` still renders, built from the same helper, whose fallback for an unmatched URL is the home page.
- There is no 500 page until step 12 adds one.
- The login page is `noindex, follow`. Every other page defaults to `index, follow` (`base.html:32`), the signed-in and admin pages included (for example, `/listing/<slug>/edit` canonicalizes to itself with `index, follow`). Crawlers reach those only as a redirect to the login, so this is tidiness rather than a leak.
- The canonical is absolute and built from the Host header, so it is correct through nginx (`https://www.annielytics.com/tools/treks-and-the-city/`) and reads `https://127.0.0.1:8028/...` when gunicorn is hit directly. Every server check here sends the production Host header for that reason.

There is no tool that captures the app's URL behavior for a before-and-after comparison.

## The changes

1. Build `scripts/url-list/`. From `/sitemap.xml` plus every route the step 1 suite knows, and their variants (no trailing slash, a filtered search with `?list=` and `?tag=`, a place permalink, the 404, the login page, a signed-in page), record each URL's status code, `Location` header, canonical, `og:url`, and robots meta. It runs against a local server and against gunicorn on the servers over SSH with the production Host header. Capture production and `main` before any change.
2. Per decision 33a, remove `proxy_set_header X-Script-Name` and `proxy_set_header X-Forwarded-Prefix` from every Treks location in both nginx files, following the x-script-name-sweep skill's per-app proof first. Back up each config, run `sudo nginx -t`, reload, and write the PCI change-log row into the Google Sheet.
3. Remove the unused `APPLICATION_ROOT` setting from `services/config.py` and `.env.example`, or document it as unused, whichever the step 1 tests show is safe.
4. Per decision 32a, drop `og:url` from the 404 and the step 12 error page (through a block in the base template that those templates empty), give every signed-in and admin page `noindex`, and keep every other page's canonical as it is.
5. Add tests that the 404 and error pages render no canonical and no `og:url`, that every signed-in and admin page is `noindex`, that every other public page's canonical is absolute and starts with the production prefix under the production Host, and that no non-comment line outside `scripts/deploy.py` contains the literal prefix.

## Done when

The URL list captured after the change matches the one captured before for every URL, apart from the approved canonical change. Run it locally on `main` against the branch, then on staging after the deploy, then on production after the ship. Every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit and redeploy through `scripts/deploy.py`. Restore each nginx config from its backup (`sudo cp <backup> /etc/nginx/sites-available/<file>`, `sudo nginx -t`, `sudo systemctl reload nginx`), and log the rollback in the PCI sheet.

## Paste-ready prompt: build and stage

```
Run step 13 (URL prefix) of the Treks and the City standards cleanup,
following docs/standards-cleanup/13-url-prefix.md exactly. Read
docs/standards-cleanup/README.md and the x-script-name-sweep skill first.
Decisions 32 and 33 apply; stop if either is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 12 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-url-prefix. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change.
3. Sample-file review gate (Python): build scripts/url-list/ and capture
   the URL list on production (gunicorn on 127.0.0.1:8028 over SSH, with
   the production Host header) and on main locally. Give me a clickable
   link to the script, a short summary, the captured list, and the git
   diff command, then STOP until I approve.
4. Sample-file review gate (HTML): per decision 32, add the og:url
   and robots blocks to templates/main/base.html and drop og:url from the
   404. Give me a clickable link, a short summary, and the git diff
   command, then STOP until I approve. Then the error template and the
   signed-in pages.
5. Sample-file review gate (Python): remove the unused APPLICATION_ROOT
   from services/config.py and add the tests. Give me a clickable link, a
   short summary, and the git diff command, then STOP until I approve.
   .env.example is a single file of its kind, so show its change the same
   way and STOP until I approve.
6. Run the full suite, the browser test, the URL list against main, and
   check_format.py and check_style.py on every changed file, each gated on
   its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-url-prefix
   (never by hand). Run the URL list on staging (127.0.0.1:8027). Then,
   per decision 33, show me the exact nginx lines you will remove
   from the staging config, back it up, edit it, run sudo nginx -t,
   reload, rerun the URL list, and write the PCI change-log row into the
   Google Sheet, reading it back.
8. Report what you verified and how, and STOP. Do not merge to main,
   touch the production nginx config, or deploy to production until I
   say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/13-url-prefix.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 13 report. It needs no edits.

```
Ship step 13 (URL prefix) of the Treks and the City standards cleanup to
production, following docs/standards-cleanup/13-url-prefix.md and the
rules in docs/standards-cleanup/README.md. This is my go-ahead for step
13 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-url-prefix and confirm it
   passes, gating on the exit code.
2. Merge standards-url-prefix to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Per decision 33, back up /etc/nginx/sites-available/annielytics.conf,
   remove the two dead headers from the Treks location, run sudo nginx -t,
   reload, and write the PCI change-log row into the Google Sheet, reading
   it back.
5. Run the URL list on production and confirm it matches the capture from
   before, apart from the approved canonical change.
6. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
7. Mark step 13 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
8. Give me https://www.annielytics.com/tools/treks-and-the-city/ and
   https://www.annielytics.com/tools/treks-and-the-city/no-such-page/ to
   spot-check. Then tell me the standards cleanup is finished.
```
