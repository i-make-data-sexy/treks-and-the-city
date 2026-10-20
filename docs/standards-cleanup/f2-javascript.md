# Step F2: Format the JavaScript

Branch: `standards-format-js`

The second formatting step. Read "Formatting comes first" in the README before anything else.

## Decisions this step reads

Decisions 12 and 13, from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Measured with `audit_format.py` on 2026-10-20. All 4 tracked scripts, 7,983 lines, fail it, and none has an About This File section. Between them they hold 129 uneven runs, 426 comments over one line, 417 wordy comments, 24 history notes, and 9 comments inside a block.

| File | Lines | Findings |
|---|---|---|
| `static/js/app.js` | 6,556 | 855 |
| `static/js/chat.js` | 1,089 | 108 |
| `static/js/sw.js` | 170 | 23 |
| `static/js/link-shortcut.js` | 168 | 19 |

Two scripts need care beyond the formatter:

- `sw.js` is the service worker. Its `CACHE_NAME` (`treks-v8`) and its `SHELL_ASSETS` list must not change. Its header comment narrates every cache bump from v6 to v8, which is history and goes, cut to a one-line label saying the name is bumped to make browsers reinstall the worker.
- `app.js` holds a hand-kept copy of the palette hexes for the Leaflet map pins (see `CLAUDE.md`). Keep the label that says so, cut to one line since it is a warning that stops the copy drifting.

The model is AI Strategy's `static/js/network.js` and `static/js/page-tools.js`, with the rules in the JavaScript section of `~/.claude/rules/formatting/code-formatting.md` and the worked example in `~/.claude/formatting-examples/04-javascript.js`. A two-line or longer comment becomes one line, never stacked `//` lines.

## The changes

One commit per pass, all four passes on the sample first: alignment and spacing (`format_js.py`), dead code and history (`strip_dead_comments.py`, printing every removal), About This File (`add_about.py`), and one-line comments (a reviewed JSON list applied with `apply_comment_edits.py`). In the last commit, add `js` to `scripts/git-hooks/format-languages`.

The sample file is `static/js/app.js`. It holds 855 of the 1,005 findings and carries the map, filters, search, quick add, and tagging code, so it exercises every pass.

## Proving it

- `python3 -I ~/.claude/formatting-tools/verify_equivalent.py js main <files>` exits 0 for every script, and `node --check` passes on each.
- `scripts/screenshot-diff/run.sh main standards-format-js` reports no differences, and the opt-in browser test from step 1 (`venv/bin/python3 -m pytest -m browser`) passes.
- The full suite passes with the same count before every commit.
- `check_format.py` exits 0 on every script.

## Done when

`check_format.py` passes on all 4 scripts, `verify_equivalent.py js` and `node --check` pass, the screenshot diff and the browser test show no change, and the suite passes with the same count.

## Rollback

Revert the merge commit.

## Paste-ready prompt: build and stage

```
Run step F2 (format the JavaScript) of the Treks and the City standards
cleanup, following docs/standards-cleanup/f2-javascript.md exactly. Read
docs/standards-cleanup/README.md first, starting with "Formatting comes
first", then ~/.claude/rules/formatting/code-formatting.md,
~/.claude/formatting-examples/04-javascript.js, and
~/.claude/formatting-tools/HANDOFF-prompt.md. Open AI Strategy's
leaderboard_assistant/static/js/network.js and page-tools.js as the
model. Decisions 12 and 13 apply.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F1 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-format-js. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Record the count, and capture
   the screenshot-diff baseline.
3. Sample-file review gate (JavaScript): run all four passes on
   static/js/app.js. Prove it with verify_equivalent.py js, node --check,
   and the screenshot diff. Give me a clickable link to it, a short
   summary of what changed, every comment you deleted, and the git diff
   command, then STOP until I approve. Carry any correction I ask for into
   the rest.
4. On approval, do chat.js, sw.js, and link-shortcut.js, one commit per
   pass. In sw.js, CACHE_NAME and SHELL_ASSETS stay exactly as they are.
   Add js to scripts/git-hooks/format-languages in the last commit.
5. Prove it: verify_equivalent.py js against main and node --check on
   every script, the screenshot diff, the browser test, the full suite
   (same count), and check_format.py on every script, each gated on its
   exit code.
6. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-format-js
   (never by hand). Read the service log for a clean boot and run the
   staging health check from the README against 127.0.0.1:8027.
7. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so. The one exception is decision 12b:
   then run the ship prompt below yourself once every check passes.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f2-javascript.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F2 report. It needs no edits.

```
Ship step F2 (format the JavaScript) of the Treks and the City standards
cleanup to production, following docs/standards-cleanup/f2-javascript.md
and the rules in docs/standards-cleanup/README.md. This is my go-ahead
for step F2 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-format-js and confirm it
   passes, gating on the exit code.
2. Merge standards-format-js to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R) the pages I check.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step F2 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step F3, whose prompt is at
   the bottom of docs/standards-cleanup/f3-python.md.
```
