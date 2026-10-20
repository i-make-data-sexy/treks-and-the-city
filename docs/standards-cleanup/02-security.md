# Step 2: Security

Branch: `standards-security`

Each fix below is independent, so commit them separately. A problem in one can then be reverted without losing the rest.

Staging and production share one database (`~/apps/shared/treks-and-the-city/places.db`), so anything this step writes on staging writes to production's data. None of these fixes changes data, but test `/capture/` with a request that is refused, never one that saves.

## Decisions this step reads

Decisions 4, 5, 6, 7, 8, 9, and 10, from `docs/standards-cleanup/README.md`. Stop if any is blank.

## Background

Checked on 2026-10-20 in the code and against gunicorn on both servers:

- `/capture/` (`main.capture`, `blueprints/main/routes.py` around line 307) takes GET and POST with no login and no CSRF check, and a POST saves a record into an "Inbox" list. It is the `share_target` in `static/manifest.webmanifest`, which is how the installed app on your phone shares a link into Treks. Anyone who finds the URL can write to your library.
- No form in the app carries a CSRF token. The only state check is Authlib's OAuth `state` on the Google callback. The session cookie is `SameSite=Lax`, which stops a cross-site POST from carrying it in current browsers, so this is a defense in depth gap rather than an open door. Admin writes are POSTs to `/places/<id>/...`, `/api/tags/...`, `/review/...`, and the rest.
- `config.py:56` reads `SECRET_KEY` from the environment and falls back to `"dev-only-change-me"`. Both server `.env` files set `SECRET_KEY`, so production is fine today, but a missing line would fall back to a public key without any error.
- `get_config()` defaults `FLASK_ENV` to `"development"`, which loads `DEBUG = True`. Both systemd units set `FLASK_ENV=production`, so the servers are fine, but a unit that lost the line would serve in debug mode. Staging runs `FLASK_ENV=production` too.
- Neither the app nor nginx sets `X-Content-Type-Options`, `X-Frame-Options`, or `Referrer-Policy` (checked on 8027, 8028, and through nginx). The `Server` header reads `nginx/1.18.0 (Ubuntu)`.
- `ProdConfig` already sets `SESSION_COOKIE_SECURE = True`, `HTTPONLY`, and `SameSite=Lax`, with a 30-day lifetime.
- The Google allowlists default to real addresses hardcoded in `config.py:28-29`, overridable from the environment. The comment there says the default is deliberate, so a missing variable keeps the allowlist closed rather than opening it.
- Exception text reaches a response in five places, all behind login: `services/ai_lookup.py:87` through `tagging.search_restroom_ai` (admin), `services/resolver.py` through chat (`chat/routes.py:704`) and quick add (`quick_add.py:300`), both signed in, and `closures.py:47` and `enrich.py:207` through query arguments (admin).
- Both server `.env` files carry `AUTH_USERNAME` and `AUTH_PASSWORD_HASH`, which no code reads (the password login was replaced by Google Sign-In).
- No public debug route exists, and every route is registered once.

## The changes

- 2a, `/capture/`, per decision 4a. Require a signed-in session (either role) and a CSRF check, and keep the share target working for a signed-in phone. A refused share lands on the login page with the shared text kept in the `next` URL, so it is not lost.
- 2b, CSRF, per decision 5a. Add Flask-WTF's `CSRFProtect`, a hidden token in every form, and the `X-CSRFToken` header on every `fetch` POST in the scripts, with the Google callback exempt (Authlib's `state` covers it). Pin Flask-WTF in `requirements.txt`.
- 2c, the secret key, per decision 6a. `ProdConfig` refuses to boot when `SECRET_KEY` is unset or equals the development default, with a clear error. `.env.example` names the variable with no value.
- 2d, the default environment, per decision 7a. `get_config()` defaults to production, and your local `.env` sets `FLASK_ENV=development` (give Annie the line to add).
- 2e, security headers, in a new `services/security.py` with `register_security(app)`, using `setdefault` so a route that sets its own header keeps it: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and `X-Frame-Options: SAMEORIGIN` per decision 8a. The Content Security Policy waits for step 10. Writing it here as its own module means step F7 has no security code to move.
- 2f, the allowlist. Per decision 9a the defaults in `config.py` stay. Add a test that a missing allowlist variable still leaves the list closed.
- 2g, exception text. Per decision 10a the five messages behind login stay as they are, so this step changes nothing there.
- 2h, the stale keys. Give Annie the two lines to delete from each server `.env` by hand. Claude never edits a `.env` with a command.

