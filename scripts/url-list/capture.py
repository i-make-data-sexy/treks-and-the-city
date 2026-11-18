# ========================================================================
#   About This File
# ========================================================================

"""
Captures the app's URL behavior as one JSON snapshot, for a before-and-
after comparison.

For each of a fixed list of GET checks (every route the step 1 suite
knows, plus the sitemap, a filtered search, a place permalink, the
404, the login page, and a signed-in page), records the status code,
the Location header on a redirect, and, for an HTML page, its
canonical href, its og:url content, and its robots content.

Stdlib only, so it runs with the bare python3 already on the server
with no venv. Hits the target with http.client directly (not
urllib.request) so a redirect is reported rather than followed, and
sets the Host header explicitly so canonical_url() builds the right
absolute URL on a server reached through a spoofed Host, matching the
README's own health-check curl calls.

Usage:
    python3 capture.py <base-url> [--host HOST] [--prefix PREFIX]
                        [--admin-cookie VALUE] [--chat-cookie VALUE]
                        [--out PATH]

<base-url> is e.g. http://127.0.0.1:5099 locally or
http://127.0.0.1:8028 on a server over SSH. Pass
--prefix /tools/treks-and-the-city against gunicorn directly, since it
expects the request path already mounted the way nginx would send it;
leave it unset for a local app.run() server, which has no SCRIPT_NAME.
With no --out, the JSON prints to stdout.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import argparse
import json
import re
import sys
from http.client import HTTPConnection, HTTPSConnection
from urllib.parse import urlsplit



# ========================================================================
#   The Fixed URL List
# ========================================================================

# Slugs shared by every environment's places.db
PLACE = "125-carder-rd"
LIST  = "chat-finds"
TAG   = "alcohol"
WALK  = "midtown-holiday-walk"

# Each check's label, path, and cookie role
URL_CHECKS = [
    ("home",                    "/",                            None),
    ("home-signed-in",          "/",                            "admin"),
    ("map",                     "/map/",                        None),
    ("map-no-slash",            "/map",                         None),
    ("sitemap",                 "/sitemap.xml",                 None),
    ("manifest",                "/manifest.webmanifest",        None),
    ("service-worker",          "/sw.js",                       None),
    ("404",                     "/no-such-page/",               None),
    ("login",                   "/auth/login/",                 None),
    ("listing",                 f"/listing/{PLACE}/",           None),
    ("listing-edit",            f"/listing/{PLACE}/edit",       "admin"),
    ("filtered-search-list",     f"/?list={LIST}",               None),
    ("filtered-search-list-tag", f"/?list={LIST}&tag={TAG}",     None),
    ("legacy-list",              f"/list/{LIST}/",               None),
    ("legacy-list-tag",          f"/list/{LIST}/tag/{TAG}/",     None),
    ("legacy-tag",               f"/tag/{TAG}/",                 None),
    ("legacy-map-tag",           f"/map/tag/{TAG}/",             None),
    ("legacy-map-list-tag",      f"/map/list/{LIST}/tag/{TAG}/", None),
    ("legacy-place",             f"/place/{PLACE}/",             None),
    ("list-redirect",            f"/lists/{LIST}/",              None),
    ("capture-signed-out",       "/capture/",                    None),
    ("closures",                 "/closures/",                   "admin"),
    ("lists-picker",             "/lists/",                      "admin"),
    ("edit-list",                f"/lists/{LIST}/edit/",         "admin"),
    ("review",                   "/review/",                     "admin"),
    ("tags",                     "/tags/",                       "admin"),
    ("quick-add",                "/manage/quick-add/",           "admin"),
    ("chat-usage",                "/manage/chat-usage/",         "admin"),
    ("import",                    "/import/",                    "admin"),
    ("no-pin",                    "/admin/no-pin/",               "admin"),
    ("link-sweep",                "/admin/link-sweep/",           "admin"),
    ("walks",                     "/walks/",                      None),
    ("walk-view",                 f"/walks/{WALK}/",              None),
    ("walk-edit",                 f"/walks/{WALK}/edit/",         "admin"),
    ("chat",                      "/chat/",                       "admin"),
    ("chat-history",              "/chat/history/",              "admin"),
]



# ========================================================================
#   One Request
# ========================================================================

def fetch(base_url: str, path: str, host: str, cookie: str, prefix: str) -> dict:
    """
    GETs one path without following a redirect, and reads back what matters

    Args:
        base_url (str): The scheme and authority to connect to, e.g. http://127.0.0.1:8028
        path (str): The request path, with any query string
        host (str): The Host header to send, or "" to send the base_url's own
        cookie (str): The "session" cookie value to send, or "" to send none
        prefix (str): Prepended to the request path (e.g. /tools/treks-and-the-city), since gunicorn hit directly expects the mounted path, not the bare one nginx would strip

    Returns:
        dict: status, location, canonical, og_url, and robots, each None when absent
    """

    parts    = urlsplit(base_url)
    conn_cls = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    conn     = conn_cls(parts.hostname, parts.port)

    headers = {"Host": host or parts.netloc}
    if cookie:
        headers["Cookie"] = f"session={cookie}"

    conn.request("GET", prefix + path, headers=headers)
    resp = conn.getresponse()
    body = resp.read().decode("utf-8", errors="replace")
    conn.close()

    def meta(pattern: str) -> str | None:
        """
        Pulls one attribute's value out of the response body, or None

        Args:
            pattern (str): A regex with one capture group for the value

        Returns:
            str | None: The captured value, or None when the pattern does not match
        """

        found = re.search(pattern, body)
        return found.group(1) if found else None

    return {
        "status":    resp.status,
        "location":  resp.getheader("Location"),
        "canonical": meta(r'rel="canonical" href="([^"]*)"'),
        "og_url":    meta(r'property="og:url" content="([^"]*)"'),
        "robots":    meta(r'name="robots" content="([^"]*)"'),
    }



# ========================================================================
#   Entry Point
# ========================================================================

def main() -> None:
    """
    Captures every check in URL_CHECKS and writes the result as JSON

    Args:
        None

    Returns:
        None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("--host",         default="")
    parser.add_argument("--prefix",       default="")
    parser.add_argument("--admin-cookie", default="")
    parser.add_argument("--chat-cookie",  default="")
    parser.add_argument("--out",          default="")
    args = parser.parse_args()

    cookies = {"admin": args.admin_cookie, "chat": args.chat_cookie}

    results = []
    for label, path, role in URL_CHECKS:
        cookie = cookies.get(role, "") if role else ""
        if role and not cookie:
            results.append({"label": label, "path": path, "skipped": "no cookie supplied"})
            continue
        row = fetch(args.base_url, path, args.host, cookie, args.prefix)
        results.append({"label": label, "path": path, **row})

    output = json.dumps(results, indent=2)
    if args.out:
        with open(args.out, "w") as handle:
            handle.write(output + "\n")
    else:
        print(output)


if __name__ == "__main__":
    main()