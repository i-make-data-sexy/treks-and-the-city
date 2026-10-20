# Step 8: Design Tokens

Branch: `standards-design-tokens`

Every raw color, font size, and line height in the CSS becomes a token holding the exact same value, and a pre-commit gate stops raw values from coming back. A visitor sees no pixel change. The skill is `~/.claude/skills/design-tokens/SKILL.md`.

## Decisions this step reads

Decision 25 (consolidation) and decision 26 (the hand-kept palette copies), from `docs/standards-cleanup/README.md`. Stop if either is blank.

## Background

The app already has a strong token file. `static/css/variables.css` defines 37 tokens, the five brand roles with their tints, the neutrals, `--rule`, and the font families, and `CLAUDE.md` forbids any color outside it. Measured on 2026-10-20 with `check_raw_values.py`, across the 4 CSS files (before step 7 split them, so recount at the start):

| Check | Raw values |
|---|---|
| `color` (hex) | 35 (29 in `app.css`, 6 in `chat.css`) |
| `rgb` (`rgb()` and `rgba()`) | 57 |
| `font-size` | 173 |
| `line-height` | 33 |

The font sizes are the bulk: 14px (33 uses), 13px (23), 12px (21), and 15px (19) lead, alongside half sizes like 12.5px, 13.5px, and 14.5px.

Two places hold a hand-kept copy of the palette that CSS variables cannot reach, per `CLAUDE.md`: the Leaflet pin colors in the map script (8 quoted hex values in `app.js`, such as `IN_COLOR = "#1D3557"` at line 2415, plus `"#9aa3ac"` and `"#D29235"`, which are not in the palette) and `theme_color` and `background_color` in `static/manifest.webmanifest`. The templates hold 15 hex values: the four Google logo fills on the sign-in button (`login.html:28-31`), which are Google's required brand colors and stay, and `<meta name="theme-color" content="#ffffff">` in the base template.

There is no pre-commit gate for raw values. Step F1 installed `scripts/git-hooks/pre-commit` for formatting, so this step appends to it.

## The changes

1. Run `python3 ~/.claude/skills/design-tokens/scripts/audit_tokens.py .` for the cluster report, and recount with `check_raw_values.py` per check.
2. Pass A, extraction. Every literal becomes a token holding its exact value, named for its role, in `static/css/variables.css`. Font sizes follow the skill's type-scale guidance, extracting the exact values first. Every `rgba()` that is a brand role at an opacity becomes a token named for that role and its use.
3. Per decision 25, consolidation (merging near-duplicate colors, snapping the half sizes onto a scale) either runs as step 8B after this step ships, or not at all.
4. Per decision 26, either read the pin colors from the CSS variables at runtime (`getComputedStyle(document.documentElement)`) so the copy in the script goes away, or keep the copy with a test that fails when it drifts from `variables.css`. The two pin colors outside the palette (`#9aa3ac` and `#D29235`) become tokens first, or map to the nearest palette role if Annie approves the visual change. The manifest and the `theme-color` meta tag cannot read CSS, so they get the drift test either way. The Google logo fills stay as they are.
5. Append the raw-value gate to `scripts/git-hooks/pre-commit` (`check_raw_values.py --staged --checks color,rgb,font-size,line-height`), and add a test that runs the same check on every tracked CSS file, so the suite fails even where the hook is not installed.

The samples are the stylesheet with the most raw values after step 7's split (name it in the report, with `variables.css`) for CSS, the map script that paints the pins for JavaScript, and the new raw-value test for Python.

## Done when

```
git ls-files '*.css' | xargs python3 ~/.claude/skills/design-tokens/scripts/check_raw_values.py --checks color,rgb,font-size,line-height
```

reports zero raw values, `scripts/screenshot-diff/run.sh main standards-design-tokens` reports no changed pixels, and every file the step changed passes `check_format.py` and `check_style.py`. Re-run `format_css.py` on every changed stylesheet since a token name longer than the value it replaced moves the columns.

## Rollback

Revert the merge commit. Token extraction is value for value, so reverting one file at a time is also safe.

## Paste-ready prompt: build and stage

```
Run step 8 (design tokens) of the Treks and the City standards cleanup,
following docs/standards-cleanup/08-design-tokens.md exactly. Read
docs/standards-cleanup/README.md, the "Brand colors only" section of
CLAUDE.md, and ~/.claude/skills/design-tokens/SKILL.md first. Decisions
25 and 26 apply; stop if either is blank.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Confirm step 7B is merged and live (marked done in the README). Branch
   off an up-to-date main as standards-design-tokens. Never work on main.
2. Run venv/bin/python3 -m pytest and venv/bin/python3 -m pytest -m browser
   and confirm both pass before any change. Capture the screenshot-diff
   baseline.
3. Run audit_tokens.py and recount check_raw_values.py per check, and
   report the numbers.
4. Sample-file review gate (CSS): run Pass A on the stylesheet with the
   most raw values. Run the screenshot diff, then give me a clickable link
   to it and to static/css/variables.css, a short summary (the tokens added
   and their names), the diff result, and the git diff command, and STOP
   until I approve. Carry any naming correction into the rest.
5. On approval, run Pass A on every other stylesheet.
6. Sample-file review gate (JavaScript): apply decision 26 to the map
   script's pin colors. Give me a clickable link, a short summary, and the
   git diff command, then STOP until I approve.
7. Sample-file review gate (Python): add the raw-value test and the
   palette drift test. Give me a clickable link, a short summary, and the
   git diff command, then STOP until I approve. Append the gate to
   scripts/git-hooks/pre-commit.
8. Prove it: the check_raw_values.py command in the step file (zero), the
   screenshot diff (no changed pixels), the browser test, the full suite,
   and check_format.py and check_style.py on every changed file, each
   gated on its exit code.
9. Push, and deploy the branch to staging with
   venv/bin/python3 scripts/deploy.py staging --branch standards-design-tokens
   (never by hand). Run the staging health check from the README against
   127.0.0.1:8027.
10. Report what you verified and how, and STOP. Do not merge to main or
    touch production until I say so.

When you stop, offer the ship-to-production prompt at the bottom of
docs/standards-cleanup/08-design-tokens.md as a lettered to-do, rather
than pasting it.
```

## Paste-ready prompt: ship to production

Paste this once you are happy with the step 8 report. It needs no edits.

```
Ship step 8 (design tokens) of the Treks and the City standards cleanup
to production, following docs/standards-cleanup/08-design-tokens.md and
the rules in docs/standards-cleanup/README.md. This is my go-ahead for
step 8 only.

Repo root: /Users/anniecushing/Dropbox/Annielytics/Code/Python/Treks and the City

1. Run venv/bin/python3 -m pytest on standards-design-tokens and confirm
   it passes, gating on the exit code.
2. Merge standards-design-tokens to main and push.
3. Deploy with venv/bin/python3 scripts/deploy.py production and run the
   production health check from the README against 127.0.0.1:8028.
4. Remind me to hard-refresh (Command-Shift-R) the pages I check.
5. Switch staging back to main with
   venv/bin/python3 scripts/deploy.py staging.
6. Mark step 8 done in docs/standards-cleanup/README.md with today's date
   and the merge commit, commit, and push to main.
7. Give me https://www.annielytics.com/tools/treks-and-the-city/ to
   spot-check. Then tell me the next step is step 9, whose prompt is at
   the bottom of docs/standards-cleanup/09-inline-code.md, unless decision
   25 chose a step 8B, in which case it is
   docs/standards-cleanup/08b-token-consolidation.md.
```
