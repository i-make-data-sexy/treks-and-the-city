# ========================================================================
#   About This File
# ========================================================================

"""
Visits every page with Chrome and records each Content Security Policy
violation and every external host reached.

Usage: walk.py <base url> <chat cookie> <admin cookie> <report json>

The pages come from routes.py: the public ones signed out, as the
"chat" role, and as the "admin" role; the login-only ones as "chat" and
"admin"; the admin-only ones as "admin" only, since another role just
redirects to the login page. Every violation fires a
securitypolicyviolation event and a console message, whether the
policy blocks or only reports, so this list is exactly what the policy
costs a page. JavaScript errors are recorded too, to catch a script
that stops working once something it needs is refused.

Nothing is aborted, so a run with no policy yet lists every external
host the pages actually reach, which scripts/csp-walk/run.sh prints as
a summary. Runs locally only, since Cloudflare blocks automated
browsers on staging and production.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import os
import sys
from pathlib      import Path
from urllib.parse import urlparse

# Third party
from playwright.sync_api import Browser, BrowserContext, Page, Route, sync_playwright

# Local
from routes import ADMIN_PAGES, LOGIN_PAGES, PUBLIC_PAGES



# ========================================================================
#   Global Variables
# ========================================================================

VIEWPORT          = {"width": 1280, "height": 900}
PAGE_LOAD_MS      = 30000
SETTLE_MS         = 1500

# Reports each violation to window.__tcCsp
LISTENER = """
document.addEventListener('securitypolicyviolation', function (e) {
  try {
    window.__tcCsp({directive: e.effectiveDirective, blocked: e.blockedURI,
                    source: e.sourceFile, line: e.lineNumber,
                    sample: e.sample, disposition: e.disposition});
  } catch (err) {}
});
"""



# ========================================================================
#   Arguments
# ========================================================================

def parse_args() -> tuple:
    """
    Reads the base URL, the two role cookies, and the report path from the command line

    Args:
        None

    Returns:
        tuple: The base URL, a role-to-cookie dict, and the report Path
    """

    base    = sys.argv[1]
    cookies = {"chat": sys.argv[2], "admin": sys.argv[3]}
    report  = Path(sys.argv[4])

    return base, cookies, report



# ========================================================================
#   Building the Visit List
# ========================================================================

def build_visits() -> list:
    """
    Lists every (name, path, role) visit the walk makes

    Args:
        None

    Returns:
        list: One (name, path, role) tuple per visit; role is None, "chat", or "admin"
    """

    visits = []

    for name, path in PUBLIC_PAGES:
        visits.append((name, path, None))
        visits.append((f"{name}-chat", path, "chat"))
        visits.append((f"{name}-admin", path, "admin"))

    for name, path in LOGIN_PAGES:
        visits.append((f"{name}-chat", path, "chat"))
        visits.append((f"{name}-admin", path, "admin"))

    for name, path in ADMIN_PAGES:
        visits.append((f"{name}-admin", path, "admin"))

    return visits



# ========================================================================
#   Request Routing
# ========================================================================

def route_filter(route: Route, entry: dict) -> None:
    """
    Lets every request through, recording the host it reached

    entry is bound by a closure in open_context, since Playwright's own second positional argument would overwrite a default one.

    Args:
        route (Route): The intercepted request
        entry (dict): The report entry to record the host into

    Returns:
        None
    """

    host = urlparse(route.request.url).hostname or ""
    if host and host not in entry["hosts"]:
        entry["hosts"].append(host)

    route.continue_()



# ========================================================================
#   Visiting a Page
# ========================================================================

def open_context(browser: Browser, entry: dict) -> BrowserContext:
    """
    Opens a fresh browser context that records violations into the entry

    Args:
        browser (Browser): The running Chromium
        entry (dict): The report entry the context writes into

    Returns:
        BrowserContext: The configured context
    """

    def handle_route(route: Route, *_extra: object) -> None:
        """
        Forwards the route to route_filter, swallowing Playwright's own request argument

        Args:
            route (Route): The intercepted request
            *_extra (object): Playwright's own request argument, unused

        Returns:
            None
        """

        route_filter(route, entry)

    def handle_violation(_source: Page, violation: dict) -> None:
        """
        Appends one violation reported from the page into the entry

        Args:
            _source (Page): The page that reported it, unused
            violation (dict): The violation details

        Returns:
            None
        """

        entry["violations"].append(violation)

    ctx = browser.new_context(viewport=VIEWPORT)
    ctx.set_default_timeout(PAGE_LOAD_MS)
    ctx.expose_binding("__tcCsp", handle_violation)
    ctx.add_init_script(LISTENER)
    ctx.route("**/*", handle_route)

    return ctx


def watch_page(page: Page, entry: dict) -> None:
    """
    Records policy console messages and uncaught JavaScript errors into the entry

    Args:
        page (Page): The page to watch
        entry (dict): The report entry to write into

    Returns:
        None
    """

    page.on(
        "console",
        lambda m, e=entry: e["console"].append(m.text) if "Content Security Policy" in m.text else None,
    )
    page.on("pageerror", lambda err, e=entry: e["errors"].append(str(err)[:200]))


def visit_page(browser: Browser, base: str, name: str, path: str, role: str, cookies: dict) -> dict:
    """
    Loads one page under one role and returns what was recorded

    Args:
        browser (Browser): The running Chromium
        base (str): The base URL of the server
        name (str): The name used in the report
        path (str): The path to load
        role (str): "chat", "admin", or None for signed out
        cookies (dict): The role-to-cookie-value map

    Returns:
        dict: The report entry with its hosts, violations, console messages, errors, and status
    """

    entry = {
        "page":       name,
        "path":       path,
        "role":       role,
        "hosts":      [],
        "violations": [],
        "console":    [],
        "errors":     [],
    }

    ctx = open_context(browser, entry)
    if role:
        ctx.add_cookies([{"name": "session", "value": cookies[role],
                          "domain": "127.0.0.1", "path": "/"}])

    page = ctx.new_page()
    watch_page(page, entry)

    try:
        resp = page.goto(base + path, wait_until="load", timeout=PAGE_LOAD_MS)
        page.wait_for_timeout(SETTLE_MS)
        entry["status"] = resp.status if resp else None
    except Exception as exc:
        entry["errors"].append(f"WALK {type(exc).__name__}: {str(exc)[:160]}")
    finally:
        ctx.close()

    return entry


def print_result(entry: dict) -> None:
    """
    Prints one line saying whether the visit was clean

    Args:
        entry (dict): The report entry for the visit

    Returns:
        None
    """

    found = entry["violations"] or entry["console"] or entry["errors"]
    flag  = "CHECK" if found else "CLEAN"

    print(f"{flag:5} {entry['page']:16} {entry.get('status')} {entry['path']}", flush=True)



# ========================================================================
#   The Walk
# ========================================================================

def main() -> None:
    """
    Walks every page under every role and writes the hosts, violations, and errors to the report

    Args:
        None

    Returns:
        None
    """

    base, cookies, report = parse_args()
    results               = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        for name, path, role in build_visits():
            entry = visit_page(browser, base, name, path, role, cookies)

            print_result(entry)
            results.append(entry)

    report.write_text(json.dumps(results, indent=1))

    # Skip Chrome's slow shutdown
    os._exit(0)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()