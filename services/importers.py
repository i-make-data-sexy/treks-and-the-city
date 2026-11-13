# ========================================================================
#   About This File
# ========================================================================

"""
Importers that turn Google exports into rows in the local database.

Handles the three shapes Google hands you. Takeout saved lists arrive as
CSV or GeoJSON, and custom My Maps arrive as KML or KMZ. Everything is
normalized to the same place record so the rest of the app never has to
care where a place came from.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import base64
import csv
import json
import re
import sqlite3
import zipfile
from pathlib      import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from xml.etree    import ElementTree



# ========================================================================
#   Global Variables
# ========================================================================

URL_RE         = re.compile(r"https?://[^\s<>\"')]+")

# Place ids always start with ChI
PLACE_ID_RE    = re.compile(r"\b(ChI[A-Za-z0-9_\-]{10,})\b")

AT_COORDS_RE   = re.compile(r"@(-?\d+\.\d+),(-?\d+\.\d+)")
BANG_COORDS_RE = re.compile(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)")

HEX_FTID_RE    = re.compile(r"!1s(0x[0-9a-f]+):(0x[0-9a-f]+)", re.I)

MEDIA_DOMAINS  = {
    "youtube.com":   "youtube",      # Full watch links
    "youtu.be":      "youtube",      # Shortened share links
    "instagram.com": "instagram",    # Reels and posts
    "tiktok.com":    "tiktok",       # Short video
    "facebook.com":  "facebook",     # Reels and video posts
    "fb.watch":      "facebook",     # Shortened Facebook video
    "x.com":         "x",
    "twitter.com":   "x",
}

SKIP_NAMES = {
    "archive_browser.html",
    "user_generated_content.json",
    "settings.json",
    "metadata.json",
}



# ========================================================================
#   URL Parsing
# ========================================================================

def classify_media_url(url: str) -> str:
    """
    Works out whether a URL is a social video and which platform it is on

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


def extract_media_from_note(note: str) -> tuple | None:
    """
    Pulls the first link out of a note and classifies it

    Args:
        note (str): The note text saved alongside a place

    Returns:
        tuple | None: (media_url, media_kind), both None when the note has no link
    """

    if not note:
        return None, None

    match = URL_RE.search(note)
    if not match:
        return None, None

    url = match.group(0).rstrip(".,;)")
    return url, classify_media_url(url)


def all_media_from_note(note: str) -> list:
    """
    Finds every distinct source link in a note, not just the first

    Args:
        note (str): The note text saved alongside a place

    Returns:
        list: Dicts with kind and url, one per distinct platform, in the order they first appear. Two links to the same platform (two Instagram posts, say) collapse to the first one
    """

    if not note:
        return []

    sources    = []
    seen_kinds = set()

    for match in URL_RE.finditer(note):
        url  = match.group(0).rstrip(".,;)")
        kind = classify_media_url(url)

        if kind in seen_kinds:
            continue

        seen_kinds.add(kind)
        sources.append({"kind": kind, "url": url})

    return sources


def place_id_from_ftid(pair: str) -> str | None:
    """
    Builds a Google place id out of a data blob's hex ftid pair

    Args:
        pair (str): The hex pair, e.g. "0x89c259b206a020f3:0x1bc010494a484f2f"

    Returns:
        str | None: The Google place id, or None when the pair does not parse
    """

    try:
        first, second = pair.split(":")
        body = (int(first, 16).to_bytes(8, "little") + b"\x11"
                + int(second, 16).to_bytes(8, "little"))
    except (ValueError, OverflowError):
        return None

    return base64.urlsafe_b64encode(b"\x0a\x12\x09" + body).decode().rstrip("=")


def cid_from_place_id(google_place_id: str) -> str | None:
    """
    Reads the legacy numeric cid back out of a Google place id

    Args:
        google_place_id (str): A Google place id

    Returns:
        str | None: The cid, or None when the id is not the decodable shape
    """

    if not google_place_id or not google_place_id.startswith("ChIJ"):
        return None

    try:
        body = google_place_id[4:]
        raw  = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        if len(raw) != 17 or raw[8] != 0x11:
            return None
        return str(int.from_bytes(raw[-8:], "little"))
    except Exception:
        return None


