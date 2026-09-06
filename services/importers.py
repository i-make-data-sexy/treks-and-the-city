"""
Importers that turn Google exports into rows in the local database.

Handles the three shapes Google hands you. Takeout saved lists arrive as
CSV or GeoJSON, and custom My Maps arrive as KML or KMZ. Everything is
normalized to the same place record so the rest of the app never has to
care where a place came from.
"""

import base64
import csv
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from xml.etree import ElementTree


# ========================================================================
#   URL parsing
# ========================================================================

# Any http(s) link sitting inside your note, which is how a saved reel
# or video ends up attached to a place
URL_RE = re.compile(r"https?://[^\s<>\"')]+")

# Google place ids always start with ChI and are base64-ish after that
PLACE_ID_RE = re.compile(r"\b(ChI[A-Za-z0-9_\-]{10,})\b")

# Coordinates embedded in a maps URL. These are two different points, not
# two spellings of one: !3d/!4d, inside the data blob, is where the PLACE
# is, while @lat,lng,zoom is only where the map viewport happened to be
# centred when the link was copied. A link copied while zoomed out to the
# whole city carries an @ pair miles from the place itself, so the two are
# read in that order -- see parse_maps_url().
AT_COORDS_RE = re.compile(r"@(-?\d+\.\d+),(-?\d+\.\d+)")
BANG_COORDS_RE = re.compile(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)")

# Older /maps/place/ URLs carry identity as a hex pair inside the data
# parameter, where the second half converts to the legacy numeric cid
HEX_FTID_RE = re.compile(r"!1s(0x[0-9a-f]+):(0x[0-9a-f]+)", re.I)


MEDIA_DOMAINS = {
    "youtube.com": "youtube",       # Full watch links
    "youtu.be": "youtube",          # Shortened share links
    "instagram.com": "instagram",   # Reels and posts
    "tiktok.com": "tiktok",         # Short video
    "facebook.com": "facebook",     # Reels and video posts
    "fb.watch": "facebook",         # Shortened Facebook video
    "x.com": "x",                   # Formerly Twitter
    "twitter.com": "x",
}


def classify_media_url(url):
    """
    Works out whether a URL is a social video and which platform it is on.

    Args:
        url (str): Any URL found inside a place note

    Returns:
        str: A platform slug, or "other" when the domain is unrecognized
    """
    host = (urlparse(url).netloc or "").lower()
    host = host[4:] if host.startswith("www.") else host

    for domain, kind in MEDIA_DOMAINS.items():
        if host == domain or host.endswith("." + domain):
            return kind

    return "other"


def extract_media_from_note(note):
    """
    Pulls the first link out of a note and classifies it.

    This is what makes the "saved from a reel" filter work, since Google
    keeps those links in the free text note and nowhere else.

    Args:
        note (str): The note text saved alongside a place

    Returns:
        tuple: (media_url, media_kind), both None when the note has no link
    """
    if not note:
        return None, None

    match = URL_RE.search(note)
    if not match:
        return None, None

    url = match.group(0).rstrip(".,;)")
    return url, classify_media_url(url)


def all_media_from_note(note):
    """
    Finds every distinct source link in a note, not just the first.

    A note commonly carries the site's own link plus the reel or post you
    actually found it from, and each deserves its own source badge. Only
    media_url/media_kind (the first link) is stored on the place row, so
    this re-scans the note live rather than reading a second column.

    Args:
        note (str): The note text saved alongside a place

    Returns:
        list: Dicts with kind and url, one per distinct platform, in the
            order they first appear. Two links to the same platform (two
            Instagram posts, say) collapse to the first one.
    """
    if not note:
        return []

    sources = []
    seen_kinds = set()

    for match in URL_RE.finditer(note):
        url = match.group(0).rstrip(".,;)")
        kind = classify_media_url(url)

        if kind in seen_kinds:
            continue

        seen_kinds.add(kind)
        sources.append({"kind": kind, "url": url})

    return sources


