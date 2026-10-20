# Step F1: Format the CSS

Branch: `standards-format-css`

The first formatting step. Read "Formatting comes first" in the README before anything else. Every CSS file here ends this step reading the way AI Strategy's stylesheets read.

## Decisions this step reads

Decision 12 (how a formatting step reaches production), decision 13 (the formatting pre-commit hook), and decision 14 (the CSS main-column cap), from `docs/standards-cleanup/README.md`. Stop if any is blank.

## Background

Measured with `audit_format.py` on 2026-10-20. All 4 tracked CSS files, 7,234 lines, fail it, and none has an About This File section. Between them they hold 350 comments over one line, 369 wordy comments, 44 comments inside a rule, 24 history notes (a "was #0273BE blue" palette note, among others), and 534 ragged blocks.

| File | Lines | Findings |
|---|---|---|
| `static/css/app.css` | 5,952 | 1,119 |
| `static/css/chat.css` | 946 | 147 |
| `static/css/components.css` | 198 | 30 |
| `static/css/variables.css` | 138 | 25 |

No formatter that would fight the format is configured (no Prettier, Black, flake8, or ruff config, and `core.hooksPath` is unset), so nothing needs removing first.

The model is AI Strategy's `static/css/base.css` and `static/css/components.css`. The rules are the CSS section of `~/.claude/rules/formatting/code-formatting.md`, and the worked example is `~/.claude/formatting-examples/02-css.css`. Step 7 splits `app.css` later. This step only formats it, so the split works in clean files.

`CLAUDE.md` documents the palette in prose and says two places hold a copy of a palette hex by hand (`static/js/app.js` and `static/manifest.webmanifest`). The palette comments in `variables.css` are the source of some of that prose, so keep the token group labels, cut to one line each, and drop the "was #0273BE blue" history.

## The changes

1. Per decision 13a, add the pre-commit hook from `~/.claude/rules/formatting/format-gate.md`. `scripts/git-hooks/pre-commit` runs `python3 -I ~/.claude/formatting-tools/check_format.py --staged` on the staged files of each language listed in `scripts/git-hooks/format-languages`. The list starts empty, and each F step adds its language in its last commit. Per decision 14a, write `scripts/git-hooks/format-css-cap` holding 17. Set `git config core.hooksPath scripts/git-hooks` on this clone.
2. Expand every one-line rule with `expand_css_one_liners.py` first, so its values join the file's columns. Then work in the order the rule gives, one commit per pass, applying all four passes to the sample file first.
   - Alignment and spacing: Run `format_css.py`. Values start in the file's main column, a rule holding a longer name moves all its values to the second column, and media queries share both. It also sets the banner spacing, one blank line between rules, and none before a closing brace.
   - Dead code and history: Run `strip_dead_comments.py` and delete commented-out rules, NEW and OLD markers, dates, and step numbers. Print every comment removed.
   - About This File: Run `add_about.py` with a short description of what each stylesheet styles.
   - One-line comments: List every comment over one line with `audit_comments.py`, write a reviewed JSON list of one-line labels (AI Strategy's lists in `~/.claude/formatting-tools/edits/` show the voice), and apply it with `apply_comment_edits.py`, which refuses any edit that changes a declaration. No comment sits beside a declaration or inside a rule.
3. In the last commit, add `css` to `scripts/git-hooks/format-languages`.

The sample file is `static/css/app.css`. It holds 1,119 of the 1,523 findings, and it carries the map, the cards, the filters, the header and footer, and the media queries, so it exercises every part of the CSS rule.

## Proving it

- `python3 -I ~/.claude/formatting-tools/verify_equivalent.py css main <files>` exits 0 for every CSS file, so each is identical once whitespace and comments are stripped.
- `scripts/screenshot-diff/run.sh main standards-format-css` (built in step 1) reports no differences.
- The full suite passes with the same count before every commit.
- `~/.claude/formatting-tools/check_format.py` exits 0 on every CSS file, and three files read top to bottom in an editor look like AI Strategy's.

## Done when

`check_format.py` passes on all 4 CSS files, `verify_equivalent.py css` passes, the screenshot diff shows no change, and the suite passes with the same count.

## Rollback

Revert the merge commit. The change is whitespace and comments only, so a revert of any one file is also safe.

## Paste-ready prompt: build and stage

```
Run step F1 (format the CSS) of the Treks and the City standards cleanup,
following docs/standards-cleanup/f1-css.md exactly. Read
docs/standards-cleanup/README.md first, starting with "Formatting comes
first", then ~/.claude/rules/formatting/code-formatting.md,
~/.claude/rules/formatting/format-gate.md,
~/.claude/formatting-examples/02-css.css, and
~/.claude/formatting-tools/HANDOFF-prompt.md. Open AI Strategy's
leaderboard_assistant/static/css/base.css and components.css as the
model. Decisions 12, 13, and 14 apply; stop if any is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 2 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-format-css. Never work on main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
   Record the count, and capture the screenshot-diff baseline.
3. Sample-file review gate (shell): add the pre-commit hook, an empty
   scripts/git-hooks/format-languages, and scripts/git-hooks/format-css-cap
   holding 17, per decisions 13a and 14a, and set core.hooksPath on this
   clone. Give me a clickable link to scripts/git-hooks/pre-commit, a short
   summary, and the git diff command, then STOP until I approve. Then
   commit it.
4. Sample-file review gate (CSS): expand the one-line rules, then run all
   four passes on static/css/app.css (alignment and spacing, dead code and
   history, About This File, one-line comments). Prove it with
   verify_equivalent.py and the screenshot diff. Give me a clickable link
   to it, a short summary of what changed, every comment you deleted, and
   the git diff command, then STOP until I approve. Carry any correction I
   ask for into the rest.
5. On approval, do the other three CSS files, one commit per pass, and add
   css to scripts/git-hooks/format-languages in the last commit.
6. Prove it: verify_equivalent.py css against main on every file, the
   screenshot diff, the full suite (same count), and check_format.py on
   every CSS file, each gated on its exit code. Read three files top to
   bottom.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-format-css
   (never by hand). Read the service log for a clean boot and run the
   staging health check from the README against 127.0.0.1:8027.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f1-css.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F1 report. It needs no edits.

```
Ship step F1 (format the CSS) of the Treks and the City standards
cleanup to production, following docs/standards-cleanup/f1-css.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step F1 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-format-css and confirm it
   passes, gating on the exit code.
2. Merge standards-format-css to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R) the pages I check.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step F1 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step F2, whose prompt is at
   the bottom of docs/standards-cleanup/f2-javascript.md.
```
