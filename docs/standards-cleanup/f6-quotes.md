# Step F6: Convert the Quotes

Branch: `standards-format-quotes`

The sixth formatting step. Read "Formatting comes first" in the README before anything else. The rule wants double quotes in Python, JavaScript, HTML attributes, and Jinja literals outside an attribute, as AI Strategy now has them. This is not a whitespace change, so it has its own step and its own proof, the "Step 2: quote cleanup" section of `~/.claude/rules/formatting/code-formatting.md`.

## Decisions this step reads

Decisions 12 and 13, from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Counted on 2026-10-20, this app already uses double quotes almost everywhere. What remains is small:

- Python: 162 single-quoted strings, in 16 of the 101 files (counted with `tokenize`, so text inside a string does not count)
- JavaScript: about 86 single-quoted spans, many of them inside template literals or HTML strings, which stay
- Templates: about 60 single-quoted attribute values and Jinja literals, many of them a Jinja literal inside a double-quoted attribute (`href="{{ url_for('main.index') }}"`), which stays single

A single quote stays where the string holds a double quote, or where the language needs it (a JavaScript template literal, a CSS `url()` value, or a Jinja literal inside a double-quoted attribute). Look for the two cases AI Strategy kept on purpose as well: a string a test matches as exact text, and single-quoted HTML attributes inside a Python or JavaScript string. List what you keep and why, for Annie to confirm.

## The changes

One commit per language: Python (`quotes_py.py`), JavaScript (`quotes_js.js`), HTML attributes, then the Jinja literals outside an attribute (`quotes_jinja.py`), each on its sample first. The samples are the files with the most single quotes in each language, found with the counts above (name them in the report), and `blueprints/main/templates/main/base.html` for the templates.

## Proving it

- Python: The `ast.dump` of every file is identical before and after.
- JavaScript: A token comparison that treats `'x'` and `"x"` as the same string finds no other change, and `node --check` passes.
- HTML: Every page renders the same through the Flask test client, signed in and signed out.
- Jinja: Every template parses to the same Jinja tree (`quotes_jinja.py --verify main`).
- The full suite passes with the same count before every commit. The screenshot diff and the browser test pass after the JavaScript and HTML commits.
- `check_format.py` still exits 0 on every changed file.

## Done when

Every string that can take double quotes has them, each kept single quote is on the list Annie approved, every proof above passes, and the suite passes with the same count.

## Rollback

Revert the merge commit.

## Paste-ready prompt: build and stage

```
Run step F6 (convert the quotes) of the Treks and the City standards
cleanup, following docs/standards-cleanup/f6-quotes.md exactly. Read
docs/standards-cleanup/README.md first, starting with "Formatting comes
first", then the Quotes rule and the "Step 2: quote cleanup" section of
~/.claude/rules/formatting/code-formatting.md, and the quote notes in
~/.claude/formatting-tools/HANDOFF-prompt.md. Decisions 12 and 13
apply.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step F5 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-format-quotes. Never work on main.
2. Run venv/bin/python3 -m pytest and confirm it passes before any change.
   Record the count. Count the single-quoted strings in each language, and
   list the ones that must stay single, with the reason for each.
3. Sample-file review gate (Python): convert the Python file with the most
   single quotes and prove it with ast.dump. Give me a clickable link to
   it, a short summary, the list of quotes kept, and the git diff command,
   then STOP until I approve. Then do the rest of the Python.
4. Sample-file review gate (JavaScript): convert the script with the most
   single quotes and prove it with the token comparison and node --check.
   Give me a clickable link, a short summary, the quotes kept, and the git
   diff command, then STOP until I approve. Then do the rest.
5. Sample-file review gate (HTML and Jinja): convert
   blueprints/main/templates/main/base.html, attributes first, then the
   Jinja literals outside an attribute with quotes_jinja.py, and prove it
   with the render comparison and quotes_jinja.py --verify main. Give me a
   clickable link, a short summary, the quotes kept, and the git diff
   command, then STOP until I approve. Then do the rest.
6. Prove it: every check in the step file, the full suite (same count),
   the screenshot diff, the browser test, and check_format.py on every
   changed file, each gated on its exit code.
7. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-format-quotes
   (never by hand). Read the service log for a clean boot and run the
   staging health check from the README against 127.0.0.1:8027.
8. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so. The one exception is decision 12b:
   then run the ship prompt below yourself once every check passes.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/f6-quotes.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step F6 report. It needs no edits.

```
Ship step F6 (convert the quotes) of the Treks and the City standards
cleanup to production, following docs/standards-cleanup/f6-quotes.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step F6 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-format-quotes and confirm
   it passes, gating on the exit code.
2. Merge standards-format-quotes to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production, read the
   service log for a clean boot, and run the production health check from
   the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R) the pages I check.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step F6 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step F7, whose prompt is at
   the bottom of docs/standards-cleanup/f7-python-structure.md.
```