def place_id_from_ftid(pair):
    """
    Builds a Google place id out of a data blob's hex ftid pair.

    A /maps/place/ URL copied from the address bar never carries a ChIJ
    place id in its text -- only this hex pair -- but the two encode the
    same identity. A place id is the two halves of the ftid, each as
    eight little-endian bytes with a 0x11 between them, behind the
    three-byte protobuf header every id shares (which is what spells the
    leading "ChIJ"). Verified by round-tripping known ids in both
    directions, and this is what lets a pasted desktop link name its
    exact Google entity instead of leaving the app to guess by name.

    Args:
        pair (str): The hex pair, e.g. "0x89c259b206a020f3:0x1bc010494a484f2f"

    Returns:
        str: The Google place id, or None when the pair does not parse
    """
    try:
        first, second = pair.split(":")
        body = (int(first, 16).to_bytes(8, "little") + b"\x11"
                + int(second, 16).to_bytes(8, "little"))
    except (ValueError, OverflowError):
        return None

    return base64.urlsafe_b64encode(b"\x0a\x12\x09" + body).decode().rstrip("=")


def cid_from_place_id(google_place_id):
    """
    Reads the legacy numeric cid back out of a Google place id.

    The app matches on cid as well as place id (see
    find_existing_place), so anything that moves a place onto a new
    Google id has to move both, or the row would still dedupe against
    the entity it just left.

    Only the ChIJ shape decodes -- the two-fixed64 protobuf whose header
    spells that prefix, verified by the 0x11 separator sitting between
    the halves. Other real shapes exist (an address geocode's id starts
    "Ej" and is base64 of the address text itself), and reading the
    last eight bytes of one of those produced a garbage cid that then
    got stored, matched, and tombstoned as if it meant something.

    Args:
        google_place_id (str): A Google place id

    Returns:
        str: The cid, or None when the id is not the decodable shape
    """
    if not google_place_id or not google_place_id.startswith("ChIJ"):
        return None

    try:
        body = google_place_id[4:]
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        if len(raw) != 17 or raw[8] != 0x11:
            return None
        return str(int.from_bytes(raw[-8:], "little"))
    except Exception:
        return None


def last_in_data_blob(pattern, url):
    """
    Reads a data-blob field from the LAST entity a maps link describes.

    A /data= blob can name more than one thing, and the one you picked is
    always the last: Google lists the context first (the search you ran,
    the neighbourhood, the street address the pin sits on) and the place
    itself after it. Reading the first match instead gave two places in
    the library the wrong identity outright -- Astoria Park was filed
    under the cid of "South Hill", a hill inside it, and a Fairfield
    hotel under the cid of "325 W 33rd St", the address it stands on.
    Both were confirmed against Google's own Place Details.

    Args:
        pattern (re.Pattern): A compiled data-blob pattern, e.g. HEX_FTID_RE
        url (str): The Google Maps URL

    Returns:
        re.Match: The last match, or None when the pattern never matches
    """
    match = None
    for match in pattern.finditer(url):
        pass

    return match