def last_in_data_blob(pattern: re.Pattern, url: str) -> re.Match | None:
    """
    Reads a data-blob field from the LAST entity a maps link describes

    Args:
        pattern (re.Pattern): A compiled data-blob pattern, e.g. HEX_FTID_RE
        url (str): The Google Maps URL

    Returns:
        re.Match | None: The last match, or None when the pattern never matches
    """

    match = None
    for match in pattern.finditer(url):
        pass

    return match


def parse_maps_url(url: str) -> dict:
    """
    Extracts whatever identifiers a Google Maps URL happens to carry

    Args:
        url (str): A Google Maps URL from a Takeout export

    Returns:
        dict: Keys place_id, cid, lat, lng, name, any of which may be None
    """

    result = {"place_id": None, "cid": None, "lat": None, "lng": None, "name": None}

    if not url:
        return result

    parsed = urlparse(url)
    query  = parse_qs(parsed.query)

    # Newer links carry the place id in the query
    for key in ("query_place_id", "place_id"):
        if key in query and query[key]:
            result["place_id"] = query[key][0]
            break

    if not result["place_id"]:
        found = PLACE_ID_RE.search(url)
        if found:
            result["place_id"] = found.group(1)

    # Older saves used cid instead of place_id
    if "cid" in query and query["cid"]:
        result["cid"] = query["cid"][0]

    if "ftid" in query and query["ftid"]:
        parts = query["ftid"][0].split(":")
        if len(parts) == 2 and parts[1].startswith("0x"):
            try:
                result["cid"] = str(int(parts[1], 16))
            except ValueError:
                pass
            if not result["place_id"]:
                result["place_id"] = place_id_from_ftid(query["ftid"][0])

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

    coords = (last_in_data_blob(BANG_COORDS_RE, url)
              or AT_COORDS_RE.search(url))
    if coords:
        result["lat"] = float(coords.group(1))
        result["lng"] = float(coords.group(2))

    # /maps/place/ path carries a fallback name
    path_match = re.search(r"/maps/place/([^/@]+)", parsed.path)
    if path_match:
        result["name"] = unquote(path_match.group(1)).replace("+", " ")
    elif "query" in query and query["query"]:
        candidate = query["query"][0].strip()
        if not re.fullmatch(r"-?\d+\.\d+,-?\d+\.\d+", candidate):
            result["name"] = candidate

    return result


def google_maps_search_url(name: str, place_id: str) -> str:
    """
    Builds the Google Maps link that opens a Google place id as its real listing

    Args:
        name (str): The place's name, for the URL's query text
        place_id (str): The Google place id

    Returns:
        str: A Google Maps URL
    """

    return ("https://www.google.com/maps/search/?api=1&query="
            + quote(name or "") + "&query_place_id=" + quote(place_id))



# ========================================================================
#   Format Readers
# ========================================================================

def read_takeout_csv(path: Path) -> list:
    """
    Reads a Takeout saved list CSV into normalized place records

    Args:
        path (Path): Path to the CSV file

    Returns:
        list: Normalized place dicts
    """

    records = []

    with open(path, newline="", encoding="utf-8-sig") as handle:
        lines = handle.read().splitlines(keepends=True)

    header_index = next(
        (i for i, line in enumerate(lines)
         if line.strip().lower().startswith("title,")),
        None,
    )

    if header_index is None:
        return records

    reader = csv.DictReader(lines[header_index:])

    # Map lowercase headers back to the file's casing
    headers = {(h or "").strip().lower(): h for h in (reader.fieldnames or [])}

    title_key = headers.get("title")
    note_key  = headers.get("note")
    url_key   = headers.get("url")
    tags_key  = headers.get("tags")

    if not title_key and not url_key:
        return records

    for row in reader:
        name = (row.get(title_key) or "").strip() if title_key else ""
        note = (row.get(note_key) or "").strip() if note_key else ""
        url  = (row.get(url_key) or "").strip() if url_key else ""

        # Skip the blank spacer row a preamble leaves behind
        if not name and not url:
            continue

        record = build_record(name=name, note=note, maps_url=url)

        record["source_tags"] = (
            (row.get(tags_key) or "").strip() if tags_key else ""
        ) or None

        records.append(record)

    return records


