"""
SQLite data layer for Treks and the City.

Owns the connection helper and the schema. SQLite is used rather than
Postgres so the whole app is a single portable file with no server to
run. Every query lives behind a function here or in search.py, so the
storage engine can be swapped later without touching the blueprints.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g


# ========================================================================
#   Schema
# ========================================================================

SCHEMA = """
-- A place saved on one or more lists, or discovered live and kept
CREATE TABLE IF NOT EXISTS places (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id        TEXT UNIQUE,          -- Google place_id once resolved
    cid             TEXT,                 -- Legacy Google customer id from old URLs
    slug            TEXT,                 -- Keyword URL, e.g. blue-bottle-coffee. See services/slugs.py
    name            TEXT NOT NULL,
    note            TEXT,                 -- Your own note from the saved list
    maps_url        TEXT,                 -- The Google Maps link Takeout gave us
    maps_url_override TEXT,               -- Hand-typed link that always wins over
                                           -- place_id/maps_url/coordinates, for the
                                           -- rare place Google gets wrong. See
                                           -- app.py's maps_link().
    media_url       TEXT,                 -- Reel or video URL pulled out of the note
    media_kind      TEXT,                 -- youtube, instagram, tiktok, facebook, other
    address         TEXT,
    lat             REAL,
    lng             REAL,
    saved_at        TEXT,                 -- When you saved it, where Takeout provides it
    resolved_name   TEXT,                 -- The name Google returned for the lookup
    description     TEXT,                 -- Google's own "About" summary for the place
    description_source TEXT,              -- "google" or "ai_inferred", so a guess never
                                           -- looks the same as a Google-sourced fact
    match_score     REAL,                 -- How well that matched your saved name
    duplicate_of    INTEGER,              -- Set when another row already holds this place id
    review_status   TEXT,                 -- accepted or rejected, once you have looked
    excluded        INTEGER NOT NULL DEFAULT 0,  -- Dropped by you from the map view
    original_name   TEXT,                 -- The name you saved, kept when you rename
    business_status TEXT,                 -- OPERATIONAL, CLOSED_TEMPORARILY, CLOSED_PERMANENTLY
    status_checked_at TEXT,               -- When we last asked Google

    -- Everything below comes from one Place Details call at the Enterprise
    -- + Atmosphere tier, the same tier editorialSummary already pays for.
    -- details_fetched_at marks that the call has been made at all, since a
    -- field Google genuinely does not know about a place comes back blank
    -- forever -- without this marker the backfill would keep re-billing a
    -- place hoping a null field would someday populate.
    details_fetched_at TEXT,
    primary_type_label TEXT,              -- Google's own type, e.g. "Thai Restaurant" (the cuisine, for restaurants)
    serves_coffee   INTEGER,              -- 1/0/NULL, NULL means Google does not say
    serves_alcohol  INTEGER,              -- Derived: true if beer/wine/cocktails any true
    good_for_children INTEGER,
    price_level     INTEGER,              -- Google's own $ count: 0 free, 1-4 is $ to $$$$
    rating          REAL,
    rating_count    INTEGER,
    opening_hours   TEXT,                 -- JSON array of weekday description strings
    website_url     TEXT,
    phone           TEXT,
    wheelchair_accessible INTEGER,
    generative_summary TEXT,              -- Google's AI-written overview, when there is no editorialSummary
    review_summary  TEXT,                 -- Synthesized from customer reviews
    restroom        INTEGER,
    restroom_source TEXT,                 -- "google" or "ai_inferred"
    outdoor_seating INTEGER,
    delivery        INTEGER,
    takeout         INTEGER,
    dine_in         INTEGER,
    reservable      INTEGER,
    allows_dogs     INTEGER,
    parking_options TEXT,                 -- JSON, Google returns a small nested object
    payment_options TEXT,                 -- JSON, same

    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- One row per saved list or custom My Map
CREATE TABLE IF NOT EXISTS lists (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    slug            TEXT,                 -- Keyword URL, e.g. nyc-sledding. See services/list_slugs.py
    kind            TEXT NOT NULL DEFAULT 'saved_list',  -- saved_list or my_map
    source_file     TEXT,
    description     TEXT,   -- The list's own blurb, from the export preamble
    original_name   TEXT,   -- The name Takeout gave it, kept when you rename
    archived        INTEGER NOT NULL DEFAULT 0,  -- Hidden from chips and the tagging queue
    decided         INTEGER NOT NULL DEFAULT 0,  -- Whether you have sorted it in the picker

    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (name, kind)
);

-- A place can live on several lists, which is a signal in its own right
CREATE TABLE IF NOT EXISTS place_lists (
    place_id        INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    list_id         INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    PRIMARY KEY (place_id, list_id)
);

-- Fields the LLM fills in that Google never gave us
CREATE TABLE IF NOT EXISTS enrichment (
    place_id        INTEGER PRIMARY KEY REFERENCES places(id) ON DELETE CASCADE,
    primary_type    TEXT,                 -- museum, restaurant, park, bar, shop
    price_amount    REAL,                 -- Real admission or entree price in dollars
    price_level     INTEGER,              -- Google 1 to 4, kept for coarse sorting
    vibe_tags       TEXT,                 -- Comma separated: creative, weird, quiet
    indoor          INTEGER,              -- 1 indoor, 0 outdoor, NULL unknown
    time_needed     INTEGER,              -- Typical visit length in minutes
    kid_friendly    INTEGER,
    summary         TEXT,
    enriched_at     TEXT
);

-- Dish level index so "bone marrow" is a local lookup, not a web search
CREATE TABLE IF NOT EXISTS dishes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id        INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    dish            TEXT NOT NULL,
    mention_count   INTEGER NOT NULL DEFAULT 1,
    UNIQUE (place_id, dish)
);

