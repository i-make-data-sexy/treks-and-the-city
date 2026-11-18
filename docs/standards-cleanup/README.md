# Treks and the City Standards Cleanup

This folder brings Treks and the City up to the standards AI Strategy reached in October 2026, one step per file. Each step has the background, the exact changes, the "done when" check, a rollback, and two paste-ready prompts at the bottom, one to build and stage and one to ship to production. Run one step per Claude Code session, and let each step reach production before starting the next.

The steps are the fixed list in `~/.claude/skills/app-refactor-audit/baseline.md`, with none dropped, plus one extra step (7B) for what the audit found here. The app has never had a cleanup plan before.

The before numbers below came from running `~/.claude/skills/app-refactor-audit/scripts/audit_app.py` and each step's "done when" command on 2026-10-20, read only, then reading the code and both servers.

## Formatting comes first

Reformatting every CSS, JavaScript, Python, and template file to match AI Strategy is one of the most important parts of this cleanup. AI Strategy is the only app fully reformatted, and every file here has to read the way its files do when the cleanup ends. Formatting steps F1 to F7 run right after step 2, before step 3 or any later step, so every later step works in formatted files and keeps them that way.

Read these before any formatting work:

- The rules: `~/.claude/rules/formatting/code-formatting.md`, with the column rules, the one-line comment rule, the file structure, and the sweep procedure
- The gate: `~/.claude/rules/formatting/format-gate.md`
- The examples: One worked file per language in `~/.claude/formatting-examples/`
- The model files: AI Strategy's own files in `~/Dropbox/Annielytics/Code/Python/AI Strategy/leaderboard_assistant/`, namely `services/filters.py` and `app.py` for Python, `static/css/base.css` and `static/css/components.css` for CSS, `static/js/network.js` and `static/js/page-tools.js` for JavaScript, and `templates/base.html` and `templates/index.html` for templates
- The tools: The formatters, the tidiness audit (`audit_format.py`), the equivalence proof (`verify_equivalent.py`), and the comment tools in `~/.claude/formatting-tools/`
- The handoff: `~/.claude/formatting-tools/HANDOFF-prompt.md`, with the rules AI Strategy's sweep settled and its pitfalls
- The comment style: The annielytics-comment-style skill and its `check_style.py`

Every file in AI Strategy meets these standards, and every file here must meet them too:

- Values line up in columns, and a long line that keeps its column beats a short line that breaks it.
- A comment is one line, a short label of a few words, on its own line above the code. Docstring explanations and each Args and Returns entry are one line too. Only the About This File section runs longer.
- No comment sits inside a block (a CSS rule, an object, or a dict), apart from short group labels in `:root`.
- Every file opens with an About This File section. Python files also follow `filters.py`'s banners (Imports, Global Variables, then one per section) with no loose code.
- Python, JavaScript, and HTML attributes use double quotes.
- Every Python function carries full type hints.
- Comments carry no history, no commented-out code, and no names.

| Step | Covers | Before (audit on 2026-10-20) |
|---|---|---|
| F1 | 4 CSS files, 7,234 lines | No file clean, none with an About section. 350 comments over one line, 369 wordy, 44 inside a rule, 24 history notes, 534 ragged blocks. `app.css` holds 1,119 of the 1,523 findings. F1 also adds the formatting pre-commit hook. |
| F2 | 4 scripts, 7,983 lines | No file clean, none with an About section. 129 uneven runs, 426 comments over one line, 417 wordy, 24 history notes. `app.js` holds 855 of the 1,005 findings. |
| F3 | 101 Python files, 41,344 lines | No file clean, none with an About section. 685 uneven runs, 1,016 comments and docstring entries over one line, 716 wordy, 210 inside a block, 110 history notes. `check_style.py` reports 112. |
| F4 | 47 templates, 5,083 lines | No file clean, none with an About section. 222 comments over one line, 227 wordy, 4 history notes. No HTML comments. |
| F5 | JSON, requirements, editor settings | 3 JSON files, 1 requirements file, no shell scripts, no `.vscode/settings.json`. |
| F6 | Quotes | 162 single-quoted Python strings in 16 files, about 86 in the scripts, about 60 in the templates. |
| F7 | Python structure and type hints, formerly step 5 | 833 functions without a hint. `app.py` mixes setup, filters, context helpers, and routes, and `wsgi.py` builds the app a second time. |

