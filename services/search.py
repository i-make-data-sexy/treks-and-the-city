"""
Provides search and filtering over the local place index.

Every query resolves to a set of structured filters, then those filters
run as ordinary SQL. Natural language is turned into filters up front by
parse_query, so results stay predictable and explainable rather than
depending on a similarity score nobody can audit.
"""

import math
import re


# ========================================================================
#   Query parsing
# ========================================================================

# Rough type vocabulary, enough to route the common asks without an API key
TYPE_KEYWORDS = {
    "museum": ["museum", "museums", "gallery", "galleries", "exhibit"],
    "restaurant": ["restaurant", "restaurants", "dinner", "lunch", "eat", "food"],
    "bar": ["bar", "bars", "cocktail", "cocktails", "drinks", "speakeasy"],
    "cafe": ["cafe", "cafes", "coffee", "bakery", "pastry"],
    "park": ["park", "parks", "garden", "gardens", "outdoors", "trail"],
    "shop": ["shop", "shops", "store", "bookstore", "vintage", "thrift"],
    "theater": ["theater", "theatre", "show", "comedy", "improv", "concert"],
}

# What each of those types looks like in Google's own words. Google gives
# a place a specific label ("Art museum", "Coffee Shop", "Wine Bar") on
# 886 of 1110 places here, and it is right where the LLM enrichment is
# loose: enrichment had 34 libraries filed under museum, which is how a
# search for "museum" used to return libraries. Matched as substrings
# against the lowercased label, so one entry covers a whole family, and
# "restaurant" alone catches Thai, Vegan, Pizza, and the rest.
GOOGLE_TYPE_LABELS = {
    "museum": ["museum", "gallery", "aquarium", "zoo", "planetarium"],
    "restaurant": ["restaurant", "diner", "bistro", "steak house", "deli",
                   "food court", "izakaya", "hot dog stand", "caterer"],
    "bar": ["bar", "pub", "brewery", "winery", "lounge", "izakaya"],
    "cafe": ["cafe", "coffee", "bakery", "tea house", "pastry", "juice",
             "dessert", "ice cream", "candy", "chocolate", "confectionery"],
    "park": ["park", "garden", "hiking", "trail", "playground", "beach",
             "nature preserve", "natural feature", "island", "plaza",
             "scenic spot", "observation deck", "marina"],
    # No bare "shop": nearly every "... Shop" Google hands back here is
    # food (Coffee, Bagel, Ice Cream, Pastry, Juice), which belongs to
    # cafe above. The retail ones are named individually.
    "shop": ["store", "boutique", "market", "mall", "hypermarket",
             "supermarket", "gift shop", "bicycle shop", "butcher shop"],
    "theater": ["theater", "theatre", "cinema", "movie", "concert",
                "comedy", "performing arts", "live music", "event venue"],
}

# Adjectives worth keeping as vibe filters rather than dropping into text search
VIBE_WORDS = [
    "creative", "weird", "quirky", "quiet", "cozy", "romantic", "cheap",
    "fancy", "casual", "hidden", "historic", "artsy", "loud", "chill",
]

PRICE_RE = re.compile(r"(?:under|below|less than|max|up to)\s*\$?\s*(\d+)", re.I)
FREE_RE = re.compile(r"\bfree\b", re.I)

# Words that carry no search value once the structured filters are out.
# "dishes" and "spots" matter here, since a query like "restaurant with
# bone marrow dishes" should search for bone marrow, not for dishes.
STOPWORDS = [
    "with", "for", "a", "an", "the", "in", "near", "me", "that", "has",
    "have", "and", "or", "of", "to", "at", "on", "is", "are", "my", "i",
    "dish", "dishes", "place", "places", "spot", "spots", "thing", "things",
    "something", "some", "want", "looking", "find", "show", "good", "best",
    "any", "serving", "serves", "where", "can", "get", "do", "does", "go",
    "see", "visit", "nearby", "today", "tonight", "this", "weekend", "us",
    "we", "our", "somewhere", "cool", "fun", "nice",
]
STOPWORD_RE = re.compile(r"\b(" + "|".join(STOPWORDS) + r")\b", re.I)


