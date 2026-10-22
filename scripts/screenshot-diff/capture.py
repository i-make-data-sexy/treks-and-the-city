# ========================================================================
#   About This File
# ========================================================================

"""
Screenshots every page once signed out and once signed in as admin.

Takes the base URL, the output folder, the window height, a clock time
in milliseconds, and the admin session cookie's value. Drives
Playwright's Chromium headlessly, aborts every third-party request
except fonts, the Leaflet/mark.js CDN, and the map's own tile server,
and replays recorded CDN responses byte for byte on the second side.
The browser clock is frozen, so a relative timestamp on the page (a
chat thread's "2 hours ago") draws the same both times. Next to each
image it records the footer's bottom edge and the window height, for
the pinned-footer check.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import hashlib
import json
import os
import sys
from pathlib      import Path
from urllib.parse import urlparse

# Third party
from playwright.sync_api import Browser, Page, Route, sync_playwright



# ========================================================================
#   Global Variables
# ========================================================================

BASE, OUT = sys.argv[1], Path(sys.argv[2])
HEIGHT, CLOCK_MS, ADMIN_COOKIE = int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]

WIDTHS        = [375, 768, 1024, 1440]

LOCAL_HOSTS   = {"127.0.0.1", "localhost"}
ALLOWED_HOSTS = LOCAL_HOSTS | {
    "fonts.googleapis.com", "fonts.gstatic.com",
    "cdnjs.cloudflare.com", "server.arcgisonline.com",
}

# Seeded by tests/fixtures/seed.py
PLACE_SLUG     = "fixture-brooklyn-roastery"
EDIT_LIST_SLUG = "fixture-coffee-shops"

PUBLIC_PAGES   = [
    ("home", "/"),
    ("map", "/map/"),
    ("listing", f"/listing/{PLACE_SLUG}/"),
    ("list-detail", f"/lists/{EDIT_LIST_SLUG}/"),
    ("login", "/auth/login/"),
    ("capture", "/capture/"),
    ("404", "/no-such-page/"),
]

# Manage-only pages, admin cookie only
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
    ("quick-add", "/manage/quick-add/"),
    ("chat-usage", "/manage/chat-usage/"),
    ("chat", "/chat/"),
    ("chat-history", "/chat/history/"),
]

# Freezes motion and the caret for matching renders
FREEZE_CSS    = ("*,*::before,*::after{transition:none!important;"
                 "animation:none!important;caret-color:transparent!important}")

OPEN_SECTIONS = ("document.querySelectorAll('details:not(.nav-manage)')"
                 ".forEach(d => d.open = true)")

# Waits up to 3s for every image to load
DECODE_IMAGES = """() => Promise.race([
    Promise.all([...document.images].map((img) => img.decode().catch(() => null))),
    new Promise((resolve) => setTimeout(resolve, 3000)),
])"""

# Where the footer ends, read once the page settles
FOOTER_METRICS = """() => {
    const f = document.querySelector('footer.app-footer');
    return {
        footer_bottom: f ? f.getBoundingClientRect().bottom : null,
        inner_height: window.innerHeight,
        doc_height: document.documentElement.scrollHeight,
    };
}"""

CDN_CACHE = OUT.parent / "cdn-cache"



# ========================================================================
#   Capturing a Page
# ========================================================================

def route_filter(route: Route) -> None:
    """
    Serves local requests, replays cached CDN responses, and aborts the rest

    Args:
        route (Route): The intercepted request

    Returns:
        None
    """

    url  = route.request.url
    host = urlparse(url).hostname or ""
    if host in LOCAL_HOSTS:
        if urlparse(url).path == "/sw.js":
            route.abort()
            return
        route.continue_()
        return
    if host not in ALLOWED_HOSTS:
        route.abort()
        return
    key = hashlib.sha256(url.encode()).hexdigest()
    body_path, meta_path = CDN_CACHE / key, CDN_CACHE / f"{key}.json"
    if not meta_path.exists():
        try:
            resp = route.fetch(timeout=15000)
        except Exception:
            route.abort()
            return
        body_path.write_bytes(resp.body())
        meta_path.write_text(json.dumps({"status": resp.status, "headers": resp.headers}))
    meta    = json.loads(meta_path.read_text())
    headers = {k: v for k, v in meta["headers"].items()
               if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")}
    route.fulfill(status=meta["status"], headers=headers, body=body_path.read_bytes())


def capture(browser: Browser, cookie: str | None, key: str, path: str, width: int) -> tuple:
    """
    Captures one page at one width and reads where its footer ends

    Args:
        browser (Browser): The launched browser
        cookie (str | None): The admin session cookie's value, or None for a visitor
        key (str): The capture's name and width, used for the file name
        path (str): The path to load
        width (int): The window width

    Returns:
        tuple: The note for the capture, and its footer metrics or None
    """

    # Bypasses CSP so the freeze CSS isn't blocked
    ctx = browser.new_context(viewport={"width": width, "height": HEIGHT},
                              device_scale_factor=1, reduced_motion="reduce",
                              timezone_id="UTC", locale="en-US",
                              bypass_csp=True)
    ctx.set_default_timeout(15000)
    ctx.route("**/*", route_filter)
    if cookie:
        ctx.add_cookies([{"name": "session", "value": cookie,
                          "domain": "127.0.0.1", "path": "/"}])
    page = ctx.new_page()
    page.clock.set_fixed_time(CLOCK_MS)
    metrics = None
    try:
        resp = page.goto(BASE + path, wait_until="networkidle", timeout=45000)
        page.add_style_tag(content=FREEZE_CSS)
        page.evaluate("document.fonts.ready")
        page.evaluate(OPEN_SECTIONS)
        page.wait_for_timeout(1500)

        # Half-drawn images differ between runs
        page.evaluate(DECODE_IMAGES)
        page.wait_for_timeout(500)
        metrics = page.evaluate(FOOTER_METRICS)
        page.screenshot(path=str(OUT / f"{key}.png"), full_page=True,
                        animations="disabled", caret="hide", timeout=20000)
        note = f'{resp.status if resp else "?"} {path}'
    except Exception as exc:
        note = f"ERROR {type(exc).__name__}: {str(exc)[:120]}"
    finally:
        ctx.close()
    return note, metrics



# ========================================================================
#   Running the Capture
# ========================================================================

def main() -> None:
    """
    Captures every page, signed out then signed in, into the output directory

    Args:
        None

    Returns:
        None
    """

    OUT.mkdir(parents=True, exist_ok=True)
    CDN_CACHE.mkdir(exist_ok=True)

    work = [(name, path, None) for name, path in PUBLIC_PAGES]
    work += [(f"{name}-signed-in", path, ADMIN_COOKIE) for name, path in PUBLIC_PAGES]
    work += [(name, path, ADMIN_COOKIE) for name, path in ADMIN_PAGES]

    notes, metrics = {}, {}
    with sync_playwright() as p:
        # Rasterizer flags, so two runs draw identical text
        browser = p.chromium.launch(headless=True, args=[
            "--force-color-profile=srgb", "--disable-gpu", "--font-render-hinting=none",
            "--disable-lcd-text", "--disable-font-subpixel-positioning",
            "--disable-skia-runtime-opts", "--disable-partial-raster",
            "--disable-checker-imaging", "--disable-threaded-animation",
            "--disable-threaded-scrolling", "--disable-renderer-backgrounding",
            "--force-device-scale-factor=1", "--disable-features=PaintHolding"])
        for name, path, cookie in work:
            for width in WIDTHS:
                key = f"{name}@{width}"
                notes[key], metrics[key] = capture(browser, cookie, key, path, width)
            print(name, notes.get(f"{name}@{WIDTHS[-1]}"), flush=True)
            (OUT / "_notes.json").write_text(json.dumps(notes, indent=1))
            (OUT / "_footer.json").write_text(json.dumps(metrics, indent=1))

    # Exit hard, as Chrome can hang on shutdown
    os._exit(0)



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    main()