-- The passport. One row each time you actually go somewhere.
CREATE TABLE IF NOT EXISTS visits (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id        INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    visited_on      TEXT NOT NULL,
    note            TEXT,
    rating          INTEGER
);

-- The tag vocabulary, seeded from taxonomy.json
CREATE TABLE IF NOT EXISTS tags (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    slug            TEXT NOT NULL UNIQUE,   -- near-water
    name            TEXT NOT NULL,          -- near water
    tag_group       TEXT NOT NULL,          -- Which shelf it sits on in the UI
    group_slug      TEXT NOT NULL,
    color           TEXT,
    implies         TEXT,                   -- Comma separated slugs applied with it
    sort_order      INTEGER NOT NULL DEFAULT 0
);

-- Which tags are on which place. Source records whether you picked it or
-- whether it came in from a bulk action, so a bad bulk apply can be undone
-- without touching anything you tagged by hand.
CREATE TABLE IF NOT EXISTS place_tags (
    place_id        INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    tag_id          INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source          TEXT NOT NULL DEFAULT 'manual',   -- manual, bulk, implied
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (place_id, tag_id)
);

CREATE INDEX IF NOT EXISTS idx_place_tags_tag ON place_tags(tag_id);
CREATE INDEX IF NOT EXISTS idx_places_name ON places(name);
CREATE INDEX IF NOT EXISTS idx_places_media ON places(media_url);
CREATE INDEX IF NOT EXISTS idx_dishes_dish ON dishes(dish);

-- Full text search across the name, your note, the LLM summary, and
-- google_text -- everything Google's Place Details API told us about the
-- place (About, its AI overview, the review summary, the type, hours,
-- confirmed amenities, and the rest) flattened into one searchable blob
-- by services.google_details.google_search_text(). See
-- migrate_places_fts() below for how an existing database (which still
-- has the three-column shape) picks up that fourth column. Deliberately
-- not a contentless table, since those cannot be deleted from on older
-- SQLite builds and re-importing has to rewrite rows.
CREATE VIRTUAL TABLE IF NOT EXISTS places_fts USING fts5(
    name,
    note,
    summary,
    google_text
);

-- Chat usage used to live here, but as of 2026-09-04 it's its own
-- database (see services/chat_db.py) so staging and production -- two
-- otherwise-separate places.db files -- can point at the same ledger
-- file and share one real-dollar cost total instead of each thinking
-- it's the whole picture. An older places.db may still carry an empty
-- or stale chat_usage table from before the split; it's harmless and
-- left alone rather than dropped.

-- A save logged from the Quick Add screen: paste a Google Maps URL the
-- moment you save something on your phone, without stopping to resolve
-- and file it right then. Sits here as 'pending' until you come back and
-- run Add, which is the same import pipeline every other place in this
-- app goes through -- this table only ever holds the queue, never the
-- place data itself once added.
CREATE TABLE IF NOT EXISTS quick_saves (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    maps_url        TEXT NOT NULL,
    list_hint       TEXT,             -- the list name typed at capture time, if any
    note            TEXT,
    resolved_name   TEXT,             -- the place's real name, once looked up (see
                                       -- fetch_preview) -- a URL-parsed guess only
                                       -- when no lookup could run
    preview_json    TEXT,             -- Google's rating/reviews/address/etc., fetched
                                       -- the moment the link was pasted -- see
                                       -- quick_saves.fetch_preview()
    status          TEXT NOT NULL DEFAULT 'pending',  -- 'pending' or 'added'
    added_place_id  INTEGER REFERENCES places(id),
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    added_at        TEXT
);