Once a language's F step ships, its files stay formatted for the rest of the cleanup. Every later step runs `python3 -I ~/.claude/formatting-tools/check_format.py` and `check_style.py` on each file it changes, fixes every finding before it commits, and re-runs the formatter where a change moved a column. A step is not done while a file it touched has a finding.

## This app is live, indexed, and shares one database

- The app is public at https://www.annielytics.com/tools/treks-and-the-city/, and its sitemap lists 648 URLs (the home page, every listing, and the filtered list pages). Behavior stays identical unless a step says otherwise, or a decision below approves an intended change.
- It holds your personal places library, with Google Sign-In for you (admin) and one other account, and paid API keys (Anthropic and Google Maps).
- Staging and production share one database, `~/apps/shared/treks-and-the-city/places.db` (since 2026-09-05, per `CLAUDE.md`). A change tried on staging changes production's data. No step in this plan changes data on purpose, and each step that could write (step 2's `/capture/` check, the browser walks) uses requests that are refused or read only.
- Every deploy goes through `scripts/deploy.py`, which backs up the database, pulls, restarts, smoke-tests, and syncs your local library with the server's. Never build the SSH, git, and restart steps by hand.
- The URL work goes last because it is the change most able to break a ranked URL without any error to show for it.

## What the audit found

The script reported 11 findings. Each was checked against the code and both servers.

