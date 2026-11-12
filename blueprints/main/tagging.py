# ========================================================================
#   About This File
# ========================================================================

"""
The tagging blueprint and the admin lock on its management routes. Its
routes live in the *_routes.py files beside it, which app.py imports
before registering the blueprint.
"""



# ========================================================================
#   Imports
# ========================================================================

# Third party
from flask import Blueprint, request, Response

# Local
from services.auth import require_admin



# ========================================================================
#   Global Variables
# ========================================================================

tagging_bp        = Blueprint("tagging", __name__)

_PUBLIC_ENDPOINTS = {
    "tagging.list_detail",
    "tagging.map_view",
    "tagging.legacy_map_filter_paths",
    "tagging.walk_view",
}



# ========================================================================
#   Access Control
# ========================================================================

@tagging_bp.before_request
def _require_login_for_management() -> Response:
    """
    Locks every management route on this blueprint behind the admin role

    Args:
        None

    Returns:
        Response: A redirect or JSON error response, otherwise None (Flask treats a before_request returning None as "carry on")
    """

    if request.endpoint in _PUBLIC_ENDPOINTS:
        return None

    return require_admin()