def parse_maps_url(url):
    """
    Extracts whatever identifiers a Google Maps URL happens to carry.

    Takeout gives several URL shapes depending on how old the save is,
    so this pulls out any place id, legacy cid, and coordinates it finds
    rather than assuming a single format.

    Args:
        url (str): A Google Maps URL from a Takeout export

    Returns:
        dict: Keys place_id, cid, lat, lng, name, any of which may be None
    """
    result = {"place_id": None, "cid": None, "lat": None, "lng": None, "name": None}

    if not url:
        return result

    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    # Newer share links put the place id straight in the query string
    for key in ("query_place_id", "place_id"):
        if key in query and query[key]:
            result["place_id"] = query[key][0]
            break

    if not result["place_id"]:
        found = PLACE_ID_RE.search(url)
        if found:
            result["place_id"] = found.group(1)

    # Older saves used a numeric cid instead of a place id
    if "cid" in query and query["cid"]:
        result["cid"] = query["cid"][0]

    # ftid carries the same identity as a hex pair, second half is the cid
    # and the whole pair converts to the real place id (place_id_from_ftid)
    if "ftid" in query and query["ftid"]:
        parts = query["ftid"][0].split(":")
        if len(parts) == 2 and parts[1].startswith("0x"):
            try:
                result["cid"] = str(int(parts[1], 16))
            except ValueError:
                pass
            if not result["place_id"]:
                result["place_id"] = place_id_from_ftid(query["ftid"][0])

    # Older saves hide the same hex pair in the data path segment, where
    # the place you picked is the last one listed (see last_in_data_blob).
    # The pair IS the place's Google identity, so it fills the place id
    # too -- a desktop /maps/place/ link never spells a ChIJ id in its
    # text, and without this conversion the app was left guessing the
    # entity by name (which is how Great Hill's listing got filed under
    # a rating-less geographic feature instead of the park).
    if not result["cid"] or not result["place_id"]:
        hex_match = last_in_data_blob(HEX_FTID_RE, url)
        if hex_match:
            if not result["cid"]:
                try:
                    result["cid"] = str(int(hex_match.group(2), 16))
                except ValueError:
                    pass
            if not result["place_id"]:
                result["place_id"] = place_id_from_ftid(
                    hex_match.group(1) + ":" + hex_match.group(2)
                )

    # The place's own coordinates first, the map viewport only as a
    # fallback. A /maps/place/ link copied from the address bar carries
    # both, and reading the viewport first put Forest Park's pin 14 km
    # away in Manhattan, because that link was copied zoomed out far
    # enough to show the whole city. The @ pair is still worth having
    # when it is all there is -- a dropped-pin link carries nothing else.
    coords = (last_in_data_blob(BANG_COORDS_RE, url)
              or AT_COORDS_RE.search(url))
    if coords:
        result["lat"] = float(coords.group(1))
        result["lng"] = float(coords.group(2))

    # /maps/place/Some+Name/ carries a human readable name we can fall back on
    path_match = re.search(r"/maps/place/([^/@]+)", parsed.path)
    if path_match:
        result["name"] = unquote(path_match.group(1)).replace("+", " ")
    elif "query" in query and query["query"]:
        # /maps/search/?api=1&query=<name>&query_place_id=<id> is the shape
        # google_maps_search_url() itself builds (the chatbot's "Send to
        # Quick Add" link is exactly this), so a paste of one of our own
        # links should resolve a name too. Skip it when query looks like a
        # bare "lat,lng" pair instead of a name -- Maps uses that same
        # param for a coordinate-only search link.
        candidate = query["query"][0].strip()
        if not re.fullmatch(r"-?\d+\.\d+,-?\d+\.\d+", candidate):
            result["name"] = candidate

    return result


def google_maps_search_url(name, place_id):
    """
    Builds the Google Maps link a Google place id opens best as -- the
    real listing, with its name, hours, photos, and reviews attached,
    rather than a bare dropped pin. The inverse of parse_maps_url(): that
    one reads a place id out of a URL, this one builds a URL from one.

    Shared by app.py's maps_link() (an already-saved place) and the
    chatbot's "send to Quick Add" action (a place found but not saved
    yet), so both point at the exact same link format.

    Args:
        name (str): The place's name, for the URL's query text
        place_id (str): The Google place id

    Returns:
        str: A Google Maps URL
    """
    return ("https://www.google.com/maps/search/?api=1&query="
            + quote(name or "") + "&query_place_id=" + quote(place_id))


# ========================================================================
#   Format readers
# ========================================================================

