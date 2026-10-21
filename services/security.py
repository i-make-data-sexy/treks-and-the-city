"""
Security headers and CSRF protection applied to every response.

Both are wired through one register_security(app) call from
create_app(), rather than each living wherever the next refactor
happens to put app-level setup, so a later reorganization of app.py
(see docs/standards-cleanup/f7-python-structure.md) finds no security
code of its own to go hunt down and move.
"""

from flask_wtf import CSRFProtect

csrf = CSRFProtect()


def register_security(app):
    """
    Turns on CSRF protection and adds the baseline security response headers

    Args:
        app (Flask): The application instance

    Returns:
        None
    """
    csrf.init_app(app)
    _register_headers(app)


def _register_headers(app):
    """
    Adds the baseline security response headers to every page

    Args:
        app (Flask): The application instance

    Returns:
        None
    """

    @app.after_request
    def add_security_headers(response):
        """
        Sets X-Content-Type-Options, X-Frame-Options, and Referrer-Policy

        setdefault() leaves any header a route already set on its own
        alone, so this can never clobber a more specific choice a view
        makes for itself. Runs on every response, including the 404 and
        other error pages, since those are just another response from
        this same after_request hook.

        The Content Security Policy itself waits for a later step; see
        docs/standards-cleanup/10-csp.md.

        Args:
            response (Response): The response about to go out

        Returns:
            Response: The same response, headers added
        """
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        return response
