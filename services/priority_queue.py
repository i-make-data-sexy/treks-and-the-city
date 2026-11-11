# ========================================================================
#   About This File
# ========================================================================

"""
The personal priority queue: one signed-in account's own "review this
next" list, scoped entirely by its email address.

Every function here takes the email explicitly rather than reading the
session itself, so the service stays easy to test and the blueprint
stays the only place that knows about Flask's session at all. Order is
kept as a plain rank column; a move swaps two ranks, and every other
mutation calls _resequence() so ranks always run 0..n-1 with no gaps.

Addresses listed together in SHARED_QUEUE_EMAILS belong to one person,
so queue_owner() maps each of them to a single owner address and every
account in the group reads and writes the same queue.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sqlite3



# ========================================================================
#   Shared Accounts
# ========================================================================

def queue_owner(email: str | None, groups: list) -> str | None:
    """
    Returns the address whose queue an account reads and writes

    Args:
        email (str | None): The signed-in account's email
        groups (list): Sets of addresses that share one queue, from SHARED_QUEUE_EMAILS

    Returns:
        str | None: The group's owner address when the email is in a group, else the email itself
    """

    normalized = (email or "").strip().lower()

    for group in groups:
        if normalized in group:
            return min(group)

    return email


def merge_shared_queues(conn: sqlite3.Connection, groups: list) -> int:
    """
    Moves every grouped account's queue onto its group owner's queue, keeping one copy of each place

    Args:
        conn (sqlite3.Connection): Open database connection
        groups (list): Sets of addresses that share one queue, from SHARED_QUEUE_EMAILS

    Returns:
        int: How many places were added to an owner's queue
    """

    moved = 0

    for group in groups:
        owner   = min(group)
        members = sorted(group - {owner})
        if not members:
            continue

        placeholders = ",".join("?" for _ in members)
        rows         = conn.execute(
            f"SELECT user_email, place_id FROM priority_queue"
            f" WHERE user_email IN ({placeholders}) ORDER BY rank, id",
            members,
        ).fetchall()
        if not rows:
            continue

        owned = queued_ids_for_user(conn, owner)
        for row in rows:
            if row["place_id"] not in owned:
                _append(conn, owner, row["place_id"])
                owned.add(row["place_id"])
                moved += 1

        conn.execute(
            f"DELETE FROM priority_queue WHERE user_email IN ({placeholders})", members
        )
        conn.commit()
        _resequence(conn, owner)

    return moved



# ========================================================================
#   Reading
# ========================================================================

def queue_for_user(conn: sqlite3.Connection, email: str) -> list:
    """
    Returns one account's own queue, in its own order

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email

    Returns:
        list: One dict per queued place (place_id, name, slug, address, primary_type_label), ranked first to last
    """

    rows = conn.execute(
        """
        SELECT p.id AS place_id, p.name, p.slug, p.address, p.primary_type_label,
               q.planned_date, q.calendar_event_id, q.calendar_synced_at, q.synced_by_email
          FROM priority_queue q
          JOIN places p ON p.id = q.place_id
         WHERE q.user_email = ?
         ORDER BY q.rank, q.id
        """,
        (email,),
    ).fetchall()

    items = [dict(row) for row in rows]
    for item in items:
        item["is_synced"] = bool(item["calendar_event_id"])

    return items


def queued_ids_for_user(conn: sqlite3.Connection, email: str) -> set:
    """
    Returns the place ids on one account's own queue, for a quick per-card lookup

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email

    Returns:
        set: Place ids currently on that account's queue
    """

    rows = conn.execute(
        "SELECT place_id FROM priority_queue WHERE user_email = ?", (email,)
    ).fetchall()

    return {row["place_id"] for row in rows}



# ========================================================================
#   Ordering
# ========================================================================

def _resequence(conn: sqlite3.Connection, email: str) -> None:
    """
    Renumbers one account's own queue to 0..n-1 in its current rank order

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email

    Returns:
        None
    """

    rows = conn.execute(
        "SELECT place_id FROM priority_queue WHERE user_email = ? ORDER BY rank, id",
        (email,),
    ).fetchall()

    for index, row in enumerate(rows):
        conn.execute(
            "UPDATE priority_queue SET rank = ? WHERE user_email = ? AND place_id = ?",
            (index, email, row["place_id"]),
        )

    conn.commit()



# ========================================================================
#   Writing
# ========================================================================

def _append(conn: sqlite3.Connection, email: str, place_id: int) -> None:
    """
    Inserts one place at the back of one account's own queue

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_id (int): The place row id

    Returns:
        None
    """

    next_rank = conn.execute(
        "SELECT COALESCE(MAX(rank), -1) + 1 FROM priority_queue WHERE user_email = ?",
        (email,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO priority_queue (user_email, place_id, rank) VALUES (?, ?, ?)",
        (email, place_id, next_rank),
    )
    conn.commit()


def toggle(conn: sqlite3.Connection, email: str, place_id: int) -> dict:
    """
    Adds a place to one account's own queue, or removes it if already there

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_id (int): The place row id

    Returns:
        dict: {"queued", "place_id", "queue"}, queue being the account's full, re-ranked queue
    """

    existing = conn.execute(
        "SELECT 1 FROM priority_queue WHERE user_email = ? AND place_id = ?",
        (email, place_id),
    ).fetchone()

    if existing:
        conn.execute(
            "DELETE FROM priority_queue WHERE user_email = ? AND place_id = ?",
            (email, place_id),
        )
        conn.commit()
        _resequence(conn, email)
        queued = False
    else:
        _append(conn, email, place_id)
        queued = True

    return {"queued": queued, "place_id": place_id, "queue": queue_for_user(conn, email)}


def ensure_queued(conn: sqlite3.Connection, email: str, place_id: int) -> list:
    """
    Adds a place to one account's own queue, leaving it alone if it's already there

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_id (int): The place row id

    Returns:
        list: The account's full queue, in its order, after the add
    """

    existing = conn.execute(
        "SELECT 1 FROM priority_queue WHERE user_email = ? AND place_id = ?",
        (email, place_id),
    ).fetchone()

    if not existing:
        _append(conn, email, place_id)

    return queue_for_user(conn, email)


def set_date(conn: sqlite3.Connection, email: str, place_id: int, planned_date: str | None) -> list:
    """
    Sets or clears one queued place's planned date

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_id (int): The place row id
        planned_date (str | None): An ISO date (YYYY-MM-DD), already validated by the caller, or None to clear it

    Returns:
        list: The account's full queue, in its order, after the change
    """

    if planned_date:
        conn.execute(
            "UPDATE priority_queue SET planned_date = ? WHERE user_email = ? AND place_id = ?",
            (planned_date, email, place_id),
        )
    else:
        # Clearing also drops any now-stale sync record
        conn.execute(
            """
            UPDATE priority_queue
               SET planned_date = NULL, calendar_event_id = NULL,
                   calendar_synced_at = NULL, synced_by_email = NULL
             WHERE user_email = ? AND place_id = ?
            """,
            (email, place_id),
        )

    conn.commit()

    return queue_for_user(conn, email)


def move(conn: sqlite3.Connection, email: str, place_id: int, direction: int) -> list:
    """
    Moves one queued place up or down in one account's own order

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_id (int): The place row id to move
        direction (int): -1 to move up, 1 to move down

    Returns:
        list: The account's full queue, in its order after the move (unchanged if the move was not possible)
    """

    ordered  = [row["place_id"] for row in conn.execute(
        "SELECT place_id FROM priority_queue WHERE user_email = ? ORDER BY rank, id",
        (email,),
    ).fetchall()]

    if place_id not in ordered:
        return queue_for_user(conn, email)

    index     = ordered.index(place_id)
    new_index = index + direction

    if 0 <= new_index < len(ordered):
        ordered[index], ordered[new_index] = ordered[new_index], ordered[index]
        for rank, pid in enumerate(ordered):
            conn.execute(
                "UPDATE priority_queue SET rank = ? WHERE user_email = ? AND place_id = ?",
                (rank, email, pid),
            )
        conn.commit()

    return queue_for_user(conn, email)


def remove(conn: sqlite3.Connection, email: str, place_id: int) -> list:
    """
    Removes one place from one account's own queue

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_id (int): The place row id

    Returns:
        list: The account's remaining queue, re-ranked
    """

    conn.execute(
        "DELETE FROM priority_queue WHERE user_email = ? AND place_id = ?",
        (email, place_id),
    )
    conn.commit()
    _resequence(conn, email)

    return queue_for_user(conn, email)


def remove_many(conn: sqlite3.Connection, email: str, place_ids: list) -> list:
    """
    Removes several places from one account's own queue at once

    Args:
        conn (sqlite3.Connection): Open database connection
        email (str): The signed-in account's email
        place_ids (list): The place row ids to remove

    Returns:
        list: The account's remaining queue, re-ranked
    """

    if place_ids:
        conn.executemany(
            "DELETE FROM priority_queue WHERE user_email = ? AND place_id = ?",
            [(email, place_id) for place_id in place_ids],
        )
        conn.commit()
        _resequence(conn, email)

    return queue_for_user(conn, email)