# Step 11: Layout

Branch: `standards-layout`

## Decisions this step reads

Decision 29 (how far to take the v2 structure in an app with its own header design), from `docs/standards-cleanup/README.md`. Stop if it is blank.

## Background

The baseline asks for the v2 header inside the page wrapper and the sticky footer's end state, per `~/.claude/rules/design/replicate-model-picker-mobile-header.md` and `~/.claude/rules/design/sticky-footer.md`. The sticky-footer rule lists this app among the ones with a different layout, to be checked by eye before assuming either fix applies. Checked on 2026-10-20 in `blueprints/main/templates/main/base.html` (`templates/main/base.html` after step 4):

- The app has its own header, `<header class="app-header">`, not the Annielytics `.site-header`. It carries the Treks logo and the app's own navigation, not the annielytics.com menu, so the header rule's markup and menu items do not carry over. Its inner `.wrap.header-inner` div is the v1 pattern the header rule removes.
- The header, each content block (`.wrap.page-heading` and the other `.wrap` divs), and the footer are direct children of `<body>`. There is no single page wrapper and no `<main>` landmark, so screen readers get no main region.
- The footer is a single Log in button, shown only to signed-out visitors (`show_login_footer`). It is already pinned to the bottom of a tall window: `body.has-footer` is a flex column and an empty `.footer-fill` div takes the spare height (merge 7486084). The 404 page has its own footer rules.

## The changes

Under decision 29a (structure only, no visual change):

1. Wrap the page in one wrapper holding the header, a `<main class="page-body">` with every content block, and the footer, per the sticky-footer rule's markup. The header keeps the Treks design and navigation, and loses only its inner `.wrap` div if the CSS can carry its width without it.
2. Replace the body-level flex and the `.footer-fill` spacer with the rule's end state, so `.page-body` (`flex: 1 0 auto`) takes the spare height and the footer's own top margin is the only gap above it, stripped per the rule's last-block selector with this app's hidden classes.
3. Keep the 404 page's footer looking exactly as it does.
4. Check the mobile header against the header rule's principles that apply to any app: no `position: absolute` on the menu, a single `change` listener on the checkbox toggle if the app uses one, and no click handler with `preventDefault()` on a label.

Under 29b, only item 4 runs, plus a `<main>` landmark around the content blocks.

Under 29c, mark the step not applicable in the README with this background as the evidence.

The samples are `templates/main/base.html` for the templates and the stylesheet holding the layout rules after step 7's split (name it in the report) for CSS.

## Proving it

- `scripts/screenshot-diff/run.sh main standards-layout` shows no change on any page taller than the window, signed in and signed out, at 375, 768, 1024, and 1440 wide.
- The footer pinning: on the signed-out home and the 404 page at 1440x1400, `document.querySelector('footer').getBoundingClientRect().bottom` equals `innerHeight`, as it does on `main`.
- The gap measurement from the sticky-footer rule, run on `main` and the branch, matches.
- The browser test passes.

## Done when

The gap measurement and the tall-window check pass as above, the screenshot diff shows no unexplained change, and every file the step changed passes `check_format.py` and `check_style.py`.

## Rollback

Revert the merge commit. The body-level flex and `.footer-fill` return with it.

## Paste-ready prompt: build and stage

```
Run step 11 (layout) of the Treks and the City standards cleanup,
following docs/standards-cleanup/11-layout.md exactly. Read
docs/standards-cleanup/README.md,
~/.claude/rules/design/sticky-footer.md, and
~/.claude/rules/design/replicate-model-picker-mobile-header.md first.
Decision 29 applies; stop if it is blank, and if it is c, mark the
step not applicable in the README on a docs-only branch, merge it, and
stop.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 10 is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-layout. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline, and measure the gap and the tall-window footer on main.
3. Sample-file review gate (HTML): restructure templates/main/base.html
   per decision 29. Give me a clickable link, a short summary, and
   the git diff command, then STOP until I approve. Then change any other
   template the restructure touches (the 404 page among them).
4. Sample-file review gate (CSS): change the layout rules in the
   stylesheet that holds them. Prove it with the screenshot diff and the
   footer measurements. Give me a clickable link, a short summary, the
   measurements, and the git diff command, then STOP until I approve.
5. Prove it: the screenshot diff, the gap measurement, the tall-window
   check, the browser test, the full suite, and check_format.py and
   check_style.py on every changed file, each gated on its exit code.
6. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-layout
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
7. Report what you verified and how, and STOP. Do not merge to main or
   touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/11-layout.md as a lettered to-do, rather than
pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 11 report. It needs no edits.

```
Ship step 11 (layout) of the Treks and the City standards cleanup to
production, following docs/standards-cleanup/11-layout.md and the rules
in docs/standards-cleanup/README.md. This is my go-ahead for step 11
only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-layout and confirm it
   passes, gating on the exit code.
2. Merge standards-layout to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R) the pages I check.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 11 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ (signed
   out, so the footer shows) and
   https://www.annielytics.com/tools/treks-and-the-city/no-such-page/ to
   spot-check. Then tell me the next step is step 12, whose prompt is at
   the bottom of docs/standards-cleanup/12-design-rules.md.
```
