/* ========================================================================
     About This File
   ======================================================================== */

/* The results map: pins, the pin modal, include and exclude, search
   this area, and polygon select. One IIFE. */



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

    // Hand-synced with --color-navy; Leaflet paints SVG
    var IN_COLOR  = "#1D3557";
    var OUT_COLOR = "#9aa3ac";

    // Hand-synced with --color-gold
    var NEAR_ME_COLOR = "#E9A23B";

    // How close a tap must land to close the shape
    var CLOSE_RADIUS = 12;

    // Movement before a press counts as a drag
    var DRAG_THRESHOLD = 6;

    // Spacing between freehand-sampled vertices
    var SAMPLE_MIN_DIST = 10;

    var GOLD = "#E9A23B";

    var GOLD_STROKE = "#D29235";

    // Hand-synced with --color-violet
    var SELECTION_COLOR = "#613D8F";

    var selectionIds    = new Set();
    var selectionEl     = null;
    var selectionTextEl = null;

    var drawing         = false;
    var vertices        = [];
    var vertexMarkers   = [];
    var rubberBand      = null;
    var shape           = null;
    var activeSelection = null;
    var dimmedOutside   = null;
    var isPressed       = false;
    var isDraggingPath  = false;
    var pressStart      = null;
    var pressLatLng     = null;
    var lastSample      = null;
    var toggleButton    = null;
    var drawControlEl   = null;
    var hintEl          = null;
    var keysEl          = null;
    var keyPan          = null;

    var decided = false;

    var SELECTION_TOOL_KEY = "treks.selectionToolShown";


    /* ================================================
         Drawing
       ================================================ */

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

                marker.on("click", function () {
                    if (drawing) {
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
                    + '<circle cx="13" cy="13" r="5" fill="#fff"/></svg>';

                var nearIcon = L.divIcon({
                    className:   "near-me-pin",
                    html:        nearPinSvg,
                    iconSize:    [26, 38],
                    iconAnchor:  [13, 38],
                    popupAnchor: [0, -34]
                });

                L.marker(nearPoint, { icon: nearIcon })
                    .bindTooltip("You are here")
                    .addTo(map);
                bounds.push(nearPoint);
            }

            if (mapView) {
                map.setView([mapView[0], mapView[1]], mapView[2]);
            } else {
                map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
            }
            setupWheelZoom(map);
            setupPolygonSelect();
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

    function openCardModal(placeId) {
        var card = document.getElementById("place-" + placeId);

        if (!card) {
            var entry = markers[placeId];
            if (entry && entry.slug) {
                window.location.href = APP_PREFIX + "/place/" + entry.slug + "/";
            }
            return;
        }

        if (!modalOverlay || !modalBody) {
            return;
        }

        markSelected(placeId);

        var clone = card.cloneNode(true);
        clone.removeAttribute("id");
        modalBody.innerHTML = "";
        modalBody.appendChild(clone);
        modalOverlay.hidden = false;
        document.body.classList.add("has-modal");
        modalOverlay.querySelector("[data-modal-close]").focus();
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


    /* ================================================
         Polygon select
       ================================================ */

    function clearRubberBand() {
        if (rubberBand) {
            map.removeLayer(rubberBand);
            rubberBand = null;
        }
    }

    function clearVertexMarkers() {
        vertexMarkers.forEach(function (m) { map.removeLayer(m); });
        vertexMarkers = [];
    }

    function updateRubberBand() {
        clearRubberBand();
        if (vertices.length > 1) {
            rubberBand = L.polyline(vertices, {
                color:       GOLD,
                weight:      4,
                dashArray:   "1 6",
                lineCap:     "round",
                interactive: false
            }).addTo(map);
        }
    }

    function refreshFirstVertexStyle() {
        if (!vertexMarkers.length) {
            return;
        }
        var closable = vertices.length >= 3;
        vertexMarkers[0].setStyle({
            radius: closable ? 6 : 4,
            weight: closable ? 3 : 2
        });
    }

    function updateHint(message) {
        if (!hintEl) {
            return;
        }
        hintEl.hidden = false;
        hintEl.textContent = message;
    }

    function markDecided() {
        decided = true;
        if (toggleButton) {
            toggleButton.classList.add("is-decided");
            var label = toggleButton.querySelector(".map-draw-toggle-label");
            if (label) {
                label.textContent = "Clear selection";
            }
            toggleButton.setAttribute("data-tip",
                "Undoes the include/exclude you just made and turns this off.");
        }
    }

    function addVertex(latlng) {
        vertices.push(latlng);

        if (vertices.length === 1) {
            var handle = L.circleMarker(latlng, {
                radius:      4,
                weight:      2,
                color:       GOLD,
                fillColor:   GOLD,
                fillOpacity: 1
            }).addTo(map);
            vertexMarkers.push(handle);
        }

        refreshFirstVertexStyle();
        updateRubberBand();

        updateHint(vertices.length < 3
            ? "Keep going -- need at least 3 points."
            : "Click the first point again, or press Enter, to finish.");
    }

    function pointInPolygon(point, ring) {
        var inside = false;
        for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
            var xi      = ring[i].x, yi = ring[i].y;
            var xj      = ring[j].x, yj = ring[j].y;
            var crosses = ((yi > point.y) !== (yj > point.y))
                && (point.x < (xj - xi) * (point.y - yi) / (yj - yi) + xi);
            if (crosses) {
                inside = !inside;
            }
        }
        return inside;
    }

    // Drags the whole popup card by its handle
    function wirePopupDrag(handle, body) {
        var offsetX = 0;
        var offsetY = 0;

        handle.addEventListener("pointerdown", function (event) {
            var wrapper = body.closest(".leaflet-popup-content-wrapper");
            if (!wrapper) {
                return;
            }

            var startX = event.clientX;
            var startY = event.clientY;

            try {
                handle.setPointerCapture(event.pointerId);
            } catch (_) {
            }
            handle.classList.add("is-dragging");

            function onMove(moveEvent) {
                wrapper.style.transform = "translate("
                    + (offsetX + moveEvent.clientX - startX) + "px, "
                    + (offsetY + moveEvent.clientY - startY) + "px)";
            }

            function onUp(upEvent) {
                offsetX += upEvent.clientX - startX;
                offsetY += upEvent.clientY - startY;
                handle.classList.remove("is-dragging");
                try {
                    handle.releasePointerCapture(upEvent.pointerId);
                } catch (_) {
                }
                handle.removeEventListener("pointermove", onMove);
                handle.removeEventListener("pointerup", onUp);
                handle.removeEventListener("pointercancel", onUp);
            }

            handle.addEventListener("pointermove", onMove);
            handle.addEventListener("pointerup", onUp);
            handle.addEventListener("pointercancel", onUp);

            event.preventDefault();
        });
    }

    function updateSelectionStatus() {
        if (!selectionEl) {
            return;
        }
        var size = selectionIds.size;
        selectionEl.hidden = !size;
        selectionTextEl.textContent = size.toLocaleString("en-US")
            + " place" + (size === 1 ? "" : "s") + " in your selection";
    }

    function clearWorkingSelection() {
        selectionIds.clear();
        if (activeSelection) {
            map.closePopup();
        } else {
            Object.keys(markers).forEach(function (id) {
                var entry = markers[id];
                if (entry !== selectedEntry) {
                    entry.marker.setStyle(restingStyle(entry));
                }
            });
        }
        updateSelectionStatus();
    }

    function popupButton(label, className, tip, onClick) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = ("action " + className).trim();
        button.textContent = label;
        button.setAttribute("data-tip", tip);
        button.addEventListener("click", onClick);
        return button;
    }

    // Actions apply to this shape plus the selection
    function openSelectionPopup(insideIds) {
        var count        = insideIds.length;
        var hasSelection = selectionIds.size > 0;
        var targetIds    = insideIds.slice();

        selectionIds.forEach(function (id) {
            if (markers[id] && targetIds.indexOf(id) === -1) {
                targetIds.push(id);
            }
        });

        var otherIds = Object.keys(markers).map(Number).filter(function (id) {
            return targetIds.indexOf(id) === -1;
        });

        var isIncluded     = function (id) { return !markers[id].excluded; };
        var targetIncluded = targetIds.filter(isIncluded).length;
        var otherIncluded  = otherIds.filter(isIncluded).length;
        var newIds         = insideIds.filter(function (id) { return !selectionIds.has(id); });
        var heldIds        = insideIds.filter(function (id) { return selectionIds.has(id); });

        var canExclude = targetIncluded > 0;
        var canIsolate = targetIds.length > 0
            && (otherIncluded > 0 || targetIncluded < targetIds.length);

        console.log("[map] polygon popup opened:", count, "inside,",
            selectionIds.size, "in the selection,", targetIds.length, "targeted");

        var body = document.createElement("div");
        body.className = "polygon-popup";

        var countLine = document.createElement("p");
        countLine.className = "polygon-popup-count";
        countLine.textContent = count
            ? count.toLocaleString("en-US") + " place" + (count === 1 ? "" : "s") + " in this area."
            : "No places in this area.";
        body.appendChild(countLine);
        wirePopupDrag(countLine, body);

        if (hasSelection) {
            var selectionNote = document.createElement("p");
            selectionNote.className = "polygon-popup-note";
            var selectionCount = document.createElement("b");
            selectionCount.textContent = selectionIds.size.toLocaleString("en-US");
            selectionNote.appendChild(selectionCount);
            selectionNote.appendChild(document.createTextNode(" already in your selection."));
            body.appendChild(selectionNote);
        }

        if (targetIds.length && !canExclude) {
            var excludeNote = document.createElement("p");
            excludeNote.className = "polygon-popup-note";
            excludeNote.textContent = "All already removed -- nothing to take out.";
            body.appendChild(excludeNote);
        }
        if (targetIds.length && !canIsolate) {
            var isolateNote = document.createElement("p");
            isolateNote.className = "polygon-popup-note";
            isolateNote.textContent = "Already the only places showing.";
            body.appendChild(isolateNote);
        }

        var groups = [[], [], []];

        if (canExclude) {
            groups[0].push(popupButton("Exclude selected", "is-danger-outline",
                hasSelection
                    ? "Removes the places in this shape and in your selection."
                    : "Removes just the places inside the shape.",
                function () {
                    console.log("[map] Exclude selected clicked, ids:", targetIds);
                    save(targetIds, true);
                    selectionIds.clear();
                    markDecided();
                    map.closePopup();
                    updateSelectionStatus();
                }));
        }

        if (canIsolate) {
            groups[0].push(popupButton("Include selected", "primary",
                hasSelection
                    ? "Keeps only the places in this shape and in your selection, and removes everything else in view."
                    : "Keeps only the places inside the shape, and removes everything else in view.",
                function () {
                    console.log("[map] Include selected clicked -- including",
                        targetIds.length, "excluding", otherIds.length);
                    var bounds = shape.getBounds();
                    targetIds.forEach(function (id) {
                        bounds.extend(markers[id].marker.getLatLng());
                    });
                    save(targetIds, false);
                    save(otherIds, true);
                    selectionIds.clear();
                    markDecided();
                    map.closePopup();
                    updateSelectionStatus();
                    map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
                }));
        }

        if (newIds.length) {
            groups[1].push(popupButton("Add to selection", "is-selection-outline",
                "Adds these places to your selection so you can draw another shape.",
                function () {
                    newIds.forEach(function (id) { selectionIds.add(id); });
                    console.log("[map] Add to selection:", newIds.length, "added,",
                        selectionIds.size, "now selected");
                    map.closePopup();
                    updateSelectionStatus();
                }));
        }

        if (heldIds.length) {
            groups[1].push(popupButton("Remove from selection", "is-selection-outline",
                "Takes these places out of your selection so you can draw another shape.",
                function () {
                    heldIds.forEach(function (id) { selectionIds.delete(id); });
                    console.log("[map] Remove from selection:", heldIds.length, "removed,",
                        selectionIds.size, "now selected");
                    map.closePopup();
                    updateSelectionStatus();
                }));
        }

        if (targetIds.length) {
            groups[2].push(popupButton("Edit tags or lists", "",
                hasSelection
                    ? "Add or remove tags, or file this shape's places and your selection onto a list."
                    : "Add or remove tags, or file these places onto a list.",
                function () {
                    console.log("[map] Edit tags or lists clicked, ids:", targetIds);
                    var ids = targetIds.slice();
                    selectionIds.clear();
                    map.closePopup();
                    updateSelectionStatus();
                    clearSelected();
                    if (window.mapBulkEdit) {
                        window.mapBulkEdit.open(ids);
                    }
                }));
        }

        var filled = groups.filter(function (group) { return group.length; });

        if (filled.length) {
            var actions = document.createElement("div");
            actions.className = "polygon-popup-actions";

            filled.forEach(function (group, index) {
                if (index) {
                    var divider = document.createElement("div");
                    divider.className = "polygon-popup-divider";
                    actions.appendChild(divider);
                }
                group.forEach(function (button) { actions.appendChild(button); });
            });

            body.appendChild(actions);
        }

        // Keeps the card below the map's top control row
        L.popup({
            className:             "polygon-popup-wrap",
            closeOnClick:          false,
            minWidth:              248,
            maxWidth:              340,
            autoPanPaddingTopLeft: [10, 96]
        })
            .setLatLng(shape.getBounds().getCenter())
            .setContent(body)
            .openOn(map);
    }

    function closeShape() {
        if (vertices.length < 3) {
            return;
        }

        var ring = vertices.slice();

        clearRubberBand();
        clearVertexMarkers();

        shape = L.polygon(ring, {
            color:       GOLD,
            weight:      4,
            dashArray:   "1 6",
            lineCap:     "round",
            fillColor:   GOLD,
            fillOpacity: 0.12
        }).addTo(map);

        vertices = [];

        var ringPoints            = ring.map(function (ll) { return map.latLngToLayerPoint(ll); });
        var selectedIds           = [];
        var outsideIds            = [];
        var selectedExcludedCount = 0;
        var outsideIncludedCount  = 0;

        Object.keys(markers).forEach(function (id) {
            var entry = markers[id];
            var p     = map.latLngToLayerPoint(entry.marker.getLatLng());
            if (pointInPolygon(p, ringPoints)) {
                selectedIds.push(parseInt(id, 10));
                if (entry.excluded) {
                    selectedExcludedCount += 1;
                }
                entry.marker.setStyle(styleFor(entry.excluded, true));
            } else {
                outsideIds.push(parseInt(id, 10));
                if (!entry.excluded) {
                    outsideIncludedCount += 1;
                }
                entry.marker.setStyle(selectionIds.has(entry.id)
                    ? restingStyle(entry)
                    : dimStyle(entry.excluded));
            }
        });

        activeSelection = selectedIds;
        dimmedOutside = outsideIds;

        console.log("[map] closeShape(): " + Object.keys(markers).length
            + " total markers on the page, " + selectedIds.length
            + " caught inside the shape (" + selectedExcludedCount
            + " of those already removed), " + outsideIds.length
            + " outside (" + outsideIncludedCount + " of those still included).");

        if (hintEl) {
            hintEl.hidden = true;
        }

        openSelectionPopup(selectedIds);
    }

    function resetDraw() {
        clearRubberBand();
        clearVertexMarkers();
        vertices = [];
        isPressed = false;
        isDraggingPath = false;

        if (shape) {
            map.removeLayer(shape);
            shape = null;
        }

        if (activeSelection) {
            activeSelection.forEach(function (id) {
                var entry = markers[id];
                if (entry) {
                    entry.marker.setStyle(restingStyle(entry));
                }
            });
            activeSelection = null;
        }

        if (dimmedOutside) {
            dimmedOutside.forEach(function (id) {
                var entry = markers[id];
                if (entry) {
                    entry.marker.setStyle(restingStyle(entry));
                }
            });
            dimmedOutside = null;
        }

        if (drawing) {
            updateHint("Click or drag on the map to start a shape.");
        }
    }

    function setDrawing(on) {
        if (drawing === on) {
            return;
        }

        drawing = on;
        host.classList.toggle("is-drawing", on);
        map.dragging[on ? "disable" : "enable"]();
        map.doubleClickZoom[on ? "disable" : "enable"]();
        map.getContainer().style.touchAction = on ? "none" : "";

        decided = false;

        if (toggleButton) {
            toggleButton.classList.toggle("is-active", on);
            toggleButton.classList.remove("is-decided");
            toggleButton.setAttribute("aria-pressed", on ? "true" : "false");

            var label = toggleButton.querySelector(".map-draw-toggle-label");
            if (label) {
                label.textContent = "Select area";
            }
            toggleButton.setAttribute("data-tip",
                "Draw a shape on the map to include or exclude everything inside it.");
        }

        map.closePopup();
        resetDraw();

        if (!on && hintEl) {
            hintEl.hidden = true;
        }
        if (keysEl) {
            keysEl.hidden = !on;
        }
    }

    function readSelectionToolShown() {
        try {
            return window.localStorage.getItem(SELECTION_TOOL_KEY) === "1";
        } catch (_) {
            return false;
        }
    }

    function setSelectionToolShown(shown) {
        if (!drawControlEl) {
            return;
        }

        drawControlEl.hidden = !shown;

        if (!shown) {
            setDrawing(false);
            map.closePopup();
        }

        try {
            window.localStorage.setItem(SELECTION_TOOL_KEY, shown ? "1" : "0");
        } catch (_) {}
    }

    function setupPolygonSelect() {
        var LASSO_ICON =
            '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">'
            + '<path d="M12 3 21 9 18 20 6 20 3 9Z"/></svg>';

        var DrawControl = L.Control.extend({
            options: { position: "topright" },
            onAdd:   function () {
                var container = L.DomUtil.create("div", "map-draw-control");
                container.hidden = !readSelectionToolShown();
                drawControlEl = container;

                toggleButton = L.DomUtil.create(
                    "button", "action map-draw-toggle", container
                );
                toggleButton.type = "button";
                toggleButton.setAttribute("aria-pressed", "false");
                toggleButton.setAttribute("data-tip",
                    "Draw a shape on the map to include or exclude "
                    + "everything inside it.");
                toggleButton.innerHTML = LASSO_ICON
                    + '<span class="map-draw-toggle-label">Select area</span>';

                hintEl = L.DomUtil.create("p", "map-draw-hint", container);
                hintEl.hidden = true;
                hintEl.setAttribute("aria-live", "polite");

                keysEl = L.DomUtil.create("p", "map-draw-keys", container);
                keysEl.hidden = true;
                keysEl.textContent = "Hold Space and drag to pan. Press + or - to zoom.";

                selectionEl = L.DomUtil.create("div", "map-selection-status", container);
                selectionEl.hidden = true;
                selectionTextEl = L.DomUtil.create("span", "", selectionEl);

                var clearButton = L.DomUtil.create("button", "map-selection-clear", selectionEl);
                clearButton.type = "button";
                clearButton.textContent = "Clear";
                L.DomEvent.on(clearButton, "click", clearWorkingSelection);

                L.DomEvent.disableClickPropagation(container);
                L.DomEvent.on(toggleButton, "click", function () {
                    if (decided) {
                        console.log("[map] Clear selection clicked after a"
                            + " decision -- restoring via restoreFiltered()");
                        restoreFiltered(toggleButton);
                        return;
                    }
                    setDrawing(!drawing);
                });

                return container;
            }
        });

        new DrawControl().addTo(map);

        window.mapSelectionTool = {
            isShown:  function () { return !drawControlEl.hidden; },
            setShown: setSelectionToolShown
        };

        keyPan = setupKeyPan(map, function () {
            return drawing;
        });

        map.on("mousedown", function (e) {
            if (!drawing || activeSelection || keyPan.isHeld()) {
                return;
            }
            isPressed = true;
            isDraggingPath = false;
            pressStart = e.containerPoint;
            pressLatLng = e.latlng;
            lastSample = e.containerPoint;
        });

        map.on("mousemove", function (e) {
            if (!drawing || !isPressed) {
                return;
            }

            var moved = e.containerPoint.distanceTo(pressStart);

            if (!isDraggingPath && moved > DRAG_THRESHOLD) {
                isDraggingPath = true;
                addVertex(pressLatLng);
                lastSample = pressStart;
            }

            if (isDraggingPath
                    && e.containerPoint.distanceTo(lastSample) > SAMPLE_MIN_DIST) {
                addVertex(e.latlng);
                lastSample = e.containerPoint;
            }
        });

        map.on("mouseup", function (e) {
            if (!drawing || !isPressed) {
                return;
            }
            isPressed = false;

            if (isDraggingPath) {
                isDraggingPath = false;
                if (vertices.length >= 3) {
                    closeShape();
                }
                return;
            }

            if (vertices.length >= 3 && e.containerPoint.distanceTo(
                    map.latLngToContainerPoint(vertices[0])) <= CLOSE_RADIUS) {
                closeShape();
                return;
            }

            addVertex(e.latlng);
        });

        map.on("popupclose", function (e) {
            if (e.popup && e.popup.options.className === "polygon-popup-wrap") {
                resetDraw();
            }
        });
    }

    document.addEventListener("keydown", function (event) {
        if (!drawing) {
            return;
        }

        if (event.key === "Escape") {
            map.closePopup();
            resetDraw();
        } else if (event.key === "Enter" && vertices.length >= 3) {
            closeShape();
        }
    });

    view.addEventListener("click", function (event) {

        var pinButton = event.target.closest("[data-focus-pin]");
        if (pinButton) {
            var owner = pinButton.closest(".place-card");
            focusPin(parseInt(owner.getAttribute("data-place-id"), 10));
            return;
        }

    });
}());