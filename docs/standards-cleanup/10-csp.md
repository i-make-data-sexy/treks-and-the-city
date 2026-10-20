# Step 10: Content Security Policy

Branch: `standards-csp`

## Decisions this step reads

Decision 27 (self-hosting the Google Fonts) and decision 28 (how the policy is turned on), from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

No policy is set, as a header or a meta tag, on either server (checked 2026-10-20). After step 9 the templates hold no inline code apart from JSON data scripts, so a strict policy is possible. The app loads no Google Tag Manager or other analytics, so no nonce is needed.

The app loads its two fonts (Mulish and Playfair Display) from a Google Fonts `<link>` in the base template. Cloudflare's Automatic Platform Optimization rewrites every Google Fonts link under `www.annielytics.com` into an inline `<style>` (see `~/.claude/rules/design/self-host-google-fonts.md`), which an enforced policy without `'unsafe-inline'` blocks. AI Strategy and Cloud Kingdom lost their fonts in production that way. The fonts have to be served from the app before the policy is enforced, and nothing in a local or server-side test sees the problem since neither goes through Cloudflare.

The external hosts the pages reach, from the code:

| Host | For |
|---|---|
| `cdnjs.cloudflare.com` | Leaflet 1.9.4 (script and stylesheet) and mark.js 8.11.1 |
| `server.arcgisonline.com` | Map tiles (`app.js`, Esri imagery) |
| `fonts.googleapis.com`, `fonts.gstatic.com` | The fonts, until decision 27 removes them |
| `accounts.google.com` | The Google Sign-In redirect (a navigation, which a policy does not restrict) |

The browser walk will find anything the code reading missed, such as Google place photos shown on a listing. The service worker (`/sw.js`) and the manifest need `worker-src 'self'` and `manifest-src 'self'`.

## The changes

1. Per decision 27a, self-host the fonts exactly as the rule's "The fix" describes: fetch the CSS with a Chrome user agent, download each woff2 with `curl` into `static/fonts/<family>/`, write `static/css/fonts.css` with relative URLs, and swap the link and both preconnects for one `fonts.css` link at the same position. Add the rule's two tests. Add the new font files to the service worker's precache list only if the shell needs them offline, and bump its cache name if the list changes.
2. Build `scripts/csp-walk/`, modeled on AI Strategy's and Cloud Kingdom's, a Playwright walk of every page signed out, signed in, and signed in as admin, that collects every policy violation.
3. Add the policy to `services/security.py` beside the step 2 headers: `default-src 'self'`, `script-src 'self' https://cdnjs.cloudflare.com`, `style-src 'self' https://cdnjs.cloudflare.com`, `img-src 'self' data: https://server.arcgisonline.com` plus any image host the walk finds, `font-src 'self'`, `connect-src 'self'`, `worker-src 'self'`, `manifest-src 'self'`, `form-action 'self'`, `base-uri 'self'`, `object-src 'none'`, and `frame-ancestors` to match decision 8.
4. Per decision 28a, enforce it (`Content-Security-Policy`, not Report-Only) once the walk logs zero violations.
5. Add a test that the header is present, enforced, and carries no `'unsafe-inline'` or `'unsafe-eval'`.

The samples are `services/security.py` for Python, `static/css/fonts.css` for CSS, and `templates/main/base.html` for the templates (the font link swap).

## Done when

A browser walk of every page logs zero violations, the fonts load from the app (on staging, `[...document.fonts].map(f => f.family + ' ' + f.status)` lists both families as `loaded`), the suite and browser test pass, the screenshot diff shows no change, and every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit. To drop only the policy, revert its commit and keep the self-hosted fonts, which work with or without it.

## Paste-ready prompt: build and stage

```
Run step 10 (Content Security Policy) of the Treks and the City standards
cleanup, following docs/standards-cleanup/10-csp.md exactly. Read
docs/standards-cleanup/README.md and
~/.claude/rules/design/self-host-google-fonts.md first, and open AI
Strategy's leaderboard_assistant/scripts/csp-walk/ as the model for the
walk. Decisions 27, 28, and 8 apply; stop if any is
blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 9 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-csp. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline.
3. Sample-file review gate (CSS): self-host the fonts per decision
   27, writing static/css/fonts.css. Give me a clickable link, a
   short summary, and the git diff command, then STOP until I approve.
4. Sample-file review gate (HTML): swap the Google Fonts link and its two
   preconnects in templates/main/base.html for the fonts.css link. Prove
   it with the screenshot diff (identical). Give me a clickable link, a
   short summary, and the git diff command, then STOP until I approve.
5. Build scripts/csp-walk/ and run it with no policy, to list every host
   the pages reach.
6. Sample-file review gate (Python): add the policy to
   services/security.py per the step file and decision 28, with
   its test. Run the walk again (zero violations). Give me a clickable
   link, a short summary, the walk result, and the git diff command, then
   STOP until I approve.
   If the font files join the service worker's precache list, static/js/sw.js
   is its own JavaScript sample: give me a clickable link and the git diff
   command, and STOP until I approve.
7. Run the full suite, the browser test, the walk, the screenshot diff,
   and check_format.py and check_style.py on every changed file, each
   gated on its exit code.
8. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-csp
   (never by hand). Check the header with curl -sI against 127.0.0.1:8027
   with the production Host header, and run the staging health check from
   the README.
9. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/10-csp.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 10 report. It needs no edits.

```
Ship step 10 (Content Security Policy) of the Treks and the City
standards cleanup to production, following docs/standards-cleanup/10-csp.md
and the rules in docs/standards-cleanup/README.md. This is my go-ahead
for step 10 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-csp and confirm it passes,
   gating on the exit code.
2. Merge standards-csp to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, check the
   header with curl -sI against 127.0.0.1:8028 with the production Host
   header, and run the production health check from the README.
4. Purge Cloudflare's cache for /tools/treks-and-the-city/ if the APO
   still serves the old HTML, and write the PCI change-log row for the
   Cloudflare purge into the Google Sheet if you purge.
5. Ask me to open the home page in a browser console and run
   [...document.fonts].map(f => f.family + ' ' + f.status), and confirm
   both families read loaded and the console shows no policy violations.
6. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
7. Mark step 10 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
8. Tell me the next step is step 11, whose prompt is at the bottom of
   docs/standards-cleanup/11-layout.md.
```
