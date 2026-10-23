# Treks and the City — Instructions for Claude

## Push instructions

Every change -- a new feature, a refactor, or a redesign -- goes on its
own branch off main and deploys to staging through `scripts/deploy.py`
(see "Deploying" below). Wait for Annie's go-ahead before merging to
main or deploying to production.

## Branching: every branch spins off main -- never off another branch

Start every branch from up-to-date `main`:
`git checkout main && git pull && git checkout -b <type>/<name>`.
**Never branch off another feature branch, and never merge one feature
branch into another** -- not even as a shortcut to get two approved
branches onto staging at the same time, since staging only runs one
branch per deploy.

This happened on 2026-10-04: two independent, already-approved
branches (each correctly spun off main on its own) both needed to be
live on staging at once. Merging one branch into the other instead of
into main tangled their history together and caused a real regression
-- a fix that lived on one branch silently vanished from staging the
moment the *other* branch was deployed on its own, because the two had
never actually been combined through main.

**The fix:** merge each approved branch into `main` on its own, then
deploy `main` to staging (or prod). If two branches genuinely need a
combined preview before either is approved, that is not a default
move -- ask first, since the answer is almost always "merge the
approved one to main and keep testing the other on its own branch."

## Comments: one line, and as few as possible

Every comment is a one-line label of a few words. Annie does not read
comments, so never explain why, narrate history, or write a paragraph.
The only exception is the About This File description at the top of a
file. Docstrings and JSDoc blocks stay on every function: a one-line
summary, then Args and Returns. `scripts/git-hooks/pre-commit` refuses
any staged file with a longer comment; it needs
`git config core.hooksPath scripts/git-hooks` once per clone.

## The database: staging and production share ONE file

As of 2026-09-05, staging and production point at the SAME database
(`~/apps/shared/treks-and-the-city/places.db` on the server, set via
`DATABASE_PATH` in each app's `.env` -- same pattern `CHAT_DB_PATH`
already used). There is nothing to sync between those two anymore;
they cannot drift apart because they are the same file. **This means a
schema change or a data operation tried on staging reaches production
data immediately** -- staging is no longer a safe sandbox for that the
way it originally was. Be as careful with staging's database as with
production's.

Local (the laptop) is still a genuinely separate machine with its own
`places.db`, and still needs `scripts/sync_library.py` to reconcile
with the server. See `services/library_sync.py`'s module docstring for
the full history and reasoning, including why the sync script still
lists staging and production as separate entries even though they now
resolve to one file.

## Deploying: always use scripts/deploy.py — no exceptions, no discretion

`scripts/deploy.py staging|production|both [--branch X]` pulls the
branch, restarts the service, smoke-tests it, and runs the library
sync (local <-> the shared server database) as its last step --
production only ever deploys `main`.

**This is not optional and there is no case where skipping it is your
call to make.** Deploying by hand -- `ssh` + `git checkout/pull` +
`sudo systemctl restart` -- skips the sync step and lets local drift
from the server, which already happened once (staging fell 37 places
behind, back when staging still had its own separate database). Every
deploy, staging or production, for any reason, goes through
`scripts/deploy.py`. Never construct the SSH/git/restart
steps yourself, even for a "quick" change. The only way the sync is
skipped is `--no-sync`, and that requires Annie to say so explicitly
for that one deploy -- it is never a default you choose.

## End every response with a TL;DR

Follow the global TL;DR and to-do format in `~/.claude/CLAUDE.md` -- two
`##` headings, never a bold-label template inside a code block.

## Git: always push after committing, but merging to main needs her word

Whenever you commit on a branch, push it immediately afterward (`git
push origin <branch>`) -- don't leave local commits sitting unpushed and
don't wait to be asked separately. That push is part of finishing the
commit, not a distinct step that needs its own go-ahead.

Merging a branch into `main` is different: it only happens on Annie's
explicit go-ahead, every time. Once she gives it and the merge lands,
push `main` immediately -- that push itself needs no separate ask.

## Brand colors only

The app's palette is fixed to these roles. Never introduce a new color --
reuse one of these (they're all defined as CSS variables in
`static/css/variables.css`).

| Role | Token | Hex | 20% tint token | Tint hex |
|---|---|---|---|---|
| Primary | `--color-navy` | `#1D3557` | `--color-navy-tint-20` | `#4A5D79` |
| Accent (warm) | `--color-gold` | `#E9A23B` | `--color-gold-tint-20` | `#EDB562` |
| Accent (strong warm) | `--color-brick` | `#C1440E` | `--color-brick-tint-20` | `#CD693E` |
| Accent (strong cool) | `--color-violet` | `#613D8F` | `--color-violet-tint-20` | `#8164A5` |
| Warm neutral | `--color-cream` | `#F5EEDD` | `--color-cream-tint-20` | `#F7F1E4` |

Plus the neutrals `--color-text` (`#333`), `--color-text-muted` (`#5F5F5F`),
`--color-border` (`#DEDEDE`), `--color-surface` (`#ffffff`), and
`--color-surface-sunken` (`#f7f7f7`, the page ground and the fill for sunken
controls). Cream is a text and accent colour, not a page ground -- a cream
page washed the app out.

Two things gold cannot do, because it is the one light role:

- **A gold fill never carries white text** (2.2:1). It carries
  `--color-navy` (5.7:1). Every gold fill in the app already does.
- **Gold is never small text on a light ground** (about 2:1 on its own soft
  panel). `--color-gold-shade-40` (`#8C6123`) covers that case.

Navy, brick, and violet all clear 4.5:1 both as text on white and as a fill
under white text.

A pill or chip that carries a role -- a list, a tag, a source, a confirmed
fact -- wears that role at full strength with white text (navy on gold), so
the badge row reads as colour at a glance. A pill with no role -- a plain
fact, a price, a rating, a "no" -- stays on the neutral fill, because colour
spent on every chip is colour spent on nothing.

Two places hold a copy of a palette hex that CSS variables cannot reach, so
they have to be updated by hand alongside `variables.css`:

- `static/js/map.js` and `static/js/options-panel.js` (the listing pin map)
  -- Leaflet paints map pins into SVG attributes
- `static/manifest.webmanifest` -- `theme_color` and `background_color`

The `.c-green` / `.c-amber` / `.c-rose` tag-shelf classes take their names
from each group's `color` value in `taxonomy.json`. They are slot labels,
not literal hues: `.c-green` fills with violet.

## Hairlines

Every rule in the app is `var(--rule)` -- 1px dotted, brand gold at half
strength. It draws the line where the white sheet hands off to the gray page
ground and the section rules inside a card, so both read as the same line.
Reach for that token rather than a new `1px solid` gray.

## Fonts

Playfair Display for headings, Mulish for body, both loaded from Google
Fonts in `base.html` as variable fonts.

- `--font-family-headings` is on `h1, h2, h3` only.
- The small uppercase micro-labels (`h2.detail-label`, `h3.shelf-title`) are
  headings for the document outline, not for the eye, so they are pulled back
  to `--font-family-main`. A display serif at 12px in tracked-out caps turns
  to mud. Any future micro-label heading needs the same exemption.
- Mulish sets noticeably wider than the old fallback stack. The nav pill
  sizing and the wordmark's `max-height` cap in the header are tuned around
  that; check the header still holds one row before changing either.