def read_takeout_csv(path):
    """
    Reads a Takeout saved list CSV into normalized place records.

    Google exports one CSV per saved list with Title, Note, and URL
    columns. Header casing has changed across Takeout versions, so
    matching is case insensitive and tolerant of extra columns.

    Args:
        path (Path): Path to the CSV file

    Returns:
        list: Normalized place dicts
    """
    records = []

    with open(path, newline="", encoding="utf-8-sig") as handle:
        lines = handle.read().splitlines(keepends=True)

    # Some exports put the list's own display name on the first line, then a
    # blank line, then the real header. Reading line one as the header finds
    # no columns and silently drops the whole list, so find the header first.
    header_index = next(
        (i for i, line in enumerate(lines)
         if line.strip().lower().startswith("title,")),
        None,
    )

    if header_index is None:
        return records

    reader = csv.DictReader(lines[header_index:])

    # Map lowercase header names back to whatever casing this file used
    headers = {(h or "").strip().lower(): h for h in (reader.fieldnames or [])}

    title_key = headers.get("title")
    note_key = headers.get("note")
    url_key = headers.get("url")
    tags_key = headers.get("tags")

    if not title_key and not url_key:
        return records

    for row in reader:
        name = (row.get(title_key) or "").strip() if title_key else ""
        note = (row.get(note_key) or "").strip() if note_key else ""
        url = (row.get(url_key) or "").strip() if url_key else ""

        # Exports with a preamble also carry a blank spacer row
        if not name and not url:
            continue

        record = build_record(name=name, note=note, maps_url=url)

        # Newer exports carry a Tags column, which is your own labelling
        # and worth keeping even before it maps onto the taxonomy
        record["source_tags"] = (
            (row.get(tags_key) or "").strip() if tags_key else ""
        ) or None

        records.append(record)

    return records


def read_takeout_geojson(path):
    """
    Reads a Takeout saved list in the newer GeoJSON format.

    Args:
        path (Path): Path to the .json file

    Returns:
        list: Normalized place dicts
    """
    records = []

    with open(path, encoding="utf-8") as handle:
        try:
            payload = json.load(handle)
        except json.JSONDecodeError:
            return records

    for feature in payload.get("features", []):
        props = feature.get("properties", {}) or {}
        location = props.get("location", {}) or {}
        geometry = feature.get("geometry", {}) or {}
        coords = geometry.get("coordinates") or [None, None]

        records.append(
            build_record(
                name=(location.get("name") or "").strip(),
                note=(props.get("comment") or "").strip(),
                maps_url=(props.get("google_maps_url") or "").strip(),
                address=(location.get("address") or "").strip(),
                lng=coords[0],
                lat=coords[1],
                saved_at=props.get("date"),
            )
        )

    return records


def read_kml(path):
    """
    Reads a My Maps KML or KMZ export into normalized place records.

    My Maps exports carry real coordinates, which saves a geocoding pass
    that the saved list exports usually need.

    Args:
        path (Path): Path to the .kml or .kmz file

    Returns:
        list: Normalized place dicts
    """
    if path.suffix.lower() == ".kmz":
        with zipfile.ZipFile(path) as archive:
            kml_names = [n for n in archive.namelist() if n.lower().endswith(".kml")]
            if not kml_names:
                return []
            raw = archive.read(kml_names[0])
    else:
        raw = path.read_bytes()

    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        return []

    namespace = {"kml": "http://www.opengis.net/kml/2.2"}
    records = []

    for placemark in root.iterfind(".//kml:Placemark", namespace):
        name_el = placemark.find("kml:name", namespace)
        desc_el = placemark.find("kml:description", namespace)
        coord_el = placemark.find(".//kml:Point/kml:coordinates", namespace)

        lat = lng = None
        if coord_el is not None and coord_el.text:
            parts = coord_el.text.strip().split(",")
            if len(parts) >= 2:
                try:
                    lng, lat = float(parts[0]), float(parts[1])
                except ValueError:
                    lng = lat = None

        description = (desc_el.text or "") if desc_el is not None else ""

        # My Maps descriptions are HTML, so strip tags before storing
        description = re.sub(r"<[^>]+>", " ", description)
        description = re.sub(r"\s+", " ", description).strip()

        records.append(
            build_record(
                name=(name_el.text or "").strip() if name_el is not None else "",
                note=description,
                lat=lat,
                lng=lng,
            )
        )

    return records


# ========================================================================
#   Normalization
# ========================================================================

