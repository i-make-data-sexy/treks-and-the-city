# ========================================================================
#   About This File
# ========================================================================

"""
Serves the app for the Content Security Policy walk.

Run through scripts/screenshot-diff/cleanenv.sh, so DATABASE_PATH and
the rest already point at the scratch database. Whatever header
services/security.py sends (none before step 10's policy lands) is
exactly what the walk tests, since decision 28a ships the policy
enforced from the start rather than report-only, unlike the AI
Strategy and Cloud Kingdom walks this one is modeled on.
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