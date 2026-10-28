# ========================================================================
#   About This File
# ========================================================================

"""
The search box's keyword matching. Matches exact phrases and words
across a place's text, and builds the short preview of where a match
was found.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

LITERAL_FIELDS = ("name", "original_name", "address", "note", "description",
                  "review_summary", "generative_summary")

PREVIEW_FIELDS = ("note", "description", "review_summary", "generative_summary")



# ========================================================================
#   Keyword Search
# ========================================================================

def _search_corpus(conn: sqlite3.Connection) -> list:
    """
    Reads every place's searchable text, one list of fields per place

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: (place id, list of text fields) pairs, empty fields dropped
    """

    columns = ", ".join(f"p.{field}" for field in LITERAL_FIELDS)
    rows    = conn.execute(
        f"""
        SELECT p.id, {columns},
               (SELECT f.google_text FROM places_fts f WHERE f.rowid = p.id)
                   AS google_text,
               (SELECT e.summary FROM enrichment e WHERE e.place_id = p.id)
                   AS enrichment_summary,
               (SELECT GROUP_CONCAT(d.dish, char(10))
                  FROM dishes d WHERE d.place_id = p.id) AS dish_text
          FROM places p
        """
    ).fetchall()

    extra = ("google_text", "enrichment_summary", "dish_text")

    return [
        (row["id"], [row[field] for field in LITERAL_FIELDS + extra if row[field]])
        for row in rows
    ]


def literal_matcher(
    query:      str,
    match_case: bool = False,
    whole_word: bool = False,
    regex:      bool = False,
) -> re.Pattern:
    """
    Compiles the pattern behind the search box's Aa, ab, and .* switches

    Args:
        query (str): The raw search box text
        match_case (bool): Match the case exactly
        whole_word (bool): Only match at word boundaries
        regex (bool): Read the query as a regular expression

    Returns:
        re.Pattern: The compiled pattern

    Raises:
        re.error: When regex is on and the query does not compile
    """

    pattern = query if regex else re.escape(query)

    if whole_word:
        pattern = r"\b(?:" + pattern + r")\b"

    return re.compile(pattern, 0 if match_case else re.IGNORECASE)


def literal_match_ids(
    conn:       sqlite3.Connection,
    query:      str,
    match_case: bool = False,
    whole_word: bool = False,
    regex:      bool = False,
) -> list | None:
    """
    Finds places whose text matches the query under the Aa, ab, or .* switch

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The raw search box text
        match_case (bool): Match the case exactly
        whole_word (bool): Only match at word boundaries
        regex (bool): Read the query as a regular expression

    Returns:
        list | None: Matching place ids, or None when the pattern is invalid, which the caller shows as an error rather than as no results
    """

    try:
        rx = literal_matcher(query, match_case, whole_word, regex)
    except re.error:
        return None

    return [
        place_id for place_id, fields in _search_corpus(conn)
        if any(rx.search(text) for text in fields)
    ]


def keyword_terms(query: str) -> list:
    """
    Splits the search box into the keywords a plain search looks for

    Args:
        query (str): The raw search box text

    Returns:
        list: Distinct keywords, longest first so a longer term wins over a word inside it when the highlighter walks them in order
    """

    seen  = set()
    terms = []

    for word in (query or "").split():
        if word.lower() in seen:
            continue

        seen.add(word.lower())
        terms.append(word)

    return sorted(terms, key=len, reverse=True)


def keyword_match_ids(conn: sqlite3.Connection, query: str) -> list:
    """
    Finds places containing every keyword in the query, anywhere in their text

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The raw search box text

    Returns:
        list: Matching place ids
    """

    terms = keyword_terms(query)

    if not terms:
        return []

    matches = []

    for place_id, fields in _search_corpus(conn):
        lowered = [text.lower() for text in fields]

        if all(any(_find_term_hit(term, text) != -1 for text in lowered)
               for term in terms):
            matches.append(place_id)

    return matches


def _find_term_hit(term: str, lowered_text: str) -> int:
    """
    Finds where a search term hits in already-lowercased text

    Args:
        term (str): One search term, from keyword_terms()
        lowered_text (str): Already-lowercased text to search

    Returns:
        int: The index to center an excerpt on, or -1 when no match
    """

    term = term.lower()
    hit  = lowered_text.find(term)
    if hit != -1:
        return hit

    if "-" in term:
        pieces = [p for p in term.split("-") if p]
        if pieces and all(p in lowered_text for p in pieces):
            return lowered_text.find(pieces[0])

    return -1


def match_preview(
    place:   dict,
    terms:   list,
    width:   int               = 260,
    matcher: re.Pattern | None = None,
) -> str:
    """
    Builds an excerpt of a place's text around the first search term that hits

    Args:
        place (dict): A place row
        terms (list): Search terms, from keyword_terms()
        width (int): Roughly how many characters of context to keep
        matcher (re.Pattern | None): The compiled pattern a literal or regex search ran under, which takes precedence over terms. Without it a regex search would find no excerpt at all, since "^The" appears nowhere in anybody's note as those four characters

    Returns:
        str: The excerpt, elided at each end where it was cut, or an empty string when no field contains any of the terms
    """

    if not terms and not matcher:
        return ""

    for field in PREVIEW_FIELDS:
        text = (place.get(field) or "").strip()

        if not text:
            continue

        hit = -1

        if matcher:
            found = matcher.search(text)
            hit   = found.start() if found else -1
        else:
            lowered = text.lower()

            for term in terms:
                hit = _find_term_hit(term, lowered)
                if hit != -1:
                    break

        if hit == -1:
            continue

        start = max(0, hit - width // 2)
        end   = min(len(text), start + width)

        if start:
            space = text.find(" ", start)
            start = space + 1 if 0 <= space < hit else start

        if end < len(text):
            space = text.rfind(" ", hit, end)
            end   = space if space > hit else end

        excerpt = text[start:end].strip()

        return ("\u2026" if start else "") + excerpt + ("\u2026" if end < len(text) else "")

    return _google_fact_preview(place, terms, matcher)


def _google_fact_preview(place: dict, terms: list, matcher: re.Pattern) -> str:
    """
    Names the short Google-sourced fact a search matched, when none of PREVIEW_FIELDS' prose contains the term

    Args:
        place (dict): A place row carrying the Google detail columns
        terms (list): Search terms, from keyword_terms()
        matcher (re.Pattern): A literal or regex search's own pattern, same as match_preview()'s own parameter

    Returns:
        str: The matching fact as-is, or an empty string when nothing here matches either (the search matched on the name alone, say)
    """

    from services.google_details import display_fields

    fields = display_fields(place)

    candidates = [fields.get("type_label"), fields.get("status_label"),
                  fields.get("website_label"), fields.get("phone"),
                  fields.get("payment")]
    candidates.extend(f"{h['day']} {h['time']}" for h in fields.get("hours") or [])
    candidates.extend(
        a["label"] for a in fields.get("amenities") or [] if a["state"] == "yes"
    )
    candidates.extend(fields.get("parking") or [])

    for text in candidates:
        if not text:
            continue

        if matcher:
            if matcher.search(text):
                return text
        elif any(_find_term_hit(term, text.lower()) != -1 for term in terms):
            return text

    return ""