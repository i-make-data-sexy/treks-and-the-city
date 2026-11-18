# ========================================================================
#   About This File
# ========================================================================

"""
A character-level "did you mean" for the search box, for a name that is
close to what was typed but not close enough for keyword matching to
catch. Shares the house difflib pattern services/slugs.py already uses
for a mistyped listing slug, scored against each place's name instead.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import difflib
import re
import sqlite3



# ========================================================================
#   Global Variables
# ========================================================================

SUGGEST_CUTOFF = 0.72

SUGGEST_MARGIN = 0.03



# ========================================================================
#   Did You Mean
# ========================================================================

def _normalized(text: str) -> str:
    """
    Lowercases and collapses whitespace, for a character-level score

    Args:
        text (str): A place name or a search box query

    Returns:
        str: The normalized text
    """

    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _name_tokens(text: str) -> set:
    """
    Splits a name or query into its words, for a word-overlap score

    Args:
        text (str): A place name or a search box query

    Returns:
        set: The lowercase words, with punctuation stripped
    """

    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def name_similarity(query: str, name: str) -> float:
    """
    Scores how alike a search box query and a place name are, from 0 to 1

    Args:
        query (str): The search box text
        name (str): A place's name

    Returns:
        float: The similarity score
    """

    normalized_query = _normalized(query)
    by_characters    = difflib.SequenceMatcher(
        None, normalized_query, _normalized(name)
    ).ratio()

    # Also compare against the name's leading words
    query_words = query.split()
    name_words  = re.findall(r"\S+", name or "")

    if len(query_words) < len(name_words):
        leading       = " ".join(name_words[:len(query_words)])
        by_characters = max(
            by_characters,
            difflib.SequenceMatcher(None, normalized_query, _normalized(leading)).ratio(),
        )

    a, b     = _name_tokens(query), _name_tokens(name)
    by_words = len(a & b) / len(a | b) if a and b else 0.0
    return max(by_characters, by_words)


def suggest_query(
    conn:        sqlite3.Connection,
    query:       str,
    matched_ids: list,
    cutoff:      float = SUGGEST_CUTOFF,
    margin:      float = SUGGEST_MARGIN,
) -> dict | None:
    """
    Finds the place name a misspelled search box query most likely meant

    Args:
        conn (sqlite3.Connection): Open database connection
        query (str): The search box text
        matched_ids (list): Place ids the search already found, so a place already showing is never suggested again
        cutoff (float): The lowest similarity worth offering
        margin (float): How far the best match must lead the runner-up

    Returns:
        dict | None: {"name": ...} for the best match, or None
    """

    normalized_query = _normalized(query)
    if not normalized_query:
        return None

    already = set(matched_ids or [])
    best    = {}

    # Never suggests a place the results page would hide
    rows = conn.execute(
        "SELECT id, name, original_name FROM places p WHERE p.excluded = 0"
        " AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "              WHERE pl.place_id = p.id AND l.archived = 0)"
    ).fetchall()

    for row in rows:
        if row["id"] in already:
            continue

        for candidate in (row["name"], row["original_name"]):
            if not candidate or _normalized(candidate) == normalized_query:
                continue

            score = name_similarity(query, candidate)
            if score < cutoff:
                continue

            if row["id"] not in best or score > best[row["id"]][0]:
                best[row["id"]] = (score, candidate)

    if not best:
        return None

    ranked = sorted(best.values(), key=lambda item: item[0], reverse=True)
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < margin:
        return None

    return {"name": ranked[0][1]}