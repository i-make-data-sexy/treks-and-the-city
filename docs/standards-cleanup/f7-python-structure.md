# Step F7: Python Structure and Type Hints

Branch: `standards-python-structure`

The last formatting step, which absorbs the baseline's old step 5. Read "Formatting comes first" in the README before anything else. Step F3 gave every Python file `filters.py`'s spacing, comments, docstrings, and sections. This step finishes the layout where code has to move, and adds a type hint to every function, as AI Strategy's step 13 did.

## Decisions this step reads

Decisions 12 and 13, decision 16 (the second app `wsgi.py` builds), and decision 17 (the large Python modules), and decision 18 (the large test modules), from `docs/standards-cleanup/README.md`. Stop if any is blank.

## Background

Measured on 2026-10-20.

- `app.py` (879 lines) holds `create_app()` and fifteen `register_*` functions that `create_app()` calls: number, text, and Google-details template filters, SEO helpers and the canonical URL, the error pages, membership and maps helpers, the filter URL helper, static file versioning, the review banner, the login helper, the daily review flag, the PWA routes, and the no-cache pages. Setup, template filters, context helpers, and routes all sit in one module, which the standard asks to split.
- Step 2 adds the security headers in `services/security.py` from the start, so this step has no security code to move out.
- `app.py` ends with `app = create_app()`, and `wsgi.py` imports `create_app` and calls it again. Gunicorn loads `wsgi:app`, so every worker builds the app twice at startup, running every database setup and `register_*` call twice, and serves the second copy.
- `add_type_hints.py --missing` reports 833 functions missing a hint:

| Area | Functions |
|---|---|
| `services/` | 324 |
| `tests/` | 317 |
| `blueprints/` | 86 |
| `scripts/` | 69 |
| Root (`app.py`, `config.py`, `wsgi.py`) | 37 |

Run the check with:

```
git ls-files '*.py' | xargs python3 ~/.claude/skills/annielytics-comment-style/scripts/add_type_hints.py --missing
```