def parse_query(text, anthropic_key=None, model=None):
    """
    Turns a natural language search into structured filters

    Uses Claude when an API key is configured, since it handles phrasing
    the keyword pass cannot. Falls back to keyword heuristics otherwise,
    so the app stays useful with no key set.

    Args:
        text (str): The raw search box text
        anthropic_key (str): Anthropic API key, or empty to skip the model
        model (str): Model id to call when a key is present

    Returns:
        dict: Filters with keys text, place_type, price_max, vibes, dish
    """
    if anthropic_key:
        parsed = _parse_with_claude(text, anthropic_key, model)
        if parsed:
            return parsed

    return _parse_with_keywords(text)


def _residual_text(text, filters):
    """
    Strips the parts of a query the structured filters already captured

    "creative museums under $20" becomes a place type, a price cap, and a
    vibe, and what is left is nothing. Matching on the whole sentence
    after that would demand the words "under" and "museums" appear in
    your notes, which is why a query the parser understood best used to
    return the fewest results.

    Args:
        text (str): The raw search box text
        filters (dict): What the parser already pulled out of it

    Returns:
        str: The words no structured filter accounted for
    """
    residue = (text or "").lower()
    residue = PRICE_RE.sub(" ", residue)

    # A price word has already become a filter, so leaving it in the text
    # would also demand the word appear in your notes
    if filters.get("price_max") is not None:
        residue = FREE_RE.sub(" ", residue)

    for words in TYPE_KEYWORDS.values():
        for word in words:
            residue = re.sub(rf"\b{re.escape(word)}\b", " ", residue)

    for vibe in filters.get("vibes") or []:
        residue = re.sub(rf"\b{re.escape(str(vibe))}\b", " ", residue)

    residue = re.sub(STOPWORD_RE, " ", residue)

    return re.sub(r"\s+", " ", residue).strip()


def _parse_with_keywords(text):
    """
    Extracts filters from a query using plain keyword matching

    Args:
        text (str): The raw search box text

    Returns:
        dict: Filters with keys text, place_type, price_max, vibes, dish
    """
    lowered = (text or "").lower()
    filters = {"text": text or "", "place_type": None, "price_max": None,
               "vibes": [], "dish": None}

    price_match = PRICE_RE.search(lowered)
    if price_match:
        filters["price_max"] = float(price_match.group(1))
    elif FREE_RE.search(lowered):
        filters["price_max"] = 0.0

    for place_type, words in TYPE_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in words):
            filters["place_type"] = place_type
            break

    filters["vibes"] = [v for v in VIBE_WORDS if re.search(rf"\b{v}\b", lowered)]

    # Anything left after stripping the structured bits is the free text.
    # For a restaurant query that residue is usually a dish name.
    residue = _residual_text(text, filters)

    if residue and filters["place_type"] == "restaurant":
        filters["dish"] = residue

    # When the structured filters consumed the whole query there is nothing
    # left to text match on, and falling back to the original string would
    # demand that words like "under" appear in your notes
    captured_structure = bool(
        filters["place_type"] or filters["price_max"] is not None or filters["vibes"]
    )
    filters["text"] = residue if (residue or captured_structure) else (text or "")

    return filters


