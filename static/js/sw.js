/* ========================================================================
     Service worker
   ======================================================================== */

/* Gives the app its offline shell and its home screen behavior. Strategy
   is deliberately simple. Static assets are cached and served cache-first
   so the app opens instantly. Pages and API calls go to the network first
   and fall back to the cache, so you never see stale search results but
   you still get something useful on the subway. */

/* Bumped so this file is byte-different from what's already installed,
   which is what makes a browser notice an update is available at all and
   run through install/activate (which deletes every cache but this
   one). The fetch handler below has been network-first for CSS/JS for a
   while, so this shouldn't be needed going forward; it's a one-time
   nudge for anyone whose install predates that and is still stuck on
   whatever it cached before.

   v7 bypasses the browser's own HTTP cache on every network-first fetch
   (see networkFirst below), so bump again here to push that out to
   phones already running v6: "network-first" only means something if
   the fetch it makes actually reaches the network, and one call site
   wasn't (see that function's own comment for the bug this closes).

   v8 fixes networkFirst dropping the Referer header on every page
   navigation (see that function's comment) — bump again so phones
   already running v7 pick up the fix. */
const CACHE_NAME = "treks-v8";

/* A service worker has no document to read the app-prefix meta tag from,
   so it derives the same prefix from its own registration scope instead
   (app.js registers with scope APP_PREFIX + "/"). Locally that scope is
   just "/"; on staging/prod it's "/tools/treks-and-the-city/". Building
   every shell URL off it keeps the precache hitting this app rather than
   the domain root once deployed behind the path prefix. */
const SCOPE = self.registration.scope;

const SHELL_ASSETS = [
    SCOPE,
    SCOPE + "static/css/variables.css",
    SCOPE + "static/css/app.css",
    SCOPE + "static/js/app.js",
    SCOPE + "static/img/logo-v5.png",
    SCOPE + "manifest.webmanifest"
];


/* ================================================
     Lifecycle
   ================================================ */

self.addEventListener("install", (event) => {
    // Pre-cache the shell so the first offline open still renders
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then((cache) => cache.addAll(SHELL_ASSETS))
            .then(() => self.skipWaiting())
    );
});

self.addEventListener("activate", (event) => {
    // Drop caches from older versions so updates actually take effect
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(
                keys.filter((key) => key !== CACHE_NAME)
                    .map((key) => caches.delete(key))
            ))
            .then(() => self.clients.claim())
    );
});


/* ================================================
     Fetch strategy
   ================================================ */

self.addEventListener("fetch", (event) => {
    const request = event.request;

    // Never interfere with anything that changes server state
    if (request.method !== "GET") {
        return;
    }

    const url = new URL(request.url);

    // Only handle our own origin, so map tiles and APIs pass straight through
    if (url.origin !== self.location.origin) {
        return;
    }

    /* Icons and images never change, so serving them from cache is free
       speed. Stylesheets and scripts DO change, and serving those from
       cache means an edit never reaches the browser, which looks exactly
       like the feature not working. */
    if (/\.(png|jpg|jpeg|svg|webp|ico|woff2?)$/i.test(url.pathname)) {
        event.respondWith(cacheFirst(request));
        return;
    }

    event.respondWith(networkFirst(request));
});


/**
 * Serves an asset from cache, falling back to the network and caching it
 */
function cacheFirst(request) {
    return caches.match(request).then((cached) => {
        if (cached) {
            return cached;
        }

        return fetch(request).then((response) => {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
            return response;
        });
    });
}


/**
 * Fetches from the network, falling back to the cached copy when offline.
 *
 * Every asset in SHELL_ASSETS is precached under its bare path, but
 * app.py appends a "?v=<mtime>" cache-buster to every static_url() link
 * (see register_static_versioning), so the live request for app.css or
 * variables.css never has the same URL as the precached one. An exact
 * match here would always miss, fall through to the "/" page fallback,
 * and hand back an HTML document for what was requested as CSS, which
 * renders as a totally unstyled page. Matching with ignoreSearch finds
 * the shell asset regardless of its version query string.
 *
 * "Network first" only works if the fetch it makes actually leaves the
 * device. A bare fetch(request) is still allowed to be answered straight
 * out of the browser's own HTTP cache (a layer this handler never sees or
 * controls) whenever that cache considers the prior response still
 * fresh, since app.py sends no Cache-Control on a page route to say
 * otherwise. That let a phone open a listing page, silently get a
 * browser-cached copy from before a note was edited elsewhere, and show
 * the old note indefinitely with nothing to signal it was stale: no
 * offline banner, no failed request, just quietly wrong content one tap
 * of "add a note" away from looking unrelated to this. cache: "no-store"
 * forces this fetch specifically to hit the network and skip writing to
 * (or reading from) that HTTP cache, so every page and API call this app
 * makes is provably live, and the explicit catch below remains the only
 * path back to the offline shell.
 *
 * Passing a second argument to fetch() when the first argument is a
 * Request object builds a brand-new Request rather than reusing the
 * original one, and that new Request's referrer defaults to "client"
 * unless init.referrer says otherwise. Without forwarding it explicitly,
 * every navigation this service worker intercepts (filtered search page
 * -> a listing page included) reached the server with no usable Referer,
 * which is what made "Back to search results" on a listing page quietly
 * fall back to "Back to home" instead.
 */
function networkFirst(request) {
    return fetch(request, { cache: "no-store", referrer: request.referrer })
        .then((response) => {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
            return response;
        })
        .catch(() => caches.match(request, { ignoreSearch: true }).then((cached) => {
            return cached || caches.match(SCOPE);
        }));
}
