# Step 6: Comment Style

Branch: `standards-comment-style`

## Background

`python3 ~/.claude/skills/annielytics-comment-style/scripts/check_style.py` reported 112 issues on 2026-10-20: 63 dashes, 18 docstring layouts, 16 comment prose, 11 banners, 3 JavaScript block comments, and 1 trailing comment. Steps F1 to F4 rewrite every comment and docstring, and F3's "done when" requires 0, so this step expects to find nothing left.

The step still runs since the checker is the only thing that catches drift a later fix added, and a branch that finds nothing changes only this file's status line.

## The changes

1. Run `check_style.py` from the repo root. Stage any untracked file first since the checker reads tracked files only.
2. If it reports 0, mark the step done with no code change.
3. If it reports anything, fix each finding per `~/.claude/skills/annielytics-comment-style/SKILL.md`. Each file you change also ends clean on `check_format.py`.

The sample is the file with the most findings in each filetype the fixes touch, if any.

## Done when

`check_style.py` reports 0, and every file the step changed passes `python3 -I ~/.claude/formatting-tools/check_format.py`.

## Rollback

Revert the merge commit, if there is one.

## Paste-ready prompt: build and stage

```
Run step 6 (comment style) of the Treks and the City standards cleanup,
following docs/standards-cleanup/06-comment-style.md exactly. Read
docs/standards-cleanup/README.md and
~/.claude/skills/annielytics-comment-style/SKILL.md first.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 4 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-comment-style. Never work on main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
3. Run python3 ~/.claude/skills/annielytics-comment-style/scripts/check_style.py
   and report the count.
4. If it is 0, mark step 6 done in docs/standards-cleanup/README.md with
   today's date and "no changes needed", commit, push, and merge to main.
   That docs-only merge is covered by this prompt. Then tell me the next
   step is step 7, whose prompt is at the bottom of
   docs/standards-cleanup/07-split-css.md, and stop.
5. If it is more than 0, hold the sample-file review gate: fix the file
   with the most findings in each filetype first, give me a clickable link
   to it, a short summary, and the git diff command, and STOP until I
   approve. Then fix the rest. Every changed file ends clean on
   python3 -I ~/.claude/formatting-tools/check_format.py and check_style.py.
   Run the full suite, push, deploy with
   venv/bin/python3 scripts/deploy.py staging --branch standards-comment-style,
   run the staging health check from the README against 127.0.0.1:8027,
   and STOP. Do not merge to main or touch production until I say so.

When you stop with changes on staging, offer the ship-to-production
prompt at the bottom of docs/standards-cleanup/06-comment-style.md as a
lettered to-do, rather than pasting it.
```

## Paste-ready prompt: ship to production

Only needed if the step changed code. It needs no edits.

```
Ship step 6 (comment style) of the Treks and the City standards cleanup
to production, following docs/standards-cleanup/06-comment-style.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step 6 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-comment-style and confirm
   it passes, gating on the exit code.
2. Merge standards-comment-style to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
5. Mark step 6 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
6. Tell me the next step is step 7, whose prompt is at the bottom of
   docs/standards-cleanup/07-split-css.md.
```
