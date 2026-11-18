# ========================================================================
#   About This File
# ========================================================================

"""
Security headers, the Content Security Policy, and CSRF protection
applied to every response.

All three are wired through one register_security(app) call from
create_app(), rather than each living wherever the next refactor
happens to put app-level setup, so a later reorganization of app.py
(see docs/standards-cleanup/f7-python-structure.md) finds no security
code of its own to go hunt down and move. The app loads no Google Tag
Manager or other analytics, so the policy needs no per-request nonce.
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

# One directive per entry
CSP_DIRECTIVES = [
    "default-src 'self'",
    "script-src 'self' https://cdnjs.cloudflare.com",
    "style-src 'self' https://cdnjs.cloudflare.com",
    "img-src 'self' data: https://server.arcgisonline.com",
    "font-src 'self'",
    "connect-src 'self'",
    "worker-src 'self'",
    "manifest-src 'self'",
    "form-action 'self'",
    "base-uri 'self'",
    "object-src 'none'",
    "frame-ancestors 'self'",
]

# Enforced, not report-only, per decision 28a
CSP_HEADER_NAME = "Content-Security-Policy"



# ========================================================================
#   Security Headers
# ========================================================================

def register_security(app: Flask) -> None:
    """
    Turns on CSRF protection and adds the security response headers

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    csrf.init_app(app)
    _register_headers(app)


def build_csp() -> str:
    """
    Joins the policy's directives into one header value

    Args:
        None

    Returns:
        str: The header value
    """

    return "; ".join(CSP_DIRECTIVES)


def _register_headers(app: Flask) -> None:
    """
    Adds the baseline security response headers and the Content Security Policy to every page

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.after_request
    def add_security_headers(response: Response) -> Response:
        """
        Sets X-Content-Type-Options, X-Frame-Options, Referrer-Policy, and the Content Security Policy

        Args:
            response (Response): The response about to go out

        Returns:
            Response: The same response, headers added
        """

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(CSP_HEADER_NAME, build_csp())

        return response