# Kickoff prompt — expand Google Places enrichment + Haiku fallback

Paste everything below into a fresh Claude Code session opened in this
project directory (`Treks and the City/`). It's self-contained — the new
session has none of this conversation's context.

---

You're extending the Google Places enrichment already built in this app
(`services/resolver.py`, `services/db.py`, `scripts/backfill_descriptions.py`).
The existing pattern: `FIELD_MASK` on the Places API (New) request already
includes `places.editorialSummary` (the "About" description), which pins
every resolve call to the "Enterprise + Atmosphere" pricing tier ($40 per
1,000 calls). Google bills the **whole call once at the highest tier
present, not per field** — confirmed against the official docs — so adding
more fields from that same tier costs nothing extra per call. The cost
driver is entirely how many *places* get a fresh call, not which fields are
in it.

## Read first

- `services/resolver.py` — `FIELD_MASK`, `lookup()`, `fetch_description()`,
  `save_result()`, `backfill_descriptions()`. This is the pattern to extend,
  not replace.
- `services/db.py` — `EXPECTED_COLUMNS["places"]` and the `places` CREATE
  TABLE statement. Schema changes go through `migrate_schema()` (ALTERs a
  missing column onto the live database; never drop/recreate the table).
- `scripts/backfill_descriptions.py` — the CLI script template for a
  backfill pass, including `--limit` and `--tagged-only` flags.
- `services/suggest.py` — `suggest_for_place()`, `KEYWORD_TAGS`, and the two
  keyword-collision exceptions already built (`NOT_ACTUALLY_FREE` for
  "library", `COMBO_VENUE_WORDS` for "coffee shop"). This is where the
  override behavior below plugs in.
- `blueprints/main/templates/main/tag_place.html` — where `description`,
  `resolved_name`, and `address` are currently surfaced, for the display
  pattern to extend.

## Fields to add

All of these ride the same call, same price, once you're already at the
Enterprise + Atmosphere tier. Add them all to `FIELD_MASK` and to the
Place Details field mask in `fetch_description()`.

**Tag-overriding fields** (see "Override behavior" below):
- `servesCoffee` → overrides the `caffeine` tag
- `servesBeer`, `servesWine`, `servesCocktails` → overrides the `alcohol`
  tag (true if any of the three is true)
- `goodForChildren` → overrides the `kid friendly` tag
- `priceLevel` → overrides `free` / `cheap` / `fancy`

**New display fields** (surface on the tag page, no tag interaction):
- `rating`, `userRatingCount`
- `regularOpeningHours` (nested object — store as JSON text; the useful
  part is `weekdayDescriptions`, an array of human-readable lines)
- `websiteUri`
- `nationalPhoneNumber`
- `accessibilityOptions` (nested; the useful part is
  `wheelchairAccessibleEntrance`, a boolean — this field alone is on the
  cheaper Pro tier, so it was effectively free even before this work)

**Fallback description sources** (for when `editorialSummary` is empty —
it was empty in 33 of 34 test cases):
- `generativeSummary` — AI-written by Google, likely much better coverage
- `reviewSummary` — synthesized from reviews

**Restroom + amenities** (this is what kicked off this whole thread):
- `restroom`
- `outdoorSeating`, `delivery`, `takeout`, `dineIn`, `reservable`,
  `allowsDogs`, `parkingOptions`, `paymentOptions`

Skip (not relevant to a NYC saved-places app, deliberately left out):
`evChargeOptions`, `evChargeAmenitySummary`, `fuelOptions`,
`routingSummaries`, full `reviews` text (rating + reviewSummary already
condense this signal cheaper).

## Schema changes

New nullable columns on `places` (add to both `EXPECTED_COLUMNS["places"]`
in `services/db.py` AND the CREATE TABLE statement, matching how
`description` was just added):

```
serves_coffee        INTEGER   -- 1/0/NULL (boolean)
serves_alcohol        INTEGER   -- derived: any of servesBeer/Wine/Cocktails
good_for_children     INTEGER
price_level           TEXT      -- Google's PRICE_LEVEL_* enum string
rating                REAL
rating_count          INTEGER
opening_hours         TEXT      -- JSON array of weekday description strings
website_url           TEXT
phone                 TEXT
wheelchair_accessible INTEGER
generative_summary    TEXT
review_summary        TEXT
restroom              INTEGER
outdoor_seating       INTEGER
delivery              INTEGER
takeout               INTEGER
dine_in               INTEGER
reservable             INTEGER
allows_dogs           INTEGER
parking_options       TEXT      -- JSON, Google returns a small nested object
payment_options       TEXT      -- JSON, same
```

For any boolean field, store `NULL` when Google's response omits the
attribute entirely (unknown) — don't coerce a missing attribute to `0`.
That distinction matters for the override behavior below and for the
Haiku fallback trigger.

## Override behavior (my explicit call, not just a suggestion)

**When Google's structured field is present (not NULL), it replaces the
keyword-guessed suggestion for that tag entirely** — don't run the keyword
heuristic for that tag when Google's real field is known; only fall back
to keyword-guessing when Google's field is NULL (unknown).