def read_takeout_geojson(path: Path) -> list:
    """
    Reads a Takeout saved list in the newer GeoJSON format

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
        props    = feature.get("properties", {}) or {}
        location = props.get("location", {}) or {}
        geometry = feature.get("geometry", {}) or {}
        coords   = geometry.get("coordinates") or [None, None]

        records.append(
            build_record(
                name     = (location.get("name") or "").strip(),
                note     = (props.get("comment") or "").strip(),
                maps_url = (props.get("google_maps_url") or "").strip(),
                address  = (location.get("address") or "").strip(),
                lng      = coords[0],
                lat      = coords[1],
                saved_at = props.get("date"),
            )
        )

    return records


def read_kml(path: Path) -> list:
    """
    Reads a My Maps KML or KMZ export into normalized place records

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
    records   = []

    for placemark in root.iterfind(".//kml:Placemark", namespace):
        name_el  = placemark.find("kml:name", namespace)
        desc_el  = placemark.find("kml:description", namespace)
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

        # Strip HTML tags from My Maps descriptions
        description = re.sub(r"<[^>]+>", " ", description)
        description = re.sub(r"\s+", " ", description).strip()

        records.append(
            build_record(
                name = (name_el.text or "").strip() if name_el is not None else "",
                note = description,
                lat  = lat,
                lng  = lng,
            )
        )

    return records



# ========================================================================
#   Normalization
# ========================================================================

def build_record(
    name:     str,
    note:     str          = "",
    maps_url: str          = "",
    address:  str          = "",
    lat:      float | None = None,
    lng:      float | None = None,
    saved_at: str | None   = None,
) -> dict:
    """
    Builds one normalized place record from whatever a reader could find

    Args:
        name (str): Place name
        note (str): Your own note, which may contain a video link
        maps_url (str): The Google Maps URL, when the export provided one
        address (str): Street address, when the export provided one
        lat (float | None): Latitude, when known
        lng (float | None): Longitude, when known
        saved_at (str | None): Date you saved it, when the export provided one

    Returns:
        dict: A record ready to hand to the database writer
    """

    parsed = parse_maps_url(maps_url)
    media_url, media_kind = extract_media_from_note(note)

    return {
        "name":        name or parsed["name"] or "Untitled place",
        "note":        note or None,
        "maps_url":    maps_url or None,
        "media_url":   media_url,
        "media_kind":  media_kind,
        "address":     address or None,
        "place_id":    parsed["place_id"],
        "cid":         parsed["cid"],
        "lat":         lat if lat is not None else parsed["lat"],
        "lng":         lng if lng is not None else parsed["lng"],
        "saved_at":    saved_at,
        "source_tags": None,
    }



# ========================================================================
#   Writing to the Database
# ========================================================================

def list_description_from_preamble(path: Path) -> str | None:
    """
    Reads the list's own blurb from the top of an export, if present

    Args:
        path (Path): Path to the CSV file

    Returns:
        str | None: The description, or None when the file has no preamble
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


def list_name_from_filename(path: Path) -> str:
    """
    Derives a readable list name from an export filename

    Args:
        path (Path): Path to the export file

    Returns:
        str: A cleaned up list name
    """

    stem = path.stem

    # Strip the suffix My Maps appends to filenames
    stem = re.sub(r"\s*\(\d+\)$", "", stem)
    return stem.replace("_", " ").strip() or "Unnamed list"


def upsert_list(
    conn:        sqlite3.Connection,
    name:        str,
    kind:        str,
    source_file: str,
    description: str | None = None,
) -> int:
    """
    Finds or creates the list row for an import

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): List name
        kind (str): Either saved_list or my_map
        source_file (str): Filename the list came from
        description (str | None): The list's own blurb, when the export carried one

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

    from services.list_slugs import ensure_list_slug
    ensure_list_slug(conn, row["id"], name)

    return row["id"]


