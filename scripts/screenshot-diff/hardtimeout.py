# ========================================================================
#   About This File
# ========================================================================

"""
Runs a command and kills its whole process group after a number of
seconds.

Takes the seconds, then the command to run. macOS has no timeout
command, and a hung headless browser or dev server must never hold the
harness open. A SIGTERM sent to this wrapper reaches the whole group,
so stopping the wrapper stops the server too.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import signal
import subprocess
import sys
import types
from functools import partial



# ========================================================================
#   Running the Command
# ========================================================================

def stop(proc: subprocess.Popen, signum: int, frame: types.FrameType | None) -> None:
    """
    Kills the child's process group and exits

    Args:
        proc (subprocess.Popen): The child process
        signum (int): The signal received
        frame (types.FrameType | None): The interrupted stack frame, unused

    Returns:
        None
    """

    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    sys.exit(143)


def main() -> None:
    """
    Runs the command, killing its process group when the time runs out

    Args:
        None

    Returns:
        None
    """

    secs = int(sys.argv[1])
    proc = subprocess.Popen(sys.argv[2:], start_new_session=True)

    signal.signal(signal.SIGTERM, partial(stop, proc))
    signal.signal(signal.SIGINT, partial(stop, proc))
    try:
        sys.exit(proc.wait(timeout=secs))
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        print(f"HARD TIMEOUT after {secs}s: {sys.argv[2]}", file=sys.stderr)
        sys.exit(124)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()