CREATE INDEX IF NOT EXISTS idx_quick_saves_status ON quick_saves(status);

-- One saved Chat conversation. These live here, in places.db, rather
-- than beside the cost ledger in places-chat.db (services/chat_db.py),
-- and the split is deliberate: the ledger is shared across staging and
-- production because a dollar is a dollar wherever it was spent, but a
-- conversation belongs to the library it searched. Its result cards
-- carry local place ids, so a staging conversation resumed against the
-- real library would link to the wrong places.
--
-- The title is derived from the first question asked (see
-- services/chat_sessions.derive_title) rather than typed. places_added
-- counts what was filed from this conversation, which is the one number
-- that says a thread produced something rather than just answered.
CREATE TABLE IF NOT EXISTS chat_sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    token        TEXT,                         -- the URL-facing id, random
                                                -- rather than sequential: a
                                                -- conversation's address
                                                -- should not also say how
                                                -- many came before it. See
                                                -- services/chat_sessions.new_token
    title        TEXT NOT NULL,
    scope        TEXT NOT NULL DEFAULT 'new',  -- 'new', 'saved', or 'all'
    location     TEXT NOT NULL DEFAULT 'nyc',  -- see services/geo.py
    places_added INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_chat_sessions_updated
    ON chat_sessions(updated_at DESC);

-- One turn in a conversation. An assistant turn also keeps the result
-- cards it produced (results_json) and which tools ran (tools_json), so
-- reopening a thread rebuilds exactly what was on screen -- selectable
-- cards included -- instead of a transcript of text with the findings
-- missing. Only the visible answer text goes in content, never the tool
-- calls behind it, which is the same window the model itself is re-sent
-- on a later turn.
CREATE TABLE IF NOT EXISTS chat_messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role         TEXT NOT NULL,    -- 'user' or 'assistant'
    content      TEXT NOT NULL,
    results_json TEXT,             -- assistant turns: the result cards, as JSON
    tools_json   TEXT,             -- assistant turns: which search tools ran
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_session
    ON chat_messages(session_id, id);

-- One row per place removed for good (resolver.delete_place), so the
-- removal can travel to the other environments the way the place itself
-- does. Without it a sync is a union and only ever adds: delete a place
-- in production and the next sync brings it back from staging, because
-- from the outside "deleted here" and "never arrived here" look exactly
-- the same.
--
-- Keyed by the Google place id first, because that is the one identity
-- meaning the same thing in every library, with the legacy cid carried
-- alongside it (the two are one identity spelled two ways -- see
-- tombstones.py). A place with NEITHER -- a hand-placed custom pin,
-- like a named sledding spot inside a park -- is keyed by its name AND
-- its coordinates together. Name alone would be reckless (six branches
-- of one chain share a name, and deleting the wrong one is worse than
-- failing to propagate a deletion), but a name AT a spot is one
-- specific place; this is what finally let a custom pin's deletion
-- travel instead of the pin resurrecting from whichever library still
-- held a copy (the Governors Island hills, 2026-09-06).
CREATE TABLE IF NOT EXISTS deleted_places (
    place_id    TEXT PRIMARY KEY,   -- the Google place id, when it had one
    cid         TEXT,               -- the legacy cid. Checked and written by
                                     -- hand (a plain SELECT before
                                     -- INSERT/UPDATE) rather than a unique
                                     -- constraint + upsert, so an existing
                                     -- database picks this up through the
                                     -- ordinary ALTER TABLE migration below
                                     -- with nothing extra to create in the
                                     -- right order first.
    name        TEXT,               -- what it was called -- part of the
                                     -- identity for a custom pin, and the
                                     -- log's label for everything else
    lat         REAL,               -- the pin, set only for a custom pin
    lng         REAL,               -- (no Google identity) -- see above
    deleted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- A tiny, general-purpose place for state that belongs to the app as a
-- whole rather than to any one place, list, or tag. The only row it
-- holds today is the daily review modal's last-shown date (see
-- services/daily_review.py) -- a real key/value shape rather than a
-- single dedicated column, so a second standalone flag later does not
-- need its own migration.
CREATE TABLE IF NOT EXISTS app_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


