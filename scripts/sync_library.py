# ========================================================================
#   About This File
# ========================================================================

"""
Makes the library the same in all three environments.

Local, staging and production each keep their own places.db, and all
three are now places where real saving happens. A chat run on staging
files its finds there, and one run at home files them on the laptop. This
gives every environment what the others have.

It is a union apart from deliberate deletions, which travel as
tombstones so a removal sticks rather than being handed back by the
next environment that had not heard about it. See
services/tombstones.py for the two rules that keep that safe.

Usage:

    python3 scripts/sync_library.py --dry-run      # what would move
    python3 scripts/sync_library.py                # move it
    python3 scripts/sync_library.py --skip local   # server side only
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services import library_sync as sync



# ========================================================================
#   Exporting Each Library
# ========================================================================

def export_local(out_path: Path) -> int:
    """
    Writes this machine's whole library to a bundle

    Args:
        out_path (Path): Where to write it

    Returns:
        int: How many places it holds
    """

    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_places.py"),
         "--all", "-o", str(out_path)],
        check=True, capture_output=True, text=True,
    )
    return len(sync.read_bundle(out_path))


def export_remote(env: str, out_path: Path) -> int:
    """
    Writes one server environment's library to a bundle and fetches it

    Args:
        env (str): "staging" or "production"
        out_path (Path): Where to put it on this machine

    Returns:
        int: How many places it holds
    """

    app_dir     = sync.ENVIRONMENTS[env]["app_dir"]
    remote_file = f"/tmp/library-{env}.json"

    sync.ssh(
        f"cd {app_dir} && venv/bin/python3 scripts/export_places.py"
        f" --all -o {remote_file}"
    )
    sync.scp_down(remote_file, out_path)
    sync.ssh(f"rm -f {remote_file}")
    return len(sync.read_bundle(out_path))



# ========================================================================
#   Importing Each Bundle
# ========================================================================

def import_local(bundle_path: Path, dry_run: bool) -> str:
    """
    Merges a bundle into this machine's library

    Args:
        bundle_path (Path): The bundle to merge
        dry_run (bool): Report only

    Returns:
        str: The merge's own summary line
    """

    argv = [sys.executable, str(ROOT / "scripts" / "import_places.py"), str(bundle_path)]
    if dry_run:
        argv.append("--dry-run")

    out = subprocess.run(argv, check=True, capture_output=True, text=True).stdout
    return _summary_line(out)


def import_remote(env: str, bundle_path: Path, dry_run: bool) -> str:
    """
    Merges a bundle into one server environment's library

    Args:
        env (str): "staging" or "production"
        bundle_path (Path): The bundle on this machine
        dry_run (bool): Report only

    Returns:
        str: The merge's own summary line
    """

    app_dir     = sync.ENVIRONMENTS[env]["app_dir"]
    remote_file = f"/tmp/incoming-{env}.json"

    sync.scp_up(bundle_path, remote_file)

    flag = " --dry-run" if dry_run else ""
    if not dry_run:
        sync.backup_remote_database(env, "pre-sync")

    out = sync.ssh(
        f"cd {app_dir} && venv/bin/python3 scripts/import_places.py"
        f" {remote_file}{flag}"
    )
    sync.ssh(f"rm -f {remote_file}")
    return _summary_line(out)


def _summary_line(output: str) -> str:
    """
    Pulls the one line worth repeating out of a merge's output

    Args:
        output (str): Everything the merge printed

    Returns:
        str: Its summary
    """

    lines   = (output or "").splitlines()
    summary = next((line.strip() for line in reversed(lines)
                    if line.startswith("Done.") or "would be added" in line),
                   "(no summary)")
    walks   = next((line.strip() for line in lines if line.startswith("Walks:")), None)
    return f"{summary}\n    {walks}" if walks else summary



# ========================================================================
#   Reconciling the Environments
# ========================================================================

def main() -> int:
    """
    Reconciles every environment against every other one

    Args:
        None

    Returns:
        int: 0 on success, 1 when fewer than two libraries could be read
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Report what would move and write nothing")
    parser.add_argument("--skip", action="append", default=[],
                        choices = sorted(sync.ENVIRONMENTS),
                        help    = "Leave an environment out of this run")
    args = parser.parse_args()

    targets = [e for e in sync.ENVIRONMENTS if e not in args.skip]
    if len(targets) < 2:
        print("Nothing to reconcile -- a sync needs at least two environments")
        return 0

    work = Path(tempfile.mkdtemp(prefix="library-sync-"))
    bundles, holdings, deletions, detailed, walked = {}, {}, {}, {}, {}

    print("Reading each library")
    for env in targets:
        bundles[env] = work / f"{env}.json"
        try:
            count = (export_local(bundles[env]) if env == "local"
                     else export_remote(env, bundles[env]))
        except Exception as error:  # noqa: BLE001 (one unreachable environment should not sink the rest)
            print(f"  {env}: unreachable, leaving it out ({error})")
            bundles.pop(env)
            continue
        places         = sync.read_bundle(bundles[env])
        holdings[env]  = sync.place_ids(places)
        deletions[env] = sync.tombstone_ids(bundles[env])
        detailed[env]  = sync.detail_ids(places)
        walked[env]    = sync.walk_tokens(bundles[env])
        note           = f", {len(deletions[env])} deletions" if deletions[env] else ""
        print(f"  {sync.ENVIRONMENTS[env]['label']:11} {count} places{note}")

    if len(holdings) < 2:
        print("\nFewer than two libraries could be read -- stopping")
        return 1

    missing = sync.plan_transfers(holdings)
    unheard = sync.plan_deletions({e: deletions[e] for e in holdings})
    stale   = sync.plan_detail_gaps(holdings, detailed)
    walks   = sync.plan_deletions({e: walked[e] for e in holdings})

    print("\nWhat each is missing")
    for line in sync.describe_plan(holdings, missing):
        print(line)
    for env, ids in unheard.items():
        if ids:
            print(f"  {sync.ENVIRONMENTS[env]['label']:11} has not heard about "
                  f"{len(ids)} deletion(s)")
    for env, ids in stale.items():
        if ids:
            print(f"  {sync.ENVIRONMENTS[env]['label']:11} is missing Google details "
                  f"on {len(ids)} place(s) another library already fetched")
    for env, ids in walks.items():
        if ids:
            print(f"  {sync.ENVIRONMENTS[env]['label']:11} has {len(ids)} walk change(s)"
                  f" to take in")

    gaps = (missing, unheard, stale, walks)
    if not any(any(gap.values()) for gap in gaps):
        print("\nAll libraries already agree. Nothing to do.")
        return 0

    print("\nMerging" + (" (dry run)" if args.dry_run else ""))
    for env in holdings:
        if not any(gap[env] for gap in gaps):
            continue

        for source in holdings:
            if source == env:
                continue
            summary = (import_local(bundles[source], args.dry_run) if env == "local"
                       else import_remote(env, bundles[source], args.dry_run))
            print(f"  {sync.ENVIRONMENTS[source]['label']} -> "
                  f"{sync.ENVIRONMENTS[env]['label']}: {summary}")

    print("\nDone." if not args.dry_run else "\n(dry run, nothing written)")
    return 0



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    sys.exit(main())