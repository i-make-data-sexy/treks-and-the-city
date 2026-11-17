# Step 12: Design Rules

Branch: `standards-design-rules`

## Decisions this step reads

Decision 30 (the sweep underline in this app's palette) and decision 31 (the footer icon discs), from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

Measured on 2026-10-20 against each rule in `~/.claude/rules/design/`. This app has its own palette (navy, gold, brick, violet, and cream, per `CLAUDE.md`), which forbids any color outside `static/css/variables.css`, so the rules that name Annielytics brand blue or green take this app's tokens instead.

| Rule | State |
|---|---|
| Tooltip containment (`tooltip-containment.md`) | Mostly done. The map script already runs one portaled bubble (`.tip` on `<body>`, keyed off `data-tip`, 55 uses across 10 templates and the script), clamped inside `.options-panel`, `.card`, `.picker-bucket`, or `.wrap` with a 10px margin, flipping above near the bottom, hidden on scroll and resize, and shown on keyboard focus. Two gaps: the `.tip` rule sets no `text-align: left`, which the rule requires explicitly, and `quick-add.html` uses 5 native `title=` attributes as tooltips (the estimated-address notes and the suggested-tag reasons), which the rule does not accept as a substitute. |
| Sweep underline (`add-sweep-underline-to-links.md`) | Not applied. `a` sets `text-decoration: none` with no hover state, so in-content links show no hover cue beyond any color their own rule sets. `.link-button:hover` underlines on purpose. |
| Button underline (`remove-underlines-from-buttons.md`) | The app's buttons are `.action` (89 uses), not `.button`, and no Bootstrap is loaded, so nothing paints an underline on them today. The rule's multi-state guard is still missing. |
| Footer icon discs (`apply-footer-icon-disc-redesign.md`) | Does not fit as written. The footer is a single Log in button shown only to signed-out visitors, not a row of footer links. |
| Own error pages | The 404 is done: unknown paths render the app's own 404 template with a did-you-mean (merge 7486084), covered by `tests/test_not_found.py`. There is no 500 handler, so a server error shows Flask's plain default page. |

Step 11 may change the wrapper the tooltip clamps to (`.wrap`), so recheck the container list after it.

## The changes

1. Tooltips: Add `text-align: left` to `.tip`. Move the 5 `title=` tooltips in `quick-add.html` to `data-tip`. Confirm the clamp's container list still matches the layout after step 11. Add tests that fail on a template `title=` used as a tooltip (one that is not on an `<abbr>`, `<iframe>`, or link with visible text) and on any `content: attr(data-tooltip)` in a stylesheet.
2. Sweep underline: Per decision 30a, apply the rule to in-content links, hovering to `var(--color-brick)`, excluding `.action`, the chips and pills, `.link-button`, and the map's own controls. The header navigation sweeps too, per the rule.
3. Button underline: Add the rule's multi-state guard to `.action` (`.action`, `:hover`, `:focus`, `:active`, `:visited` all `text-decoration: none`).
4. Footer discs: Per decision 31a, they do not apply because the footer is a single Log in button. Note that in the report, and change nothing.
5. Add a 500 handler that renders the app's own error template (extending the base template, with no canonical and `noindex`), logs the exception, and shows no exception text. Test it with a route that raises under the test client.
6. Re-run the 404 check and each rule's verifying checklist in a browser.

The samples are the stylesheet holding the link and button rules after step 7's split for CSS, `templates/main/quick-add.html` for the templates, and the new test file for Python.

## Done when

Each rule's verifying checklist passes in a browser, run locally with Playwright (Cloudflare blocks automated browsers on the public hosts). Each tooltip trigger at its worst-case position shows a left-aligned bubble fully inside its container with a 10px margin, keyboard focus shows the same bubble, and scrolling hides it. The screenshot diff shows no change apart from the hover states and the moved tooltips. Every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit.

## Paste-ready prompt: build and stage

```
Run step 12 (design rules) of the Treks and the City standards cleanup,
following docs/standards-cleanup/12-design-rules.md exactly. Read
docs/standards-cleanup/README.md, the "Brand colors only" section of
CLAUDE.md, and these rules in ~/.claude/rules/design/ first:
tooltip-containment.md, add-sweep-underline-to-links.md,
remove-underlines-from-buttons.md, and
apply-footer-icon-disc-redesign.md. Decisions 30 and 31 apply;
stop if either is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 11 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-design-rules. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline.
3. Sample-file review gate (CSS): make the tooltip, sweep, and button
   changes in the stylesheet that holds the link and button rules. Give me
   a clickable link, a short summary, and the git diff command, then STOP
   until I approve. Then change any other stylesheet the rules touch.
4. Sample-file review gate (HTML): move the title= tooltips in
   templates/main/quick-add.html to data-tip. Give me a clickable link, a
   short summary, and the git diff command, then STOP until I approve.
5. If the tooltip's container list in the map script needs a change
   after step 11, that script is the JavaScript sample: give me a
   clickable link, a short summary, and the git diff command, and STOP
   until I approve.
6. Sample-file review gate (Python): add the tooltip guard tests. Give me
   a clickable link, a short summary, and the git diff command, then STOP
   until I approve.
7. Run every rule's verifying checklist locally with Playwright, the
   screenshot diff, the browser test, the full suite, and check_format.py
   and check_style.py on every changed file, each gated on its exit code.
8. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-design-rules
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
9. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/12-design-rules.md as a lettered to-do, rather
than pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 12 report. It needs no edits.

```
Ship step 12 (design rules) of the Treks and the City standards cleanup
to production, following docs/standards-cleanup/12-design-rules.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step 12 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-design-rules and confirm it
   passes, gating on the exit code.
2. Merge standards-design-rules to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R) the pages I check.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 12 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check (hover a link, and a tip icon in the options panel). Then
   tell me the next step is step 13, whose prompt is at the bottom of
   docs/standards-cleanup/13-url-prefix.md.
```