# ========================================================================
#   Connection handling
# ========================================================================

def apply_pragmas(conn):
    """
    Applies the connection settings every caller needs

    Write-ahead logging is the important one. Without it, a background
    script holding a write lock blocks the web app entirely, so running
    the resolver takes the app down. WAL lets one writer and many readers
    work at once, and the busy timeout makes a competing write wait its
    turn rather than failing instantly. Public (no leading underscore)
    because services/chat_db.py's own connection helper, a second
    SQLite file that can sit on a different disk than this one (see its
    module docstring), reuses this rather than duplicating it.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """
    # Cascades are relied on throughout, and SQLite disables them by default
    conn.execute("PRAGMA foreign_keys = ON")

    # Wait for a busy database rather than failing instantly. Set before
    # anything that could contend, so the rest of this function benefits.
    conn.execute("PRAGMA busy_timeout = 15000")

    # Switching journal mode needs a brief exclusive lock, so a script
    # mid-write can block it. Once the database is already in WAL this is
    # a no-op, and failing to set it is never worth refusing to start over.
    try:
        current = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if (current or "").lower() != "wal":
            conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass

    try:
        conn.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.OperationalError:
        pass


def get_db():
    """
    Returns the request-scoped SQLite connection, opening it if needed

    Args:
        None

    Returns:
        sqlite3.Connection: Connection with row access by column name
    """
    if "db" not in g:
        path = Path(current_app.config["DATABASE_PATH"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(str(path), timeout=15)
        g.db.row_factory = sqlite3.Row

        apply_pragmas(g.db)

    return g.db


def close_db(exc=None):
    """
    Closes the request-scoped connection at the end of the request

    Args:
        exc (Exception): Exception that ended the request, if any

    Returns:
        None
    """
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _data_fingerprint(path, immutable=False):
    """
    Builds a cheap summary of what a database actually holds

    Row counts plus the newest tag timestamp, enough to tell a database
    somebody has worked in from one nothing has happened to, without
    hashing two and a half megabytes on every boot.

    Args:
        path (Path): Path to a database file
        immutable (bool): True for a snapshot, which nothing can be writing to. Without it SQLite creates a -shm beside any WAL database it opens, even read-only, and leaves a lock file sitting next to every backup

    Returns:
        tuple: The fingerprint, or None when the file cannot be read
    """
    mode = "immutable=1" if immutable else "mode=ro"

    try:
        conn = sqlite3.connect(f"file:{path}?{mode}", uri=True)
    except sqlite3.Error:
        return None

    try:
        return (
            conn.execute("SELECT COUNT(*) FROM places").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM place_tags").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM place_lists").fetchone()[0],
            conn.execute("SELECT MAX(created_at) FROM place_tags").fetchone()[0],
        )
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def backup_database(database_path, keep=20):
    """
    Snapshots the database, before anything gets a chance to change it

    Runs on boot. Hours of tagging live in this one file and there is no
    other copy of it, so a bad bulk operation, a bad migration, or a bad
    afternoon has nothing to fall back on. The snapshots are that
    fallback, and restoring is a file copy.
    Uses sqlite's own backup API rather than copying the file, because a
    plain copy taken while the app is mid-write produces a torn database
    that looks fine until the moment you need it.
    Skips the write when the newest snapshot already holds the same data.
    Compared on content rather than on the file's timestamp, because boot
    itself writes to the database (the taxonomy sync), so every restart
    looks newer than its own snapshot and the reloader restarting twice a
    keystroke would bury a week of real history under identical copies.

    Args:
        database_path (str): Path to the live database
        keep (int): How many snapshots to retain, newest first

    Returns:
        Path: The snapshot written, or None when one was not needed
    """
    live = Path(database_path)

    if not live.exists():
        return None

    folder = live.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)

    existing = sorted(folder.glob("places-*.db"), reverse=True)

    if existing and _data_fingerprint(existing[0], immutable=True) \
            == _data_fingerprint(live):
        return None

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / f"places-{stamp}.db"

    source = sqlite3.connect(str(live))
    destination = sqlite3.connect(str(target))

    try:
        with destination:
            source.backup(destination)
    finally:
        destination.close()
        source.close()

    # The live database runs in WAL mode, so the snapshot is written with
    # a -wal and a -shm beside it. Closing checkpoints them into the .db,
    # and leaving the empty pair behind only invites someone restoring a
    # snapshot to copy a stale sidecar along with it.
    for sidecar in (f"{target}-wal", f"{target}-shm"):
        Path(sidecar).unlink(missing_ok=True)

    for stale in sorted(folder.glob("places-*.db"), reverse=True)[keep:]:
        stale.unlink(missing_ok=True)
        for sidecar in (f"{stale}-wal", f"{stale}-shm"):
            Path(sidecar).unlink(missing_ok=True)

    return target