def _parse_with_claude(text, api_key, model):
    """
    Asks Claude to turn a natural language query into structured filters

    Args:
        text (str): The raw search box text
        api_key (str): Anthropic API key
        model (str): Unused. It is kept so parse_query()'s existing signature
            and every caller of it stay unchanged. This is a narrow,
            well-defined JSON-extraction task (lift a type/price/vibes/dish
            out of a sentence), the textbook case for the cheaper model, so
            it always calls Haiku regardless of what model the rest of the
            app is configured to use for everything else.

    Returns:
        dict: Parsed filters, or None when the call fails for any reason
    """
    try:
        import anthropic
    except ImportError:
        return None

    from services import llm

    schema_note = (
        "Return only JSON with these keys. "
        "text: the free text worth matching against names and notes. "
        "place_type: one of museum, restaurant, bar, cafe, park, shop, "
        "theater, or null. "
        "price_max: a dollar number the user capped spending at, or null. "
        "vibes: an array of short adjectives such as creative or quiet. "
        "dish: a specific food item the user named, or null."
    )

    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=llm.HAIKU_MODEL,
            max_tokens=400,
            system=schema_note,
            messages=[{"role": "user", "content": text}],
        )
        raw = "".join(block.text for block in response.content
                      if getattr(block, "type", "") == "text")

        import json
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            return None

        parsed = json.loads(match.group(0))
    except Exception:
        return None

    filters = {
        "text": parsed.get("text") or text or "",
        "place_type": parsed.get("place_type"),
        "price_max": parsed.get("price_max"),
        "vibes": parsed.get("vibes") or [],
        "dish": parsed.get("dish"),
    }

    # A place type is a hard filter, so it only stands when the search
    # itself gave a reason for it: a word that names the type ("museum",
    # "coffee") or a food item, which implies somewhere to eat. Left to
    # the model alone, a bare word that happens to be a business name
    # becomes a type, as when "subway" came back as a restaurant (the sandwich
    # chain), which filtered out a listing about the Subway Map artwork
    # embedded in a SoHo sidewalk even though it was indexed and matched
    # the word exactly. Dropping the type leaves the text match to do
    # the work, which is what a one-word search means.
    if filters["place_type"] and not filters["dish"]:
        type_words = TYPE_KEYWORDS.get(filters["place_type"], [])
        lowered = (text or "").lower()

        if not any(re.search(rf"\b{re.escape(w)}\b", lowered)
                   for w in type_words):
            filters["place_type"] = None

    # Claude hands back the sentence it was given as "text", having
    # already lifted the type, the price, and the vibes out of it. Left
    # alone that sentence becomes an AND of every word in it, so the
    # better the parse, the fewer the results. Same reduction the keyword
    # path does, so both paths mean the same thing by "text".
    residue = _residual_text(filters["text"], filters)
    captured = bool(
        filters["place_type"] or filters["price_max"] is not None
        or filters["vibes"] or filters["dish"]
    )
    filters["text"] = residue if (residue or captured) else filters["text"]

    return filters


# ========================================================================
#   Distance
# ========================================================================

def haversine_miles(lat1, lng1, lat2, lng2):
    """
    Computes great circle distance between two points in miles

    Args:
        lat1 (float): Latitude of the first point
        lng1 (float): Longitude of the first point
        lat2 (float): Latitude of the second point
        lng2 (float): Longitude of the second point

    Returns:
        float: Distance in miles, or None when any coordinate is missing
    """
    if None in (lat1, lng1, lat2, lng2):
        return None

    radius = 3958.8
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)

    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(d_lng / 2) ** 2)

    return radius * 2 * math.asin(math.sqrt(a))


# ========================================================================
#   The search itself
# ========================================================================

