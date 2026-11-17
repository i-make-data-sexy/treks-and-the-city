/* ========================================================================
     About This File
   ======================================================================== */

/* The results map: pins, the pin modal, include and exclude, and search
   this area. The Select area tool lives in map-lasso.js. One IIFE.

   base.html loads this script before every other pin-drawing script
   (walk-map.js, chat-results-view.js, options-panel.js), so cssToken()
   is a plain global here and those scripts call it without redefining
   it. Pin colors stay literal once read, since Leaflet paints an SVG
   with no stylesheet attached. */



/* ========================================================================
     Design Tokens
   ======================================================================== */

function cssToken(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}



/* ========================================================================
     Map view
   ======================================================================== */

(function () {
    "use strict";

    var view = document.querySelector("[data-mapview]");

    if (!view) {
        return;
    }

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    // Touch check, same idiom used elsewhere
    var isTouchDevice = !!(window.matchMedia
        && window.matchMedia("(hover: none), (pointer: coarse)").matches);

    var host           = document.getElementById("list-map");
    var data           = document.getElementById("map-data");
    var nearPointData  = document.getElementById("near-point");
    var mapViewData    = document.getElementById("map-view");
    var markers        = {};
    var map            = null;

    var showingEl    = view.querySelector("[data-showing-count]");
    var showingCount = showingEl
        ? parseInt(showingEl.getAttribute("data-count"), 10) || 0
        : 0;

    var nearPoint = null;
    if (nearPointData) {
        try {
            nearPoint = JSON.parse(nearPointData.textContent) || null;
        } catch (error) {
            nearPoint = null;
        }
    }

    var mapView = null;
    if (mapViewData) {
        try {
            mapView = JSON.parse(mapViewData.textContent) || null;
        } catch (error) {
            mapView = null;
        }
    }

    var IN_COLOR  = cssToken("--color-navy");
    var OUT_COLOR = cssToken("--color-maps-pin-out");

    var NEAR_ME_COLOR = cssToken("--color-gold");
    var GOLD          = cssToken("--color-gold");
    var GOLD_STROKE   = cssToken("--color-maps-pin-focus-stroke");

    var SELECTION_COLOR = cssToken("--color-violet");

    // The near-me pin's center dot
    var WHITE = cssToken("--color-white");

    // Shared with map-lasso.js
    var selectionIds = new Set();


    /* ================================================
         Drawing
       ================================================ */

    function escapeHtml(text) {
        var div = document.createElement("div");
        div.textContent = text || "";
        return div.innerHTML;
    }

    // A pin's hover tooltip: name, rating, and price
    function pinTooltipHtml(place) {
        var html = '<span class="pin-tip-name">' + escapeHtml(place.name) + "</span>";
        if (place.rating_caption) {
            html += '<span class="pin-tip-rating">&#9733; ' + escapeHtml(place.rating_caption) + "</span>";
        }
        if (place.price_display) {
            html += '<span class="pin-tip-price">' + escapeHtml(place.price_display) + "</span>";
        }
        return html;
    }

    function styleFor(excluded, focused) {
        return {
            radius:      focused ? 10 : 7,
            weight:      2,
            color:       focused ? GOLD_STROKE : (excluded ? OUT_COLOR : IN_COLOR),
            fillColor:   focused ? GOLD : (excluded ? OUT_COLOR : IN_COLOR),
            fillOpacity: excluded ? 0.25 : 0.65
        };
    }

    function dimStyle(excluded) {
        return {
            radius:      7,
            weight:      2,
            color:       excluded ? OUT_COLOR : IN_COLOR,
            fillColor:   excluded ? OUT_COLOR : IN_COLOR,
            fillOpacity: 0.12,
            opacity:     0.25
        };
    }

    // Violet for places in the running selection
    function restingStyle(entry) {
        if (!selectionIds.has(entry.id)) {
            return styleFor(entry.excluded, false);
        }
        return {
            radius:      7,
            weight:      2,
            color:       SELECTION_COLOR,
            fillColor:   SELECTION_COLOR,
            fillOpacity: entry.excluded ? 0.3 : 0.7
        };
    }

    if (host && data && typeof L !== "undefined") {
        var places;
        try {
            places = JSON.parse(data.textContent);
        } catch (error) {
            places = [];
        }

        if (places.length || mapView) {
            map = L.map(host, {
                scrollWheelZoom:     false,
                zoomSnap:            0.25,
                wheelPxPerZoomLevel: 120
            });

            map.attributionControl.setPrefix(false);

            addBaseTiles(map);

            var bounds = [];

            places.forEach(function (place) {
                var marker = L.circleMarker(
                    [place.lat, place.lng], styleFor(place.excluded, false)
                ).addTo(map);

                marker.bindTooltip(pinTooltipHtml(place), {
                    direction:  "top",
                    offset:     [0, -8],
                    className:  "pin-tooltip"
                });

                marker.on("click", function () {
                    if (window.mapLasso && window.mapLasso.isDrawing()) {
                        return;
                    }
                    openCardModal(place.id);
                });

                markers[place.id] = {
                    marker: marker, excluded: place.excluded, slug: place.slug, id: place.id
                };
                bounds.push([place.lat, place.lng]);
            });

            if (nearPoint) {
                var nearPinSvg =
                    '<svg width="26" height="38" viewBox="0 0 26 38" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
                    + '<path d="M13 0C5.8 0 0 5.8 0 13c0 9.4 13 25 13 25s13-15.6 13-25C26 5.8 20.2 0 13 0z" '
                    + 'fill="' + NEAR_ME_COLOR + '"/>'
                    + '<circle cx="13" cy="13" r="5" fill="' + WHITE + '"/></svg>';

                var nearIcon = L.divIcon({
                    className:   "near-me-pin",
                    html:        nearPinSvg,
                    iconSize:    [26, 38],
                    iconAnchor:  [13, 38],
                    popupAnchor: [0, -34]
                });

                var nearLabel = view.getAttribute("data-near-label");

                L.marker(nearPoint, { icon: nearIcon })
                    .bindTooltip(nearLabel ? escapeHtml(nearLabel) : "You are here")
                    .addTo(map);
                bounds.push(nearPoint);
            }

            if (mapView) {
                map.setView([mapView[0], mapView[1]], mapView[2]);
            } else {
                map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
            }
            setupWheelZoom(map);
            if (window.mapLasso) {
                window.mapLasso.setup({
                    map:             map,
                    markers:         markers,
                    host:            host,
                    selectionIds:    selectionIds,
                    gold:            GOLD,
                    styleFor:        styleFor,
                    dimStyle:        dimStyle,
                    restingStyle:    restingStyle,
                    clearSelected:   clearSelected,
                    selectedEntry:   function () { return selectedEntry; },
                    save:            save,
                    restoreFiltered: restoreFiltered
                });
            }
            addSearchAreaControl();
        }
    }


    /* ================================================
         Pin modal
       ================================================ */

    var modalOverlay = document.getElementById("place-modal");
    var modalBody    = modalOverlay
        ? modalOverlay.querySelector("[data-modal-body]")
        : null;

    var selectedEntry = null;

    function markSelected(placeId) {
        var entry = markers[placeId];

        if (selectedEntry && selectedEntry !== entry) {
            selectedEntry.marker.setStyle(restingStyle(selectedEntry));
        }

        selectedEntry = entry || null;

        if (entry) {
            entry.marker.setStyle(styleFor(entry.excluded, true));
        }
    }

    function clearSelected() {
        if (selectedEntry) {
            selectedEntry.marker.setStyle(restingStyle(selectedEntry));
            selectedEntry = null;
        }
    }

    // Shared by the pin clone and the tap preview below
    function showModal(placeId, bodyHtmlOrNode) {
        if (!modalOverlay || !modalBody) {
            return;
        }

        markSelected(placeId);

        modalBody.innerHTML = "";
        if (bodyHtmlOrNode instanceof Node) {
            modalBody.appendChild(bodyHtmlOrNode);
        } else {
            modalBody.innerHTML = bodyHtmlOrNode;
        }

        modalOverlay.hidden = false;
        document.body.classList.add("has-modal");
        modalOverlay.querySelector("[data-modal-close]").focus();
    }

    function openCardModal(placeId) {
        var card = document.getElementById("place-" + placeId);

        if (!card) {
            var entry = markers[placeId];
            if (entry && entry.slug) {
                window.location.href = APP_PREFIX + "/place/" + entry.slug + "/";
            }
            return;
        }

        var clone = card.cloneNode(true);
        clone.removeAttribute("id");
        showModal(placeId, clone);
    }

    // Matches the card-gallery's own 2-column breakpoint
    var NOTE_FULL_NOTE_MIN_WIDTH = 700;
    var NOTE_PHONE_CHAR_BUDGET   = 116;

    function noteCharBudget() {
        return window.innerWidth >= NOTE_FULL_NOTE_MIN_WIDTH ? null : NOTE_PHONE_CHAR_BUDGET;
    }

    // Mirrors note_preview()'s truncation tail
    function truncateAtWordBoundary(text, limit) {
        if (limit === null || text.length <= limit) {
            return text;
        }
        var cut       = text.slice(0, limit);
        var lastSpace = cut.lastIndexOf(" ");
        if (lastSpace > 0) {
            cut = cut.slice(0, lastSpace);
        }
        return cut.replace(/[,.;:-]+$/, "") + "…";
    }

    // The lightweight preview a touch tap opens
    function buildQuickViewHtml(card) {
        var name          = card.getAttribute("data-place-name")    || "";
        var ratingCaption = card.getAttribute("data-rating-caption") || "";
        var ratingPercent = card.getAttribute("data-rating-percent");
        var note          = card.getAttribute("data-note")          || "";
        var detailUrl     = card.getAttribute("data-detail-url")    || "";

        var html = '<div class="quick-view">';
        html += '<h3 class="quick-view-name">' + escapeHtml(name) + "</h3>";

        if (ratingCaption) {
            html += '<span class="badge fact rating-fact">';
            if (ratingPercent) {
                html += '<span class="star-rating" style="--fill: ' + ratingPercent + '%" '
                     +  'role="img" aria-label="' + escapeHtml(ratingCaption) + ' out of 5 stars">'
                     +  '<span class="star-rating-track" aria-hidden="true">&#9733;&#9733;&#9733;&#9733;&#9733;</span>'
                     +  '<span class="star-rating-fill" aria-hidden="true">&#9733;&#9733;&#9733;&#9733;&#9733;</span>'
                     +  "</span>";
            }
            html += escapeHtml(ratingCaption) + "</span>";
        }

        if (note) {
            var preview = truncateAtWordBoundary(note, noteCharBudget());
            html += '<div class="note-callout"><p class="note">' + escapeHtml(preview) + "</p></div>";
        }

        if (detailUrl) {
            html += '<div class="quick-view-actions">'
                 +  '<a class="action primary" href="' + escapeHtml(detailUrl) + '">View full listing</a>'
                 +  "</div>";
        }

        html += "</div>";
        return html;
    }

    function openQuickViewModal(card) {
        var placeId = parseInt(card.getAttribute("data-place-id"), 10);
        showModal(placeId, buildQuickViewHtml(card));
    }

    function closeCardModal() {
        if (!modalOverlay || modalOverlay.hidden) {
            return;
        }
        modalOverlay.hidden = true;
        modalBody.innerHTML = "";
        document.body.classList.remove("has-modal");
    }

    if (modalOverlay) {
        modalOverlay.addEventListener("click", function (event) {
            if (event.target === modalOverlay
                    || event.target.closest("[data-modal-close]")) {
                closeCardModal();
                return;
            }

            if (event.target.closest("a, button, form, details")) {
                return;
            }

            var cardEl = event.target.closest("[data-detail-url]");
            if (cardEl) {
                window.location.href = cardEl.getAttribute("data-detail-url");
            }
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && !modalOverlay.hidden) {
                closeCardModal();
            }
        });
    }


    /* ================================================
         Card and pin linking
       ================================================ */

    function focusPin(placeId) {
        var entry = markers[placeId];

        if (!entry || !map) {
            return;
        }

        map.setView(entry.marker.getLatLng(), Math.max(map.getZoom(), 15));
        markSelected(placeId);
        host.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }


    /* ================================================
         Include and exclude
       ================================================ */

    function applyState(placeId, excluded) {
        var card = document.getElementById("place-" + placeId);

        if (!card) {
            console.warn("[map] applyState: no card in the DOM for place",
                placeId, "-- normal if it's not on this filtered page,",
                "but its pin still updates below if it exists.");
        }

        if (card) {
            card.classList.toggle("is-out", excluded);

            var form = card.querySelector("[data-toggle-place]");
            if (form) {
                var excludedInput = form.querySelector('input[name="excluded"]');
                if (excludedInput) {
                    excludedInput.value = excluded ? "0" : "1";
                }

                if (excluded) {
                    form.removeAttribute("data-confirm-remove");
                    form.removeAttribute("data-confirm-ok-label");
                } else {
                    var placeName = card.getAttribute("data-place-name") || "this place";
                    form.setAttribute("data-confirm-remove",
                        "Remove " + placeName + " from the app for good? There is no undo.");
                    form.setAttribute("data-confirm-ok-label", "Remove");
                }

                var button = form.querySelector("button");
                if (button) {
                    var tip = excluded
                        ? "Put this place back"
                        : "Remove this place for good";
                    button.title = tip;
                    button.setAttribute("data-tip", tip);
                    button.setAttribute("aria-label", tip);
                }
            }
        }

        var entry = markers[placeId];
        if (entry) {
            if (entry.excluded !== excluded) {
                showingCount += excluded ? -1 : 1;
            }
            entry.excluded = excluded;
            if (excluded) {
                if (map.hasLayer(entry.marker)) {
                    map.removeLayer(entry.marker);
                }
            } else {
                entry.marker.setStyle(restingStyle(entry));
                if (!map.hasLayer(entry.marker)) {
                    entry.marker.addTo(map);
                }
            }
        } else {
            console.warn("[map] applyState: no marker for place", placeId,
                "-- its pin can't be re-styled because it isn't in the",
                "markers dict this page loaded with (id typo, or a place",
                "that was already off the map when the page rendered).");
        }
    }

    function recount() {
        if (!showingEl) {
            return;
        }

        showingEl.textContent = showingCount.toLocaleString("en-US");
        var plaque  = showingEl.closest(".map-counts-plaque");
        var labelEl = plaque && plaque.querySelector(".map-counts-label");
        if (labelEl) {
            labelEl.textContent = showingCount === 1 ? "Listing" : "Listings";
        }
    }

    function fitToVisibleMarkers() {
        if (!map) {
            return;
        }

        clearSelected();

        var bounds = [];
        Object.keys(markers).forEach(function (id) {
            var entry = markers[id];
            if (map.hasLayer(entry.marker)) {
                bounds.push(entry.marker.getLatLng());
            }
        });

        if (nearPoint) {
            bounds.push(nearPoint);
        }

        if (bounds.length) {
            map.once("moveend", rememberFittedView);
            map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
        }
    }


    /* ================================================
         Update visibility
       ================================================ */

    var searchAreaButton;
    var fittedView;

    function rememberFittedView() {
        if (map) {
            fittedView = { center: map.getCenter(), zoom: map.getZoom() };
        }
        updateSearchAreaVisibility();
    }

    function viewIsFitted() {
        if (!map || !fittedView) {
            return false;
        }
        return map.getZoom() === fittedView.zoom
            && map.getCenter().distanceTo(fittedView.center) < 10;
    }

    function updateSearchAreaVisibility() {
        if (searchAreaButton) {
            searchAreaButton.hidden = viewIsFitted();
        }
    }


    /* ================================================
         Search this area
       ================================================ */

    function searchThisArea() {
        if (!map) {
            return;
        }

        var form = document.querySelector("[data-search-form]");

        if (!form) {
            return;
        }

        var bounds = map.getBounds();
        var field  = form.querySelector('input[name="viewport"]');

        if (!field) {
            field = document.createElement("input");
            field.type = "hidden";
            field.name = "viewport";
            form.appendChild(field);
        }

        field.value = [
            bounds.getSouth(), bounds.getWest(),
            bounds.getNorth(), bounds.getEast()
        ].map(function (n) { return n.toFixed(6); }).join(",");
        field.setAttribute("data-chip-label", "this area");
        field.setAttribute("data-chip-kind", "other");

        var center    = map.getCenter();
        var viewField = form.querySelector('input[name="view"]');

        if (!viewField) {
            viewField = document.createElement("input");
            viewField.type = "hidden";
            viewField.name = "view";
            viewField.setAttribute("data-chip-companion", "viewport");
            form.appendChild(viewField);
        }

        viewField.value = [
            center.lat.toFixed(6), center.lng.toFixed(6), map.getZoom()
        ].join(",");

        var nearInput = form.querySelector('input[name="near"]');
        if (nearInput) {
            nearInput.parentNode.removeChild(nearInput);
        }

        field.dispatchEvent(new Event("change", { bubbles: true }));
        form.dispatchEvent(new CustomEvent("filters:apply", { bubbles: true }));
    }

    function addSearchAreaControl() {
        var UPDATE_ICON =
            '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">'
            + '<path d="M23 4v6h-6"/><path d="M1 20v-6h6"/>'
            + '<path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36'
            + 'A9 9 0 0 0 20.49 15"/></svg>';

        var SearchAreaControl = L.Control.extend({
            options: { position: "topright" },
            onAdd:   function () {
                var container = L.DomUtil.create("div", "map-search-area-control");
                var button    = L.DomUtil.create(
                    "button", "action map-search-area-btn", container
                );

                button.type = "button";
                button.setAttribute("data-tip",
                    "Narrows the list to everything on screen right "
                    + "now, closest to the center first. Zoom in or "
                    + "out first to control how much that is.");
                button.innerHTML = UPDATE_ICON + "<span>Update</span>";

                button.hidden = true;
                searchAreaButton = button;

                L.DomEvent.disableClickPropagation(container);
                L.DomEvent.on(button, "click", searchThisArea);
                return container;
            }
        });

        new SearchAreaControl().addTo(map);

        rememberFittedView();
        map.on("moveend", updateSearchAreaVisibility);
    }

    function save(ids, excluded) {
        console.log("[map] save() called:", { ids: ids, excluded: excluded });

        if (!ids || !ids.length) {
            console.warn("[map] save(): called with no ids, nothing to do.",
                "If this fired from a button click you expected to change",
                "pins, the id list built upstream (e.g. the polygon's",
                "selectedIds, or the bulk button's Object.keys(markers))",
                "came out empty -- that's the bug to chase, not this fetch.");
            return;
        }

        ids.forEach(function (id) { applyState(id, excluded); });
        recount();
        fitToVisibleMarkers();

        // Keepalive survives a back tap right after
        fetch(APP_PREFIX + "/api/places/exclude/", {
            method:    "POST",
            headers:   { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:      JSON.stringify({ ids: ids, excluded: excluded }),
            keepalive: true
        }).then(function (response) {
            // A 4xx/5xx still resolves; check response.ok
            if (!response.ok) {
                return response.text().then(function (body) {
                    throw new Error(
                        "HTTP " + response.status + ": " + body.slice(0, 300)
                    );
                });
            }
            return response.json();
        }).then(function (data) {
            console.log("[map] save() succeeded:", data);
        }).catch(function (error) {
            console.error("[map] save() failed, reverting the optimistic UI update:", error);
            ids.forEach(function (id) { applyState(id, !excluded); });
            recount();
            fitToVisibleMarkers();
        });
    }

    function restoreFiltered(button) {
        console.log("[map] restoreFiltered() called -- restoring everything"
            + " matching the current filters:", window.location.search);

        if (button) {
            button.disabled = true;
        }

        fetch(APP_PREFIX + "/api/places/restore-filtered/" + window.location.search, {
            method:    "POST",
            headers:   { "X-CSRFToken": CSRF_TOKEN },
            keepalive: true
        }).then(function (response) {
            if (!response.ok) {
                return response.text().then(function (body) {
                    throw new Error(
                        "HTTP " + response.status + ": " + body.slice(0, 300)
                    );
                });
            }
            return response.json();
        }).then(function (data) {
            console.log("[map] restoreFiltered() succeeded:", data);
            window.location.reload();
        }).catch(function (error) {
            console.error("[map] restoreFiltered() failed:", error);
            if (button) {
                button.disabled = false;
            }
        });
    }


    // Shared card tap-zone check for both paths below
    function cardTapTarget(target) {
        var card = target.closest(".place-card");
        if (!card || target.closest(".icon-actions, .card-actions, .match-preview")) {
            return null;
        }
        return card;
    }

    // Beats the race a later synthetic click can lose
    var TAP_MAX_MOVE_PX   = 10;
    var TAP_MAX_MS        = 500;
    var touchStartX       = 0;
    var touchStartY       = 0;
    var touchStartTime    = 0;
    var suppressNextClick = false;

    view.addEventListener("touchstart", function (event) {
        var touch = event.touches[0];
        if (!touch || event.touches.length > 1) {
            return;
        }
        touchStartX    = touch.clientX;
        touchStartY    = touch.clientY;
        touchStartTime = Date.now();
    }, { passive: true });

    view.addEventListener("touchend", function (event) {
        if (event.target.closest("[data-focus-pin]")) {
            return;
        }

        var tappedCard = cardTapTarget(event.target);
        var touch      = event.changedTouches[0];
        if (!tappedCard || !touch) {
            return;
        }

        var moved    = Math.hypot(touch.clientX - touchStartX, touch.clientY - touchStartY);
        var duration = Date.now() - touchStartTime;
        if (moved > TAP_MAX_MOVE_PX || duration > TAP_MAX_MS) {
            return;
        }

        event.preventDefault();
        suppressNextClick = true;
        openQuickViewModal(tappedCard);
    });

    view.addEventListener("click", function (event) {

        if (suppressNextClick) {
            suppressNextClick = false;
            return;
        }

        var pinButton = event.target.closest("[data-focus-pin]");
        if (pinButton) {
            var owner = pinButton.closest(".place-card");
            focusPin(parseInt(owner.getAttribute("data-place-id"), 10));
            return;
        }

        // A touch tap opens the quick view instead
        if (isTouchDevice) {
            var tappedCard = cardTapTarget(event.target);
            if (tappedCard) {
                event.preventDefault();
                openQuickViewModal(tappedCard);
            }
        }

    });
}());