# Treks and the City

A private app that indexes your Google Maps saved lists and custom My Maps
locally, so you can search and filter them the way Google will not. It runs
as a progressive web app, which means it installs to a phone home screen
straight from the browser with no app store involved.

It answers the questions Google Maps cannot, such as which of your saved
museums cost under $20, which of your restaurants have bone marrow on the
menu, and which places you saved from a Facebook reel and then forgot.

## Running it

```bash
python3.11 -m venv venv
venv/bin/python3 -m pip install -r requirements.txt
venv/bin/python3 app.py
```

Open http://127.0.0.1:5057/ on your laptop, or find your Mac's local IP and
open the same port from your phone on the same wifi. The app ships with a
small sample library already loaded so you can see it working before your
own exports are in.

## Getting your data in

First work out which kind of map you have, because they export differently.

- A URL like `google.com/maps/@40.66,-74.11,.../data=...!2s<id>` is a saved
  list inside the main Maps app. These come out of Google Takeout.
- A URL like `google.com/maps/d/edit?mid=...` is a custom My Map. These
  export from the My Maps page itself.

The `/maps/d/` in the path is the whole tell.

### Saved lists, via Takeout

1. Go to takeout.google.com, signed in as the account holding the lists.
2. Press Deselect all.
3. Tick Saved, which is where the lists live. Tick Maps and Maps (your
   places) too, since starred and labeled places sometimes land there
   instead, and they cost nothing extra.
4. Next step, then choose send download link by email, export once, and
   .zip.
5. Create export. Maps data usually arrives within minutes.
6. Download and unzip it.

### My Maps, if you have any

Open My Maps, open the map, use the three dot menu, and choose Export to
KML/KMZ. Pick the whole map rather than a single layer. These carry real
coordinates, so distance sorting works immediately.

### Loading it

Point the importer straight at the unzipped folder. It searches
recursively and skips Takeout's own bookkeeping files, so nothing needs
copying by hand.

```bash
venv/bin/python3 scripts/import_takeout.py --dry-run ~/Downloads/Takeout
venv/bin/python3 scripts/import_takeout.py ~/Downloads/Takeout
```

The dry run reads everything and reports what it found without writing,
which is the safe way to confirm your lists parsed before importing. The
Import screen does the same thing for files placed in `data/imports/`.

Re-importing is safe. Places are matched on their Google place id, falling
back to the legacy cid and then an exact name match, so a place saved to
three lists becomes one record on three lists rather than three duplicates.

## Filling in what Google never gave you

Google gives you price bands from $ to $$$$, which cannot answer "under
$20", and it gives you no vibe, no visit length, and no dish index. Two
enrichment passes fix that.

```bash
venv/bin/python3 scripts/enrich.py --local     # Free, instant
venv/bin/python3 scripts/enrich.py --claude    # Needs ANTHROPIC_API_KEY
```

The local pass reads your own list names and notes. A place on a list called
"Weird Museums" with a note saying "$15 suggested" becomes a museum, tagged
weird, priced at 15, with no API call. The Claude pass fills in real prices,
types, visit lengths, and a one line summary for everything the local pass
could not establish.

## Choosing which lists count

Not every saved list is an outing. The picker at `/lists/` sorts all of
them into four buckets and pre-ticks a starting state, which you then
override however you like.

Local and I could not tell start included. Other cities and countries, and
Records and logistics, start excluded. Anything the classifier cannot place
lands in I could not tell and stays included, because guessing "exclude"
risks quietly dropping a real list.

Excluding a list never deletes anything. It drops the list from the filter
chips, keeps its places out of the tagging queue, and hides them from
search. A place sitting on both an included and an excluded list stays
visible. Every decision is reversible from the same screen, and the picker
remembers what you have already sorted rather than re-guessing it.

## Tagging

The vocabulary lives in `taxonomy.json`, grouped into seven shelves purely
so 34 tags read as something scannable rather than a wall. Tags stay flat
in the database. Editing that file and restarting is all it takes to add,
rename, or regroup a tag, and your existing assignments survive it.

Three things make the tagging pass fast.

- Bulk apply: A whole list gets tagged in one action, and the dashboard
  proposes the tags that fit most places on it. Everything on NYC Thrift
  Stores is a shop and is secondhand, and saying that once beats saying it
  twenty-seven times. A bulk apply can be undone without disturbing
  anything you picked by hand.
- Suggestions: Each place arrives with dashed chips proposing tags, drawn
  from its list names, its own name and note, any video link, and its
  coordinates. Confirming a guess is faster than making a decision.
- Implications: Picking "water view" also records "view", so the broad
  filter keeps working without you having to tick both.

Lists that are not outings, such as Medical or Former Addresses, can be
hidden from the dashboard. A hidden list keeps its places and tags, it
just stops feeding the tagging queue and stops appearing as a filter chip.

## How search behaves

A query is parsed into structured filters first, then those filters run as
ordinary SQL, so results are explainable rather than depending on a
similarity score nobody can audit. "Creative museums for under $20" becomes
a type of museum, a price cap of 20, and a vibe of creative.

Three rules make the results honest.

- Type and price filter, since they are objective.
- Vibe words rank rather than exclude, since "creative" is a judgment call
  and dropping a weird little museum because nobody tagged it creative is
  the wrong trade.
