# Step F5: Format the Other Files

Branch: `standards-format-other`

The fifth formatting step. Read "Formatting comes first" in the README before anything else.

## Decisions this step reads

Decisions 12 and 13, and decision 15 (the tracked `data/list_selections.json`), from `docs/standards-cleanup/README.md`. Stop if any is blank.

## Background

Counted on 2026-10-20. The other tracked files the rule covers are:

- JSON: `taxonomy.json` (at the root, 3.5 KB), `data/list_selections.json`, and `static/manifest.webmanifest`
- Requirements: `requirements.txt` (6 pinned packages, with long prose comments between them)
- Shell scripts: none
- Editor settings: no `.vscode/settings.json`

`data/list_selections.json` needs a decision first. The app reads the selections file from beside each database (`services/lists.py`, `SELECTIONS_FILE`), so on the servers it reads the shared copy at `~/apps/shared/treks-and-the-city/list_selections.json`, and the tracked copy is only read on your Mac. Production's checkout carries an uncommitted 4-line edit to its tracked copy, which nothing on the server reads. Any commit that changes the tracked file would make `scripts/deploy.py`'s `git pull` fail on production.

`static/manifest.webmanifest` holds a hand-kept copy of the palette (`theme_color` and `background_color`, per `CLAUDE.md`), so its values stay byte for byte.

## The changes

1. JSON: Small config files align their values after the colon, per section O3 of `~/.claude/formatting-examples/06-other-formats.md`. Format `taxonomy.json` and `static/manifest.webmanifest`. Per decision 15a, untrack `data/list_selections.json` (`git rm --cached`, and add it to `.gitignore`) because each machine keeps its own beside its database. Leave your local copy in place. On production, save the uncommitted 4-line edit to its tracked copy in the session scratchpad, then reset that copy with `git checkout -- data/list_selections.json` before the deploy, so the pull goes through.
2. `requirements.txt`: Align the version specifiers into one column, and cut each prose comment to a one-line label. The package list and pins do not change here (step 3 owns them).
3. Add `.vscode/settings.json` with soft wrap off for every language, exactly as the "Editor settings" section of the formatting rule shows.

The JSON sample is `taxonomy.json`, the file the tag shelves are built from. The requirements file and the editor settings are single files, so each is its own sample.

## Proving it

- `json.loads` of each JSON file is equal before and after.
- `pip install --dry-run -r requirements.txt` resolves the same six packages.
- The full suite passes with the same count.

## Done when

Each file matches the rule's "Other files" section, its equivalence check passes, and the suite passes with the same count.

## Rollback

Revert the merge commit. Also `git add -f data/list_selections.json` to track it again.

## Paste-ready prompt: build and stage

```
Run step F5 (format the other files) of the Treks and the City standards
cleanup, following docs/standards-cleanup/f5-other-files.md exactly. Read
docs/standards-cleanup/README.md first, starting with "Formatting comes
first", then the JSON and "Other files" sections of
~/.claude/rules/formatting/code-formatting.md and
~/.claude/formatting-examples/06-other-formats.md. Decisions 12,
13, and 15 apply; stop if any is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F4 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-format-other. Never work on main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
   Record the count.
3. Sample-file review gate (JSON): format taxonomy.json and prove it with
   json.loads. Give me a clickable link to it, a short summary, and the git
   diff command, then STOP until I approve. Then do the manifest and untrack
   data/list_selections.json per decision 15a, adding it to .gitignore,
   which you show me as its own sample with the git diff command before
   committing.
4. Sample-file review gate (requirements): align requirements.txt and cut
   its comments to one line each, without changing a pin. Give me a
   clickable link, a short summary, and the git diff command, then STOP
   until I approve.
5. Sample-file review gate (editor settings): add .vscode/settings.json.
   Give me a clickable link and the git diff command, then STOP until I
   approve.
6. Prove it: json.loads equality, pip install --dry-run, and the full suite
   (same count), each gated on its exit code.
7. Copy production's uncommitted edit to
   data/list_selections.json into the session scratchpad and show it to me
   before anything resets it. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-format-other
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f5-other-files.md as a lettered to-do, rather
than pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F5 report. It needs no edits.

```
Ship step F5 (format the other files) of the Treks and the City
standards cleanup to production, following
docs/standards-cleanup/f5-other-files.md and the rules in
docs/standards-cleanup/README.md. This is my go-ahead for step F5 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-format-other and confirm it
   passes, gating on the exit code.
2. Merge standards-format-other to main and push.
3. Reset production's tracked data/list_selections.json with
   git checkout -- data/list_selections.json in ~/apps/treks-and-the-city,
   after confirming its edit is saved in the scratchpad.
4. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028. Confirm the lists filter still shows
   the selected lists.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step F5 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Tell me the next step is step F6, whose prompt is at the bottom of
   docs/standards-cleanup/f6-quotes.md.
```
