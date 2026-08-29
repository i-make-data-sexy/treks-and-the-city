/* ========================================================================
   Service worker

   Gives the app its offline shell and its home screen behavior. Strategy
   is deliberately simple. Static assets are cached and served cache-first
   so the app opens instantly. Pages and API calls go to the network first
   and fall back to the cache, so you never see stale search results but
   you still get something useful on the subway.
   ======================================================================== */

const CACHE_NAME = "treks-v2";

const SHELL_ASSETS = [
    "/",
    "/static/css/variables.css",
    "/static/css/app.css",
    "/static/js/app.js",
    "/manifest.webmanifest"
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

    // Icons and images never change, so serving them from cache is free
    // speed. Stylesheets and scripts DO change, and serving those from
    // cache means an edit never reaches the browser, which looks exactly
    // like the feature not working.
    if (/\.(png|jpg|jpeg|svg|webp|ico|woff2?)$/i.test(url.pathname)) {
        event.respondWith(cacheFirst(request));
        return;
    }

    event.respondWith(networkFirst(request));
});


/**
 * Serves an asset from cache, falling back to the network and caching it.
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
 */
function networkFirst(request) {
    return fetch(request)
        .then((response) => {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
            return response;
        })
        .catch(() => caches.match(request).then((cached) => {
            return cached || caches.match("/");
        }));
}
