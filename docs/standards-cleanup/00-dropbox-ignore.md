# Step 0: Dropbox Ignore

This step sets an extended attribute on folders on your Mac, and per decision 11 brings `CLAUDE.md` in line with the house rules on a docs-only branch. Nothing reaches a server.

## Background

The repo lives in Dropbox on purpose, but Dropbox tries to sync every file, and when the MacBook Air and the main Mac both write to the same folder, it forks files instead of merging them. In July 2026 that forked 5,418 files in AI Timeline's `venv/` and the app stopped booting (`~/.claude/rules/coding/dropbox-sync-hygiene.md` tells the story). This repo also holds a live SQLite database, `data/places.db`, which a fork would corrupt.

As of 2026-10-20:

| Path | `com.dropbox.ignored` |
|---|---|
| `venv` | 1 |
| `.git` | missing |
| `.pytest_cache` | missing |
| `__pycache__` (root and 7 nested folders) | missing |

No conflicted copies exist anywhere in the repo, `venv/` included. There is no `node_modules`, `.venv`, `.mypy_cache`, or `.ruff_cache`. The repo has a GitHub remote and `main` is pushed, so ignoring `.git` is safe: GitHub is the backup of its history.

`data/places.db` stays synced, as it is today, per decision 1a.

## Decisions this step reads

Decisions 1 and 11, from `docs/standards-cleanup/README.md`. Stop if either is blank.

## The changes

Set the attribute on every cache folder that exists, from the repo root:

```
cd "/Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City"
for d in .git venv .pytest_cache; do [ -e "$d" ] && xattr -w com.dropbox.ignored 1 "$d"; done
find . -name __pycache__ -type d -not -path './venv/*' -not -path './.git/*' \
  -exec xattr -w com.dropbox.ignored 1 {} \;
```

A `__pycache__` folder that is deleted and recreated loses the attribute, so re-run this after step 4 moves the templates and modules.

Per decision 11a, edit `CLAUDE.md` in three places, quoting each change in the report:

- "Push instructions" says to push a refactor or redesign "straight to staging". It becomes: every change goes on a branch off `main`, deploys to staging through `scripts/deploy.py`, and waits for Annie's go-ahead before `main` or production.
- "Git: always push after committing or merging" says a merge to `main` needs no go-ahead. Pushing a branch after a commit stays automatic, and a merge to `main` happens only on Annie's word.
- "End every response with a TL;DR" sets its own template in a code block with bold labels. It becomes a one-line pointer to the TL;DR and to-do format in `~/.claude/CLAUDE.md`.

## Done when

```
xattr -p com.dropbox.ignored .git venv
```

prints 1 for each, and this prints nothing:

```
find . \( -name __pycache__ -o -name .pytest_cache \) -type d -not -path './venv/*' -not -path './.git/*' \
  -exec sh -c 'xattr -p com.dropbox.ignored "$1" >/dev/null 2>&1 || echo "MISSING $1"' _ {} \;
```

## Rollback

`xattr -d com.dropbox.ignored <path>` on any folder puts it back into sync. Nothing else changes.

## Paste-ready prompt: build

`CLAUDE.md` is the one file this step changes, so it is its own sample and the prompt stops on it.

```
Run step 0 (Dropbox ignore) of the Treks and the City standards cleanup,
following docs/standards-cleanup/00-dropbox-ignore.md exactly. Read
docs/standards-cleanup/README.md and
~/.claude/rules/coding/dropbox-sync-hygiene.md first.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Count any "conflicted copy" files in the repo and tell me the number
   before changing anything. Stop if there are any in venv/ or data/.
2. Set com.dropbox.ignored on .git, venv, .pytest_cache, and every
   __pycache__ folder outside venv/ and .git/, with the commands in the
   step file. Leave data/places.db synced, per decision 1a.
3. Run both "done when" commands from the step file and paste their output.
4. This step has no server work. On a branch named
   standards-dropbox-ignore off an up-to-date main, apply decision
   11 to CLAUDE.md, give me a clickable link to it with each change
   quoted and the git diff command, and STOP until I approve (CLAUDE.md is
   the one file of its kind, so it is its own sample). Then mark step 0
   done in docs/standards-cleanup/README.md with today's date, commit, and
   push. The branch changes docs only, so this prompt is my go-ahead to
   merge it into main and push. Do not deploy anything.
5. Tell me the next step is step 1, whose prompt is at the bottom of
   docs/standards-cleanup/01-tests.md.
```