def build_record(name, note="", maps_url="", address="", lat=None, lng=None, saved_at=None):
    """
    Builds one normalized place record from whatever a reader could find.

    Args:
        name (str): Place name
        note (str): Your own note, which may contain a video link
        maps_url (str): The Google Maps URL, when the export provided one
        address (str): Street address, when the export provided one
        lat (float): Latitude, when known
        lng (float): Longitude, when known
        saved_at (str): Date you saved it, when the export provided one

    Returns:
        dict: A record ready to hand to the database writer
    """
    parsed = parse_maps_url(maps_url)
    media_url, media_kind = extract_media_from_note(note)

    return {
        "name": name or parsed["name"] or "Untitled place",
        "note": note or None,
        "maps_url": maps_url or None,
        "media_url": media_url,
        "media_kind": media_kind,
        "address": address or None,
        "place_id": parsed["place_id"],
        "cid": parsed["cid"],
        "lat": lat if lat is not None else parsed["lat"],
        "lng": lng if lng is not None else parsed["lng"],
        "saved_at": saved_at,
        "source_tags": None,
    }


# ========================================================================
#   Writing to the database
# ========================================================================

def list_description_from_preamble(path):
    """
    Reads the list's own blurb from the top of an export, if present.

    This is the description you wrote on the list in Google Maps, not its
    name. "NYC Treats" carries the blurb "Treat yoseff", so treating it as
    the name would lose the NYC in the filename that the list picker reads.

    Args:
        path (Path): Path to the CSV file

    Returns:
        str: The description, or None when the file has no preamble
    """
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for line in handle:
                stripped = line.strip().strip(",").strip()
                if not stripped:
                    continue
                if stripped.lower().startswith("title,"):
                    return None
                return stripped
    except OSError:
        return None

    return None


def list_name_from_filename(path):
    """
    Derives a readable list name from an export filename.

    Args:
        path (Path): Path to the export file

    Returns:
        str: A cleaned up list name
    """
    stem = path.stem

    # Takeout appends nothing useful, but My Maps often adds a suffix
    stem = re.sub(r"\s*\(\d+\)$", "", stem)
    return stem.replace("_", " ").strip() or "Unnamed list"


def upsert_list(conn, name, kind, source_file, description=None):
    """
    Finds or creates the list row for an import.

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): List name
        kind (str): Either saved_list or my_map
        source_file (str): Filename the list came from
        description (str): The list's own blurb, when the export carried one

    Returns:
        int: The list row id
    """
    conn.execute(
        "INSERT OR IGNORE INTO lists (name, kind, source_file, description)"
        " VALUES (?, ?, ?, ?)",
        (name, kind, source_file, description),
    )

    if description:
        conn.execute(
            "UPDATE lists SET description = COALESCE(description, ?)"
            " WHERE name = ? AND kind = ?",
            (description, name, kind),
        )
    row = conn.execute(
        "SELECT id FROM lists WHERE name = ? AND kind = ?", (name, kind)
    ).fetchone()

    # Assigned immediately, not left for the next boot's backfill, so a
    # list imported and opened in the same session already has a real
    # keyword URL rather than a temporary numeric one
    from services.list_slugs import ensure_list_slug
    ensure_list_slug(conn, row["id"], name)

    return row["id"]


def find_existing_place(conn, record):
    """
    Looks for a place we already have, so re-importing does not duplicate.

    Matching goes by Google place id first, then the legacy cid. A record
    can carry both (they are two spellings of one identity -- see
    place_id_from_ftid), and a library row saved from an older link often
    holds only the cid, so a missed place-id match falls through to the
    cid rather than stopping. Both are authoritative: when a record
    carries either and neither matches, the place is genuinely new and
    matching stops there.

    Name matching only runs for records carrying no identifier at all. It
    cannot be trusted otherwise: six Barnes & Noble branches share a name
    and are six different places, so falling through to a name match would
    silently merge them and lose five.

    Args:
        conn (sqlite3.Connection): Open database connection
        record (dict): A normalized place record

    Returns:
        int: The existing place id, or None when it is new
    """
    if record["place_id"]:
        row = conn.execute(
            "SELECT id FROM places WHERE place_id = ?", (record["place_id"],)
        ).fetchone()
        if row:
            return row["id"]

    if record["cid"]:
        row = conn.execute(
            "SELECT id FROM places WHERE cid = ?", (record["cid"],)
        ).fetchone()
        return row["id"] if row else None

    if record["place_id"]:
        return None

    # No identifier at all, so a name match is the only option left. Skip
    # the placeholder, since two unnamed places are not the same place.
    if record["name"] == "Untitled place":
        return None

    row = conn.execute(
        "SELECT id FROM places WHERE name = ? COLLATE NOCASE"
        "   AND cid IS NULL AND place_id IS NULL",
        (record["name"],),
    ).fetchone()
    return row["id"] if row else None