Tests for each: `/capture/` refuses an anonymous POST without saving, a POST without a token is refused with 400, a production config with no key raises, the headers appear on a public page, a signed-in page, and the 404.

The samples are `services/security.py` for Python (the new module the other fixes follow), the form template with the most forms for HTML (name it in the report), and the script with the most `fetch` POSTs for JavaScript (name it in the report).

## Done when

`curl -sI` against gunicorn on 127.0.0.1:8027 (and 8028 after the ship), with the production Host header, shows `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy` on every public page and the 404, an anonymous POST to `/capture/` saves nothing, and the full suite and browser test pass.

## Rollback

Each fix is its own commit, so `git revert <sha>` undoes one. The `.env` lines Annie deleted were unused, so nothing needs restoring.

## Paste-ready prompt: build and stage

```
Run step 2 (security) of the Treks and the City standards cleanup,
following docs/standards-cleanup/02-security.md exactly. Read
docs/standards-cleanup/README.md and CLAUDE.md first. Decisions 4,
5, 6, 7, 8, 9, and 10 apply;
stop if any is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 1 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-security. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change.
3. Sample-file review gate (Python): write services/security.py (fix 2e)
   and wire register_security(app) into create_app(). Give me a clickable
   link, a short summary, and the git diff command, then STOP until I
   approve. Then do fixes 2a, 2c, 2d, and 2f, one commit each, with their
   tests.
4. For fix 2b, sample-file review gate (HTML): add the CSRF token to the
   template with the most forms. Give me a clickable link, a short summary,
   and the git diff command, then STOP until I approve. Then the rest.
   Sample-file review gate (JavaScript): add the header to the script with
   the most fetch POSTs, give me the same, and STOP until I approve. Then
   the rest.
5. Sample-file review gate (other files): show me the Flask-WTF pin in
   requirements.txt and the SECRET_KEY line in .env.example, each a single
   file of its kind, with a clickable link to each and the git diff
   command, then STOP until I approve. Then give me the exact .env lines
   for fix 2d (local) and fix 2h (both servers). Do not edit any .env
   yourself.
6. Run the full suite, the browser test, and check_style.py on every
   changed file, each gated on its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-security
   (never by hand). Install Flask-WTF in ~/apps/staging/treks-and-the-city
   with venv/bin/python3 -m pip install -r requirements.txt, deploy again
   the same way, and write the PCI change-log row for the package change
   into the Google Sheet, reading it back. Check the headers with curl -sI against 127.0.0.1:8027
   with the production Host header, confirm an anonymous POST to /capture/
   is refused and saves nothing (staging shares production's database),
   and run the staging health check from the README.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/02-security.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 2 report. It needs no edits.

```
Ship step 2 (security) of the Treks and the City standards cleanup to
production, following docs/standards-cleanup/02-security.md and the rules
in docs/standards-cleanup/README.md. This is my go-ahead for step 2 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-security and confirm it
   passes, gating on the exit code.
2. Merge standards-security to main and push.
3. Before deploying, confirm ~/apps/treks-and-the-city/.env has a
   non-empty SECRET_KEY line (grep -c '^SECRET_KEY=.\+' only, never print
   it), or the guarded boot will refuse to start.
4. Install the new pins in ~/apps/treks-and-the-city with
   venv/bin/python3 -m pip install -r requirements.txt, then deploy with
   venv/bin/python3 scripts/deploy.py production. Write the PCI change-log
   row for the package change into the Google Sheet and read it back.
5. Check the headers with curl -sI against 127.0.0.1:8028 with the
   production Host header, and run the production health check from the
   README.
6. Ask me to share a link from my phone into the installed app while
   signed in, to confirm the share target still saves.
7. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
8. Mark step 2 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
9. Tell me the next step is step F1, whose prompt is at the bottom of
   docs/standards-cleanup/f1-css.md.
```