| Finding | Severity | Verdict |
|---|---|---|
| `tests/test_chat.py` is 3,305 lines | HIGH | Confirmed. One module per feature, routes and helpers mixed. Decision 18. |
| `static/js/app.js` is 6,556 lines | HIGH | Confirmed. A chain of self-contained sections, each its own function under a banner, so it splits cleanly. Steps F2 and 7B, decision 24. |
| `static/css/app.css` is 5,952 lines | HIGH | Confirmed. Steps F1 and 7. |
| No security response headers | MEDIUM | Confirmed. Neither the app nor nginx sets any, on 8027, 8028, or through nginx. Step 2. |
| `tests/test_quick_add.py` is 2,990 lines | MEDIUM | Confirmed. Decision 18. |
| `services/resolver.py` is 2,334 lines | MEDIUM | Confirmed. One concern (matching a place to Google), with long helper chains. Decision 17. |
| `blueprints/main/tagging.py` is 1,893 lines | MEDIUM | Confirmed. Routes only, for the admin tag and list screens. Decision 17. |
| `services/mapview.py` is 1,464 lines | MEDIUM | Confirmed. One concern (building the map's data). Decision 17. |
| `static/js/chat.js` is 1,089 lines | MEDIUM | Confirmed, 89 lines above the 1,000-line limit step 7B sets. Step 7B. |
| No Content Security Policy | LOW | Confirmed, as a header and as a meta tag. Step 10. |
| 26 test modules present | LOW | Confirmed, and more than the script saw: 559 tests, 1 failing, no isolation from the live database. Step 1. |

No finding was a false positive.

## What the review found by hand

- Importing `app` builds the app at module level against `.env`'s `DATABASE_PATH`, which locally is your real `data/places.db`. Every test run backs it up, runs the schema setup, seeds the tags, and restores the list selections on the live file. Step 1.
- 1 of the 559 tests fails: `TagPlaceCommitButtonTest.test_commit_button_links_to_the_next_place_in_the_queue` no longer finds "Commit" on the tag screen. Step 1 finds out whether the template or the test is wrong. A full run takes about 9.5 minutes.
- `wsgi.py` calls `create_app()` again after `app.py` already built the app at import, so every gunicorn worker runs the boot work twice. Step F7, decision 16.
- `/capture/` is public, has no CSRF check, and saves to an "Inbox" list on POST. It is the installed app's share target. Step 2, decision 4.
- No form carries a CSRF token. `SameSite=Lax` cookies blunt a cross-site POST, so this is a missing layer rather than an open door. Step 2, decision 5.
- `SECRET_KEY` falls back to `"dev-only-change-me"` when unset, and `FLASK_ENV` defaults to development (debug on). Both servers set both today. Step 2, decisions 6 and 7.
- Exception text reaches responses in five places, all behind login. Step 2, decision 10.
- Both server `.env` files carry `AUTH_USERNAME` and `AUTH_PASSWORD_HASH`, which nothing reads. Step 2.
- The Google allowlists default to real addresses in `config.py`, on purpose, so a missing variable keeps the list closed. Step 2, decision 9.
- `taxonomy.json` sits at the root, is tracked, and is rewritten by the admin tag screens, so a tag edit on a server writes into its git checkout and would block the next deploy's pull. Staging and production can also hold different taxonomies over one shared database. Step 4, decision 21.
- `data/list_selections.json` is tracked, but the servers read the shared copy beside the database. Production's checkout carries an uncommitted edit to its tracked copy, which a pull that changes the file would collide with. Step F5, decision 15.
- Both server checkouts show the tracked `.env.example` as deleted, which would block a pull that changes it. Step 1's ship restores it.
- Staging's checkout sits on the `fix/back-link-referrer-lost-by-service-worker` branch rather than `main`, though its tree matches `main`. Step 1's ship switches it back.
- The local venv was copied from an old "Google Map Recommender" project: 11 scripts in `venv/bin/`, `pip` among them, point at an interpreter that no longer exists. pytest and Playwright are installed but listed nowhere, and gunicorn is not installed locally. Step 3.
- `pip-audit` reports 4 known vulnerabilities: Flask 3.0.3 (fixed in 3.1.3), python-dotenv 1.0.1 (fixed in 1.2.2), and requests 2.32.3 (two, fixed in 2.32.4 and 2.33.0). Step 3, decision 19.
- 28 second-level packages run unpinned on the servers. Step 3, decision 20.
- The servers hold 200 database copies on staging (694 MB) and 3 on production from `scripts/deploy.py`, 20 more in the shared folder, a pre-carryover copy in production's `data/manual_backups/`, and production's stale `places.db-shm` and `-wal` files. Production's access log is 36.5 MB and has never been rotated. The nightly backup already covers the shared database, the chat database, the `.env`, and the shared selections. Step 4, decision 22.
- `DEPLOY.md` is the generic template (PostgreSQL, Firebase, ports marked unused), and `kickoff-google-enrichment.md` is a pasted kickoff prompt at the root. Step 4, decision 23.
- The templates live inside the blueprint packages. Step 4.
- The fonts load from Google Fonts, which Cloudflare's APO rewrites into an inline `<style>` that an enforced policy blocks. Step 10, decision 27.
- The service worker precaches `app.css` and `app.js` by name, so steps 7 and 7B update its list and bump its cache name.
- The header and footer sit outside any page wrapper, with no `<main>` landmark, and the app has its own header design. The signed-out footer is already pinned with a flex column and a spacer. Step 11, decision 29.
- The tooltip engine already meets the containment rule apart from an explicit `text-align: left`, and `quick-add.html` uses 5 native `title=` tooltips. In-content links have no hover cue, and the footer is a single Log in button. There is no 500 page. Step 12, decisions 30 and 31.
- The prefix runs through gunicorn's `SCRIPT_NAME` alone. nginx's `X-Forwarded-Prefix` and `X-Script-Name` reach nothing, and `config.py`'s `APPLICATION_ROOT` is unset. The 404's `og:url` still renders, and signed-in and admin pages default to `index, follow`. Step 13, decisions 32 and 33.
- Every page render runs five COUNT queries for the review banner. Decision 34.
- `.git`, `.pytest_cache`, and the 8 `__pycache__` folders lack `com.dropbox.ignored`. `venv` has it. No conflicted copies. Step 0.
- `CLAUDE.md` contradicts the house rules in three places: it says to push refactors "straight to staging", that pushing after a merge needs no go-ahead, and it sets a TL;DR template (a code block with bold labels) different from the global one. Decision 11.
- Production's error log holds 157 entries, mostly gunicorn's `ConfigurationProblem` for requests to the bare port root, which is `SCRIPT_NAME` working as designed.
- `main/index.html` is never reached by any route (an earlier search page `main/map.html` replaced), and `main/list-detail.html` is rendered only by `_old_list_detail()` in `blueprints/main/tagging.py`, which nothing calls. `list-detail.html` also crashes if it is ever reached: it builds a URL with `url_for('tagging.tag_place', place_id=place.id)`, but that route takes a `slug` now, a leftover from the slug-based-URL migration. Found and formatted as-is in step F4; no fix is in scope there.

Checked and fine: no tracked `.env` or database file, no public debug route, every route registered once, no `<style>` blocks or `on*=` handlers in the templates, no JSX or development builds, no vendored third-party files, the 404 page renders the app's own template, both server venvs run the same packages on Python 3.11.0rc1, and the nightly and offsite backups cover the app.

## Before numbers

| Step | "Done when" check | Before (2026-10-20) |
|---|---|---|
| 0 | `xattr -p com.dropbox.ignored .git venv` prints 1 for each | `venv` prints 1. `.git`, `.pytest_cache`, and 8 `__pycache__` folders lack it. |
| 1 | `venv/bin/python3 -m pytest` passes, and the revert-and-fail proof works | 558 of 559 pass. No `conftest.py`, no `pytest.ini`, no browser test, no screenshot harness. The suite writes to the live database. |
| 2 | `curl -sI` against gunicorn shows the three headers on every page | None of the three on any page, on either port. |
| F1 to F7 | See "Formatting comes first" | |
| 3 | Every line pinned, `pip-audit` clean, vendored files recorded | All 6 pinned. 4 vulnerabilities in 3 packages. No vendored files. |
| 4 | Root guard and layout tests | 11 tracked root files, 6 more than the allowlist, plus templates inside the blueprint packages. |
| 5 | Retired | Now step F7. |
| 6 | `check_style.py` reports 0 | 112, which step F3 clears. |
| 7 | No CSS file of more than 800 lines, screenshot diff unchanged | 2 above it: `app.css` (5,952) and `chat.css` (946). |
| 7B | No script of more than 1,000 lines | 2 above it: `app.js` (6,556) and `chat.js` (1,089). |
| 8 | `check_raw_values.py` reports zero | 35 hex colors, 57 `rgb()` colors, 173 font sizes, 33 line heights. |
| 9 | A test fails on any inline code | 1 executable script block and 2 `style=` attributes. |
| 10 | A browser walk logs zero violations | No policy, no walk. |
| 11 | The footer rule's gap and tall-window checks pass | Not on the v2 structure. The signed-out footer is pinned by its own method. |
| 12 | Each design rule's checklist passes | Tooltips nearly done, no sweep underline, no 500 page. |
| 13 | The before-and-after URL list matches | One working mechanism plus two dead nginx headers and an unset setting. No URL-list tool. |

## Decisions

Annie took every recommendation on 2026-10-20. The step prompts read these answers and stop if one they need is blank.

1. `data/places.db` in Dropbox (step 0). Your local library is a live SQLite file that Dropbox syncs between your Macs. a) Leave it synced since you run the app on one Mac at a time and `scripts/sync_library.py` reconciles it with the server (recommended). b) Set `com.dropbox.ignored` on `data/` too, and rebuild the library on another Mac with `scripts/sync_library.py`.
   Decision: a (recorded 2026-10-20)
