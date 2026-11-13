# ========================================================================
#   About This File
# ========================================================================

"""
Converges the library across local, staging and production.

Staging and production point at the same database file
(~/apps/shared/treks-and-the-city/places.db, set via DATABASE_PATH in
each app's .env, the same pattern CHAT_DB_PATH uses), so comparing them
below always reports nothing to add either way. That is expected, not a
bug. Staging still gets its own environment entry rather than being
collapsed away, so a future config change that un-shares the two files
is caught by this script immediately instead of going unnoticed. Local
is a genuinely separate machine, so it still needs this reconciliation.

It is a union with one exception. Every environment ends up holding
what every other one holds, and nothing is removed except where a
deletion was deliberately made: from the outside a deletion and a
place-that-never-arrived look identical, so each removal leaves a
tombstone behind (services/tombstones.py) and those travel alongside
the places. A place saved again after it was deleted outranks the
tombstone, wherever that tombstone has already reached, so re-adding
something is as final as removing it.

The writing is all done by scripts/import_places.py's merge, which goes
through the same importer every Takeout file uses, so a place another
environment already has is recognised by its Google id, or its cid
when it has no Google id (see tombstones.py), and has its blanks
filled rather than being duplicated.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import subprocess
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

SSH_HOST     = "anniecushing@208.109.215.51"
SSH_KEY      = "~/.ssh/id_ed25519_imds"

ENVIRONMENTS = {
    "local": {
        "label":   "local",
        "remote":  False,
        "app_dir": None,    # Filled in from the repo root at runtime
    },
    "staging": {
        "label":   "staging",
        "remote":  True,
        "app_dir": "~/apps/staging/treks-and-the-city",
    },
    "production": {
        "label":   "production",
        "remote":  True,
        "app_dir": "~/apps/treks-and-the-city",
    },
}

# How many backups each checkout keeps
KEEP_BACKUPS = 5



# ========================================================================
#   Remote Access
# ========================================================================

def ssh(command: str, capture: bool = True) -> str:
    """
    Runs one command on the server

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


def backup_remote_database(env: str, suffix: str) -> None:
    """
    Backs up a remote environment's database, then prunes old backups

    Args:
        env (str): "staging" or "production"
        suffix (str): A short tag for why, e.g. "pre-deploy" or "pre-sync"

    Returns:
        None
    """

    app_dir = ENVIRONMENTS[env]["app_dir"]
    ssh(
        f"cd {app_dir} && db_path=$(grep '^DATABASE_PATH=' .env | cut -d= -f2-);"
        f" db_path=${{db_path:-data/places.db}};"
        f" mkdir -p data/backups && cp \"$db_path\""
        f" data/backups/places-$(date +%Y%m%d-%H%M%S)-{suffix}.db"
        f" && cd data/backups && ls -1t places-*.db 2>/dev/null"
        f" | tail -n +{KEEP_BACKUPS + 1} | while read -r f; do rm -f \"$f\"; done"
    )


def scp_down(remote_path: str, local_path: Path) -> None:
    """
    Copies a file off the server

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


def scp_up(local_path: Path, remote_path: str) -> None:
    """
    Copies a file to the server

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



# ========================================================================
#   Planning Place Transfers
# ========================================================================

def plan_transfers(holdings: dict) -> dict:
    """
    Works out what each environment is missing

    Args:
        holdings (dict): {environment: set of Google place ids}

    Returns:
        dict: {environment: set of ids it does not have but another does}
    """

    everything = set()
    for ids in holdings.values():
        everything |= ids

    return {env: everything - ids for env, ids in holdings.items()}


def describe_plan(holdings: dict, missing: dict) -> list:
    """
    Turns a plan into the lines a person reads before agreeing to it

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



# ========================================================================
#   Tombstones
# ========================================================================

def tombstone_ids(bundle_path: Path) -> set:
    """
    Lists the deletions a bundle is carrying, as comparable tokens

    Args:
        bundle_path (Path): The bundle file

    Returns:
        set: Tokens ("pid:..." / "cid:...") for every deletion it records
    """

    data = json.loads(Path(bundle_path).read_text())

    tokens = set()
    for stone in data.get("deleted") or []:
        if stone.get("place_id"):
            tokens.add("pid:" + stone["place_id"])
        if stone.get("cid"):
            tokens.add("cid:" + stone["cid"])
        if (not stone.get("place_id") and not stone.get("cid")
                and stone.get("name")
                and stone.get("lat") is not None
                and stone.get("lng") is not None):
            tokens.add("loc:%s@%.4f,%.4f" % (
                stone["name"].strip().casefold(),
                stone["lat"], stone["lng"],
            ))
    return tokens


def walk_tokens(bundle_path: Path) -> set:
    """
    Lists a bundle's walks and walk deletions as comparable tokens

    Args:
        bundle_path (Path): The bundle file

    Returns:
        set: One token per walk (uid, edit time, stop count) and per walk deletion
    """

    data = json.loads(Path(bundle_path).read_text())

    tokens = set()
    for walk in data.get("walks") or []:
        if walk.get("uid"):
            tokens.add("walk:%s@%s#%d" % (walk["uid"], walk.get("edited_at"),
                                          len(walk.get("stops") or [])))
    for stone in data.get("deleted_walks") or []:
        if stone.get("uid"):
            tokens.add("wdel:" + stone["uid"])
    return tokens


def plan_deletions(known: dict) -> dict:
    """
    Works out which deletions each environment has not heard about

    Args:
        known (dict): {environment: set of tombstoned place ids}

    Returns:
        dict: {environment: set of deletions it has not seen}
    """

    everything = set()
    for ids in known.values():
        everything |= ids

    return {env: everything - ids for env, ids in known.items()}



# ========================================================================
#   Reading Bundles
# ========================================================================

def read_bundle(path: Path) -> list:
    """
    Reads an exported bundle off disk

    Args:
        path (Path): The bundle file

    Returns:
        list: Its places
    """

    return json.loads(Path(path).read_text()).get("places") or []


def detail_ids(places: list) -> set:
    """
    Finds which places in a bundle already carry Google Place Details

    Args:
        places (list): Places from a bundle

    Returns:
        set: One identity token (the same shape place_ids() uses) per place that has been fetched (details_fetched_at is set)
    """

    tokens = set()
    for place in places:
        if not place.get("details_fetched_at"):
            continue
        if place.get("cid"):
            tokens.add("cid:" + str(place["cid"]))
        elif place.get("place_id"):
            tokens.add("pid:" + place["place_id"])
    return tokens


def plan_detail_gaps(holdings: dict, detailed: dict) -> dict:
    """
    Works out which already-held places are still missing Google

    Args:
        holdings (dict): {environment: set of identity tokens it holds}
        detailed (dict): {environment: set of identity tokens with Google details already on file}

    Returns:
        dict: {environment: set of identity tokens it holds but has no details for, that some other environment already does}
    """

    everything_detailed = set()
    for ids in detailed.values():
        everything_detailed |= ids

    return {
        env: (everything_detailed - detailed.get(env, set())) & ids
        for env, ids in holdings.items()
    }


def place_ids(places: list) -> set:
    """
    Builds the identifiers a merge dedups on, one canonical token per place

    Args:
        places (list): Places from a bundle

    Returns:
        set: One identity token per identifiable place
    """

    tokens = set()
    for place in places:
        if place.get("cid"):
            tokens.add("cid:" + str(place["cid"]))
        elif place.get("place_id"):
            tokens.add("pid:" + place["place_id"])
    return tokens