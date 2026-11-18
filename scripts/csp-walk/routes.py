# ========================================================================
#   About This File
# ========================================================================

"""
The pages the Content Security Policy walk visits.

Mirrors scripts/screenshot-diff/capture.py's own page list and fixture
slugs, kept separately here rather than imported, since that module
reads sys.argv at the top level and is not meant to be imported. Keep
the two lists in step by hand when a page is added or removed.
"""



# ========================================================================
#   Global Variables
# ========================================================================

# Seeded by tests/fixtures/seed.py
PLACE_SLUG     = "fixture-brooklyn-roastery"
EDIT_LIST_SLUG = "fixture-coffee-shops"

# Walked signed out and as both roles
PUBLIC_PAGES = [
    ("home", "/"),
    ("map", "/map/"),
    ("listing", f"/listing/{PLACE_SLUG}/"),
    ("list-detail", f"/lists/{EDIT_LIST_SLUG}/"),
    ("login", "/auth/login/"),
    ("capture", "/capture/"),
    ("404", "/no-such-page/"),
]

# Open to either role; walked as both
LOGIN_PAGES = [
    ("quick-add", "/manage/quick-add/"),
    ("chat-usage", "/manage/chat-usage/"),
    ("chat", "/chat/"),
    ("chat-history", "/chat/history/"),
]

# Admin-only; the other role just redirects to login
ADMIN_PAGES = [
    ("lists", "/lists/"),
    ("edit-list", f"/lists/{EDIT_LIST_SLUG}/edit/"),
    ("tags", "/tags/"),
    ("tag-place", f"/listing/{PLACE_SLUG}/edit"),
    ("review", "/review/"),
    ("closures", "/closures/"),
    ("no-pin", "/admin/no-pin/"),
    ("link-sweep", "/admin/link-sweep/"),
    ("import", "/import/"),
]