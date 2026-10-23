# ========================================================================
#   About This File
# ========================================================================

"""
Backfills chat_usage rows one time, copying them out of an old places.db (from
before the ledger became its own database, see services/chat_db.py) into
the new shared chat_usage.db.

Run this once per environment when rolling out CHAT_DB_PATH, once for
staging's places.db and once for production's, pointing --dest at the
SAME shared file both times, so both environments' history lands in one
ledger instead of starting the combined total from zero. Each row is
tagged with --source-env so the usage page's breakdown still shows where
it came from.

Purely additive: it only ever reads from --source (never writes to it,
never drops its chat_usage table) and only ever inserts into --dest. Run
it with --dry-run first to see the count before touching anything.

Safe to run more than once against the same pair, but not idempotent.
Re-running duplicates every row it already copied, since chat_usage rows
carry nothing more unique than a timestamp and a cost. Run it exactly
once per (source, dest) pair.

Usage:
    python3 scripts/migrate_chat_usage.py \\
        --source /home/anniecushing/apps/staging/treks-and-the-city/data/places.db \\
        --source-env staging \\
        --dest /home/anniecushing/apps/shared/treks-and-the-city/chat_usage.db \\
        --dry-run

    (drop --dry-run to actually copy)
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import sqlite3
import sys
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import chat_db



# ========================================================================
#   Migrating Chat Usage
# ========================================================================

def _old_chat_usage_rows(source_path: str) -> list:
    """
    Reads every chat_usage row out of a pre-split places.db

    Args:
        source_path (str): Path to the old places.db

    Returns:
        list: sqlite3.Row objects, oldest first, or an empty list if that database has no chat_usage table (a fresh install, or one already migrated and cleaned up)
    """

    conn             = sqlite3.connect(source_path)
    conn.row_factory = sqlite3.Row
    try:
        has_table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='chat_usage'"
        ).fetchone()
        if not has_table:
            return []
        return conn.execute("SELECT * FROM chat_usage ORDER BY id ASC").fetchall()
    finally:
        conn.close()


def main() -> int:
    """
    Copies one source places.db's chat_usage rows into the shared ledger

    Args:
        None

    Returns:
        int: Process exit code, 0 on success
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Path to the old places.db")
    parser.add_argument(
        "--source-env", required=True, choices=["staging", "production", "local"],
        help="Label recorded on every row this run copies",
    )
    parser.add_argument("--dest", required=True, help="Path to the shared chat_usage.db")
    parser.add_argument("--dry-run", action="store_true", help="List only, write nothing")
    args = parser.parse_args()

    if not Path(args.source).exists():
        print(f"No such file: {args.source}")
        return 1

    rows = _old_chat_usage_rows(args.source)
    if not rows:
        print(f"{args.source}: no chat_usage rows to migrate (nothing to do)")
        return 0

    print(f"{args.source}: {len(rows)} row(s) to copy into {args.dest} "
          f"as source_env='{args.source_env}'")

    if args.dry_run:
        earliest, latest = rows[0]["created_at"], rows[-1]["created_at"]
        total_cost = sum(r["cost_cents"] or 0 for r in rows)
        print(f"  date range: {earliest} to {latest}")
        print(f"  total cost: ${total_cost / 100:.2f}")
        print("  dry run -- nothing written")
        return 0

    dest_conn = chat_db.connect_standalone(args.dest)
    chat_db.init_schema(dest_conn)

    for row in rows:
        dest_conn.execute(
            """
            INSERT INTO chat_usage (
                created_at, model, scope, input_tokens, output_tokens,
                cache_read_tokens, cache_creation_tokens, places_lookups,
                cost_cents, user_message, error, source_env
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["created_at"], row["model"], row["scope"],
                row["input_tokens"], row["output_tokens"],
                row["cache_read_tokens"], row["cache_creation_tokens"],
                row["places_lookups"], row["cost_cents"], row["user_message"],
                row["error"], args.source_env,
            ),
        )
    dest_conn.commit()
    dest_conn.close()

    print(f"  done -- {len(rows)} row(s) copied")
    print(f"  {args.source}'s own chat_usage table was left untouched "
          "(read-only for this script); safe to leave in place or clean "
          "up by hand once you've confirmed the shared ledger looks right.")
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    sys.exit(main())