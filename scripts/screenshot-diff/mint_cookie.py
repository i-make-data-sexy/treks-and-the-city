# ========================================================================
#   About This File
# ========================================================================

"""
Mints a signed session cookie for a role, with no browser involved.

The app has no username/password login to drive from Playwright; every
admin session starts at Google. Run through cleanenv.sh so this reads
the same SECRET_KEY the server it will be handed to is also running
with, which is what makes a cookie minted here pass that server's own
signature check. Prints the cookie value alone, so a caller can read
it straight off stdout.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import sys

# Local
from app import create_app



# ========================================================================
#   Minting the Cookie
# ========================================================================

def main() -> None:
    """
    Prints a session cookie signed for the given role

    Args:
        None

    Returns:
        None
    """

    role = sys.argv[1]
    app  = create_app()
    with app.test_request_context():
        from flask import session

        session["role"] = role
        serializer      = app.session_interface.get_signing_serializer(app)
        print(serializer.dumps(dict(session)))



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()