The model for the layout is AI Strategy's `services/filters.py` for a module and `app.py` for the app, per the "File structure" section of `~/.claude/rules/formatting/code-formatting.md`. The comment-style skill's hint pass adds builtin types only, so imported types (`Flask`, `Response`, `sqlite3.Connection`, `pytest.MonkeyPatch`, Playwright's `Page`) are finished by hand.

## The changes

1. Split `app.py` by concern, following AI Strategy's `app.py`, where `create_app()` calls one function per setup concern:
   - The template filters (number, text, Google details) move to `services/filters.py`, with one `register_filters(app)`.
   - The context helpers (SEO, membership, maps, filter URL, static versioning, review banner, login helper, daily review) move to `services/context.py`, with one `register_context(app)`. The SEO helpers may join the existing `services/seo.py` instead if it reads better, and the report says which.
   - The error pages, the PWA routes, and the no-cache pages stay registered from `app.py`, or move to their own module where they hold routes.
   - `app.py` keeps the imports, `create_app()`, and `app = create_app()` under a "Create the App" banner. Moving code never changes the hook order, a URL rule, an endpoint name, a filter name, or a context processor.
2. Per decision 16, make `wsgi.py` reuse the app `app.py` already built (`from app import app`, with `application = app`), so each worker builds one app. This is the one intended behavior change in the step, and the snapshot diff below must still be empty.
3. Finish `filters.py`'s layout everywhere else. No loose code: every statement sits in a named function apart from imports, global variables, and the one call that builds a module's object. A script ends with a `main()` under the entry-point guard. A long function becomes one helper per part, never banners inside one body. A wrapped signature puts one parameter per line with names and types aligned. Run `format_py.py`, then show a sample only once `check_format.py` reports nothing on it.
4. Per decision 17, split or keep `services/resolver.py` (2,334 lines), `blueprints/main/tagging.py` (1,893), and `services/mapview.py` (1,464). Per decision 18, do the same for `tests/test_chat.py` (3,305) and `tests/test_quick_add.py` (2,990).
5. Add a hint to every parameter and every return, per the comment-style skill's Annotations rules, using the real type the code uses and keeping each docstring's types in step. Python 3.11 runs locally and on both servers, so the `X | None` form is safe.

One commit per area (root and `services/`, `blueprints/`, `scripts/`, `tests/`), with the layout and the hints as separate commits in each.

## Sample-file review gate

Python is the only filetype, and it has two stops, each waiting for approval before the rest:

1. The split: `app.py` as it stands after it, with `services/filters.py`, `services/context.py`, and `wsgi.py`, all laid out like AI Strategy's `app.py` and `services/filters.py`. The hook and URL dump has to match `main` before this stop.
2. The layout and hints: `services/resolver.py`, the file that exercises them most (constants, helper chains, optional arguments, database rows, and network calls).

## Proving it

- The hint commits: The `ast.dump` of every file, with annotations stripped, is identical before and after.
- The layout commits: These move code, so the `ast.dump` changes. Dump the before-request and after-request hooks, context processors, template filters, CLI commands, error handlers, settings, and every URL rule on `main` and on the branch, and diff the two (`~/.claude/formatting-tools/snapshot_full.py` is the pattern to adapt). The diff must be empty.
- `python3 -m py_compile` passes on every file, the full suite passes with the same count, and the screenshot diff and browser test pass.
- `check_format.py` exits 0 on every Python file, and `check_style.py` reports 0.

## Done when

The `--missing` command above reports zero functions, every Python file follows `filters.py`'s layout, the snapshot diff is empty, the annotation-stripped `ast.dump` comparison is identical for the hint commits, `check_format.py` passes on every Python file, and `venv/bin/python3 -m pytest` passes with the same count as before.

## Rollback

Revert the merge commit. Type hints change no behavior, so a partial revert of one file's hints is also safe.

## Paste-ready prompt: build and stage

```
Run step F7 (Python structure and type hints) of the Treks and the City
standards cleanup, following docs/standards-cleanup/f7-python-structure.md
exactly. Read docs/standards-cleanup/README.md first, starting with
"Formatting comes first", then the "File structure" section of
~/.claude/rules/formatting/code-formatting.md,
~/.claude/skills/annielytics-comment-style/SKILL.md, and
~/.claude/formatting-tools/HANDOFF-prompt.md. Open AI Strategy's
leaderboard_assistant/services/filters.py and app.py as the model.
Decisions 12, 13, 16, 17, and 18 apply; stop if
any is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F6 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-python-structure. Never work on
   main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
   Record the count. Run the add_type_hints.py --missing command from the
   step file and record the total (833 on 2026-10-20). Save an ast.dump of
   every tracked .py file, annotations stripped, and a snapshot of the
   hooks, context processors, template filters, CLI commands, error
   handlers, settings, and URL rules, both in the session scratchpad.
3. Sample-file review gate (Python, the split): split app.py per the step
   file, fix wsgi.py per decision 16, and lay out app.py,
   services/filters.py, services/context.py, and wsgi.py like AI
   Strategy's app.py and services/filters.py (read both first), with
   check_format.py clean on all four. Diff the snapshot against the saved
   one and run the suite. Give me a clickable link to app.py, a short
   summary, and the git diff command, then STOP until I approve. Then
   commit it.
4. Sample-file review gate (Python, the layout and hints): give
   services/resolver.py the filters.py layout and its hints first, and
   apply decision 17 to it. Give me a clickable link to it, a short
   summary of what changed, and the git diff command for it, then STOP
   until I approve. Carry any correction I ask for into the rest.
5. After I approve, do every other file, a commit per area (root and
   services, blueprints, scripts, tests), with the layout and the hints as
   separate commits.
6. Prove nothing changed: compare the annotation-stripped ast.dump for the
   hint commits, diff the snapshot against the saved one, run py_compile
   on every file, the full suite (same count), the browser test, the
   screenshot diff, the --missing check (zero), check_style.py (0), and
   check_format.py on every Python file, each gated on its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-python-structure
   (never by hand). Read the service log for a clean boot, confirm each
   worker logged one startup rather than two, and run the staging health
   check from the README against 127.0.0.1:8027.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so. The one exception is decision 12b:
   then run the ship prompt below yourself once every check passes.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f7-python-structure.md as a lettered to-do,
rather than pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F7 report. It needs no edits.

```
Ship step F7 (Python structure and type hints) of the Treks and the City
standards cleanup to production, following
docs/standards-cleanup/f7-python-structure.md and the rules in
docs/standards-cleanup/README.md. This is my go-ahead for step F7 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-python-structure and
   confirm it passes, gating on the exit code.
2. Merge standards-python-structure to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028.
4. Confirm the security headers on 127.0.0.1:8028 match what they were
   before, with curl -sI on the home page.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step F7 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the formatting steps are finished and the next
   step is step 3, whose prompt is at the bottom of
   docs/standards-cleanup/03-requirements.md.
```