def split_ref_pairs(raw):
    """
    Splits a GROUP_CONCAT of slug-and-name pairs into dicts

    The badge chips need both halves of each list and tag: the name to
    show and the slug to filter by. Concatenating them as one paired
    column (slug, unit separator, name, rows joined on the record
    separator) keeps the two in lockstep, where two parallel
    GROUP_CONCAT columns could disagree on row order.

    Args:
        raw (str): The concatenated column value, or None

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


def matches_source(row, source_kinds):
    """
    Says whether a place was saved from any of the given platforms

    Reads every link in the note rather than the stored media_kind
    column, since that column only remembers the FIRST link. A note
    carrying a website link and then an Instagram reel still counts as
    saved from Instagram.

    Args:
        row (dict): A place row carrying a note
        source_kinds (set): Lowercase kinds, e.g. {"instagram", "youtube"}

    Returns:
        bool: True when any of the note's links match
    """
    from services.importers import all_media_from_note

    found = {src["kind"] for src in all_media_from_note(row.get("note"))}
    return bool(found & source_kinds)


def search_places(conn, filters=None, list_slugs=None, has_media=False,
                  media_kind=None, unvisited_only=False, min_lists=1,
                  origin=None, tag_slugs=None, source_kinds=None, limit=200,
                  sort_by=None, box=None, states=None, exclude_states=None,
                  cities=None):
    """
    Runs a filtered search over saved places

    Args:
        conn (sqlite3.Connection): Open database connection
        filters (dict): Output of parse_query, or None for no text filtering
        list_slugs (list): Restrict to these lists, or None for all lists
        has_media (bool): Only places whose note carried a reel or video link
        media_kind (str): Restrict to one platform such as youtube
        unvisited_only (bool): Only places with no visit recorded
        min_lists (int): Only places appearing on at least this many lists
        origin (tuple): (lat, lng) to measure distance from, or None
        tag_slugs (list): Require every one of these tags, or None for any
        source_kinds (list): Only places saved from any of these platforms
            (e.g., instagram, youtube), or None for no source filter
        limit (int): Maximum rows to return
        sort_by (str): "rating" (highest first, unrated last), "price"
            (cheapest first, unpriced last), or None/"relevance" for the
            existing distance/vibe/name ordering below. An explicit ask
            (e.g. "sort by rating") wins over that default, but distance
            still wins over an explicit sort_by, since "near me" is itself
            a request to sort a particular way
        box (tuple): (south, west, north, east) to confine results to, or
            None for anywhere. See services/geo.py. The Chat screen's
            Location filter is the only caller so far
        states (list): Only places whose address names one of these state
            codes, e.g. ("NY",). A place with no address still passes:
            see geo.address_allowed for why that is the right side to
            err on
        exclude_states (list): The mirror image, which drops places whose address
            names one of these ("Outside NY")
        cities (list): Only places whose address names one of these
            cities. Manhattan is the only caller: a box cannot separate
            it from Brooklyn, and neither can a state (see services/geo.py)

    Returns:
        list: Result dicts ready to render, each carrying its own provenance
    """
    filters = filters or {}
    clauses = []
    params = []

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

    # Text matching runs against the FTS index, plus the dish index when
    # the query named a specific food
    text = (filters.get("text") or "").strip()
    dish = (filters.get("dish") or "").strip()

    needle = (dish or text).strip()
    terms = [t for t in re.split(r"\W+", needle) if len(t) > 1]

    if terms:
        # Every term has to appear somewhere, so "bone marrow" does not
        # match a place that only mentions bone. FTS5 treats punctuation
        # as syntax, so each term is quoted before it goes into the match.
        fts_expr = " AND ".join(f'"{t}"' for t in terms)

        per_term = []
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

    # Enrichment filters are deliberately soft. A place with no enrichment
    # row yet passes through rather than being excluded, since "we have not
    # looked yet" is not the same as "this does not match". Results carry an
    # unverified flag so the difference stays visible on screen.
    # Google's own label decides when it has one, and the LLM enrichment
    # only gets a say about a place Google never typed. Both used to be
    # OR'd against a NULL check, which let every unclassified place
    # through and let a bad enrichment answer stand over a good Google
    # one. Between them, "museum" returned more libraries than museums.
    place_type = filters.get("place_type")

    if place_type:
        needles = GOOGLE_TYPE_LABELS.get(place_type, [place_type])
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

    # Where to look. The box is the coarse half of the filter, with the
    # address rules below doing the precise work. See services/geo.py.
    #
    # A place with no coordinates passes the box rather than failing it,
    # and is then judged on its address like everything else. Failing it
    # here would put roughly a tenth of the library out of reach of Chat
    # under every location setting at once, including the default, which
    # is a steep price for a coordinate nobody has filled in, since the
    # address usually says where it is perfectly well.
    if box:
        south, west, north, east = box
        clauses.append(
            "(p.lat IS NULL OR p.lng IS NULL"
            " OR (p.lat BETWEEN ? AND ? AND p.lng BETWEEN ? AND ?))"
        )
        params.extend([south, north, west, east])

    # The precise half of the Location filter. A box around a state also
    # covers its neighbours (see services/geo.py), so the state written
    # in the address is what actually decides. Matched three ways because
    # a state code can be followed by a ZIP, a comma, or the end of the
    # string.
    def _state_patterns(code):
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
        # The IS NULL arm is load-bearing, not defensive: in SQL, NOT of
        # a NULL is NULL rather than true, so without it every place
        # with no address on file would be quietly dropped from this
        # side of the filter while passing the one above. The same
        # place included by "All of NY" and excluded by "Outside NY".
        # geo.address_allowed() takes the same view: an address that
        # names no state breaks no rule.
        clauses.append(
            "(p.address IS NULL OR p.address = '' OR NOT ("
            + " OR ".join(matches) + "))"
        )

    if filters.get("price_max") is not None:
        clauses.append("(e.price_amount IS NULL OR e.price_amount <= ?)")
        params.append(filters["price_max"])

    # Google's own $ tier, a different axis from price_amount above (a
    # real dollar figure the LLM enrichment fills in). Same soft-filter
    # rule: a place Google never priced still shows, flagged unverified,
    # rather than being excluded for a fact nobody has established. The
    # slider only engages this at all once one of its three controls has
    # actually moved (min, max, or the free toggle).
    price_level_min = filters.get("price_level_min")
    price_level_max = filters.get("price_level_max")
    include_free = filters.get("include_free")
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

    # Vibe words deliberately do NOT filter. "Creative" is a judgment call,
    # and excluding a weird little museum because nobody tagged it creative
    # is worse than ranking it a little lower. Vibes are scored below.

    if list_slugs:
        placeholders = ",".join("?" for _ in list_slugs)
        clauses.append(
            "p.id IN (SELECT pl.place_id FROM place_lists pl"
            f"          JOIN lists l ON l.id = pl.list_id WHERE l.slug IN ({placeholders}))"
        )
        params.extend(list_slugs)

    # Tags are an AND, since picking free and kid friendly means both
    for slug in (tag_slugs or []):
        clauses.append(
            "p.id IN (SELECT pt.place_id FROM place_tags pt"
            " JOIN tags t ON t.id = pt.tag_id WHERE t.slug = ?)"
        )
        params.append(slug)

    # A place you dropped on the map stays dropped everywhere
    clauses.append("p.excluded = 0")

    # A place stays visible if any list it sits on is still included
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

    if clauses:
        sql += " WHERE " + " AND ".join(clauses)

    sql += " ORDER BY p.name COLLATE NOCASE LIMIT ?"
    params.append(limit)

    rows = [dict(row) for row in conn.execute(sql, params).fetchall()]

    # min_lists is applied here rather than in SQL, since the count is a
    # correlated subquery and HAVING would need a GROUP BY we do not want
    if min_lists > 1:
        rows = [r for r in rows if (r.get("list_count") or 0) >= min_lists]

    # Source is also applied in Python, since it reads every link in the
    # note rather than the single stored media_kind column. See
    # matches_source() for why the column alone would miss real sources
    if source_kinds:
        wanted = {k.lower() for k in source_kinds}
        rows = [r for r in rows if matches_source(r, wanted)]

    enrichment_filtered = bool(
        filters.get("place_type") or filters.get("price_max") is not None
        or price_level_active
    )
    wanted_vibes = [v.lower() for v in (filters.get("vibes") or [])]

    for row in rows:
        row["lists"] = [n for n in (row.get("list_names") or "").split(" | ") if n]
        row["tags"] = [t for t in (row.get("tag_names") or "").split(",") if t]
        row["list_refs"] = split_ref_pairs(row.get("list_pairs"))
        row["tag_refs"] = split_ref_pairs(row.get("tag_pairs"))
        row["distance_miles"] = None

        # A result is unverified when the thing you filtered on is exactly
        # the thing we have not established for it yet. Asking for a price
        # cap makes a place with no known price unverified, even when its
        # type is known.
        missing_type = (filters.get("place_type")
                        and row.get("primary_type") is None)
        missing_price = (filters.get("price_max") is not None
                         and row.get("price_amount") is None)
        missing_price_level = price_level_active and row.get("price_level") is None
        row["unverified"] = bool(missing_type or missing_price or missing_price_level)
        row["missing_type"] = bool(missing_type)
        row["missing_price"] = bool(missing_price)
        row["missing_price_level"] = bool(missing_price_level)

        # Score how many of the requested vibes this place actually carries
        have = (row.get("vibe_tags") or "").lower()
        row["vibe_hits"] = [v for v in wanted_vibes if v in have]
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
        # Highest rating first; a place Google never rated sorts last
        # rather than tying with a genuine 0, which would misread as the
        # worst-rated result instead of an unknown one
        rows.sort(key=lambda r: (r["rating"] is None, -(r["rating"] or 0),
                                 r["name"].lower()))
    elif sort_by == "price":
        # Cheapest first; an unpriced place sorts last for the same reason
        # an unrated one does above
        rows.sort(key=lambda r: (r["price_amount"] is None,
                                 r["price_amount"] or 0, r["name"].lower()))
    elif wanted_vibes:
        # Best vibe match first, then confirmed before unverified
        rows.sort(key=lambda r: (-r["vibe_score"], r["unverified"],
                                 r["name"].lower()))
    elif enrichment_filtered:
        # Confirmed matches first, unverified guesses after them
        rows.sort(key=lambda r: (r["unverified"], r["name"].lower()))

    return rows


def build_provenance(row, filters):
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


def place_by_slug(conn, slug):
    """
    Loads one place for its own standalone listing page, enriched the same

    way a search result is.

    A direct slug lookup rather than routing through search_places(),
    since this is reached by a keyword URL, not a query, so there is no
    text or filters to apply, just one place to show.

    Args:
        conn (sqlite3.Connection): Open database connection
        slug (str): The place's keyword slug

    Returns:
        dict: The place, ready for _place_card.html, or None if no place
            holds this slug (or it has been removed)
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

    place = dict(row)
    place["lists"] = [n for n in (place.get("list_names") or "").split(" | ") if n]
    place["hidden_lists"] = [
        n for n in (place.get("hidden_list_names") or "").split(" | ") if n
    ]
    place["tags"] = [t for t in (place.get("tag_names") or "").split(",") if t]
    place["list_refs"] = split_ref_pairs(place.get("list_pairs"))
    place["tag_refs"] = split_ref_pairs(place.get("tag_pairs"))

    # Same trust rule the map view applies (mapview.filtered_places):
    # only a confirmed location earns a pin, so the listing page's own
    # little map can never point somewhere the lookup merely guessed
    place["trusted"] = (
        place["lat"] is not None
        and (place["review_status"] == "accepted"
             or (place["match_score"] or 0) >= 0.6)
    )
    place["distance_miles"] = None
    place["why"] = build_provenance(place, {})

    return place


# ========================================================================
#   Supporting lookups
# ========================================================================

def all_lists(conn):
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


def library_stats(conn):
    """
    Returns headline counts for the home screen

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Counts of places, lists, places with media, and unvisited places
    """
    def scalar(sql):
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
        "places": scalar(f"SELECT COUNT(*) FROM places p{included}"),
        "lists": scalar("SELECT COUNT(*) FROM lists WHERE archived = 0"),
        "with_media": scalar(
            f"SELECT COUNT(*) FROM places p{included} AND media_url IS NOT NULL"
        ),
        "unvisited": scalar(
            "SELECT COUNT(*) FROM places p "
            "WHERE NOT EXISTS (SELECT 1 FROM visits v WHERE v.place_id = p.id)"
        ),
        "enriched": scalar("SELECT COUNT(*) FROM enrichment"),
    }
