# ========================================================================
#   About This File
# ========================================================================

"""
Provides search and filtering over the local place index.

Filters run as ordinary SQL, so results stay predictable and explainable
rather than depending on a similarity score nobody can audit. The search
box's own keyword matching lives in services/map_keywords.py
(keyword_match_ids); search_places here serves Chat's tools.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import math
import re
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

GOOGLE_TYPE_LABELS = {
    "museum":     ["museum", "gallery", "aquarium", "zoo", "planetarium"],
    "restaurant": ["restaurant", "diner", "bistro", "steak house", "deli",
                   "food court", "izakaya", "hot dog stand", "caterer"],
    "bar":     ["bar", "pub", "brewery", "winery", "lounge", "izakaya"],
    "cafe":    ["cafe", "coffee", "bakery", "tea house", "pastry", "juice",
                "dessert", "ice cream", "candy", "chocolate", "confectionery"],
    "park":    ["park", "garden", "hiking", "trail", "playground", "beach",
                "nature preserve", "natural feature", "island", "plaza",
                "scenic spot", "observation deck", "marina"],
    "shop":    ["store", "boutique", "market", "mall", "hypermarket",
                "supermarket", "gift shop", "bicycle shop", "butcher shop"],
    "theater": ["theater", "theatre", "cinema", "movie", "concert",
                "comedy", "performing arts", "live music", "event venue"],
}



# ========================================================================
#   Distance
# ========================================================================

def haversine_miles(lat1: float, lng1: float, lat2: float, lng2: float) -> float | None:
    """
    Computes great circle distance between two points in miles

    Args:
        lat1 (float): Latitude of the first point
        lng1 (float): Longitude of the first point
        lat2 (float): Latitude of the second point
        lng2 (float): Longitude of the second point

    Returns:
        float | None: Distance in miles, or None when any coordinate is missing
    """

    if None in (lat1, lng1, lat2, lng2):
        return None

    radius = 3958.8
    d_lat  = math.radians(lat2 - lat1)
    d_lng  = math.radians(lng2 - lng1)

    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(d_lng / 2) ** 2)

    return radius * 2 * math.asin(math.sqrt(a))



# ========================================================================
#   The Search Itself
# ========================================================================

def split_ref_pairs(raw: str | None) -> list:
    """
    Splits a GROUP_CONCAT of slug-and-name pairs into dicts

    Args:
        raw (str | None): The concatenated column value, or None

    Returns:
        list: Dicts with slug and name, in the stored order
    """

    pairs = []

    for chunk in (raw or "").split("\x1e"):
        if not chunk:
            continue
        slug, _, name = chunk.partition("\x1f")
        pairs.append({"slug": slug, "name": name})

    return pairs


def matches_source(row: dict, source_kinds: set) -> bool:
    """
    Says whether a place was saved from any of the given platforms

    Args:
        row (dict): A place row carrying a note
        source_kinds (set): Lowercase kinds, e.g. {"instagram", "youtube"}

    Returns:
        bool: True when any of the note's links match
    """

    from services.importers import all_media_from_note

    found = {src["kind"] for src in all_media_from_note(row.get("note"))}
    return bool(found & source_kinds)


def search_places(
    conn:           sqlite3.Connection,
    filters:        dict | None  = None,
    list_slugs:     list | None  = None,
    has_media:      bool         = False,
    media_kind:     str | None   = None,
    unvisited_only: bool         = False,
    min_lists:      int          = 1,
    origin:         tuple | None = None,
    tag_slugs:      list | None  = None,
    source_kinds:   list | None  = None,
    limit:          int          = 200,
    sort_by:        str | None   = None,
    box:            tuple | None = None,
    states:         list | None  = None,
    exclude_states: list | None  = None,
    cities:         list | None  = None,
    exclude_ids:    list | None  = None,
) -> list:
    """
    Runs a filtered search over saved places

    Args:
        conn (sqlite3.Connection): Open database connection
        filters (dict | None): Structured filters (text, dish, place_type, vibes, price_max), or None for no text filtering
        list_slugs (list | None): Restrict to these lists, or None for all lists
        has_media (bool): Only places whose note carried a reel or video link
        media_kind (str | None): Restrict to one platform such as youtube
        unvisited_only (bool): Only places with no visit recorded
        min_lists (int): Only places appearing on at least this many lists
        origin (tuple | None): (lat, lng) to measure distance from, or None
        tag_slugs (list | None): Require every one of these tags, or None for any
        source_kinds (list | None): Only places saved from any of these platforms (e.g., instagram, youtube), or None for no source filter
        limit (int): Maximum rows to return
        sort_by (str | None): "rating" (highest first, unrated last), "price" (cheapest first, unpriced last), or None/"relevance" for the existing distance/vibe/name ordering below. An explicit ask (e.g. "sort by rating") wins over that default, but distance still wins over an explicit sort_by, since "near me" is itself a request to sort a particular way
        box (tuple | None): (south, west, north, east) to confine results to, or None for anywhere. See services/geo.py. The Chat screen's Location filter is the only caller so far
        states (list | None): Only places whose address names one of these state codes, e.g. ("NY",). A place with no address still passes: see geo.address_allowed for why that is the right side to err on
        exclude_states (list | None): The mirror image, which drops places whose address names one of these ("Outside NY")
        cities (list | None): Only places whose address names one of these cities. Manhattan is the only caller: a box cannot separate it from Brooklyn, and neither can a state (see services/geo.py)
        exclude_ids (list | None): Place ids to leave out, or None. "10 more" results passes the ids already shown, so a repeat search picks up past them rather than from the top again

    Returns:
        list: Result dicts ready to render, each carrying its own provenance
    """

    filters = filters or {}
    clauses = []
    params  = []

    sql = """
        SELECT
            p.*,
            e.primary_type,
            e.price_amount,
            e.vibe_tags,
            e.summary,
            e.time_needed,
            (SELECT COUNT(*) FROM place_lists pl2 WHERE pl2.place_id = p.id)
                AS list_count,
            (SELECT GROUP_CONCAT(l.name, ' | ')
               FROM place_lists pl3
               JOIN lists l ON l.id = pl3.list_id
              WHERE pl3.place_id = p.id AND l.archived = 0) AS list_names,
            (SELECT GROUP_CONCAT(l.name, ' | ')
               FROM place_lists pl4
               JOIN lists l ON l.id = pl4.list_id
              WHERE pl4.place_id = p.id AND l.archived = 1) AS hidden_list_names,
            (SELECT COUNT(*) FROM visits v WHERE v.place_id = p.id) AS visit_count,
            (SELECT GROUP_CONCAT(t.name, ',')
               FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
              WHERE pt.place_id = p.id
              ORDER BY t.sort_order) AS tag_names,
            (SELECT GROUP_CONCAT(l.slug || char(31) || l.name, char(30))
               FROM place_lists pl5 JOIN lists l ON l.id = pl5.list_id
              WHERE pl5.place_id = p.id AND l.archived = 0) AS list_pairs,
            (SELECT GROUP_CONCAT(t.slug || char(31) || t.name, char(30))
               FROM place_tags pt2 JOIN tags t ON t.id = pt2.tag_id
              WHERE pt2.place_id = p.id
              ORDER BY t.sort_order) AS tag_pairs
        FROM places p
        LEFT JOIN enrichment e ON e.place_id = p.id
    """

    text = (filters.get("text") or "").strip()
    dish = (filters.get("dish") or "").strip()

    needle = (dish or text).strip()
    terms  = [t for t in re.split(r"\W+", needle) if len(t) > 1]

    if terms:
        fts_expr = " AND ".join(f'"{t}"' for t in terms)

        per_term    = []
        term_params = []
        for term in terms:
            per_term.append(
                "(p.name LIKE ? OR p.note LIKE ? OR e.summary LIKE ?"
                " OR p.id IN (SELECT place_id FROM dishes WHERE dish LIKE ?))"
            )
            term_params.extend([f"%{term}%"] * 4)

        clauses.append(
            "(p.id IN (SELECT rowid FROM places_fts WHERE places_fts MATCH ?)"
            f" OR ({' AND '.join(per_term)}))"
        )
        params.append(fts_expr)
        params.extend(term_params)

    place_type = filters.get("place_type")

    if place_type:
        needles     = GOOGLE_TYPE_LABELS.get(place_type, [place_type])
        label_match = " OR ".join(
            "LOWER(p.primary_type_label) LIKE ?" for _ in needles
        )

        clauses.append(
            "(CASE WHEN p.primary_type_label IS NOT NULL"
            "       AND p.primary_type_label <> ''"
            f"      THEN ({label_match})"
            "       ELSE (e.primary_type IS NULL OR e.primary_type = ?)"
            " END)"
        )
        params.extend(f"%{n}%" for n in needles)
        params.append(place_type)

    if box:
        south, west, north, east = box
        clauses.append(
            "(p.lat IS NULL OR p.lng IS NULL"
            " OR (p.lat BETWEEN ? AND ? AND p.lng BETWEEN ? AND ?))"
        )
        params.extend([south, north, west, east])

    def _state_patterns(code: str) -> list:
        """
        Builds the three LIKE patterns that match a state code in an address

        Args:
            code (str): Two letter state code

        Returns:
            list: Patterns for a code followed by a ZIP, a comma, or the end of the string
        """

        return [f"%, {code} %", f"%, {code},%", f"%, {code}"]

    if states:
        matches = []
        for code in states:
            for pattern in _state_patterns(code):
                matches.append("p.address LIKE ?")
                params.append(pattern)
        clauses.append(
            "(p.address IS NULL OR p.address = '' OR " + " OR ".join(matches) + ")"
        )

    if cities:
        matches = []
        for city in cities:
            matches.append("p.address LIKE ?")
            params.append(f"%, {city}, %")
        clauses.append(
            "(p.address IS NULL OR p.address = '' OR " + " OR ".join(matches) + ")"
        )

    if exclude_states:
        matches = []
        for code in exclude_states:
            for pattern in _state_patterns(code):
                matches.append("p.address LIKE ?")
                params.append(pattern)
        clauses.append(
            "(p.address IS NULL OR p.address = '' OR NOT ("
            + " OR ".join(matches) + "))"
        )

    if filters.get("price_max") is not None:
        clauses.append("(e.price_amount IS NULL OR e.price_amount <= ?)")
        params.append(filters["price_max"])

    price_level_min    = filters.get("price_level_min")
    price_level_max    = filters.get("price_level_max")
    include_free       = filters.get("include_free")
    price_level_active = bool(
        price_level_min is not None or price_level_max is not None or include_free
    )

    if price_level_active:
        lo = price_level_min if price_level_min is not None else 1
        hi = price_level_max if price_level_max is not None else 4
        free_clause = "p.price_level = 0 OR " if include_free else ""
        clauses.append(
            f"(p.price_level IS NULL OR {free_clause}"
            "(p.price_level BETWEEN ? AND ?))"
        )
        params.extend([lo, hi])

    if list_slugs:
        placeholders = ",".join("?" for _ in list_slugs)
        clauses.append(
            "p.id IN (SELECT pl.place_id FROM place_lists pl"
            f"          JOIN lists l ON l.id = pl.list_id WHERE l.slug IN ({placeholders}))"
        )
        params.extend(list_slugs)

    # Tags combine with AND
    for slug in (tag_slugs or []):
        clauses.append(
            "p.id IN (SELECT pt.place_id FROM place_tags pt"
            " JOIN tags t ON t.id = pt.tag_id WHERE t.slug = ?)"
        )
        params.append(slug)

    # Dropped places stay excluded everywhere
    clauses.append("p.excluded = 0")

    # Visible while any of its lists is active
    clauses.append(
        "EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "         WHERE pl.place_id = p.id AND l.archived = 0)"
    )

    if has_media:
        clauses.append("p.media_url IS NOT NULL")

    if media_kind:
        clauses.append("p.media_kind = ?")
        params.append(media_kind)

    if unvisited_only:
        clauses.append("NOT EXISTS (SELECT 1 FROM visits v WHERE v.place_id = p.id)")

    if exclude_ids:
        placeholders = ",".join("?" for _ in exclude_ids)
        clauses.append(f"p.id NOT IN ({placeholders})")
        params.extend(exclude_ids)

    if clauses:
        sql += " WHERE " + " AND ".join(clauses)

    sql += " ORDER BY p.name COLLATE NOCASE LIMIT ?"
    params.append(limit)

    rows = [dict(row) for row in conn.execute(sql, params).fetchall()]

    if min_lists > 1:
        rows = [r for r in rows if (r.get("list_count") or 0) >= min_lists]

    if source_kinds:
        wanted = {k.lower() for k in source_kinds}
        rows   = [r for r in rows if matches_source(r, wanted)]

    enrichment_filtered = bool(
        filters.get("place_type") or filters.get("price_max") is not None
        or price_level_active
    )
    wanted_vibes = [v.lower() for v in (filters.get("vibes") or [])]

    for row in rows:
        row["lists"]          = [n for n in (row.get("list_names") or "").split(" | ") if n]
        row["tags"]           = [t for t in (row.get("tag_names") or "").split(",") if t]
        row["list_refs"]      = split_ref_pairs(row.get("list_pairs"))
        row["tag_refs"]       = split_ref_pairs(row.get("tag_pairs"))
        row["distance_miles"] = None

        missing_type               = (filters.get("place_type")
                                      and row.get("primary_type") is None)
        missing_price              = (filters.get("price_max") is not None
                                      and row.get("price_amount") is None)
        missing_price_level        = price_level_active and row.get("price_level") is None
        row["unverified"]          = bool(missing_type or missing_price or missing_price_level)
        row["missing_type"]        = bool(missing_type)
        row["missing_price"]       = bool(missing_price)
        row["missing_price_level"] = bool(missing_price_level)

        # Score matched vibes
        have              = (row.get("vibe_tags") or "").lower()
        row["vibe_hits"]  = [v for v in wanted_vibes if v in have]
        row["vibe_score"] = len(row["vibe_hits"])

        if origin:
            row["distance_miles"] = haversine_miles(
                origin[0], origin[1], row.get("lat"), row.get("lng")
            )

        row["why"] = build_provenance(row, filters)

    if origin:
        rows.sort(key=lambda r: (r["distance_miles"] is None,
                                 r["distance_miles"] or 0))
    elif sort_by == "rating":
        rows.sort(key=lambda r: (r["rating"] is None, -(r["rating"] or 0),
                                 r["name"].lower()))
    elif sort_by == "price":
        rows.sort(key=lambda r: (r["price_amount"] is None,
                                 r["price_amount"] or 0, r["name"].lower()))
    elif wanted_vibes:
        # Best vibe match first, confirmed before unverified
        rows.sort(key=lambda r: (-r["vibe_score"], r["unverified"],
                                 r["name"].lower()))
    elif enrichment_filtered:
        # Confirmed before unverified
        rows.sort(key=lambda r: (r["unverified"], r["name"].lower()))

    return rows


def build_provenance(row: dict, filters: dict) -> str:
    """
    Builds the one line explaining why a result matched and where it came from

    Args:
        row (dict): A result row from search_places
        filters (dict): The filters that produced this result

    Returns:
        str: A short human readable explanation
    """

    parts = []

    lists = row.get("lists") or []
    if len(lists) == 1:
        parts.append(f"on {lists[0]}")
    elif len(lists) > 1:
        parts.append(f"on {len(lists)} lists including {lists[0]}")

    if row.get("media_kind"):
        from services.media_labels import media_label
        parts.append(f"saved from {media_label(row['media_kind'])}")

    if row.get("vibe_hits"):
        parts.append("matches " + " and ".join(row["vibe_hits"]))

    if row.get("price_amount") is not None:
        parts.append(f"about ${row['price_amount']:.0f}")

    if row.get("distance_miles") is not None:
        parts.append(f"{row['distance_miles']:.1f} mi away")

    if row.get("price_level") is not None:
        from services.google_details import PRICE_LEVEL_DISPLAY
        label = PRICE_LEVEL_DISPLAY.get(row["price_level"])
        if label:
            parts.append(label if label == "Free" else f"Google prices this at {label}")

    if row.get("visit_count"):
        parts.append("already visited")

    missing = []
    if row.get("missing_type"):
        missing.append("type")
    if row.get("missing_price"):
        missing.append("price")
    if row.get("missing_price_level"):
        missing.append("price tier")

    if len(missing) == 1:
        parts.append(f"{missing[0]} not established yet")
    elif len(missing) == 2:
        parts.append(f"{missing[0]} and {missing[1]} not established yet")
    elif missing:
        parts.append(f"{', '.join(missing[:-1])}, and {missing[-1]} not established yet")

    return ", ".join(parts) if parts else "saved place"


def place_by_slug(conn: sqlite3.Connection, slug: str) -> dict | None:
    """
    Loads one place for its own standalone listing page, enriched the same

    Args:
        conn (sqlite3.Connection): Open database connection
        slug (str): The place's keyword slug

    Returns:
        dict | None: The place, ready for _place_card.html, or None if no place holds this slug (or it has been removed)
    """

    row = conn.execute(
        """
        SELECT p.*, e.primary_type, e.price_amount, e.vibe_tags, e.summary,
               e.time_needed,
               (SELECT COUNT(*) FROM visits v WHERE v.place_id = p.id) AS visit_count,
               (SELECT COUNT(*) FROM place_lists pl2 WHERE pl2.place_id = p.id)
                   AS list_count,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl3 JOIN lists l ON l.id = pl3.list_id
                 WHERE pl3.place_id = p.id AND l.archived = 0) AS list_names,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl4 JOIN lists l ON l.id = pl4.list_id
                 WHERE pl4.place_id = p.id AND l.archived = 1) AS hidden_list_names,
               (SELECT GROUP_CONCAT(t.name, ',')
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names,
               (SELECT GROUP_CONCAT(l.slug || char(31) || l.name, char(30))
                  FROM place_lists pl5 JOIN lists l ON l.id = pl5.list_id
                 WHERE pl5.place_id = p.id AND l.archived = 0) AS list_pairs,
               (SELECT GROUP_CONCAT(t.slug || char(31) || t.name, char(30))
                  FROM place_tags pt2 JOIN tags t ON t.id = pt2.tag_id
                 WHERE pt2.place_id = p.id ORDER BY t.sort_order) AS tag_pairs
          FROM places p
          LEFT JOIN enrichment e ON e.place_id = p.id
         WHERE p.slug = ? AND p.excluded = 0
        """,
        (slug,),
    ).fetchone()

    if not row:
        return None

    place                 = dict(row)
    place["lists"]        = [n for n in (place.get("list_names") or "").split(" | ") if n]
    place["hidden_lists"] = [
        n for n in (place.get("hidden_list_names") or "").split(" | ") if n
    ]
    place["tags"]      = [t for t in (place.get("tag_names") or "").split(",") if t]
    place["list_refs"] = split_ref_pairs(place.get("list_pairs"))
    place["tag_refs"]  = split_ref_pairs(place.get("tag_pairs"))

    place["trusted"] = (
        place["lat"] is not None
        and (place["review_status"] == "accepted"
             or (place["match_score"] or 0) >= 0.6)
    )
    place["distance_miles"] = None
    place["why"]            = build_provenance(place, {})

    return place



# ========================================================================
#   Supporting Lookups
# ========================================================================

def all_lists(conn: sqlite3.Connection) -> list:
    """
    Returns every list with a count of the places on it

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: List rows with an added place_count field
    """

    rows = conn.execute(
        """
        SELECT l.*, COUNT(pl.place_id) AS place_count
          FROM lists l
          LEFT JOIN place_lists pl ON pl.list_id = l.id
         WHERE l.archived = 0
         GROUP BY l.id
         ORDER BY l.kind, l.name COLLATE NOCASE
        """
    ).fetchall()
    return [dict(row) for row in rows]


def library_stats(conn: sqlite3.Connection) -> dict:
    """
    Returns headline counts for the home screen

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Counts of places, lists, places with media, and unvisited places
    """

    def scalar(sql: str) -> int:
        """
        Runs a single-value count query

        Args:
            sql (str): A SELECT returning one value in its first column

        Returns:
            int: The first column of the first row, or 0 when there is no row
        """

        row = conn.execute(sql).fetchone()
        return row[0] if row else 0

    included = (
        " WHERE p.excluded = 0"
        "   AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l"
        "                 ON l.id = pl.list_id"
        "               WHERE pl.place_id = p.id AND l.archived = 0)"
    )

    return {
        "places":     scalar(f"SELECT COUNT(*) FROM places p{included}"),
        "lists":      scalar("SELECT COUNT(*) FROM lists WHERE archived = 0"),
        "with_media": scalar(
            f"SELECT COUNT(*) FROM places p{included} AND media_url IS NOT NULL"
        ),
        "unvisited":  scalar(
            "SELECT COUNT(*) FROM places p "
            "WHERE NOT EXISTS (SELECT 1 FROM visits v WHERE v.place_id = p.id)"
        ),
        "enriched":   scalar("SELECT COUNT(*) FROM enrichment"),
    }