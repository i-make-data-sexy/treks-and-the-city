# Step F3: Format the Python

Branch: `standards-format-python`

The third formatting step. Read "Formatting comes first" in the README before anything else. This step gives every Python file the spacing, comments, docstrings, and section layout of AI Strategy's `services/filters.py` and `app.py`. Wrapping loose code in functions, and the type hints, stay in step F7.

## Decisions this step reads

Decisions 12 and 13, from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Measured with `audit_format.py` on 2026-10-20. All 101 tracked Python files, 41,344 lines, fail it, and none has an About This File section. Between them they hold 685 uneven runs, 1,016 comments and docstring entries over one line, 716 wordy comments, 210 comments inside a block, and 110 history notes. The heaviest are:

| File | Lines | Findings |
|---|---|---|
| `services/resolver.py` | 2,334 | 240 |
| `scripts/apply_reviewed_notes.py` | 634 | 210 |
| `blueprints/main/tagging.py` | 1,893 | 184 |
| `tests/test_chat.py` | 3,305 | 143 |

`check_style.py` reports 112 comment-style issues today: 63 dashes, 18 docstring layouts, 16 comment prose, 11 banners, 3 JavaScript block comments, and 1 trailing comment. This step fixes all of them, which leaves step 6 with nothing to do.

Many module docstrings here carry long histories (`services/library_sync.py`, for one, explains the 2026-09-05 move to a shared database). That history stays in git and in `CLAUDE.md`, and the About This File section says what the module does now. Where a docstring holds a warning that `CLAUDE.md` does not, such as why a sync must never be skipped, move the warning into `CLAUDE.md` before cutting it here, and list each one you move.

The model is AI Strategy's `services/filters.py` and `app.py`. The rules are the Python section of `~/.claude/rules/formatting/code-formatting.md`, and the worked example is `~/.claude/formatting-examples/03-python.py`. The comment-style skill governs banners and docstrings.

## The changes

One commit per pass, all five passes on the sample first.

1. Alignment and spacing: Run `format_py.py`. Consecutive assignments align their `=`, keyword arguments in a multi-line call align, dict values align after the colon, `from X import` runs align their `import`, wrapped conditions lead with `and` and `or`, and trailing comments in a block share one column. Three blank lines above a section banner, two above a subsection banner, and one blank line after every docstring.
2. Dead code and history: Run `strip_dead_comments.py`, printing every comment removed. Dates, "moved out of", "used to", and step numbers go.
3. About This File: Run `add_about_py.py`, turning each module docstring into the About This File section.
4. One-line comments and docstrings: A reviewed JSON list applied with `apply_comment_edits.py`. Every comment is one line, a short label. A docstring's explanation paragraph and each Args and Returns entry are one line. A warning that stops a line being "fixed" wrongly stays, cut to its label.
5. Sections: Every file takes `app.py`'s layout: About This File, Imports grouped and labeled (Python built-ins, Third party, Local), Global Variables, one section per area of helpers, and a route file's routes in one Routes section. Statements only move. Side-effect statements keep their order, and no statement reads a name before it is defined. Comments inside a dict or call are deleted, with a label above the statement where one helps.

In the last commit, add `py` to `scripts/git-hooks/format-languages`.

The sample file is `services/resolver.py`, the file with the most findings. It carries constants, long docstrings, helper chains, and trailing comments, so it exercises every pass.

## Proving it

- `python3 -I ~/.claude/formatting-tools/verify_equivalent.py py main <files>` exits 0 for the alignment and dead-code passes. A file that gains a module docstring in the About pass is proved equal apart from that docstring, and `verify_equivalent.py py-comments` exits 0 for the About and docstring passes.
- The sections pass moves statements, so it is proved three ways: the multiset of top-level statements matches the previous commit, the app's URL map matches `main`, and the suite passes.
- `git ls-files '*.py' | xargs python3 -m py_compile` passes.
- The full suite passes with the same count before every commit.
- `check_style.py` reports 0, and `check_format.py` exits 0 on every Python file.

## Done when

`check_format.py` passes on all 101 Python files, `verify_equivalent.py` passes on every file, `check_style.py` reports 0, and the suite passes with the same count.

## Rollback

Revert the merge commit. The code is unchanged by construction.

## Paste-ready prompt: build and stage

```
Run step F3 (format the Python) of the Treks and the City standards
cleanup, following docs/standards-cleanup/f3-python.md exactly. Read
docs/standards-cleanup/README.md first, starting with "Formatting comes
first", then ~/.claude/rules/formatting/code-formatting.md,
~/.claude/formatting-examples/03-python.py,
~/.claude/skills/annielytics-comment-style/SKILL.md, and
~/.claude/formatting-tools/HANDOFF-prompt.md. Open AI Strategy's
leaderboard_assistant/services/filters.py and app.py as the model.
Decisions 12 and 13 apply.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F2 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-format-python. Never work on main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
   Record the count.
3. Sample-file review gate (Python): run all five passes on
   services/resolver.py and prove it with verify_equivalent.py. Give me a
   clickable link to it, a short summary of what changed, every comment
   you deleted, and the git diff command, then STOP until I approve. Carry
   any correction I ask for into the rest.
4. On approval, do the other Python files, scripts and tests included, one
   commit per pass. Before cutting a module docstring that holds a warning
   CLAUDE.md lacks, move the warning into CLAUDE.md, and list each one.
   Add py to scripts/git-hooks/format-languages in the last commit.
5. Prove it: verify_equivalent.py (py, and py-comments for the docstring
   pass) against main on every file, the statement multiset and URL map
   for the sections pass, py_compile on every file, the full suite (same
   count), check_style.py (0), and check_format.py on every Python file,
   each gated on its exit code. Read three files top to bottom.
6. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-format-python
   (never by hand). Read the service log for a clean boot and run the
   staging health check from the README against 127.0.0.1:8027.
7. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so. The one exception is decision 12b:
   then run the ship prompt below yourself once every check passes.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f3-python.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F3 report. It needs no edits.

```
Ship step F3 (format the Python) of the Treks and the City standards
cleanup to production, following docs/standards-cleanup/f3-python.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step F3 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-format-python and confirm
   it passes, gating on the exit code.
2. Merge standards-format-python to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028.
4. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
5. Mark step F3 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
6. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step F4, whose prompt is at
   the bottom of docs/standards-cleanup/f4-html.md.
```