2. The bug the revert-and-fail proof uses (step 1). a) Deleted listings coming back after a sync (the `keep-deleted-listings-deleted` and tombstone fixes), the bug that silently undid your own edits (recommended). b) The back link falling back to the home page (b4a3c8e, the latest fix). c) Claude picks.
   Decision: a (recorded 2026-10-20)
3. The browser test and the screenshot harness (step 1). a) An opt-in Playwright test (`-m browser`) and a screenshot harness copied from AI Timeline's, seeded from a small fixture database, which every later step uses for its proof (recommended). b) Neither, with every later step proved by before-and-after captures by hand.
   Decision: a (recorded 2026-10-20)
4. `/capture/` (step 2). a) Require a signed-in session and a CSRF check, keeping the phone's share target working while you are signed in (recommended). b) Keep it public, and add a CSRF check and a per-address rate limit. c) Leave it.
   Decision: a (recorded 2026-10-20)
5. CSRF protection (step 2). a) Flask-WTF's `CSRFProtect` on every form and `fetch` POST, with the Google callback exempt (recommended). b) A lighter `Origin` header check on every POST in a `before_request` hook. c) Leave it to `SameSite=Lax`.
   Decision: a (recorded 2026-10-20)
6. A missing or default `SECRET_KEY` (step 2). a) Refuse to boot in production, so a misconfigured server fails on staging (recommended). b) Log a warning and carry on.
   Decision: a (recorded 2026-10-20)
7. The default environment (step 2). a) Default to production, with your local `.env` setting `FLASK_ENV=development` (recommended). b) Leave the development default.
   Decision: a (recorded 2026-10-20)
8. `X-Frame-Options` (step 2, and `frame-ancestors` in step 10). a) `SAMEORIGIN` (recommended, unless the app is shown in an iframe somewhere). b) `DENY`. c) Omit it.
   Decision: a (recorded 2026-10-20)
9. The allowlist defaults in `config.py` (step 2). a) Leave them since they keep the list closed when a variable is missing (recommended). b) Move them to the `.env` files and refuse to boot without them.
   Decision: a (recorded 2026-10-20)