def connect_standalone(database_path):
    """
    Opens a connection outside a Flask request, for CLI scripts

    Args:
        database_path (str): Filesystem path to the SQLite database

    Returns:
        sqlite3.Connection: Connection with row access by column name
    """
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    apply_pragmas(conn)
    return conn


def init_schema(conn):
    """
    Creates every table and index if they do not already exist

    Then migrates an older database up to the current shape and backfills
    slugs and chat tokens.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        None
    """
    conn.executescript(SCHEMA)
    conn.commit()

    # Bring an older database up to the current shape rather than needing
    # it to be deleted and rebuilt
    migrate_schema(conn)

    # places_fts is a virtual table, so migrate_schema()'s ordinary ALTER
    # TABLE approach can't add its new column the way it can for a real
    # table (see migrate_places_fts() for why and what it does instead)
    migrate_places_fts(conn)

    # The slug index and backfill both depend on the slug column existing,
    # which migrate_schema() just guaranteed for an older database (a
    # fresh one already has it from SCHEMA above). Doing this here, after
    # migration, is what lets one code path serve both cases.
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_places_slug"
        " ON places(slug) WHERE slug IS NOT NULL"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_lists_slug"
        " ON lists(slug) WHERE slug IS NOT NULL"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_sessions_token"
        " ON chat_sessions(token) WHERE token IS NOT NULL"
    )
    conn.commit()

    from services.slugs import backfill_slugs
    backfill_slugs(conn)

    from services.list_slugs import backfill_list_slugs
    backfill_list_slugs(conn)

    # Same shape as the two backfills above: the column arrived after the
    # rows did, so anything written before it exists gets one now
    from services.chat_sessions import backfill_tokens
    backfill_tokens(conn)


# Columns added to a table after a database already exists. CREATE TABLE
# IF NOT EXISTS silently does nothing to an existing table, so a new column
# has to be ALTERed on. Without this, adding a column means deleting the
# database, which throws away every list choice and every tag in it.
EXPECTED_COLUMNS = {
    "chat_sessions": {
        "location": "TEXT NOT NULL DEFAULT 'nyc'",
        "token": "TEXT",
    },
    "lists": {
        "slug": "TEXT",
        "description": "TEXT",
        "original_name": "TEXT",
        "archived": "INTEGER NOT NULL DEFAULT 0",
        "decided": "INTEGER NOT NULL DEFAULT 0",
    },
    "places": {
        "cid": "TEXT",
        "slug": "TEXT",
        "resolved_name": "TEXT",
        "description": "TEXT",
        "description_source": "TEXT",
        "match_score": "REAL",
        "duplicate_of": "INTEGER",
        "review_status": "TEXT",
        "excluded": "INTEGER NOT NULL DEFAULT 0",
        "original_name": "TEXT",
        "business_status": "TEXT",
        "status_checked_at": "TEXT",
        "media_url": "TEXT",
        "media_kind": "TEXT",
        "saved_at": "TEXT",
        "maps_url_override": "TEXT",
        # Google Place Details enrichment (Enterprise + Atmosphere tier).
        # See the SCHEMA comment above for what each one holds.
        "details_fetched_at": "TEXT",
        "primary_type_label": "TEXT",
        "serves_coffee": "INTEGER",
        "serves_alcohol": "INTEGER",
        "good_for_children": "INTEGER",
        "price_level": "INTEGER",
        "rating": "REAL",
        "rating_count": "INTEGER",
        "opening_hours": "TEXT",
        "website_url": "TEXT",
        "phone": "TEXT",
        "wheelchair_accessible": "INTEGER",
        "generative_summary": "TEXT",
        "review_summary": "TEXT",
        "restroom": "INTEGER",
        "restroom_source": "TEXT",
        "outdoor_seating": "INTEGER",
        "delivery": "INTEGER",
        "takeout": "INTEGER",
        "dine_in": "INTEGER",
        "reservable": "INTEGER",
        "allows_dogs": "INTEGER",
        "parking_options": "TEXT",
        "payment_options": "TEXT",
        # The note as it read before the link sweep rewrote it, so the
        # sweep screen can still show a before/after once it's applied
        # (see services/link_sweep.py)
        "link_sweep_before": "TEXT",
        # When the swept note was checked off as verified on the sweep
        # screen. Set means hidden from that screen, not removed; clearing
        # it brings the row back.
        "link_qa_at": "TEXT",
    },
    "enrichment": {
        "summary": "TEXT",
        "time_needed": "INTEGER",
        "kid_friendly": "INTEGER",
    },
    "place_tags": {
        "source": "TEXT NOT NULL DEFAULT 'manual'",
    },
    "deleted_places": {
        "cid": "TEXT",
        "lat": "REAL",
        "lng": "REAL",
    },
    "quick_saves": {
        # A one-shot business-info lookup, run the moment the link is
        # pasted rather than deferred to Add time (see
        # quick_saves.fetch_preview()). Stored as one JSON blob rather
        # than a column per field: it is display-only (the authoritative
        # write still goes through enrich_added_place() at Add time, the
        # same as before), so it does not need to join or filter the way
        # a real column would, and a blob keeps this table from growing
        # a second copy of half of places' own columns for data that is
        # never more than a preview.
        "preview_json": "TEXT",
    },
}


