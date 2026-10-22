# ========================================================================
#   About This File
# ========================================================================

"""
Starts the app on a given port for the screenshot-diff harness.

Run through cleanenv.sh, so DATABASE_PATH and the rest already point at
the scratch database. Debug and the reloader are both off: the
reloader forks a second process, and a filesystem watch has no reason
to fire inside a detached worktree the harness never edits.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys

# Local
from app import create_app



# ========================================================================
#   Entry Point
# ========================================================================

def main() -> None:
    """
    Builds the app and serves it on the given port

    Args:
        None

    Returns:
        None
    """

    port = int(sys.argv[1])
    app  = create_app()
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()