10. Exception text behind login (step 2). a) Leave it since only you and one other signed-in account see it and it names the cause (recommended). b) A generic message everywhere, with the detail logged server-side.
    Decision: a (recorded 2026-10-20)
11. `CLAUDE.md`'s conflicts with the house rules (step 0). a) In step 0's docs branch, change "push straight to staging" to the branch, staging, and go-ahead flow, make pushing after a merge to `main` follow your go-ahead, and replace its TL;DR template with a pointer to the global format (recommended). b) Leave `CLAUDE.md` as it is.
    Decision: a (recorded 2026-10-20)
12. How a formatting step reaches production (steps F1 to F7). a) Like every other step, each ships only on your word, with its own ship prompt (recommended). b) Claude ships each F step itself once every proof passes, and stops on any failure or unexplained difference.
    Decision: a (recorded 2026-10-20)
13. A gate that keeps the formatting from drifting back (step F1). a) A pre-commit hook under `scripts/git-hooks/` running `~/.claude/formatting-tools/check_format.py` on the staged files of each finished language, per `format-gate.md`, with step 8 adding its raw-value check (recommended). b) The per-step "done when" check only.
    Decision: a (recorded 2026-10-20)
14. The CSS main column (step F1). a) Cap it at 17 characters (`background-color:`), as Model Safety does, in `scripts/git-hooks/format-css-cap` (recommended). b) The default of 20, as the apps swept before 2026-10-17 use.
    Decision: a (recorded 2026-10-20), changed 2026-10-21 to a fixed main column at 21 in `scripts/git-hooks/format-css-column`, one tab further out than 17, as Daybell Case Search uses
15. The tracked `data/list_selections.json` (step F5). a) Untrack it since each machine keeps its own beside its database, and save production's uncommitted edit to the scratchpad before resetting that copy (recommended). b) Keep it tracked and formatted, and reset production's copy before the deploy.
    Decision: a (recorded 2026-10-20)
16. The second app `wsgi.py` builds (step F7). a) Reuse the app `app.py` builds, so each worker boots once (recommended). b) Leave it.
    Decision: a (recorded 2026-10-20)
17. The large Python modules (step F7). a) Keep `services/resolver.py`, `blueprints/main/tagging.py`, and `services/mapview.py` whole since each holds one concern, and give them `filters.py`'s layout (recommended). b) Split `resolver.py` and `mapview.py` into packages by stage, and `tagging.py` into tag and list route files.
    Decision: a (recorded 2026-10-20)
18. The large test modules (step F7). a) Keep `tests/test_chat.py` and `tests/test_quick_add.py` whole, laid out with a section per feature (recommended). b) Split each into files by feature.
    Decision: a (recorded 2026-10-20)
19. Package versions (step 3). a) Bump only what `pip-audit` names: Flask to 3.1.3, python-dotenv to 1.2.2, and requests to 2.33.0 (recommended). b) Bump every package to its latest release.
    Decision: a (recorded 2026-10-20)
20. The 28 unpinned second-level packages (step 3). a) A `constraints.txt` pinned to what production runs, installed with `-c` everywhere, as AI Timeline's step 3B did (recommended). b) Leave them unpinned.
    Decision: a (recorded 2026-10-20)
21. The runtime-written `taxonomy.json` (step 4). a) Keep the tracked file as the seed in `data/`, and have the admin screens read and write a live copy beside the database (the shared folder on the servers), the way the list selections already work (recommended). b) Move it to `data/` and keep writing the tracked file. c) Leave it at the root.
    Decision: a (recorded 2026-10-20)
22. Server clutter and logs (step 4). a) Keep the newest 5 pre-deploy copies in each checkout and have `scripts/deploy.py` prune older ones, delete the 20 shared copies older than the nightly backups, the link-sweep `.bak`, `manual_backups/`, and the stale `-shm` and `-wal`, and add a logrotate rule keeping 365 rotations (recommended). b) The same, but copy everything to your Mac first. c) Leave all of it.
    Decision: a (recorded 2026-10-20)
23. The documents at the root (step 4). a) Keep `README.md`, `CLAUDE.md`, and `DEPLOY.md` at the root, allowlisted in the guard test, rewrite `DEPLOY.md` for this app, and delete `kickoff-google-enrichment.md` (it stays in git history) (recommended). b) The same, but move the kickoff to `docs/`. c) Move `DEPLOY.md` to `docs/` too.
    Decision: a (recorded 2026-10-20)