def write_records(conn, records, list_id):
    """
    Writes normalized records to the database and links them to a list.

    Args:
        conn (sqlite3.Connection): Open database connection
        records (list): Normalized place dicts
        list_id (int): The list these places belong to

    Returns:
        dict: Counts of created, updated, and linked rows
    """
    stats = {"created": 0, "updated": 0, "linked": 0}

    for record in records:
        existing_id = find_existing_place(conn, record)

        if existing_id:
            # Fill in blanks without clobbering data we already have
            conn.execute(
                """
                UPDATE places SET
                    place_id   = COALESCE(place_id, ?),
                    cid        = COALESCE(cid, ?),
                    note       = COALESCE(NULLIF(note, ''), ?),
                    maps_url   = COALESCE(maps_url, ?),
                    media_url  = COALESCE(media_url, ?),
                    media_kind = COALESCE(media_kind, ?),
                    address    = COALESCE(address, ?),
                    lat        = COALESCE(lat, ?),
                    lng        = COALESCE(lng, ?),
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    record["place_id"], record["cid"], record["note"],
                    record["maps_url"], record["media_url"], record["media_kind"],
                    record["address"], record["lat"], record["lng"], existing_id,
                ),
            )
            place_id = existing_id
            stats["updated"] += 1
        else:
            cursor = conn.execute(
                """
                INSERT INTO places
                    (place_id, cid, name, note, maps_url, media_url, media_kind,
                     address, lat, lng, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["place_id"], record["cid"], record["name"], record["note"],
                    record["maps_url"], record["media_url"], record["media_kind"],
                    record["address"], record["lat"], record["lng"], record["saved_at"],
                ),
            )
            place_id = cursor.lastrowid
            stats["created"] += 1

            # Assigned immediately, not left for the next boot's backfill,
            # so a place imported and opened in the same session already
            # has a real keyword URL rather than a temporary numeric one.
            from services.slugs import ensure_slug
            ensure_slug(conn, place_id, record["name"])

        cursor = conn.execute(
            "INSERT OR IGNORE INTO place_lists (place_id, list_id) VALUES (?, ?)",
            (place_id, list_id),
        )
        if cursor.rowcount:
            stats["linked"] += 1

        # Keep the search index in step with the places table -- reading
        # back what the row actually holds, not what this record carried.
        # The update branch above is COALESCE all the way down, so an
        # incoming blank never reaches the table, but indexing the record
        # regardless wrote those blanks straight into search: re-adding a
        # place from a bare ?cid= link (whose name parses as "Untitled
        # place") left the row named correctly and yet unfindable by that
        # name. enrich.py's summary lives only in this table, so it is
        # carried forward too, the same way resolver.merge_into() does it.
        indexed = conn.execute(
            "SELECT name, note FROM places WHERE id = ?", (place_id,)
        ).fetchone()
        summary = conn.execute(
            "SELECT summary FROM places_fts WHERE rowid = ?", (place_id,)
        ).fetchone()

        conn.execute("DELETE FROM places_fts WHERE rowid = ?", (place_id,))
        conn.execute(
            "INSERT INTO places_fts (rowid, name, note, summary) VALUES (?, ?, ?, ?)",
            (place_id, indexed["name"], indexed["note"] or "",
             summary["summary"] if summary else ""),
        )

    conn.commit()
    return stats


