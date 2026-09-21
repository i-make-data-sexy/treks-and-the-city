"""
Deploys to staging or production, then makes the libraries agree.

The steps are the ones DEPLOY.md documents by hand (pull on the server,
restart the service), with the library sync (scripts/sync_library.py)
run afterwards, so the three environments never quietly drift apart the
way they did the day a chat on staging filed a list that production never
heard about.

Usage:

    python3 scripts/deploy.py staging
    python3 scripts/deploy.py production
    python3 scripts/deploy.py both
    python3 scripts/deploy.py staging --branch feat/something
    python3 scripts/deploy.py both --no-sync
"""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services import library_sync as sync

SERVICES = {
    "staging": "treks-and-the-city-staging",
    "production": "treks-and-the-city",
}


def deploy(env, branch):
    """
    Pulls and restarts one environment

    Args:
        env (str): "staging" or "production"
        branch (str): The branch to deploy

    Returns:
        str: The commit now checked out there
    """
    app_dir = sync.ENVIRONMENTS[env]["app_dir"]
    service = SERVICES[env]

    print(f"\n{env}")
    print(f"  pulling {branch}")
    sync.ssh(
        f"set -e; cd {app_dir}"
        f" && git fetch --quiet origin"
        f" && git checkout --quiet {branch}"
        f" && git pull --quiet origin {branch}"
    )

    # A backup before the restart, because a restart is what runs any
    # pending schema migration. Reads DATABASE_PATH out of .env rather
    # than assuming data/places.db, since staging and production share one
    # file since 2026-09-05 (see library_sync.py's module docstring),
    # which lives outside either app's own data/ directory, and backing
    # up the same shared file from both environments during a "both"
    # deploy is harmless (later timestamp just wins).
    sync.ssh(
        f"cd {app_dir} && db_path=$(grep '^DATABASE_PATH=' .env | cut -d= -f2-);"
        f" db_path=${{db_path:-data/places.db}};"
        f" mkdir -p data/backups && cp \"$db_path\""
        f" data/backups/places-$(date +%Y%m%d-%H%M%S)-pre-deploy.db"
    )

    print("  restarting")
    sync.ssh(f"sudo systemctl restart {service}", capture=False)

    # The service takes a few seconds to come up, and asking too early
    # reports "activating" as though something were wrong
    state = sync.ssh(
        f"for i in 1 2 3 4 5 6 7 8; do"
        f"  s=$(systemctl is-active {service});"
        f"  [ \"$s\" = active ] && break; sleep 2;"
        f" done; echo $s"
    ).strip()

    commit = sync.ssh(f"cd {app_dir} && git log --oneline -1").strip()
    print(f"  {state}: {commit}")

    if state != "active":
        raise RuntimeError(f"{service} did not come up ({state})")

    return commit


def smoke_test(env):
    """
    Asks the running app for a page, through its own prefix

    Curling the bare "/" of the gunicorn port returns a 500, because SCRIPT_NAME is set to the app's URL prefix and gunicorn refuses a path that does not start with it. That is configuration working, not the app being broken, and this is here so nobody has to rediscover it.

    Args:
        env (str): "staging" or "production"

    Returns:
        str: The HTTP status of the home page
    """
    service = SERVICES[env]
    return sync.ssh(
        f"port=$(sudo grep -oE '127\\.0\\.0\\.1:[0-9]+'"
        f"   /etc/systemd/system/{service}.service | head -1 | cut -d: -f2);"
        f" curl -s -o /dev/null -w '%{{http_code}}'"
        f"   http://127.0.0.1:$port/tools/treks-and-the-city/"
    ).strip()


def main():
    """
    Runs the deploy, then the sync

    Args:
        None

    Returns:
        int: 0 on success
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["staging", "production", "both"])
    parser.add_argument("--branch", default="main", help="Defaults to main")
    parser.add_argument("--no-sync", action="store_true",
                        help="Deploy without reconciling the libraries afterwards")
    args = parser.parse_args()

    targets = (["staging", "production"] if args.target == "both" else [args.target])

    if "production" in targets and args.branch != "main":
        parser.error("production deploys main -- deploy a branch to staging first")

    for env in targets:
        deploy(env, args.branch)
        status = smoke_test(env)
        print(f"  home page: HTTP {status}")
        if status != "200":
            raise RuntimeError(f"{env} answered {status}, stopping here")

    if args.no_sync:
        print("\nSkipping the library sync (--no-sync)")
        return 0

    print("\nReconciling the libraries")
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "sync_library.py")]
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
