# Step F4: Format the Templates

Branch: `standards-format-html`

The fourth formatting step. Read "Formatting comes first" in the README before anything else.

## Decisions this step reads

Decisions 12 and 13, from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Measured with `audit_format.py` on 2026-10-20. All 47 tracked templates, 5,083 lines, fail it, and none has an About This File section or the separator banner after it. Between them they hold 222 comments over one line, 227 wordy comments, and 4 history notes. There are no HTML comments to convert since every template comment is already a Jinja comment.

The templates live inside the blueprint packages (`blueprints/main/templates/main/`, `blueprints/auth/templates/auth/`, `blueprints/chat/templates/chat/`). Step 4 moves them to a root `templates/` folder. This step formats them where they are.

| File | Findings |
|---|---|
| `blueprints/main/templates/main/map.html` | 105 |
| `blueprints/main/templates/main/base.html` | 74 |
| `blueprints/main/templates/main/quick_add.html` | 42 |
| `blueprints/main/templates/main/_place_card.html` | 24 |

The model is AI Strategy's `templates/base.html` and `templates/index.html`, with the HTML and Jinja2 section of `~/.claude/rules/formatting/code-formatting.md` and the worked example in `~/.claude/formatting-examples/05-html-jinja.html`. Every tag stays on one line, with its attributes in their original order. The toolchain is `~/.claude/formatting-tools/html-sweep/`, which carries its own rendered-page proof.

## The changes

One commit per pass, all passes on the sample first: alignment and indentation (four spaces per Jinja block level, aligned `{% set %}` runs, split tags joined back onto one line), dead code and history, the About This File section with its separator banner (Page Layout for a full document, Page Content for a child template, and the partial's own name for a partial), and one-line comments. In the last commit, add `html` to `scripts/git-hooks/format-languages`.

The sample file is `blueprints/main/templates/main/base.html`, the base template every page extends. It carries the header, the footer, the head links, and the blocks, so it shows the layout every other template follows.

## Proving it

- Every page renders the same through the Flask test client, before and after, once whitespace is collapsed. Use the route list from the step 1 suite, signed in and signed out.
- `scripts/screenshot-diff/run.sh main standards-format-html` reports no differences.
- The full suite passes with the same count before every commit.
- `check_format.py` exits 0 on every template.

## Done when

`check_format.py` passes on all 47 templates, every page renders the same, the screenshot diff shows no change, and the suite passes with the same count.

## Rollback

Revert the merge commit.

## Paste-ready prompt: build and stage

```
Run step F4 (format the templates) of the Treks and the City standards
cleanup, following docs/standards-cleanup/f4-html.md exactly. Read
docs/standards-cleanup/README.md first, starting with "Formatting comes
first", then the HTML and Jinja2 section of
~/.claude/rules/formatting/code-formatting.md,
~/.claude/formatting-examples/05-html-jinja.html,
~/.claude/formatting-tools/html-sweep/README.md, and
~/.claude/formatting-tools/HANDOFF-prompt.md. Open AI Strategy's
leaderboard_assistant/templates/base.html and index.html as the model.
Decisions 12 and 13 apply.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F3 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-format-html. Never work on main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
   Record the count, capture the screenshot-diff baseline, and render
   every page through the test client, signed in and signed out, into the
   session scratchpad.
3. Sample-file review gate (HTML): run every pass on
   blueprints/main/templates/main/base.html and prove it with the render
   comparison and the screenshot diff. Give me a clickable link to it, a
   short summary of what changed, every comment you deleted, and the git
   diff command, then STOP until I approve. Carry any correction I ask for
   into the rest.
4. On approval, do the other 46 templates, one commit per pass, and add
   html to scripts/git-hooks/format-languages in the last commit.
5. Prove it: the render comparison on every page, the screenshot diff, the
   full suite (same count), and check_format.py on every template, each
   gated on its exit code.
6. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-format-html
   (never by hand). Read the service log for a clean boot and run the
   staging health check from the README against 127.0.0.1:8027.
7. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so. The one exception is decision 12b:
   then run the ship prompt below yourself once every check passes.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f4-html.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F4 report. It needs no edits.

```
Ship step F4 (format the templates) of the Treks and the City standards
cleanup to production, following docs/standards-cleanup/f4-html.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step F4 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-format-html and confirm it
   passes, gating on the exit code.
2. Merge standards-format-html to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028.
4. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
5. Mark step F4 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
6. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step F5, whose prompt is at
   the bottom of docs/standards-cleanup/f5-other-files.md.
```
