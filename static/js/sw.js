/* ========================================================================
     About This File
   ======================================================================== */

/* The service worker. Precaches the app shell so it works offline, then
   serves images from cache and everything else from the network first. */



/* ========================================================================
     Service worker
   ======================================================================== */

const CACHE_NAME = "treks-v10";

const SCOPE = self.registration.scope;

const SHELL_ASSETS = [
    SCOPE,
    SCOPE + "static/css/variables.css",
    SCOPE + "static/css/base.css",
    SCOPE + "static/css/filters.css",
    SCOPE + "static/css/results.css",
    SCOPE + "static/css/quick-add.css",
    SCOPE + "static/css/tagging.css",
    SCOPE + "static/css/maps.css",
    SCOPE + "static/css/controls.css",
    SCOPE + "static/css/detail.css",
    SCOPE + "static/css/header.css",
    SCOPE + "static/css/pages.css",
    SCOPE + "static/js/search-controls.js",
    SCOPE + "static/js/filters.js",
    SCOPE + "static/js/tagging.js",
    SCOPE + "static/js/map-tiles.js",
    SCOPE + "static/js/map.js",
    SCOPE + "static/js/options-panel.js",
    SCOPE + "static/js/filter-chips.js",
    SCOPE + "static/js/manage.js",
    SCOPE + "static/img/logo-v5.png",
    SCOPE + "manifest.webmanifest"
];


/* ================================================
     Lifecycle
   ================================================ */

self.addEventListener("install", (event) => {
    // Pre-caches the shell for the first offline open
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then((cache) => cache.addAll(SHELL_ASSETS))
            .then(() => self.skipWaiting())
    );
});

self.addEventListener("activate", (event) => {
    // Drops caches from older versions so updates apply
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

    // Leaves alone anything that changes server state
    if (request.method !== "GET") {
        return;
    }

    const url = new URL(request.url);

    // Our own origin only; the rest passes through
    if (url.origin !== self.location.origin) {
        return;
    }

    if (/\.(png|jpg|jpeg|svg|webp|ico|woff2?)$/i.test(url.pathname)) {
        event.respondWith(cacheFirst(request));
        return;
    }

    event.respondWith(networkFirst(request));
});

// Serves from cache, fetching and caching on a miss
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

// Falls back to cache when the network is offline
function networkFirst(request) {
    // Forwards referrer; fetch() would default it away
    return fetch(request, { cache: "no-store", referrer: request.referrer })
        .then((response) => {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
            return response;
        })
        // ignoreSearch matches past the ?v= cache-buster
        .catch(() => caches.match(request, { ignoreSearch: true }).then((cached) => {
            return cached || caches.match(SCOPE);
        }));
}