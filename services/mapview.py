# ========================================================================
#   About This File
# ========================================================================

"""
The filtered map view, and place-level include or exclude.

List-level inclusion answers "is this list about outings at all". This
answers the finer question of whether a particular place belongs, which is
far easier to judge by seeing it on a map than by reading its name. A place
in Phoenix sitting on a New York list is obvious as a pin and invisible as
a row of text.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import math
import sqlite3

# Local
from services import address_geography



# ========================================================================
#   Global Variables
# ========================================================================

DEFAULT_MAP_VIEW = [40.7128, -73.9700, 10]

EXCLUSIONS       = [
    {
        "slug": "outside-manhattan",
        "name": "Outside Manhattan",
        "kind": "geo",
        "tip":  "Drops anything not on Manhattan island, decided from its "
                "coordinates rather than its tags. Places with no confirmed "
                "location are kept, since we cannot tell.",
    },
    {
        "slug": "outside-nyc",
        "name": "Outside NYC",
        "kind": "geo",
        "tip":  "Drops anything outside the five boroughs, decided from its "
                "coordinates. Places with no confirmed location are kept.",
    },
    {
        "slug": "outside-ny",
        "name": "Outside NY",
        "kind": "geo",
        "tip":  "Drops anything outside New York State entirely. Places "
                "with no confirmed location are kept.",
    },
    {
        "slug": "all-of-ny",
        "name": "All NY listings",
        "kind": "geo",
        "tip":  "Drops all listings in NY.",
    },
]

LOCATIONS        = [
    {
        "slug": "manhattan",
        "name": "Manhattan only",
        "tip":  "Keeps only places on Manhattan island, decided from "
                       "coordinates rather than tags. Places with no confirmed "
                       "location are kept, since we cannot tell.",
    },
    {
        "slug": "nyc",
        "name": "All of NYC",
        "tip":  "Keeps only places within the five boroughs. Places with "
                       "no confirmed location are kept.",
    },
    {
        "slug": "ny",
        "name": "All NY listings",
        "tip":  "Keeps only places within New York State -- broader than "
                       "the five boroughs, Long Island and Upstate included. "
                       "Places with no confirmed location are kept.",
    },
    {
        "slug": "nj",
        "name": "NJ only",
        "tip":  "Keeps only places in New Jersey. Places with no confirmed "
                       "location are kept.",
    },
]

SORT_BY_SQL      = {
    "name":   "p.name COLLATE NOCASE",
    "date":   "p.created_at",
    "rating": "p.rating",
}
SORT_DIR_SQL     = {"asc": "ASC", "desc": "DESC"}

CARD_PAGE_SIZE   = 10



# ========================================================================
#   Locations and Exclusions
# ========================================================================

def apply_locations(places: list, location_slugs: list) -> list:
    """
    Narrows to places matching ANY of the chosen locations

    Args:
        places (list): Output of the place query
        location_slugs (list): Slugs from LOCATIONS to require, or empty for no location narrowing

    Returns:
        list: The places that survived
    """

    if not location_slugs:
        return places

    wanted = set(location_slugs)
    checks = {
        "manhattan": address_geography.in_manhattan,
        "nyc":       address_geography.in_nyc,
        "ny":        address_geography.in_ny_state,
        "nj":        address_geography.in_nj,
    }
    active = [checks[slug] for slug in wanted if slug in checks]

    if not active:
        return places

    return [
        place for place in places
        if any(check(place) is not False for check in active)
    ]


def apply_exclusions(places: list, exclude_slugs: list) -> list:
    """
    Drops places matching any chosen exclusion

    Args:
        places (list): Output of the place query
        exclude_slugs (list): Slugs of the exclusions to apply

    Returns:
        list: The places that survived
    """

    if not exclude_slugs:
        return places

    wanted    = set(exclude_slugs)
    lists_out = {s.split(".", 1)[1] for s in wanted if s.startswith("list.")}
    tags_out  = {s.split(".", 1)[1] for s in wanted if s.startswith("tag.")}
    kept      = []

    for place in places:
        if "outside-manhattan" in wanted and address_geography.in_manhattan(place) is False:
            continue

        if "outside-nyc" in wanted and address_geography.in_nyc(place) is False:
            continue

        if "outside-ny" in wanted and address_geography.in_ny_state(place) is False:
            continue

        if "all-of-ny" in wanted and address_geography.in_ny_state(place) is True:
            continue

        if lists_out and lists_out & {
            ref["slug"] for ref in place.get("list_refs") or []
        }:
            continue

        if tags_out and tags_out & {
            ref["slug"] for ref in place.get("tag_refs") or []
        }:
            continue

        kept.append(place)

    return kept



# ========================================================================
#   Querying Places
# ========================================================================

def _place_order_clause(sort_by: str, sort_dir: str) -> str:
    """
    Builds the ORDER BY clause filtered_places() runs with

    Args:
        sort_by (str): "name", "date", "rating", or anything else/None
        sort_dir (str): "asc", "desc", or anything else/None

    Returns:
        str: A SQL ORDER BY clause
    """

    column    = SORT_BY_SQL.get(sort_by)
    direction = SORT_DIR_SQL.get(sort_dir)

    if not column or not direction:
        return "p.excluded, p.name COLLATE NOCASE"

    if sort_by == "date":
        return f"p.excluded, {column} {direction}, p.id {direction}"

    if sort_by == "rating":
        return (
            f"p.excluded, (CASE WHEN {column} IS NULL THEN 1 ELSE 0 END), "
            f"{column} {direction}, p.name COLLATE NOCASE"
        )

    return f"p.excluded, {column} {direction}"


def filtered_places(
    conn:                sqlite3.Connection,
    list_slugs:          list | None = None,
    tag_slugs:           list | None = None,
    query:               str | None  = None,
    show_excluded:       bool        = True,
    has_media:           bool        = False,
    unvisited_only:      bool        = False,
    visited_only:        bool        = False,
    min_lists:           int         = 1,
    price_level_min:     int | None  = None,
    price_level_max:     int | None  = None,
    include_free:        bool        = False,
    source_kinds:        list | None = None,
    only_ids:            list | None = None,
    missing_google_info: bool        = False,
    sort_by:             str | None  = None,
    sort_dir:            str | None  = None,
    limit:               int         = 5000,
) -> list:
    """
    Returns places for the map, with everything a card needs

    Args:
        conn (sqlite3.Connection): Open database connection
        list_slugs (list | None): Restrict to these lists, or None for all included
        tag_slugs (list | None): Require all of these tags, or None
        query (str | None): Substring to match on name or note, or None
        show_excluded (bool): Include places you have already dropped
        has_media (bool): Only places saved with a reel or video link
        unvisited_only (bool): Only places with neither a logged visit nor the manual "visited" tag
        visited_only (bool): Only places with a logged visit, the manual "visited" tag, or both, which reads two signals instead of one (see the visited_check clause below). Ticking both this and unvisited_only is a contradiction, not a special case, and just returns nothing, same as any other pair of filters that can't both be true
        min_lists (int): Only places on at least this many lists
        price_level_min (int | None): Google $ tier lower bound, or None
        price_level_max (int | None): Google $ tier upper bound, or None
        include_free (bool): Also let confirmed-free places through
        source_kinds (list | None): Only places saved from any of these platforms (e.g., instagram, youtube), or None for no source filter
        only_ids (list | None): Restrict to these place ids, or None for no restriction. This is how the natural-language search reaches the map, since search.search_places answers "what did that sentence mean" with a set of ids and everything else here is the ordinary filtering applied on top of them. An empty list is a real answer (nothing matched) and is honoured as such
        missing_google_info (bool): Only places Google Place Details has never been fetched for (details_fetched_at IS NULL), meaning no rating, hours, phone, website, or amenity facts yet, whether or not a place_id has been matched. The same gate resolver.backfill_place_details() uses, so this filter shows exactly what a backfill run would still pick up
        sort_by (str | None): "name", "date" (by created_at, the closest thing to a save date this data actually has, since there is no saved_at from Takeout to lean on; see services/db.py), or "rating" (Google's rating, unrated places sorted last in either direction). None, or any other value, falls back to the plain A-to-Z default, same as leaving sort_dir unset does
        sort_dir (str | None): "asc" or "desc". Only takes effect paired with a recognized sort_by; a sort_by with no matching sort_dir falls back to the plain A-to-Z default too, same as render_map() already only ever sends the two together. Near me and Update (see render_map()) still narrow to what is nearby, but only override this order with distance when no explicit sort_by is set -- an explicit sort stays in force within the narrowed set
        limit (int): Safety cap on rows, set well past the library size so it is never reached in practice

    Returns:
        list: Place dicts ready to render as cards and pins
    """

    # A place stays visible while any list is included
    clauses = [
        "EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "         WHERE pl.place_id = p.id AND l.archived = 0)"
    ]
    params = []

    if not show_excluded:
        clauses.append("p.excluded = 0")

    if list_slugs:
        marks = ",".join("?" for _ in list_slugs)
        clauses.append(
            "p.id IN (SELECT pl.place_id FROM place_lists pl"
            f"          JOIN lists l ON l.id = pl.list_id WHERE l.slug IN ({marks}))"
        )
        params.extend(list_slugs)

    for slug in (tag_slugs or []):
        clauses.append(
            "p.id IN (SELECT pt.place_id FROM place_tags pt"
            "          JOIN tags t ON t.id = pt.tag_id WHERE t.slug = ?)"
        )
        params.append(slug)

    if only_ids is not None:
        if not only_ids:
            return []

        marks = ",".join("?" for _ in only_ids)
        clauses.append(f"p.id IN ({marks})")
        params.extend(only_ids)
    elif query:
        clauses.append("(p.name LIKE ? OR p.note LIKE ?)")
        params.extend([f"%{query}%", f"%{query}%"])

    if has_media:
        clauses.append("p.media_url IS NOT NULL")

    if missing_google_info:
        clauses.append("p.details_fetched_at IS NULL")

    visited_check = (
        "(EXISTS (SELECT 1 FROM visits v WHERE v.place_id = p.id)"
        " OR EXISTS (SELECT 1 FROM place_tags pt"
        "             JOIN tags t ON t.id = pt.tag_id"
        "             WHERE pt.place_id = p.id AND t.slug = ?))"
    )

    if unvisited_only:
        clauses.append(f"NOT {visited_check}")
        params.append("visited")

    if visited_only:
        clauses.append(visited_check)
        params.append("visited")

    if min_lists > 1:
        clauses.append(
            "(SELECT COUNT(*) FROM place_lists pl2 WHERE pl2.place_id = p.id) >= ?"
        )
        params.append(min_lists)

    if price_level_min is not None or price_level_max is not None or include_free:
        lo = price_level_min if price_level_min is not None else 1
        hi = price_level_max if price_level_max is not None else 4
        free_clause = "p.price_level = 0 OR " if include_free else ""
        clauses.append(
            f"(p.price_level IS NULL OR {free_clause}"
            "(p.price_level BETWEEN ? AND ?))"
        )
        params.extend([lo, hi])

    order_clause = _place_order_clause(sort_by, sort_dir)

    sql = f"""
        SELECT p.*,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 0) AS list_names,
               (SELECT GROUP_CONCAT(l.name, ' | ')
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id = p.id AND l.archived = 1) AS hidden_list_names,
               (SELECT GROUP_CONCAT(t.name, ', ')
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id = p.id ORDER BY t.sort_order) AS tag_names,
               (SELECT GROUP_CONCAT(l.slug || char(31) || l.name, char(30))
                  FROM place_lists pl5 JOIN lists l ON l.id = pl5.list_id
                 WHERE pl5.place_id = p.id AND l.archived = 0) AS list_pairs,
               (SELECT GROUP_CONCAT(t.slug || char(31) || t.name, char(30))
                  FROM place_tags pt2 JOIN tags t ON t.id = pt2.tag_id
                 WHERE pt2.place_id = p.id ORDER BY t.sort_order) AS tag_pairs
          FROM places p
         WHERE {' AND '.join(clauses)}
         ORDER BY {order_clause}
         LIMIT ?
    """
    params.append(limit)

    rows = [dict(row) for row in conn.execute(sql, params)]

    if source_kinds:
        from services.search import matches_source

        wanted = {k.lower() for k in source_kinds}
        rows   = [r for r in rows if matches_source(r, wanted)]

    from services.search import split_ref_pairs

    for row in rows:
        row["lists"]        = [n for n in (row["list_names"] or "").split(" | ") if n]
        row["hidden_lists"] = [
            n for n in (row["hidden_list_names"] or "").split(" | ") if n
        ]
        row["tags"]      = [t for t in (row["tag_names"] or "").split(", ") if t]
        row["list_refs"] = split_ref_pairs(row.get("list_pairs"))
        row["tag_refs"]  = split_ref_pairs(row.get("tag_pairs"))

        row["trusted"] = (
            row["lat"] is not None
            and (row["review_status"] == "accepted"
                 or (row["match_score"] or 0) >= 0.6)
        )

    return rows


def no_pin_count(conn: sqlite3.Connection) -> int:
    """
    Counts places still waiting on a confirmed location

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many in-scope places still need your attention
    """

    return sum(
        1 for place in filtered_places(conn)
        if not place["trusted"] and place["review_status"] != "accepted"
    )


def set_excluded(conn: sqlite3.Connection, place_ids: list, excluded: bool) -> int:
    """
    Includes or excludes a set of places

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): Place row ids to change
        excluded (bool): True to drop them, False to bring them back

    Returns:
        int: How many rows changed
    """

    if not place_ids:
        return 0

    marks  = ",".join("?" for _ in place_ids)
    cursor = conn.execute(
        f"UPDATE places SET excluded = ?, updated_at = datetime('now')"
        f" WHERE id IN ({marks})",
        (1 if excluded else 0, *place_ids),
    )
    conn.commit()
    return cursor.rowcount


def map_stats(conn: sqlite3.Connection, places: list) -> dict:
    """
    Summarizes a filtered set for the header

    Args:
        conn (sqlite3.Connection): Open database connection
        places (list): Output of filtered_places

    Returns:
        dict: Counts of what is shown, drawn, excluded, and unmapped
    """

    return {
        "total":    len(places),
        "drawn":    sum(1 for p in places if p["trusted"] and not p["excluded"]),
        "excluded": sum(1 for p in places if p["excluded"]),
        "unmapped": sum(1 for p in places if not p["trusted"]),
    }


def paginate_places(places: list, page: int = 1) -> dict:
    """
    Narrows to one page of CARD_PAGE_SIZE places for the card gallery

    Args:
        places (list): The full filtered (and possibly near or viewport narrowed) set, in whatever order the map already shows it
        page (int): The 1-indexed page to return, where out-of-range values clamp into [1, total_pages]

    Returns:
        dict: Holds "places" (this page's places), "page" (the page actually returned, after clamping), "total_pages" (how many pages exist, at least 1), and "total" (how many places were paginated over)
    """

    total       = len(places)
    total_pages = max(1, math.ceil(total / CARD_PAGE_SIZE))
    page        = min(max(page, 1), total_pages)
    start       = (page - 1) * CARD_PAGE_SIZE

    return {
        "places":      places[start:start + CARD_PAGE_SIZE],
        "page":        page,
        "total_pages": total_pages,
        "total":       total,
    }


def removed_count(conn: sqlite3.Connection) -> int:
    """
    Counts places you removed, regardless of the current filters

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many in-scope places you have removed
    """

    return conn.execute(
        """
        SELECT COUNT(*) FROM places p
         WHERE p.excluded = 1
           AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                        WHERE pl.place_id = p.id AND l.archived = 0)
        """
    ).fetchone()[0]



# ========================================================================
#   Filter Options
# ========================================================================

def available_filters(
    conn:          sqlite3.Connection,
    exclude_slugs: list | None = None,
    query:         str | None  = None,
    only_ids:      list | None = None,
) -> dict:
    """
    Counts what each list and tag would still give you, after exclusions

    Args:
        conn (sqlite3.Connection): Open database connection
        exclude_slugs (list | None): Exclusions currently applied
        query (str | None): Text filter currently applied, or None
        only_ids (list | None): The parsed search's matching ids, or None, passed straight through so the counts in the menus describe the same set the map is showing

    Returns:
        dict: Keys lists, tags, and total, with lists and tags each mapping slug to a count
    """

    places    = filtered_places(conn, None, None, query, show_excluded=False,
                                only_ids=only_ids)
    survivors = apply_exclusions(places, exclude_slugs)
    ids       = [p["id"] for p in survivors]

    if not ids:
        return {"lists": {}, "tags": {}, "total": 0}

    marks = ",".join("?" for _ in ids)

    lists = {
        row["slug"]: row["n"] for row in conn.execute(
            f"""SELECT l.slug, COUNT(*) AS n
                  FROM place_lists pl JOIN lists l ON l.id = pl.list_id
                 WHERE pl.place_id IN ({marks}) GROUP BY l.id""", ids
        )
    }

    tags = {
        row["slug"]: row["n"] for row in conn.execute(
            f"""SELECT t.slug, COUNT(*) AS n
                  FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.place_id IN ({marks}) GROUP BY t.id""", ids
        )
    }

    return {"lists": lists, "tags": tags, "total": len(ids)}