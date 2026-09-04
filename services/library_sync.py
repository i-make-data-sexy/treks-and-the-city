"""
Converging the library across local, staging and production.

Each environment keeps its own places.db, deliberately -- staging exists
so a schema change can be tried against real-shaped data without that
attempt reaching the real library. But all three are now places where
real saving happens: a chat run on staging files a list there, and one
run at home files it on the laptop, and neither knows about the other.
That is what this reconciles.

It is a union, never a mirror. Every environment ends up holding what
every other one holds, and nothing is removed from any of them. That
choice is what makes it safe to run unattended, and it has one honest
consequence: DELETIONS DO NOT PROPAGATE. Remove a place in production
and the next sync will bring it back from staging, because from the
outside a deletion and a place-that-never-arrived look identical.
Keeping a tombstone for every removal is the fix, and is a bigger piece
of work than this; until then, remove a place in each environment, or
run the removal screens after a sync rather than before one.

The writing is all done by scripts/import_places.py's merge, which goes
through the same importer every Takeout file uses -- so a place another
environment already has is recognised by its Google id and has its
blanks filled rather than being duplicated.
"""

import json
import subprocess
from pathlib import Path

# Where each environment lives. Local is a path on this machine; the two
# server environments are reached over SSH, using the same key and host
# DEPLOY.md documents.
SSH_HOST = "anniecushing@208.109.215.51"
SSH_KEY = "~/.ssh/id_ed25519_imds"

ENVIRONMENTS = {
    "local": {
        "label": "local",
        "remote": False,
        "app_dir": None,  # filled in from the repo root at runtime
    },
    "staging": {
        "label": "staging",
        "remote": True,
        "app_dir": "~/apps/staging/treks-and-the-city",
    },
    "production": {
        "label": "production",
        "remote": True,
        "app_dir": "~/apps/treks-and-the-city",
    },
}



def ssh(command, capture=True):
    """
    Runs one command on the server.

    Args:
        command (str): The shell command to run there
        capture (bool): Whether to return its output

    Returns:
        str: stdout when capturing, otherwise an empty string

    Raises:
        RuntimeError: When the command fails
    """
    argv = ["ssh", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes",
            "-i", str(Path(SSH_KEY).expanduser()), SSH_HOST, command]

    result = subprocess.run(argv, capture_output=capture, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"ssh failed ({result.returncode}): {(result.stderr or '').strip()[:400]}"
        )
    return result.stdout if capture else ""


def scp_down(remote_path, local_path):
    """
    Copies a file off the server.

    Args:
        remote_path (str): Path on the server
        local_path (Path): Where to put it here

    Returns:
        None

    Raises:
        RuntimeError: When the copy fails
    """
    argv = ["scp", "-q", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes",
            "-i", str(Path(SSH_KEY).expanduser()),
            f"{SSH_HOST}:{remote_path}", str(local_path)]

    if subprocess.run(argv).returncode != 0:
        raise RuntimeError(f"could not copy {remote_path} down")


def scp_up(local_path, remote_path):
    """
    Copies a file to the server.

    Args:
        local_path (Path): The file here
        remote_path (str): Where to put it there

    Returns:
        None

    Raises:
        RuntimeError: When the copy fails
    """
    argv = ["scp", "-q", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes",
            "-i", str(Path(SSH_KEY).expanduser()),
            str(local_path), f"{SSH_HOST}:{remote_path}"]

    if subprocess.run(argv).returncode != 0:
        raise RuntimeError(f"could not copy {local_path} up")


def plan_transfers(holdings):
    """
    Works out what each environment is missing.

    Args:
        holdings (dict): {environment: set of Google place ids}

    Returns:
        dict: {environment: set of ids it does not have but another does}
    """
    everything = set()
    for ids in holdings.values():
        everything |= ids

    return {env: everything - ids for env, ids in holdings.items()}


def describe_plan(holdings, missing):
    """
    Turns a plan into the lines a person reads before agreeing to it.

    Args:
        holdings (dict): {environment: set of Google place ids}
        missing (dict): Output of plan_transfers

    Returns:
        list: Lines to print
    """
    lines = []
    for env in ENVIRONMENTS:
        if env not in holdings:
            continue
        gap = len(missing.get(env, ()))
        lines.append(
            f"  {ENVIRONMENTS[env]['label']:11} holds {len(holdings[env]):5} "
            + (f"-> {gap} to add" if gap else "-> already has everything")
        )
    return lines


def tombstone_ids(bundle_path):
    """
    The deletions a bundle is carrying.

    Args:
        bundle_path (Path): The bundle file

    Returns:
        set: The Google place ids it records as deleted
    """
    data = json.loads(Path(bundle_path).read_text())
    return {s["place_id"] for s in (data.get("deleted") or []) if s.get("place_id")}


def plan_deletions(known):
    """
    Works out which deletions each environment has not heard about.

    The missing-PLACES calculation cannot see these. A deletion means
    another library holds something it should remove, and removing is
    the one thing "what am I missing" never asks about -- so an
    environment that is not missing a single place can still be a whole
    deletion behind.

    Args:
        known (dict): {environment: set of tombstoned place ids}

    Returns:
        dict: {environment: set of deletions it has not seen}
    """
    everything = set()
    for ids in known.values():
        everything |= ids

    return {env: everything - ids for env, ids in known.items()}


def read_bundle(path):
    """
    Reads an exported bundle off disk.

    Args:
        path (Path): The bundle file

    Returns:
        list: Its places
    """
    return json.loads(Path(path).read_text()).get("places") or []


def place_ids(places):
    """
    The identifiers a merge dedups on.

    A place with no Google id cannot be matched across databases with any
    confidence -- six branches of one shop share a name -- so it is left
    out of the comparison entirely rather than risk merging two different
    places into one.

    Args:
        places (list): Places from a bundle

    Returns:
        set: The Google place ids present
    """
    return {p["place_id"] for p in places if p.get("place_id")}