def find_existing_place(conn: sqlite3.Connection, record: dict) -> int | None:
    """
    Looks for a place we already have, so re-importing does not duplicate

    Args:
        conn (sqlite3.Connection): Open database connection
        record (dict): A normalized place record

    Returns:
        int | None: The existing place id, or None when it is new
    """

    if record["place_id"]:
        row = conn.execute(
            "SELECT id FROM places WHERE place_id = ?", (record["place_id"],)
        ).fetchone()
        if row:
            return row["id"]

    if record["cid"]:
        # Never match a row with its own place_id
        row = conn.execute(
            "SELECT id FROM places WHERE cid = ? AND place_id IS NULL",
            (record["cid"],),
        ).fetchone()
        if row:
            return row["id"]

    if record["place_id"]:
        return None

    if record["name"] == "Untitled place":
        return None

    row = conn.execute(
        "SELECT id FROM places WHERE name = ? COLLATE NOCASE"
        "   AND cid IS NULL AND place_id IS NULL",
        (record["name"],),
    ).fetchone()
    return row["id"] if row else None


def write_records(conn: sqlite3.Connection, records: list, list_id: int) -> dict:
    """
    Writes normalized records to the database and links them to a list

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
            # Fill blanks without clobbering existing data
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

            from services.slugs import ensure_slug
            ensure_slug(conn, place_id, record["name"])

        cursor = conn.execute(
            "INSERT OR IGNORE INTO place_lists (place_id, list_id) VALUES (?, ?)",
            (place_id, list_id),
        )
        if cursor.rowcount:
            stats["linked"] += 1

        from services.google_details import sync_place_search_text
        sync_place_search_text(conn, place_id)

    conn.commit()
    return stats



# ========================================================================
#   Running an Import
# ========================================================================

def import_file(conn: sqlite3.Connection, path: Path) -> dict:
    """
    Imports a single export file of any supported format

    Args:
        conn (sqlite3.Connection): Open database connection
        path (Path): Path to the export file

    Returns:
        dict: Import stats plus the list name and detected format
    """

    path   = Path(path)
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

    from services import tombstones

    kept            = [r for r in records if not tombstones.blocks(conn, r)]
    skipped_deleted = len(records) - len(kept)

    list_name   = list_name_from_filename(path)
    description = (list_description_from_preamble(path) if suffix == ".csv"
                   else None)
    list_id     = upsert_list(conn, list_name, kind, path.name, description)
    stats       = write_records(conn, kept, list_id)

    stats.update({"file": path.name, "list": list_name, "kind": kind,
                  "found": len(records), "skipped_deleted": skipped_deleted})
    return stats


def looks_skippable(path: Path) -> bool:
    """
    Says whether a file is Takeout bookkeeping rather than place data

    Args:
        path (Path): Path to a candidate file

    Returns:
        bool: True when the file should be passed over quietly
    """

    if path.name.lower() in SKIP_NAMES:
        return True

    # Skip review and profile exports in the same tree
    lowered = path.stem.lower()
    return lowered in {"reviews", "profile", "photos"}


def import_directory(conn: sqlite3.Connection, directory: Path, dry_run: bool = False) -> list:
    """
    Imports every supported export file in a directory tree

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

    results  = []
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


def preview_file(path: Path) -> dict:
    """
    Reads an export and reports what it holds without writing anything

    Args:
        path (Path): Path to the export file

    Returns:
        dict: Summary of what an import would create
    """

    path   = Path(path)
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
        "file":        path.name,
        "list":        list_name_from_filename(path),
        "kind":        kind,
        "found":       len(records),
        "with_media":  sum(1 for r in records if r["media_url"]),
        "with_coords": sum(1 for r in records if r["lat"] is not None),
        "sample":      records[0]["name"],
    }