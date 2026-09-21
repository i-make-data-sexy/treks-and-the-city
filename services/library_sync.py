"""
Converges the library across local, staging and production.

2026-09-05: staging and production now point at the SAME database file
(~/apps/shared/treks-and-the-city/places.db, set via DATABASE_PATH in
each app's .env, the same pattern CHAT_DB_PATH already used). They used
to each keep their own places.db. Staging existed so a schema change
could be tried against real-shaped data without that attempt reaching
the real library, but both had become places where real saving
happens (a chat run on staging filed a list there, one run at home
filed it on the laptop), and drift between them was never noticed until
it was large. Sharing one file makes that pair impossible to drift
apart. Local is still a genuinely separate machine, so it still needs
this reconciliation; comparing staging against production below is now
comparing the same file to itself and will always report nothing to
add either way, which is expected, not a bug. It's kept as its own
environment entry rather than collapsed away so that a future config
change that ever un-shares them again is caught by this script
immediately, with the script resuming real work rather than silently
doing nothing.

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
environment already has is recognised by its Google id (or, since
2026-09-05, its legacy cid when it has no Google id, see
tombstones.py) and has its blanks filled rather than being duplicated.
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
        "app_dir": None,  # Filled in from the repo root at runtime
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


def scp_down(remote_path, local_path):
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


def scp_up(local_path, remote_path):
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


def plan_transfers(holdings):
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


def describe_plan(holdings, missing):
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


def tombstone_ids(bundle_path):
    """
    Lists the deletions a bundle is carrying, as comparable tokens

    One token per identifier a tombstone holds, prefixed so a place id
    and a cid can never collide. Reading only the place ids, as the
    original version of this did, made a cid-keyed deletion invisible to
    plan_deletions, so it counted as "heard everywhere" and never
    travelled, and the place it deleted lived on in every other
    library.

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
            # A custom pin's name-and-location stone. Rounded to four
            # decimals (about 11 meters) so the same pin spells the
            # same token in every library despite float formatting.
            tokens.add("loc:%s@%.4f,%.4f" % (
                stone["name"].strip().casefold(),
                stone["lat"], stone["lng"],
            ))
    return tokens


def plan_deletions(known):
    """
    Works out which deletions each environment has not heard about

    The missing-PLACES calculation cannot see these. A deletion means
    another library holds something it should remove, and removing is
    the one thing "what am I missing" never asks about, so an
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
    Reads an exported bundle off disk

    Args:
        path (Path): The bundle file

    Returns:
        list: Its places
    """
    return json.loads(Path(path).read_text()).get("places") or []


def detail_ids(places):
    """
    Finds which places in a bundle already carry Google Place Details

    Args:
        places (list): Places from a bundle

    Returns:
        set: One identity token (the same shape place_ids() uses) per
            place that has been fetched (details_fetched_at is set)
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


def plan_detail_gaps(holdings, detailed):
    """
    Works out which already-held places are still missing Google

    details that another environment has already paid to fetch.

    This is a real gap in what plan_transfers can see. Once every
    environment holds the same place identities, missing[env] is empty
    everywhere, but "holds the identity" and "has Google's rating,
    hours, and the rest of it filled in" are different questions.
    Without this, a backfill run on one environment never registers as
    unfinished business anywhere else, and the reconciliation reports
    "nothing to do" while a place enriched on one environment sits
    blank on the others. On 2026-09-07 a same-day backfill on one
    environment never reached another, and a place already fetched
    there got fetched AGAIN, and billed again, on this one, because
    nothing here could see it had already been asked.

    Args:
        holdings (dict): {environment: set of identity tokens it holds}
        detailed (dict): {environment: set of identity tokens with
            Google details already on file}

    Returns:
        dict: {environment: set of identity tokens it holds but has no
            details for, that some other environment already does}
    """
    everything_detailed = set()
    for ids in detailed.values():
        everything_detailed |= ids

    return {
        env: (everything_detailed - detailed.get(env, set())) & ids
        for env, ids in holdings.items()
    }


def place_ids(places):
    """
    Builds the identifiers a merge dedups on, one canonical token per place

    The cid is preferred over the place id because it is the stabler
    spelling of the identity: one real place can sit in two libraries
    under two different place ids (a listing re-pointed at the right
    Google entity in one library keeps its old id in another until the
    next merge), and comparing raw place ids made such a pair read as
    two places each library was "missing" forever, even though the
    merge itself correctly recognised them as one. The cid rides inside
    both spellings, so it is the same on both sides.

    A place with no identifier at all cannot be matched across
    databases with any confidence (six branches of one shop share a
    name), so it is left out of the comparison entirely rather than
    risk merging two different places into one.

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
