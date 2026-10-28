/* ========================================================================
     About This File
   ======================================================================== */

/* The results map's Select area tool: drawing a shape, the selection
   popup, the running selection, and showing or hiding the tool. map.js
   calls setup once its map is built. One IIFE. */



/* ========================================================================
     Map lasso
   ======================================================================== */

(function () {
    "use strict";

    // How close a tap must land to close the shape
    var CLOSE_RADIUS = 12;

    // Movement before a press counts as a drag
    var DRAG_THRESHOLD = 6;

    // Spacing between freehand-sampled vertices
    var SAMPLE_MIN_DIST = 10;

    var SELECTION_TOOL_KEY = "treks.selectionToolShown";

    // Set by setup from map.js
    var shared       = null;
    var map          = null;
    var markers      = null;
    var host         = null;
    var selectionIds = null;
    var GOLD         = null;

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
                if (entry !== shared.selectedEntry()) {
                    entry.marker.setStyle(shared.restingStyle(entry));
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
                    shared.save(targetIds, true);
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
                    shared.save(targetIds, false);
                    shared.save(otherIds, true);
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
                    shared.clearSelected();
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
                entry.marker.setStyle(shared.styleFor(entry.excluded, true));
            } else {
                outsideIds.push(parseInt(id, 10));
                if (!entry.excluded) {
                    outsideIncludedCount += 1;
                }
                entry.marker.setStyle(selectionIds.has(entry.id)
                    ? shared.restingStyle(entry)
                    : shared.dimStyle(entry.excluded));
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
                    entry.marker.setStyle(shared.restingStyle(entry));
                }
            });
            activeSelection = null;
        }

        if (dimmedOutside) {
            dimmedOutside.forEach(function (id) {
                var entry = markers[id];
                if (entry) {
                    entry.marker.setStyle(shared.restingStyle(entry));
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

    function setup(api) {
        shared       = api;
        map          = api.map;
        markers      = api.markers;
        host         = api.host;
        selectionIds = api.selectionIds;
        GOLD         = api.gold;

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
                        shared.restoreFiltered(toggleButton);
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


    /* ================================================
         Hook for map.js
       ================================================ */

    window.mapLasso = {
        setup:     setup,
        isDrawing: function () { return drawing; }
    };
}());