- Still render as a **suggestion chip**, not an auto-applied tag — keep
  the existing "tap to confirm" model, don't change that part of the UX.
- But the **reason/provenance text should say it came from Google**, not
  read like a guess: e.g. `"Google confirms this serves coffee"` instead
  of `'"coffee" in the name'`. This is a stronger signal than a keyword
  match and should read that way.
- When Google's field is explicitly `false` (e.g., `goodForChildren` is
  confirmed false), the tag should NOT be suggested at all, even if the
  keyword guesser would have matched on the name/note. A confirmed "no"
  overrides a maybe.
- When Google's field is NULL (Google doesn't know), fall through to the
  existing keyword-guess behavior unchanged.

Wire this into `suggest_for_place()` in `services/suggest.py`, likely as a
short-circuit check before each affected tag's keyword-loop iteration,
mirroring the shape of the existing `NOT_ACTUALLY_FREE` /
`COMBO_VENUE_WORDS` exceptions already in that file.

## Haiku fallback for descriptions + restroom

**Scope: only these two fields, only when Google has nothing.** Don't
build a general-purpose Haiku enrichment pipeline — just these two gaps.

- **Description fallback**: when `description`, `generative_summary`, AND
  `review_summary` are all NULL/empty for a place, that's a Haiku
  candidate.
- **Restroom fallback**: when `restroom` is NULL (Google doesn't know),
  that's a Haiku candidate.

**Mechanism**: spawn Haiku agents (the Agent tool's `model: "haiku"`
option) with web search access, one per place or small batch, searching
something like `"<place name>" "<address>" restroom` or `"<place name>"
"<address>" about description`. This mirrors what Annie has seen Gemini
do when it asks for an address to disambiguate a specific branch — her
saved places are already resolved to a specific `place_id`/address, so
there's no disambiguation problem here.

**Critical: label the source, don't blend it with Google's data.** Add a
`description_source` and `restroom_source` column (values: `"google"` or
`"ai_inferred"` or NULL). On the tag page, an AI-inferred answer must
render with a visibly different, lower-confidence treatment — e.g. "AI's
best guess, unconfirmed" — never presented with the same visual weight as
a Google-sourced fact. This matches the app's existing honesty pattern
(see `row["unverified"]` in `services/search.py` and the
`missing_type`/`missing_price` flags) — a guess and a verified fact should
never look the same on screen.

**Do not treat a Haiku "yes" on restroom as license to suggest a tag or
badge with the same weight as a Google-confirmed one** if you build any
restroom-related UI beyond a plain field — keep the provenance visible
everywhere it's read, not just in the database.

## Workflow — checkpoints, don't skip these

1. **Propose the plan first** (which fields go where, the exact override
   logic, the Haiku prompt/search query shape) and get a quick sign-off
   before writing code — this is a big surface area across resolver,
   schema, suggestion engine, and templates.
2. Build the schema + resolver changes. Test the field mask against 2-3
   real places first (near-zero cost, confirms the response shape before
   committing to a design) — the same way `fetch_description()` was
   verified against 79th Street Greenmarket and 6BC Botanical Garden
   before anything ran at scale.
3. Build the suggestion-override logic and verify it against known cases:
   a place with `goodForChildren: true`, a place with it `false`, a place
   with it `NULL` (should still keyword-guess).
4. Build the tag-page display for the new fields (rating, hours, website,
   phone, amenities) — keep it readable, don't just dump 15 new lines;
   group logically (Google's own info block, similar to how
   `resolved_name` + `description` + `address` already group together).
5. **Before running the backfill at scale, count how many places actually
   need a fresh call and report the cost estimate** (at $40/1,000 calls),
   same as the existing `backfill_descriptions.py` script already does —
   extend that script (or add a new one) to also report per-field
   population once the Enterprise-tier fields are added, so it's clear
   what's actually populating vs. coming back empty. **Stop and get an
   explicit go-ahead before running the full-library pass.** Annie is on
   the pay-as-you-go Claude plan and this genuinely spends real money —
   don't treat an earlier "yes, run it" for descriptions as blanket
   authorization for this larger pass.
6. For the Haiku fallback, run it only on the leftover gap (places where
   Google's fields came back empty), and only after the Google pass is
   done and its coverage is known — no point guessing at a description
   Google was about to hand over for free.
7. Never test schema or backfill changes against the live
   `data/places.db` directly — copy it to a temp path first
   (`services.db.connect_standalone` on the copy), same convention used
   throughout this app's development. The live database is not a test
   fixture.

## What NOT to do

- Don't auto-apply any tag, Google-sourced or not — suggestions stay
  tap-to-confirm across this whole app, no exceptions.
- Don't let an AI-inferred (Haiku) answer look identical to a
  Google-sourced one anywhere it's displayed.
- Don't run a bulk paid pass (Google or Haiku) without reporting the
  count and estimated cost first and getting a go-ahead.
- Don't add the EV/fuel/routing fields or full review text — out of scope
  per the "skip" list above.
