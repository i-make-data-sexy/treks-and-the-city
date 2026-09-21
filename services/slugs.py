"""
Turns a place's name into a stable, keyword-based URL, instead of a bare
numeric id or a search query string.

A slug is assigned once and kept. Two places sharing a name (two branches
of the same chain, say) get a numeric suffix on the second one rather than
colliding, so every place ends up with exactly one permanent, readable
path.
"""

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
