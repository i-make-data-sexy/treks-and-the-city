# ========================================================================
#   About This File
# ========================================================================

"""
The tag vocabulary and everything that reads or writes it.

Tags are flat in the database. The groups in taxonomy.json exist only so
the tagging screen can present 34 tags as seven short shelves rather than
one undifferentiated wall. Implications let a child tag pull in its parent,
so picking "near water" also records "view" and the broad filter keeps
working without you having to remember to tick both.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re
import sqlite3
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

NEEDS_TAG_REVIEW_CLAUSE = (
    "NOT EXISTS (SELECT 1 FROM place_tags pt"
    "             WHERE pt.place_id = p.id AND pt.source != 'google')"
)

NEEDS_TAG_REVIEW_SCOPE = (
    NEEDS_TAG_REVIEW_CLAUSE + " AND p.excluded = 0"
    " AND EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
    "              WHERE pl.place_id = p.id AND l.archived = 0)"
)



# ========================================================================
#   Slugs
# ========================================================================

def slugify(name: str) -> str:
    """
    Converts a tag name into a stable slug

    Args:
        name (str): Human readable tag name

    Returns:
        str: Lowercase hyphenated slug
    """

    return re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")



# ========================================================================
#   Seeding
# ========================================================================

def taxonomy_path(conn: sqlite3.Connection) -> Path:
    """
    Works out where the live taxonomy lives, beside the database

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        Path: Location of the live taxonomy file
    """

    row     = conn.execute("PRAGMA database_list").fetchone()
    db_path = Path(row[2]) if row and row[2] else Path("data/places.db")
    return db_path.parent / "taxonomy.json"


def ensure_taxonomy_file(conn: sqlite3.Connection, seed_path: Path) -> Path:
    """
    Returns the live taxonomy path, seeding it from the tracked file on first boot

    Args:
        conn (sqlite3.Connection): Open database connection
        seed_path (Path): The tracked seed file, data/taxonomy.json

    Returns:
        Path: The live taxonomy file, beside the database
    """

    live = taxonomy_path(conn)

    if not live.exists() and seed_path.exists():
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_text(seed_path.read_text(encoding="utf-8"), encoding="utf-8")

    return live


def load_taxonomy(path: Path) -> list:
    """
    Reads the tag vocabulary from its JSON file

    Args:
        path (Path): Path to taxonomy.json

    Returns:
        list: Group dicts, each holding its tags
    """

    with open(path, encoding="utf-8") as handle:
        return json.load(handle).get("groups", [])


def seed_tags(conn: sqlite3.Connection, taxonomy_path: Path, prune: bool = False) -> dict:
    """
    Writes the vocabulary into the tags table, leaving assignments intact

    Args:
        conn (sqlite3.Connection): Open database connection
        taxonomy_path (Path): Path to taxonomy.json
        prune (bool): Delete tags no longer in the file, and their assignments

    Returns:
        dict: Counts of tags written and pruned
    """

    groups = load_taxonomy(taxonomy_path)
    seen   = []
    order  = 0

    for group in groups:
        for tag in group.get("tags", []):
            slug = tag.get("slug") or slugify(tag["name"])
            seen.append(slug)
            implies = ",".join(slugify(i) for i in tag.get("implies", []))

            conn.execute(
                """
                INSERT INTO tags (slug, name, tag_group, group_slug, color,
                                  implies, sort_order)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    name       = excluded.name,
                    tag_group  = excluded.tag_group,
                    group_slug = excluded.group_slug,
                    color      = excluded.color,
                    implies    = excluded.implies,
                    sort_order = excluded.sort_order
                """,
                (slug, tag["name"], group["name"], group["slug"],
                 group.get("color", "blue"), implies or None, order),
            )
            order += 1

    pruned = 0
    if prune and seen:
        placeholders = ",".join("?" for _ in seen)
        cursor       = conn.execute(
            f"DELETE FROM tags WHERE slug NOT IN ({placeholders})", seen
        )
        pruned = cursor.rowcount

    conn.commit()
    return {"written": len(seen), "pruned": pruned}


def add_tag(
    conn:          sqlite3.Connection,
    name:          str,
    group_slug:    str,
    taxonomy_path: Path,
    implies:       list | None = None,
) -> dict:
    """
    Adds a tag from the app, and writes it back into taxonomy.json

    Args:
        conn (sqlite3.Connection): Open database connection
        name (str): The tag name as you would write it
        group_slug (str): Which shelf it belongs on
        taxonomy_path (Path): Path to taxonomy.json
        implies (list | None): Slugs to apply alongside it, or None

    Returns:
        dict: The created tag, or an error key explaining why not
    """

    name = (name or "").strip().lower()

    if not name:
        return {"error": "A tag needs a name"}

    slug = slugify(name)

    if not slug:
        return {"error": "That name has no letters or numbers in it"}

    existing = conn.execute(
        "SELECT name FROM tags WHERE slug = ?", (slug,)
    ).fetchone()

    if existing:
        return {"error": f"You already have a tag called {existing['name']!r}"}

    with open(taxonomy_path, encoding="utf-8") as handle:
        data = json.load(handle)

    group = next((g for g in data.get("groups", [])
                  if g.get("slug") == group_slug), None)

    if not group:
        return {"error": "That group does not exist"}

    entry = {"name": name}
    if implies:
        entry["implies"] = list(implies)

    group.setdefault("tags", []).append(entry)

    with open(taxonomy_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    # Reseed so the new tag works immediately
    seed_tags(conn, taxonomy_path)

    return {"slug": slug, "name": name, "group": group["name"]}


def rename_tag(conn: sqlite3.Connection, old_slug: str, new_name: str, taxonomy_path: Path) -> dict:
    """
    Renames a tag without disturbing anything already tagged with it

    Args:
        conn (sqlite3.Connection): Open database connection
        old_slug (str): Slug of the tag to rename
        new_name (str): The new name
        taxonomy_path (Path): Path to taxonomy.json

    Returns:
        dict: The new slug and how many places kept it, or an error
    """

    row = conn.execute(
        "SELECT id, name FROM tags WHERE slug = ?", (old_slug,)
    ).fetchone()

    if not row:
        return {"error": f"No tag called {old_slug!r}"}

    new_name = (new_name or "").strip().lower()
    new_slug = slugify(new_name)

    if not new_slug:
        return {"error": "The new name has no letters or numbers in it"}

    clash = conn.execute(
        "SELECT id FROM tags WHERE slug = ? AND id != ?", (new_slug, row["id"])
    ).fetchone()

    if clash:
        return {"error": f"A tag called {new_name!r} already exists"}

    kept = conn.execute(
        "SELECT COUNT(*) FROM place_tags WHERE tag_id = ?", (row["id"],)
    ).fetchone()[0]

    with open(taxonomy_path, encoding="utf-8") as handle:
        data = json.load(handle)

    for group in data.get("groups", []):
        for tag in group.get("tags", []):
            if slugify(tag["name"]) == old_slug:
                tag["name"] = new_name

            # Carry implies references over to the new slug
            if tag.get("implies"):
                tag["implies"] = [new_slug if slugify(i) == old_slug else i
                                  for i in tag["implies"]]

    with open(taxonomy_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    conn.execute(
        "UPDATE tags SET slug = ?, name = ? WHERE id = ?",
        (new_slug, new_name, row["id"]),
    )
    conn.execute(
        "UPDATE tags SET implies = REPLACE(implies, ?, ?) WHERE implies LIKE ?",
        (old_slug, new_slug, f"%{old_slug}%"),
    )
    conn.commit()

    return {"was": row["name"], "now": new_name, "slug": new_slug, "kept": kept}


def delete_tag(conn: sqlite3.Connection, slug: str, taxonomy_path: Path) -> dict:
    """
    Removes a tag from the vocabulary and from every place carrying it

    Args:
        conn (sqlite3.Connection): Open database connection
        slug (str): Slug of the tag to remove
        taxonomy_path (Path): Path to taxonomy.json

    Returns:
        dict: How many assignments went with it, or an error
    """

    row = conn.execute("SELECT id, name FROM tags WHERE slug = ?", (slug,)).fetchone()

    if not row:
        return {"error": "No such tag"}

    used = conn.execute(
        "SELECT COUNT(*) FROM place_tags WHERE tag_id = ?", (row["id"],)
    ).fetchone()[0]

    with open(taxonomy_path, encoding="utf-8") as handle:
        data = json.load(handle)

    for group in data.get("groups", []):
        group["tags"] = [t for t in group.get("tags", [])
                         if slugify(t["name"]) != slug]

    with open(taxonomy_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    conn.execute("DELETE FROM tags WHERE id = ?", (row["id"],))
    conn.commit()

    return {"name": row["name"], "removed_from": used}



# ========================================================================
#   Reading
# ========================================================================

def all_tags(conn: sqlite3.Connection) -> list:
    """
    Returns every tag with a count of how many places carry it

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Tag rows with an added place_count field
    """

    rows = conn.execute(
        """
        SELECT t.*, COUNT(pt.place_id) AS place_count
          FROM tags t
          LEFT JOIN place_tags pt ON pt.tag_id = t.id
          LEFT JOIN places p ON p.id = pt.place_id
                            AND EXISTS (SELECT 1 FROM place_lists pl
                                          JOIN lists l ON l.id = pl.list_id
                                         WHERE pl.place_id = p.id
                                           AND l.archived = 0)
         WHERE pt.place_id IS NULL OR p.id IS NOT NULL
         GROUP BY t.id
         ORDER BY t.sort_order
        """
    ).fetchall()
    return [dict(row) for row in rows]


def grouped_tags(conn: sqlite3.Connection, place_id: int | None = None) -> list:
    """
    Returns the vocabulary arranged into its groups, ready to render

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int | None): Place to mark applied tags for, or None

    Returns:
        list: Group dicts, each with a tags list
    """

    applied = set()
    if place_id:
        applied = {
            row["tag_id"] for row in conn.execute(
                "SELECT tag_id FROM place_tags WHERE place_id = ?", (place_id,)
            )
        }

    groups = []
    for tag in all_tags(conn):
        tag["applied"] = tag["id"] in applied

        if not groups or groups[-1]["slug"] != tag["group_slug"]:
            groups.append({"name": tag["tag_group"], "slug": tag["group_slug"],
                           "color": tag["color"], "tags": []})
        groups[-1]["tags"].append(tag)

    return groups


def group_tag_list(conn: sqlite3.Connection, tag_dicts: list) -> list:
    """
    Arranges an arbitrary subset of tags into the same group and color shape grouped_tags() uses

    Args:
        conn (sqlite3.Connection): Open database connection
        tag_dicts (list): Dicts carrying at least a "slug", in any order. Extra keys (suggest.py's suggestion lists carry "reason") ride along untouched

    Returns:
        list: Group dicts (name, slug, color, tags), skipping any group with nothing in tag_dicts, in taxonomy order
    """

    by_slug = {t["slug"]: t for t in tag_dicts}
    if not by_slug:
        return []

    groups = []
    for group in grouped_tags(conn):
        matched = [
            {**tag, **by_slug[tag["slug"]]}
            for tag in group["tags"] if tag["slug"] in by_slug
        ]
        if matched:
            groups.append({**group, "tags": matched})

    return groups


def grouped_tags_marked(
    conn:        sqlite3.Connection,
    suggestions: list | None = None,
    place_id:    int | None  = None,
) -> list:
    """
    Returns the whole vocabulary in its groups, with the guessed tags flagged

    Args:
        conn (sqlite3.Connection): Open database connection
        suggestions (list | None): Suggestion dicts carrying "slug", and usually "reason" (see suggest.py), or None for no guesses
        place_id (int | None): Place whose existing tags to mark applied, or None when no place row exists yet

    Returns:
        list: Every group dict, each tag carrying "suggested", "reason", and "applied"
    """

    by_slug = {s["slug"]: s for s in (suggestions or [])}

    groups = []
    for group in grouped_tags(conn, place_id):
        marked = []
        for tag in group["tags"]:
            hit = by_slug.get(tag["slug"])
            marked.append({
                **tag,
                "suggested": hit is not None,
                "reason":    (hit or {}).get("reason", ""),
            })
        groups.append({**group, "tags": marked})

    return groups


def tags_for_place(conn: sqlite3.Connection, place_id: int) -> list:
    """
    Returns the tags currently on one place

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id

    Returns:
        list: Tag rows in vocabulary order
    """

    rows = conn.execute(
        """
        SELECT t.*, pt.source
          FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
         WHERE pt.place_id = ?
         ORDER BY t.sort_order
        """,
        (place_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def tag_slugs_for_place_ids(conn: sqlite3.Connection, place_ids: list) -> list:
    """
    Returns the slugs that sit on every one of the given places

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): The place row ids

    Returns:
        list: Distinct tag slugs, in vocabulary order
    """

    place_ids = list(dict.fromkeys(place_ids))
    if not place_ids:
        return []

    placeholders = ",".join("?" for _ in place_ids)
    rows         = conn.execute(
        f"""
        SELECT t.slug, t.sort_order
          FROM place_tags pt JOIN tags t ON t.id = pt.tag_id
         WHERE pt.place_id IN ({placeholders})
         GROUP BY t.id
        HAVING COUNT(DISTINCT pt.place_id) = ?
         ORDER BY t.sort_order
        """,
        place_ids + [len(place_ids)],
    ).fetchall()
    return [row["slug"] for row in rows]


def list_tag_state(conn: sqlite3.Connection, list_id: int) -> dict:
    """
    Reports what is actually tagged on a list, as opposed to suggested

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list row id

    Returns:
        dict: Places tagged, the tags in use, and whether any came in bulk
    """

    tagged = conn.execute(
        """
        SELECT COUNT(DISTINCT pl.place_id) AS n
          FROM place_lists pl
         WHERE pl.list_id = ?
           AND EXISTS (SELECT 1 FROM place_tags pt
                        WHERE pt.place_id = pl.place_id)
        """,
        (list_id,),
    ).fetchone()["n"]

    applied = [
        dict(row) for row in conn.execute(
            """
            SELECT t.name, t.slug, COUNT(*) AS n,
                   SUM(CASE WHEN pt.source = 'bulk' THEN 1 ELSE 0 END) AS bulk_n
              FROM place_tags pt
              JOIN tags t ON t.id = pt.tag_id
              JOIN place_lists pl ON pl.place_id = pt.place_id
             WHERE pl.list_id = ?
             GROUP BY t.id
             ORDER BY t.sort_order
            """,
            (list_id,),
        )
    ]

    return {
        "tagged":   tagged,
        "applied":  applied,
        "has_bulk": any(row["bulk_n"] for row in applied),
    }



# ========================================================================
#   Review Queue
# ========================================================================

def needs_tag_review_count(conn: sqlite3.Connection) -> int:
    """
    Counts places still waiting on a keyword-tag pass

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        int: How many in-scope, non-excluded places have no tag beyond what Google already confirmed on its own
    """

    return conn.execute(
        f"SELECT COUNT(*) FROM places p WHERE {NEEDS_TAG_REVIEW_SCOPE}"
    ).fetchone()[0]


def next_needing_tag(
    conn:       sqlite3.Connection,
    after_name: str | None = None,
    after_id:   int        = 0,
) -> dict | None:
    """
    Finds the next place still needing a keyword-tag pass, in the /tags/ dashboard's alphabetical order

    Args:
        conn (sqlite3.Connection): Open database connection
        after_name (str | None): Only return a place sorting after this name; None (the default) returns the very first one in the queue, the same place "Start tagging" jumps to
        after_id (int): The id to break a name tie against; ignored when after_name is None

    Returns:
        dict | None: {"id": int, "slug": str, "name": str}, or None when nothing is left in the queue
    """

    if after_name is None:
        row = conn.execute(
            f"""
            SELECT id, slug, name FROM places p
             WHERE {NEEDS_TAG_REVIEW_SCOPE}
             ORDER BY p.name COLLATE NOCASE, p.id
             LIMIT 1
            """
        ).fetchone()
    else:
        row = conn.execute(
            f"""
            SELECT id, slug, name FROM places p
             WHERE {NEEDS_TAG_REVIEW_SCOPE}
               AND (p.name COLLATE NOCASE > ?
                    OR (p.name COLLATE NOCASE = ? AND p.id > ?))
             ORDER BY p.name COLLATE NOCASE, p.id
             LIMIT 1
            """,
            (after_name, after_name, after_id),
        ).fetchone()

    return dict(row) if row else None


def tagging_progress(conn: sqlite3.Connection) -> dict:
    """
    Returns how far through the collection the tagging has got

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        dict: Total places, how many carry at least one reviewed tag, and the percent
    """

    in_scope = (
        "EXISTS (SELECT 1 FROM place_lists pl JOIN lists l ON l.id = pl.list_id"
        "         WHERE pl.place_id = p.id AND l.archived = 0)"
        " AND p.excluded = 0"
    )

    total = conn.execute(
        f"SELECT COUNT(*) FROM places p WHERE {in_scope}"
    ).fetchone()[0]

    tagged = conn.execute(
        f"SELECT COUNT(*) FROM places p WHERE {in_scope}"
        f"   AND NOT ({NEEDS_TAG_REVIEW_CLAUSE})"
    ).fetchone()[0]

    return {
        "total":    total,
        "tagged":   tagged,
        "untagged": total - tagged,
        "percent":  round(100 * tagged / total) if total else 0,
    }



# ========================================================================
#   Writing
# ========================================================================

def apply_tag(
    conn:     sqlite3.Connection,
    place_id: int,
    tag_slug: str,
    source:   str = "manual",
) -> list:
    """
    Adds a tag to a place, along with anything that tag implies

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tag_slug (str): Slug of the tag to apply
        source (str): manual, bulk, implied, or google, where google marks a tag Google itself confirmed (see suggest.apply_google_confirmed_tags), which needs_tag_review_count() below reads to tell "Google already answered this" apart from "a person has actually looked"

    Returns:
        list: Slugs actually added, including implied ones
    """

    tag = conn.execute(
        "SELECT id, implies FROM tags WHERE slug = ?", (tag_slug,)
    ).fetchone()

    if not tag:
        return []

    added = []
    conn.execute(
        "INSERT OR IGNORE INTO place_tags (place_id, tag_id, source) "
        "VALUES (?, ?, ?)",
        (place_id, tag["id"], source),
    )
    added.append(tag_slug)

    for implied in (tag["implies"] or "").split(","):
        implied = implied.strip()
        if not implied:
            continue

        parent = conn.execute(
            "SELECT id FROM tags WHERE slug = ?", (implied,)
        ).fetchone()

        if parent:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO place_tags (place_id, tag_id, source) "
                "VALUES (?, ?, 'implied')",
                (place_id, parent["id"]),
            )
            if cursor.rowcount:
                added.append(implied)

    conn.commit()
    return added


def remove_tag(conn: sqlite3.Connection, place_id: int, tag_slug: str) -> bool:
    """
    Removes a tag from a place

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tag_slug (str): Slug of the tag to remove

    Returns:
        bool: True when a row was removed
    """

    cursor = conn.execute(
        "DELETE FROM place_tags WHERE place_id = ? AND tag_id = "
        "(SELECT id FROM tags WHERE slug = ?)",
        (place_id, tag_slug),
    )
    conn.commit()
    return bool(cursor.rowcount)


def toggle_tag(conn: sqlite3.Connection, place_id: int, tag_slug: str) -> dict:
    """
    Turns a tag on if it is off, and off if it is on

    Args:
        conn (sqlite3.Connection): Open database connection
        place_id (int): The place row id
        tag_slug (str): Slug of the tag to toggle

    Returns:
        dict: The resulting state and any implied tags that came with it
    """

    has_it = conn.execute(
        "SELECT 1 FROM place_tags WHERE place_id = ? AND tag_id = "
        "(SELECT id FROM tags WHERE slug = ?)",
        (place_id, tag_slug),
    ).fetchone()

    if has_it:
        remove_tag(conn, place_id, tag_slug)
        return {"applied": False, "slug": tag_slug, "implied": []}

    added = apply_tag(conn, place_id, tag_slug)
    return {"applied": True, "slug": tag_slug,
            "implied": [s for s in added if s != tag_slug]}


def bulk_apply(conn: sqlite3.Connection, list_id: int, tag_slugs: list) -> dict:
    """
    Applies tags to every place on a list in one action

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list to apply across
        tag_slugs (list): Slugs of the tags to apply

    Returns:
        dict: How many places were touched and how many assignments landed
    """

    place_ids = [
        row["place_id"] for row in conn.execute(
            "SELECT place_id FROM place_lists WHERE list_id = ?", (list_id,)
        )
    ]

    before = conn.execute("SELECT COUNT(*) FROM place_tags").fetchone()[0]

    for place_id in place_ids:
        for slug in tag_slugs:
            apply_tag(conn, place_id, slug, source="bulk")

    after = conn.execute("SELECT COUNT(*) FROM place_tags").fetchone()[0]
    return {"places": len(place_ids), "added": after - before}


def undo_bulk(conn: sqlite3.Connection, list_id: int, tag_slugs: list) -> int:
    """
    Reverses a bulk apply, leaving hand-picked tags untouched

    Args:
        conn (sqlite3.Connection): Open database connection
        list_id (int): The list the bulk apply ran against
        tag_slugs (list): Slugs to pull back off

    Returns:
        int: How many assignments were removed
    """

    if not tag_slugs:
        return 0

    placeholders = ",".join("?" for _ in tag_slugs)
    cursor       = conn.execute(
        f"""
        DELETE FROM place_tags
         WHERE source = 'bulk'
           AND tag_id IN (SELECT id FROM tags WHERE slug IN ({placeholders}))
           AND place_id IN (SELECT place_id FROM place_lists WHERE list_id = ?)
        """,
        (*tag_slugs, list_id),
    )
    conn.commit()
    return cursor.rowcount


def bulk_apply_to_ids(conn: sqlite3.Connection, place_ids: list, tag_slugs: list) -> dict:
    """
    Applies tags across an arbitrary set of places in one action

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): The place row ids to tag, e.g. a lassoed selection
        tag_slugs (list): Slugs of the tags to apply

    Returns:
        dict: How many places were touched and how many assignments landed
    """

    before = conn.execute("SELECT COUNT(*) FROM place_tags").fetchone()[0]

    for place_id in place_ids:
        for slug in tag_slugs:
            apply_tag(conn, place_id, slug, source="bulk")

    after = conn.execute("SELECT COUNT(*) FROM place_tags").fetchone()[0]
    return {"places": len(place_ids), "added": after - before}


def bulk_remove_from_ids(conn: sqlite3.Connection, place_ids: list, tag_slugs: list) -> dict:
    """
    Removes tags across an arbitrary set of places in one action

    Args:
        conn (sqlite3.Connection): Open database connection
        place_ids (list): The place row ids to untag, e.g. a lassoed selection
        tag_slugs (list): Slugs of the tags to remove

    Returns:
        dict: How many places were touched and how many assignments were removed
    """

    removed = 0
    for place_id in place_ids:
        for slug in tag_slugs:
            if remove_tag(conn, place_id, slug):
                removed += 1

    return {"places": len(place_ids), "removed": removed}