"""
Turns a place's name into a stable, keyword-based URL, instead of a bare
numeric id or a search query string.

A slug is assigned once and kept. Two places sharing a name (two branches
of the same chain, say) get a numeric suffix on the second one rather than
colliding, so every place ends up with exactly one permanent, readable
path.
"""

import difflib
import re


def base_slug(name):
    """
    Reduces a name to the URL-safe form a slug starts from

    An apostrophe is dropped rather than turned into a hyphen, so "Liz's
    Book Bar" reads as lizs-book-bar rather than the uglier liz-s-book-bar.

    Args:
        name (str): A place name

    Returns:
        str: Lowercase and hyphenated, with no leading or trailing hyphen
    """
    text = (name or "").strip().lower()
    text = text.replace("'", "").replace("’", "")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "place"


def unique_slug(conn, name, place_id=None):
    """
    Builds a slug for a place, guaranteed not to collide with another one

    The plain slug wins unless another place already has it, in which case
    a numeric suffix is added until one is free. place_id excludes the
    place's own current row from that check, so re-deriving a slug for a
    place that already holds it does not treat itself as a collision.

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The place name to slugify
        place_id (int): The place this slug is for, or None for a new row

    Returns:
        str: A slug no other place currently holds
    """
    stem = base_slug(name)
    candidate = stem
    suffix = 1

    while True:
        owner = conn.execute(
            "SELECT id FROM places WHERE slug = ? AND id != ?",
            (candidate, place_id or -1),
        ).fetchone()

        if not owner:
            return candidate

        suffix += 1
        candidate = f"{stem}-{suffix}"


def ensure_slug(conn, place_id, name):
    """
    Assigns a slug to one place immediately

    The place gets a keyword URL from the moment it exists rather than
    waiting for the next backfill pass.

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        name (str): The place's current name

    Returns:
        str: The slug that was assigned
    """
    slug = unique_slug(conn, name, place_id)
    conn.execute("UPDATE places SET slug = ? WHERE id = ?", (slug, place_id))
    return slug


def backfill_slugs(conn):
    """
    Assigns a slug to every place that does not have one yet

    Idempotent and cheap, so it runs on every app boot rather than needing
    a one-off migration script. A place renamed later keeps whatever slug
    it already has. This only fills a gap and never re-derives one that
    is already set, so a bookmarked or shared link never breaks under you.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many places were assigned a slug
    """
    rows = conn.execute(
        "SELECT id, name FROM places WHERE slug IS NULL ORDER BY id"
    ).fetchall()

    for row in rows:
        ensure_slug(conn, row["id"], row["name"])

    if rows:
        conn.commit()

    return len(rows)


# ========================================================================
#   Did you mean
# ========================================================================

# How alike a stale slug and a real one must be before the 404 page offers
# it. Measured against the library's own slugs: typos and a dropped or
# added word clear it, and unrelated words rarely do
SUGGEST_CUTOFF = 0.72

# How far the best match must lead the runner-up. A stale slug like
# street-library fits a dozen numbered libraries about equally, and picking
# one of them would be a guess dressed up as help, so a near tie offers
# nothing
SUGGEST_MARGIN = 0.03


def _slug_tokens(slug):
    """
    Splits a slug into its words, without the numeric suffix

    The suffix is what keeps two places with the same name apart, so it says
    nothing about which name was meant.

    Args:
        slug (str): A place slug

    Returns:
        set: The hyphen-separated words, without purely numeric ones
    """
    return {t for t in (slug or "").split("-") if t and not t.isdigit()}


def slug_similarity(stale, candidate):
    """
    Scores how alike two slugs are, from 0 (nothing in common) to 1 (same)

    Takes the better of two views. Character similarity catches a typo or
    a dropped letter. Shared words catch a place whose name gained or lost
    a word since the link was made, which changes most of the characters
    while leaving the name recognisable.

    Args:
        stale (str): The slug from the URL that matched nothing
        candidate (str): A real place's slug

    Returns:
        float: The similarity score
    """
    by_characters = difflib.SequenceMatcher(None, stale, candidate).ratio()
    a, b = _slug_tokens(stale), _slug_tokens(candidate)
    by_words = len(a & b) / len(a | b) if a and b else 0.0
    return max(by_characters, by_words)


def suggest_place(conn, stale_slug, cutoff=SUGGEST_CUTOFF, margin=SUGGEST_MARGIN):
    """
    Finds the saved place a stale or mistyped listing slug most likely meant

    Only places a listing page would show are considered (not removed
    ones), so a suggestion never points at another 404. The closest one
    wins when it clears the cutoff and clearly leads the runner-up, and
    nothing is offered otherwise, since a wrong guess is worse than none.

    Args:
        conn (sqlite3.Connection): Open database connection
        stale_slug (str): The slug from the URL that matched nothing
        cutoff (float): The lowest similarity worth offering
        margin (float): How far the best match must lead the next one

    Returns:
        dict: {"slug": ..., "name": ...} for the best match, or None
    """
    stale = base_slug(stale_slug) if stale_slug else ""
    if not stale or stale == "place":
        return None

    scored = []
    rows = conn.execute(
        "SELECT slug, name FROM places "
        "WHERE excluded = 0 AND slug IS NOT NULL AND slug != ''"
    ).fetchall()
    for row in rows:
        if row["slug"] == stale:
            continue
        score = slug_similarity(stale, row["slug"])
        if score >= cutoff:
            scored.append((score, row["slug"], row["name"]))

    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < margin:
        return None
    return {"slug": scored[0][1], "name": scored[0][2]}
