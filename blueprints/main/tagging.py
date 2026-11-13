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
from flask import Blueprint, redirect, request, Response, url_for

# Local
from services.auth       import require_admin
from services.db         import get_db
from services.list_slugs import current_slug
from services.walks      import current_walk_slug



# ========================================================================
#   Global Variables
# ========================================================================

tagging_bp        = Blueprint("tagging", __name__)

_PUBLIC_ENDPOINTS = {
    "tagging.list_detail",
    "tagging.map_view",
    "tagging.legacy_map_filter_paths",
    "tagging.walks_index",
    "tagging.walk_view",
    "tagging.legacy_walk_view",
}

_RENAMED_SLUG_RULES = {
    "/walks/<slug>/": current_walk_slug,
    "/lists/<slug>/": current_slug,
}



# ========================================================================
#   Renamed Lists and Walks
# ========================================================================

@tagging_bp.before_request
def _follow_renamed_slug() -> Response:
    """
    Sends an old list or walk URL on to its current one

    Args:
        None

    Returns:
        Response: A redirect when the slug is an old one, otherwise None
    """

    rule = request.url_rule.rule if request.url_rule else ""
    slug = (request.view_args or {}).get("slug")

    if not slug or request.endpoint == "tagging.legacy_walk_view":
        return None

    resolve = next((fn for prefix, fn in _RENAMED_SLUG_RULES.items() if prefix in rule), None)
    if not resolve:
        return None

    now = resolve(get_db(), slug)
    if not now or now == slug:
        return None

    target = url_for(request.endpoint, **dict(request.view_args, slug=now))
    if request.query_string:
        target += "?" + request.query_string.decode()

    return redirect(target, code=301 if request.method == "GET" else 307)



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