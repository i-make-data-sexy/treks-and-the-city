# ========================================================================
#   About This File
# ========================================================================

"""
Security headers and CSRF protection applied to every response.

Both are wired through one register_security(app) call from
create_app(), rather than each living wherever the next refactor
happens to put app-level setup, so a later reorganization of app.py
(see docs/standards-cleanup/f7-python-structure.md) finds no security
code of its own to go hunt down and move.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask     import Flask, Response
from flask_wtf import CSRFProtect



# ========================================================================
#   Global Variables
# ========================================================================

csrf = CSRFProtect()



# ========================================================================
#   Security Headers
# ========================================================================

def register_security(app: Flask) -> None:
    """
    Turns on CSRF protection and adds the baseline security response headers

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    csrf.init_app(app)
    _register_headers(app)


def _register_headers(app: Flask) -> None:
    """
    Adds the baseline security response headers to every page

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.after_request
    def add_security_headers(response: Response) -> Response:
        """
        Sets X-Content-Type-Options, X-Frame-Options, and Referrer-Policy

        Args:
            response (Response): The response about to go out

        Returns:
            Response: The same response, headers added
        """

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        return response