24. Splitting the scripts (step 7B). a) Split `app.js` (and `chat.js` if it still runs to more than 1,000 lines) along its existing section banners into plain script files, with no build step (recommended). b) Convert to ES modules with `import`. c) Leave them whole and mark step 7B skipped.
    Decision: a (recorded 2026-10-20)
25. Token consolidation (step 8). a) Pixel-identical tokens and the gate only (recommended). b) Also add a step 8B that merges near-duplicate colors and snaps the half font sizes (12.5px, 13.5px, 14.5px) onto a scale, a visual change you review.
    Decision: a (recorded 2026-10-20)
26. The hand-kept palette copies (step 8). a) Read the pin colors from the CSS variables at runtime, and keep a drift test for the manifest and the `theme-color` tag (recommended). b) Keep every copy, each with a drift test.
    Decision: a (recorded 2026-10-20)
27. Google Fonts (step 10). a) Serve Mulish and Playfair Display from the app, per `self-host-google-fonts.md` (recommended, and needed before the policy is enforced). b) Keep the Google link and allow `'unsafe-inline'` styles, which weakens the policy.
    Decision: a (recorded 2026-10-20)
28. Turning the policy on (step 10). a) Enforce it once the walk logs zero violations, as AI Strategy did (recommended). b) Send it Report-Only for a week first.
    Decision: a (recorded 2026-10-20)
29. The layout (step 11). a) Restructure to one wrapper holding the header, a `<main class="page-body">`, and the footer, with the sticky footer's end state, keeping the Treks header design and looking identical (recommended). b) Only add a `<main>` landmark and check the mobile menu. c) Mark the step not applicable.
    Decision: a (recorded 2026-10-20)
30. The sweep underline (step 12). a) Apply it to in-content links, hovering to `--color-brick`, excluding buttons, chips, and the map controls (recommended). b) Hover to `--color-violet`. c) Skip it.
    Decision: a (recorded 2026-10-20)
31. The footer icon discs (step 12). a) Mark them not applicable since the footer is a single Log in button (recommended). b) Restyle the Log in button as a disc that expands to its label.
    Decision: a (recorded 2026-10-20)
32. Canonicals and robots (step 13). a) Keep every page's own canonical, drop `og:url` from the 404 and error pages, and mark signed-in and admin pages `noindex` (recommended). b) Drop only the 404's `og:url`.
    Decision: a (recorded 2026-10-20)
33. The dead nginx headers (step 13). a) Remove `X-Script-Name` and `X-Forwarded-Prefix` from every Treks location in both configs, with a PCI row each (recommended). b) Leave them.
    Decision: a (recorded 2026-10-20)
34. The review banner's five COUNT queries on every page (no step). a) Leave them since they are cheap on SQLite and keep the counts live (recommended). b) Cache the counts for a minute in step F7.
    Decision: a (recorded 2026-10-20)

## The steps

