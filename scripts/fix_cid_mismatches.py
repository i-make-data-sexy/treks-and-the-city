# ========================================================================
#   About This File
# ========================================================================

"""
Corrects a stored cid that disagrees with its own place_id.

A place's cid is one identity spelled two ways with its place_id
(see importers.cid_from_place_id), so once a place_id is resolved the
cid should always decode out of it. When it does not, the stored cid
is left over from whatever first wrote it (usually an old maps_url
pointing at a different business entirely) and was simply never
replaced. That stale cid is exactly what let The Plaza Food Hall's
tombstone delete The Plaza Hotel on 2026-11-12, and 80+ other rows
carry the same kind of mismatch.

The fix is a plain UPDATE: cid = cid_from_place_id(place_id). The one
risk is handing a row a cid that some OTHER row already holds, which
would create a brand new collision instead of fixing one -- found on
Vintage Thrift West, whose own derived cid turned out to already be
Flamingos Vintage Pound's stored cid. Where that would happen, the row
is set to NULL instead; its place_id is already a complete identity on
its own, so losing a wrong cid costs it nothing.

Nothing is written without a backup first, and nothing is committed
unless a fresh check, run inside the same transaction, finds every
non-null cid in the table unique afterward.

Usage:

    python3 scripts/fix_cid_mismatches.py --dry-run    # what would change
    python3 scripts/fix_cid_mismatches.py              # change it

    # the shared staging/production database, over ssh
    python3 scripts/fix_cid_mismatches.py --remote --dry-run
    python3 scripts/fix_cid_mismatches.py --remote
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib  import Path



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.importers import cid_from_place_id

REMOTE_DB = "/home/anniecushing/apps/shared/treks-and-the-city/places.db"



# ========================================================================
#   Finding What Needs Fixing
# ========================================================================

def find_proposals(conn: sqlite3.Connection) -> list:
    """
    Works out the collision-safe fix for every mismatched cid

    Args:
        conn (sqlite3.Connection): Open database connection

    Returns:
        list: Dicts of id, name, place_id, before, after (a cid or None), and reason
    """

    rows = conn.execute("SELECT id, name, place_id, cid FROM places").fetchall()

    final_cid = {row["id"]: row["cid"] for row in rows}
    proposals = []

    candidates = [row for row in rows if row["place_id"] and row["cid"]]
    for row in candidates:
        target = cid_from_place_id(row["place_id"])
        if target is None or target == row["cid"]:
            continue

        claimant = next(
            (rid for rid, cid in final_cid.items()
             if cid == target and rid != row["id"]),
            None,
        )

        if claimant is None:
            final_cid[row["id"]] = target
            proposals.append({
                "id": row["id"], "name": row["name"], "place_id": row["place_id"],
                "before": row["cid"], "after": target,
                "reason": "corrected to cid_from_place_id(place_id)",
            })
        else:
            final_cid[row["id"]] = None
            proposals.append({
                "id": row["id"], "name": row["name"], "place_id": row["place_id"],
                "before": row["cid"], "after": None,
                "reason": f"its own derived cid is already held by row {claimant}, so cleared instead",
            })

    return proposals



# ========================================================================
#   Applying and Verifying
# ========================================================================

def backup(database_path: Path) -> Path:
    """
    Copies the database aside before anything is written

    Args:
        database_path (Path): The live database file

    Returns:
        Path: Where the copy was written
    """

    folder = database_path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)

    stamp  = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / f"places-{stamp}-pre-cid-fix.db"
    shutil.copy2(database_path, target)
    return target


def apply_proposals(conn: sqlite3.Connection, proposals: list) -> None:
    """
    Writes every proposed cid, committing only if the result has no collisions

    Args:
        conn (sqlite3.Connection): Open database connection
        proposals (list): find_proposals() output

    Returns:
        None

    Raises:
        RuntimeError: When a post-write check finds a remaining collision
    """

    conn.execute("BEGIN IMMEDIATE")
    try:
        for proposal in proposals:
            conn.execute(
                "UPDATE places SET cid = ? WHERE id = ?",
                (proposal["after"], proposal["id"]),
            )

        dupes = conn.execute(
            "SELECT cid, COUNT(*) AS n FROM places"
            " WHERE cid IS NOT NULL GROUP BY cid HAVING n > 1"
        ).fetchall()
        if dupes:
            conn.rollback()
            raise RuntimeError(
                f"aborted, nothing written: {len(dupes)} cid(s) would still collide"
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise



# ========================================================================
#   Reporting
# ========================================================================

def report(proposals: list) -> None:
    """
    Prints what was found

    Args:
        proposals (list): find_proposals() output

    Returns:
        None
    """

    corrected = [p for p in proposals if p["after"] is not None]
    nulled    = [p for p in proposals if p["after"] is None]

    print(f"Mismatched cid(s) found: {len(proposals)}")
    print(f"  {len(corrected)} would be corrected to cid_from_place_id(place_id)")
    print(f"  {len(nulled)} would be cleared instead (would otherwise collide)")

    for p in proposals:
        print(f"  id={p['id']:<6} {p['name'][:34]:<34} {p['before']!r} -> {p['after']!r}")
        print(f"           {p['reason']}")



# ========================================================================
#   Command Line
# ========================================================================

def main() -> int:
    """
    Parses the command line, then reports on and optionally fixes the mismatches

    Args:
        None

    Returns:
        int: The process exit status
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="report without changing anything")
    parser.add_argument("--remote", action="store_true",
                        help="run against the shared staging/production database")
    parser.add_argument("--db", help="path to a places.db, for a one-off check")
    args = parser.parse_args()

    if args.remote:
        return run_remote(args.dry_run)

    db_path = Path(args.db or str(ROOT / "data" / "places.db"))
    conn    = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    proposals = find_proposals(conn)

    print(f"Database: {db_path}\n")
    report(proposals)

    if not proposals:
        print("\nNothing to fix.")
    elif args.dry_run:
        print("\nDry run, nothing written.")
    else:
        saved = backup(db_path)
        print(f"\nBacked up to {saved}")
        apply_proposals(conn, proposals)
        print(f"Fixed {len(proposals)} row(s).")

    conn.close()
    return 0


def run_remote(dry_run: bool) -> int:
    """
    Runs the same pass against the shared server database over ssh

    Args:
        dry_run (bool): Report without changing anything

    Returns:
        int: The remote exit status
    """

    from services.library_sync import SSH_HOST, SSH_KEY

    command = ("cd ~/apps/staging/treks-and-the-city"
              " && venv/bin/python3 scripts/fix_cid_mismatches.py --db %s %s"
              % (REMOTE_DB, "--dry-run" if dry_run else ""))

    import subprocess
    return subprocess.run(
        ["ssh", "-i", str(Path(SSH_KEY).expanduser()), SSH_HOST, command]
    ).returncode



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    sys.exit(main())