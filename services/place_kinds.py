"""
Classifies places into the venue kinds the one-off bulk scripts key off
of (library, park, pool) so mark_library_restrooms.py,
mark_kid_friendly.py, mark_parks_free.py, and anything after them all
agree on what counts as a library, a park, or a pool instead of each
script drifting its own slightly different name-matching rules.

A place counts by Google's own primary_type_label wherever Google has
already typed it (Library, Park, State Park, City Park, Amusement Park,
Water Park, Swimming Pool). Where Google has not run a Place Details
call yet (primary_type_label is still NULL), a name match steps in,
but only for "library" and "pool", where a name match is reliable
enough on its own once the two known library exceptions are excluded
(NOT_ACTUALLY_FREE, reused from suggest.py). "park" needs its own
exception list (NOT_ACTUALLY_A_PARK below): the word collides with
gym-chain names like "Fitness Park" that plainly are not a park, and a
name containing "parking" never counts, since "park" is a literal
substring of it.
"""

from services.suggest import NOT_ACTUALLY_FREE

PARK_TYPES = ("Park", "State Park", "City Park", "Amusement Park", "Water Park")
POOL_TYPES = ("Swimming Pool",)

# A saved name that reads as a park but is not one, such as a gym chain rather than a
# playground or a green space. Checked casefold against the bare name,
# same as NOT_ACTUALLY_FREE.
NOT_ACTUALLY_A_PARK = ["fitness park"]


def _rows(conn, sql, params=()):
    """
    Runs a query and hands back plain dicts

    Args:
        conn (sqlite3.Connection): Open database connection
        sql (str): The SQL to run
        params (tuple): Values bound to the placeholders in sql

    Returns:
        list: One dict per result row
    """
    return [dict(row) for row in conn.execute(sql, params)]


def find_libraries(conn):
    """
    Finds every place that counts as a library

    Leaves out the two names NOT_ACTUALLY_FREE already tracks (a museum
    and a gift shop, both with "library" in their own name).

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows, each tagged kind="library"
    """
    rows = _rows(
        conn,
        "SELECT * FROM places"
        " WHERE primary_type_label = 'Library'"
        "    OR (primary_type_label IS NULL AND name LIKE '%library%' COLLATE NOCASE)",
    )
    excluded = {ex.casefold() for ex in NOT_ACTUALLY_FREE}
    for row in rows:
        row["kind"] = "library"
    return [row for row in rows if row["name"].casefold() not in excluded]


def find_parks(conn):
    """
    Finds every place Google types as a park

    Adds a name match for the ones Google has not typed yet, and leaves
    out NOT_ACTUALLY_A_PARK and anything that reads as "parking" rather
    than "park".

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows, each tagged kind="park"
    """
    placeholders = ",".join("?" for _ in PARK_TYPES)
    rows = _rows(
        conn,
        f"SELECT * FROM places WHERE primary_type_label IN ({placeholders})",
        PARK_TYPES,
    )
    rows += _rows(
        conn,
        "SELECT * FROM places"
        " WHERE primary_type_label IS NULL"
        "   AND name LIKE '%park%' COLLATE NOCASE"
        "   AND name NOT LIKE '%parking%' COLLATE NOCASE",
    )
    excluded = {ex.casefold() for ex in NOT_ACTUALLY_A_PARK}
    for row in rows:
        row["kind"] = "park"
    return [row for row in rows if row["name"].casefold() not in excluded]


def find_pools(conn):
    """
    Finds every place Google types as a pool

    Adds a name match for the ones Google has not typed yet.

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Place rows, each tagged kind="pool"
    """
    placeholders = ",".join("?" for _ in POOL_TYPES)
    rows = _rows(
        conn,
        f"SELECT * FROM places WHERE primary_type_label IN ({placeholders})",
        POOL_TYPES,
    )
    rows += _rows(
        conn,
        "SELECT * FROM places"
        " WHERE primary_type_label IS NULL AND name LIKE '%pool%' COLLATE NOCASE",
    )
    for row in rows:
        row["kind"] = "pool"
    return rows


def is_amusement_park(row):
    """
    Says whether a park row is specifically an amusement park

    Trusts Google's own primary_type_label first (a place typed
    "Amusement Park" is one, full stop). Where Google has not typed the
    place at all, falls back to the name itself carrying the phrase
    "amusement park", so an unfetched amusement park is not silently
    treated as an ordinary, free one.

    Args:
        row (dict): A place row, as returned by find_parks()

    Returns:
        bool: True when the place is an amusement park
    """
    if row.get("primary_type_label") == "Amusement Park":
        return True

    return "amusement park" in (row.get("name") or "").casefold()