| Step | File | What it fixes | Size | Status |
|---|---|---|---|---|
| 0 | [00-dropbox-ignore.md](00-dropbox-ignore.md) | `.git` and the cache folders sync through Dropbox. `CLAUDE.md`'s conflicts, per decision 11. | Tiny | Done 2026-10-20 |
| 1 | [01-tests.md](01-tests.md) | A suite that writes to the live database, 1 failing test, no browser test or screenshot harness. | Medium | Done 2026-10-21, merge ea1cf13 |
| 2 | [02-security.md](02-security.md) | A public write route, no CSRF, a default secret key, a debug default, no headers. | Medium | Done 2026-10-21, merge 93161db |
| F1 | [f1-css.md](f1-css.md) | 4 CSS files to AI Strategy's format, and the formatting pre-commit hook. | Large | Done 2026-10-22, merge bc7ff9d |
| F2 | [f2-javascript.md](f2-javascript.md) | 4 scripts to AI Strategy's format. | Large | Done 2026-10-22, merge 9389b6f |
| F3 | [f3-python.md](f3-python.md) | 101 Python files to `filters.py`'s spacing, comments, docstrings, and sections. | Large | Done 2026-10-22, merge da20dca |
| F4 | [f4-html.md](f4-html.md) | 47 templates to AI Strategy's format. | Medium | Done 2026-10-22, merge c0ff8fe |
| F5 | [f5-other-files.md](f5-other-files.md) | JSON, requirements, and editor settings. | Small | Done 2026-10-22, merge 6e093cf |
| F6 | [f6-quotes.md](f6-quotes.md) | The remaining single quotes. | Small | Done 2026-10-22, merge 4cf0726 |
| F7 | [f7-python-structure.md](f7-python-structure.md) | `app.py` split by concern, the double boot, 833 functions without hints. Formerly step 5. | Large | Done 2026-10-23, merge 7262c6b |
| 3 | [03-requirements.md](03-requirements.md) | 4 vulnerabilities, unpinned second-level packages, a broken local venv. | Small | Done 2026-10-23, merge 1e9755a |
| 4 | [04-root-files.md](04-root-files.md) | Root clutter, templates inside packages, the runtime-written taxonomy, server clutter, an unrotated log. | Medium | Done 2026-10-23, merge b69eb81 |
| 5 | Moved to [f7-python-structure.md](f7-python-structure.md) | Now step F7. | | Moved 2026-10-20 |
| 6 | [06-comment-style.md](06-comment-style.md) | Confirms `check_style.py` stays at 0 after F3. | Tiny | Done 2026-10-23, no changes needed |
| 7 | [07-split-css.md](07-split-css.md) | 2 CSS files of more than 800 lines. | Medium | Done 2026-10-23, merge 7f74413 |
| 7B | [07b-split-javascript.md](07b-split-javascript.md) | 2 scripts of more than 1,000 lines. Not in the baseline. | Medium | Done 2026-10-23, merge c2d4f6c. `map.js` (1,049 lines) holds the one map section whole and may not grow |
| 8 | [08-design-tokens.md](08-design-tokens.md) | 298 raw color and type values, no raw-value gate. | Medium | Done 2026-11-17, merge 96fac47 |
| 9 | [09-inline-code.md](09-inline-code.md) | 1 inline script and 2 `style=` attributes. | Small | Done 2026-11-17, merge 0f8e91f |
| 10 | [10-csp.md](10-csp.md) | No policy, and Google Fonts that APO would break under one. | Medium | Done 2026-11-17, merge 4d89aaa |
| 11 | [11-layout.md](11-layout.md) | No page wrapper and no `<main>` landmark. | Small | Done 2026-11-17, merge f11a8ac |
| 12 | [12-design-rules.md](12-design-rules.md) | Tooltip gaps, no link hover cue, no 500 page. | Small | Done 2026-11-18, merge 4492ffa |
| 13 | [13-url-prefix.md](13-url-prefix.md) | Dead nginx headers, the 404's `og:url`, indexable signed-in pages. | Medium, highest SEO risk | Done 2026-11-18, merge 8b5549c |

## Rules every step follows

- Never work on `main`. Each step gets its own branch off an up-to-date `main`.
- Run the suite before touching anything, so a later failure is known to be new: `venv/bin/python3 -m pytest`, and from step 1 on, `venv/bin/python3 -m pytest -m browser`.
- Gate every deploy on the test exit code. Never put `pytest | tail` or `pytest ...;` in a chain that ends in a push or deploy.
- Keep behavior identical unless the step or a decision says otherwise.
- Follow the sample-file review gate. Whenever a step changes or creates any file of a filetype, apply the change to the named sample file first, give Annie a clickable link to it, a short summary of what changed, and the `git diff` command for it, and STOP. Change the rest of that filetype only after she approves, carrying over any correction she asks for. Each filetype gets its own stop.
- Formatting is a gate. From step F1 on, every file a step changes ends clean on `python3 -I ~/.claude/formatting-tools/check_format.py` and `python3 ~/.claude/skills/annielytics-comment-style/scripts/check_style.py`, matching AI Strategy. From step F3 on, the expected comment-style count is 0.
- Deploy only with `scripts/deploy.py`, which runs the library sync as its last step. `--no-sync` only when Annie says so for that one deploy.
- Staging shares production's database. Never write test data through staging.
- Deploy the branch to staging, confirm it is healthy, report what was verified and how, and stop. Production only on Annie's explicit word, every time.
- Once a step reaches production, switch staging back to `main` (`venv/bin/python3 scripts/deploy.py staging`).
- Server `.env` changes are Annie's to make by hand. Claude gives the exact line and file and never edits a `.env` with a command.
- An nginx, firewall, logrotate, Cloudflare, or server package change gets a row in the PCI Network Security Change Log, which Claude writes into the Google Sheet itself (tab "PCI Compliance Log", read the tab first, write below the last filled row, never use the append call, read it back), as `~/.claude/CLAUDE.md` describes. Run `sudo nginx -t` before every nginx reload, and back up the config first.
- Plan and code prose follows `~/.claude/rules/editorial/annielytics-writing-rules.md`.
- Exporting the prompts to an Evernote file follows `~/.claude/rules/coding/evernote-exports.md`.