def migrate_schema(conn):
    """
    Adds any column the code expects that an older database is missing

    This is what makes the database durable across code changes. Every
    column added here is nullable or carries a default, so an existing row
    stays valid and nothing already in the database is disturbed.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Descriptions of the columns that were added
    """
    added = []

    for table, columns in EXPECTED_COLUMNS.items():
        existing = {
            row[1] for row in conn.execute(f"PRAGMA table_info({table})")
        }

        # A table that does not exist yet is handled by the schema script
        if not existing:
            continue

        for name, definition in columns.items():
            if name in existing:
                continue

            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
            added.append(f"{table}.{name}")

    if added:
        conn.commit()

    return added


def migrate_places_fts(conn):
    """
    Rebuilds places_fts with its google_text column when an older database still has the three-column shape (name, note, summary)

    Unlike every ordinary table above, this can't be done with a plain
    ALTER TABLE ADD COLUMN. places_fts is an FTS5 virtual table, and this
    app's SQLite builds (confirmed locally and via the sqlite3 CLI, both
    3.4x) refuse that outright with
    "OperationalError: virtual tables may not be altered" rather than
    silently doing nothing, so there is no risk of this quietly no-op'ing.
    The only way to add a column here is to drop the index and rebuild
    it, which is safe, since places_fts is a derived index, never the source
    of truth for anything, so dropping and repopulating it touches no
    real data and just makes search briefly unavailable mid-rebuild.
    BEGIN IMMEDIATE takes the write lock before the "already migrated"
    check, not after. Gunicorn boots several worker processes, each
    running create_app() (and this) independently at import time, so
    without an up-front lock two workers can each pass the check and
    then race their own DROP and rebuild against each other. That is
    exactly what happened the first time this shipped, a live
    IntegrityError on the shared staging and production database while two
    workers' INSERT loops interleaved against what each believed was
    its own freshly emptied table (2026-09-18). With the lock, only one
    worker ever gets past the check into the rebuild, and every other
    worker blocks here (up to the 15s busy_timeout apply_pragmas sets)
    until the first commits, then re-checks and finds nothing left to
    do.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        bool: Whether a rebuild happened
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(places_fts)")}
        if "google_text" in columns:
            conn.rollback()
            return False

        from services.google_details import google_search_text

        conn.execute("DROP TABLE places_fts")
        conn.execute(
            "CREATE VIRTUAL TABLE places_fts USING fts5(name, note, summary, google_text)"
        )

        rows = conn.execute(
            """
            SELECT p.*, e.summary AS enrichment_summary
              FROM places p
              LEFT JOIN enrichment e ON e.place_id = p.id
            """
        ).fetchall()

        for row in rows:
            place = dict(row)
            conn.execute(
                "INSERT INTO places_fts (rowid, name, note, summary, google_text)"
                " VALUES (?, ?, ?, ?, ?)",
                (place["id"], place["name"], place.get("note") or "",
                 place.get("enrichment_summary") or "", google_search_text(place)),
            )
    except Exception:
        conn.rollback()
        raise

    conn.commit()
    return True


def init_app(app):
    """
    Registers the connection teardown with the Flask app

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    app.teardown_appcontext(close_db)