- A place with no enrichment yet is included rather than excluded, and says
  so on its card. Not having looked is not the same as not matching.

Every result carries a provenance line explaining why it matched and where
it came from, such as "on Weird Museums, saved from instagram, about $15".

## Installing it on a phone

Open the app in Safari or Chrome on your phone and use Add to Home Screen.
Three files do the work.

- `static/manifest.webmanifest` tells the browser the name, icon, colors,
  and that it should open without browser chrome.
- `static/js/sw.js` is the service worker, which caches the shell so the app
  opens instantly and still renders something useful underground.
- The meta tags in `base.html`, which are what iOS actually reads.

The service worker is served from `/sw.js` rather than from `/static/`,
because a service worker can only control pages at or below its own URL
path. Serving it from `/static/js/` would limit it to that folder.

## Capturing a reel without leaving the app

The manifest registers the app as a share target, so on Android you can
share a reel or video straight into it and the link lands in an Inbox list
with its source attached. iOS has no share target API, so an iOS Shortcut
that posts `url` and `title` to `/capture/` does the same job.

## Configuration

Copy `.env.example` to `.env`. Every key is optional. Without them the app
still imports, searches, filters, and ranks. With `ANTHROPIC_API_KEY` set
you get natural language query parsing and the enrichment pass. With
`GOOGLE_MAPS_API_KEY` set you can extend it to live discovery search for
places you have not saved.

### Sharing chat usage between staging and production

Staging and production each keep their own `places.db` on purpose -- one
is the real library, the other a scratch copy for testing changes. But
both spend from the same Anthropic key, so the chat usage ledger
(`chat_usage`, see `services/chat_db.py`) lives in its own database file
rather than inside `places.db`, and can be pointed at one shared location
so both environments' totals, and the monthly budget and hourly rate cap
that guard them, are one real number instead of two that each think
they're the whole picture.

Locally this needs no setup -- `CHAT_DB_PATH` unset just puts the ledger
beside `places.db`, same as before. On the server, set `CHAT_DB_PATH` in
BOTH staging's and production's `.env` to the same absolute path, outside
either app's own directory so a redeploy can never delete it, e.g.:

```
CHAT_DB_PATH=/home/anniecushing/apps/shared/treks-and-the-city/chat_usage.db
```

Also set `APP_ENV=staging` / `APP_ENV=production` in each `.env` -- a
label only, recorded on each row so the usage page can show which
environment logged it, but it plays no part in the shared total or caps.

If either environment already has chat history in its old `places.db`,
carry it over once with `scripts/migrate_chat_usage.py` (run with
`--dry-run` first) so the combined total doesn't start from zero:

```bash
python3 scripts/migrate_chat_usage.py \
    --source /home/anniecushing/apps/staging/treks-and-the-city/data/places.db \
    --source-env staging \
    --dest /home/anniecushing/apps/shared/treks-and-the-city/chat_usage.db

python3 scripts/migrate_chat_usage.py \
    --source /home/anniecushing/apps/treks-and-the-city/data/places.db \
    --source-env production \
    --dest /home/anniecushing/apps/shared/treks-and-the-city/chat_usage.db
```

## Logging in

Search and the map are open to anyone with the URL. Everything else is
behind Google Sign-In, split into two roles:

- **admin** reaches Manage (lists, tags, review, closures, seasonal, no
  pin, import) and Chat both. The Manage button itself is only ever
  shown to an admin session.
- **chat** reaches Chat, plus Quick Add for pasting a Google Maps link
  and filing it with a list, a note, and tags. Nothing else under
  Manage.

Nobody else's Google account gets a session at all -- not "logged out",
turned away outright, no matter how valid their own Google sign-in was.
Who's on each list lives in `ADMIN_EMAILS` / `CHAT_EMAILS` in `.env` (see
`.env.example`); `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` come from
the Google Cloud Console (APIs & Services > Credentials > OAuth client
ID, type "Web application") and identify this app to Google. See
`services/auth.py` and `services/google_oauth.py` for how the two fit
together.

The client is the shared "Annielytics Apps (Web)" client in the
`annielytics` Google Cloud project, which the Firebase login for the other
Annielytics apps also uses. Treks has its own secret on that client, added
on 2026-11-02. Leave the older secret alone, since Firebase depends on it,
and don't remove the Treks secret as unused. Treks' four callback addresses
(`/auth/google/callback/` on www, staging, `127.0.0.1:5057`, and
`localhost:5057`) sit in the client's redirect list next to Firebase's.
Treks' first client lived in the `crawl-canvas` project and stopped working
when that project was shut down on 2026-10-28.

## Layout

```
app.py                      App factory, plus the two PWA routes
config.py                   Environment based config
services/db.py              SQLite connection and schema
services/importers.py       Takeout CSV, Takeout GeoJSON, and My Maps KML
services/search.py          Query parsing, filtering, ranking, provenance
services/enrich.py          Local inference pass and the Claude pass
blueprints/main/routes.py   Screens, actions, and JSON endpoints
scripts/import_takeout.py   Command line importer
scripts/enrich.py           Command line enrichment
```

## Resetting

Delete `data/places.db` and re-run the importer. Nothing else holds state.