## Common commands

Run the tests locally (a full run takes about 9.5 minutes):

```
venv/bin/python3 -m pytest
venv/bin/python3 -m pytest -m browser
```

Run the app locally, then open http://127.0.0.1:5057/ (locally the app serves at the root, with no prefix):

```
venv/bin/python3 app.py
```

Deploy a branch to staging:

```
venv/bin/python3 scripts/deploy.py staging --branch <branch>
```

Deploy to production, only after Annie's go-ahead, once the branch is merged to `main` and pushed (production only ever deploys `main`):

```
venv/bin/python3 scripts/deploy.py production
```

Then switch staging back to `main`:

```
venv/bin/python3 scripts/deploy.py staging
```

After any deploy, read the service log for a clean boot:

```
ssh -i ~/.ssh/id_ed25519_imds anniecushing@208.109.215.51 \
  "sudo journalctl -u treks-and-the-city-staging -n 20 --no-pager"
```

Confirmed against the systemd units and nginx on 2026-10-20:

- Production is `treks-and-the-city.service`, gunicorn with 3 workers on 127.0.0.1:8028, in `~/apps/treks-and-the-city`, logging to its `logs/` folder.
- Staging is `treks-and-the-city-staging.service`, 3 workers on 127.0.0.1:8027, in `~/apps/staging/treks-and-the-city`, with its own venv.
- Both run Python 3.11.0rc1, set `FLASK_ENV=production` and `SCRIPT_NAME=/tools/treks-and-the-city`, and load `.env` through the app (python-dotenv), not systemd. A bare-path request returns 500 by design.
- nginx serves the app at `/tools/treks-and-the-city/` from `/etc/nginx/sites-available/annielytics.conf` (production) and `/etc/nginx/sites-available/staging.annielytics.conf` (staging, behind a password apart from the manifest). Cloudflare returns 403 to curl, so every check hits gunicorn from the server with the production Host header.

Staging health check:

```
ssh -i ~/.ssh/id_ed25519_imds anniecushing@208.109.215.51 \
  "for p in '' map/ listing/125-carder-rd/ auth/login/ sitemap.xml manifest.webmanifest sw.js no-such-page/ manage/quick-add/ tags/; do curl -s -o /dev/null -H 'Host: www.annielytics.com' -w \"%{http_code} /\$p\n\" http://127.0.0.1:8027/tools/treks-and-the-city/\$p; done"
```

Production health check:

```
ssh -i ~/.ssh/id_ed25519_imds anniecushing@208.109.215.51 \
  "for p in '' map/ listing/125-carder-rd/ auth/login/ sitemap.xml manifest.webmanifest sw.js no-such-page/ manage/quick-add/ tags/; do curl -s -o /dev/null -H 'Host: www.annielytics.com' -w \"%{http_code} /\$p\n\" http://127.0.0.1:8028/tools/treks-and-the-city/\$p; done"
```

Healthy output is six 200s, a 301 for `map/`, a 404 for `no-such-page/`, and a 302 to the login for `manage/quick-add/` and `tags/`.

## Shipping a step to production

Each step file ends with two prompts, both ready to paste with no edits:

1. Build and stage. Claude builds the step, proves it, deploys it to staging, and stops. Its report offers the second prompt as a lettered to-do.
2. Ship to production. It merges to `main`, does that step's production-only work, deploys, switches staging back to `main`, marks the step done here, and names the next step.

Ship every step before starting the next since each build prompt begins by confirming the previous step is live. The order is 0, 1, 2, F1 to F7, 3, 4, 6, 7, 7B, 8, and 9 to 13. Step 0 has no ship prompt because it only touches your Mac and one docs line.

## Links to test

Staging (behind the staging password):

- Home, with the map, filters, and search: https://staging.annielytics.com/tools/treks-and-the-city/
- A listing: https://staging.annielytics.com/tools/treks-and-the-city/listing/125-carder-rd/
- Quick add (signed in): https://staging.annielytics.com/tools/treks-and-the-city/manage/quick-add/
- Chat (signed in): https://staging.annielytics.com/tools/treks-and-the-city/chat/
- The 404 page: https://staging.annielytics.com/tools/treks-and-the-city/no-such-page/

Production:

- Home: https://www.annielytics.com/tools/treks-and-the-city/
- A listing: https://www.annielytics.com/tools/treks-and-the-city/listing/125-carder-rd/
- The 404 page: https://www.annielytics.com/tools/treks-and-the-city/no-such-page/