def import_file(conn, path):
    """
    Imports a single export file of any supported format.

    Args:
        conn (sqlite3.Connection): Open database connection
        path (Path): Path to the export file

    Returns:
        dict: Import stats plus the list name and detected format
    """
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".csv":
        records, kind = read_takeout_csv(path), "saved_list"
    elif suffix in (".json", ".geojson"):
        records, kind = read_takeout_geojson(path), "saved_list"
    elif suffix in (".kml", ".kmz"):
        records, kind = read_kml(path), "my_map"
    else:
        return {"error": f"Unsupported file type: {suffix}", "file": path.name}

    if not records:
        return {"error": "No places found in file", "file": path.name}

    # A place deliberately deleted in the app stays deleted, even though
    # a Takeout export made before the deletion still lists it -- the
    # snapshot only records what Google Maps held when it was taken, not
    # the removal made here since. Without this, re-importing a Takeout
    # file quietly resurrected every place it predated deleting. Wanting
    # one of them back is a re-add through the app (Quick Add, Chat),
    # which is the deliberate act that outranks a tombstone.
    from services import tombstones

    kept = [r for r in records if not tombstones.blocks(conn, r)]
    skipped_deleted = len(records) - len(kept)

    list_name = list_name_from_filename(path)
    description = (list_description_from_preamble(path) if suffix == ".csv"
                   else None)
    list_id = upsert_list(conn, list_name, kind, path.name, description)
    stats = write_records(conn, kept, list_id)

    stats.update({"file": path.name, "list": list_name, "kind": kind,
                  "found": len(records), "skipped_deleted": skipped_deleted})
    return stats


# Takeout ships its own bookkeeping alongside your data. These are not
# place exports and reporting them as failures would bury the real results.
SKIP_NAMES = {
    "archive_browser.html",
    "user_generated_content.json",
    "settings.json",
    "metadata.json",
}


def looks_skippable(path):
    """
    Says whether a file is Takeout bookkeeping rather than place data.

    "Labeled places" / "Labelled places" is deliberately NOT in this set,
    even though it sits in the same part of the export tree as reviews and
    profile data. It is a genuine saved-list export (every place you have
    applied a custom label to in Google Maps), in the same GeoJSON shape
    read_takeout_geojson already handles, so skipping it silently dropped
    every custom-labeled place on import.

    Args:
        path (Path): Path to a candidate file

    Returns:
        bool: True when the file should be passed over quietly
    """
    if path.name.lower() in SKIP_NAMES:
        return True

    # Takeout hides review and profile exports in the same tree
    lowered = path.stem.lower()
    return lowered in {"reviews", "profile", "photos"}


def import_directory(conn, directory, dry_run=False):
    """
    Imports every supported export file in a directory tree.

    Searching is recursive, so you can point this straight at an unzipped
    Takeout folder rather than pulling the CSVs out by hand.

    Args:
        conn (sqlite3.Connection): Open database connection
        directory (Path): Directory holding the export files
        dry_run (bool): Report what would be imported without writing

    Returns:
        list: One stats dict per file processed
    """
    directory = Path(directory)
    if not directory.exists():
        return []

    results = []
    patterns = ("*.csv", "*.json", "*.geojson", "*.kml", "*.kmz")

    found = []
    for pattern in patterns:
        found.extend(directory.rglob(pattern))

    for path in sorted(set(found)):
        if looks_skippable(path):
            continue

        results.append(preview_file(path) if dry_run
                       else import_file(conn, path))

    return results


def preview_file(path):
    """
    Reads an export and reports what it holds without writing anything.

    Args:
        path (Path): Path to the export file

    Returns:
        dict: Summary of what an import would create
    """
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".csv":
        records, kind = read_takeout_csv(path), "saved_list"
    elif suffix in (".json", ".geojson"):
        records, kind = read_takeout_geojson(path), "saved_list"
    elif suffix in (".kml", ".kmz"):
        records, kind = read_kml(path), "my_map"
    else:
        return {"error": f"Unsupported file type: {suffix}", "file": path.name}

    if not records:
        return {"error": "No places found, so this is probably not a list",
                "file": path.name}

    return {
        "file": path.name,
        "list": list_name_from_filename(path),
        "kind": kind,
        "found": len(records),
        "with_media": sum(1 for r in records if r["media_url"]),
        "with_coords": sum(1 for r in records if r["lat"] is not None),
        "sample": records[0]["name"],
    }
