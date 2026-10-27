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
    var tagGroupsData  = document.getElementById("tag-groups-data");
    var bulkListsData  = document.getElementById("bulk-lists-data");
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

    // Tag vocabulary and lists for the bulk-edit panel
    var tagGroups = [];
    if (tagGroupsData) {
        try {
            tagGroups = JSON.parse(tagGroupsData.textContent) || [];
        } catch (error) {
            tagGroups = [];
        }
    }

    var bulkLists = [];
    if (bulkListsData) {
        try {
            bulkLists = JSON.parse(bulkListsData.textContent) || [];
        } catch (error) {
            bulkLists = [];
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
    var hintEl          = null;

    var decided = false;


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
                    marker: marker, excluded: place.excluded, slug: place.slug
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
            selectedEntry.marker.setStyle(
                styleFor(selectedEntry.excluded, false)
            );
        }

        selectedEntry = entry || null;

        if (entry) {
            entry.marker.setStyle(styleFor(entry.excluded, true));
        }
    }

    function clearSelected() {
        if (selectedEntry) {
            selectedEntry.marker.setStyle(
                styleFor(selectedEntry.excluded, false)
            );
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
         Bulk edit panel
       ================================================ */

    function buildBulkTagsSection(ids, setStatus) {
        var section = document.createElement("section");
        section.className = "bulk-edit-section";

        var heading = document.createElement("h3");
        heading.textContent = "Tags";
        section.appendChild(heading);

        if (!tagGroups.length) {
            var none = document.createElement("p");
            none.className = "bulk-edit-hint";
            none.textContent = "No tags to apply yet.";
            section.appendChild(none);
            return section;
        }

        // Add or remove, depending on the mode
        var mode = "add";

        var modeRow = document.createElement("div");
        modeRow.className = "bulk-edit-mode";

        var addModeBtn = document.createElement("button");
        addModeBtn.type = "button";
        addModeBtn.className = "bulk-edit-mode-btn is-on";
        addModeBtn.textContent = "Add";

        var removeModeBtn = document.createElement("button");
        removeModeBtn.type = "button";
        removeModeBtn.className = "bulk-edit-mode-btn";
        removeModeBtn.textContent = "Remove";

        function setMode(next) {
            mode = next;
            addModeBtn.classList.toggle("is-on", mode === "add");
            removeModeBtn.classList.toggle("is-on", mode === "remove");
        }

        addModeBtn.addEventListener("click", function () { setMode("add"); });
        removeModeBtn.addEventListener("click", function () { setMode("remove"); });

        modeRow.appendChild(addModeBtn);
        modeRow.appendChild(removeModeBtn);
        section.appendChild(modeRow);

        var hint = document.createElement("p");
        hint.className = "bulk-edit-hint";
        hint.textContent = "Tap a tag to add or remove it for every place selected.";
        section.appendChild(hint);

        tagGroups.forEach(function (group) {
            var shelf = document.createElement("div");
            shelf.className = "tag-shelf c-" + group.color;

            var shelfTitle = document.createElement("h4");
            shelfTitle.className = "shelf-title";
            shelfTitle.textContent = group.name;
            shelf.appendChild(shelfTitle);

            var row = document.createElement("div");
            row.className = "tag-row";

            group.tags.forEach(function (tag) {
                var chip = document.createElement("button");
                chip.type = "button";
                chip.className = "tag-chip";
                chip.textContent = tag.name;

                chip.addEventListener("click", function () {
                    var removing = mode === "remove";
                    chip.disabled = true;

                    console.log("[map] bulk tag", removing ? "remove" : "add",
                        tag.slug, "on", ids.length, "places");

                    fetch(APP_PREFIX + "/api/places/tags/", {
                        method:  "POST",
                        headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
                        body:    JSON.stringify({ ids: ids, slugs: [tag.slug], remove: removing })
                    }).then(function (response) {
                        return response.json().then(function (body) {
                            if (!response.ok) {
                                throw new Error(body.error || ("HTTP " + response.status));
                            }
                            return body;
                        });
                    }).then(function () {
                        chip.disabled = false;
                        setStatus((removing ? "Removed ‘" : "Added ‘") + tag.name
                            + (removing ? "’ from " : "’ to ")
                            + ids.length.toLocaleString("en-US") + " places.");
                    }).catch(function (error) {
                        console.error("[map] bulk tag update failed:", error);
                        chip.disabled = false;
                        setStatus("Couldn't save that: " + error.message);
                    });
                });

                row.appendChild(chip);
            });

            shelf.appendChild(row);
            section.appendChild(shelf);
        });

        return section;
    }

    function buildBulkListsSection(ids, setStatus) {
        var section = document.createElement("section");
        section.className = "bulk-edit-section";

        var heading = document.createElement("h3");
        heading.textContent = "Lists";
        section.appendChild(heading);

        function postLists(body, onDone) {
            fetch(APP_PREFIX + "/api/places/lists/", {
                method:  "POST",
                headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
                body:    JSON.stringify(Object.assign({ ids: ids }, body))
            }).then(function (response) {
                return response.json().then(function (responseBody) {
                    if (!response.ok) {
                        throw new Error(responseBody.error || ("HTTP " + response.status));
                    }
                    return responseBody;
                });
            }).then(onDone).catch(function (error) {
                console.error("[map] bulk list update failed:", error);
                setStatus("Couldn't save that: " + error.message);
            });
        }

        if (bulkLists.length) {
            var addRow = document.createElement("div");
            addRow.className = "bulk-edit-list-row";

            var addSelect = document.createElement("select");
            addSelect.className = "search-input";
            bulkLists.forEach(function (list) {
                var option = document.createElement("option");
                option.value = list.id;
                option.textContent = list.name;
                addSelect.appendChild(option);
            });

            var addButton = document.createElement("button");
            addButton.type = "button";
            addButton.className = "action primary";
            addButton.textContent = "Add to list";
            addButton.addEventListener("click", function () {
                var name = addSelect.options[addSelect.selectedIndex].textContent;
                postLists({ action: "add", list_id: addSelect.value }, function () {
                    setStatus("Added " + ids.length.toLocaleString("en-US")
                        + " places to ‘" + name + "’.");
                });
            });

            addRow.appendChild(addSelect);
            addRow.appendChild(addButton);
            section.appendChild(addRow);

            var removeRow = document.createElement("div");
            removeRow.className = "bulk-edit-list-row";

            var removeSelect = addSelect.cloneNode(true);

            var removeButton = document.createElement("button");
            removeButton.type = "button";
            removeButton.className = "action is-danger-outline";
            removeButton.textContent = "Remove from list";
            removeButton.addEventListener("click", function () {
                var name = removeSelect.options[removeSelect.selectedIndex].textContent;
                postLists({ action: "remove", list_id: removeSelect.value }, function (responseBody) {
                    setStatus("Took " + responseBody.removed.toLocaleString("en-US")
                        + " of " + ids.length.toLocaleString("en-US")
                        + " places off ‘" + name + "’.");
                });
            });

            removeRow.appendChild(removeSelect);
            removeRow.appendChild(removeButton);
            section.appendChild(removeRow);
        }

        var createRow = document.createElement("div");
        createRow.className = "bulk-edit-list-row";

        var createInput = document.createElement("input");
        createInput.type = "text";
        createInput.className = "search-input";
        createInput.placeholder = "or a brand new list";
        createInput.maxLength = 80;
        createInput.autocomplete = "off";

        var createButton = document.createElement("button");
        createButton.type = "button";
        createButton.className = "action";
        createButton.textContent = "Create and add all";
        createButton.addEventListener("click", function () {
            var name = createInput.value.trim();
            if (!name) {
                setStatus("Give the new list a name first.");
                return;
            }
            postLists({ action: "create", new_list: name }, function (responseBody) {
                var verb = responseBody.existed
                    ? "Added"
                    : "Created ‘" + responseBody.name + "’ and added";
                setStatus(verb + " " + ids.length.toLocaleString("en-US") + " places"
                    + (responseBody.existed ? " to ‘" + responseBody.name + "’." : "."));
                createInput.value = "";
            });
        });

        createRow.appendChild(createInput);
        createRow.appendChild(createButton);
        section.appendChild(createRow);

        return section;
    }

    function openBulkEditModal(ids) {
        if (!modalOverlay || !modalBody || !ids.length) {
            return;
        }

        console.log("[map] opening bulk edit for", ids.length, "places:", ids);

        clearSelected();

        var panel = document.createElement("div");
        panel.className = "bulk-edit-panel";

        var title = document.createElement("h2");
        title.className = "bulk-edit-title";
        title.textContent = "Edit " + ids.length.toLocaleString("en-US")
            + " place" + (ids.length === 1 ? "" : "s");
        panel.appendChild(title);

        var statusLine = document.createElement("p");
        statusLine.className = "bulk-edit-status";
        statusLine.setAttribute("role", "status");
        statusLine.setAttribute("aria-live", "polite");
        panel.appendChild(statusLine);

        function setStatus(message) {
            statusLine.textContent = message;
        }

        panel.appendChild(buildBulkTagsSection(ids, setStatus));
        panel.appendChild(buildBulkListsSection(ids, setStatus));

        modalBody.innerHTML = "";
        modalBody.appendChild(panel);
        modalOverlay.hidden = false;
        document.body.classList.add("has-modal");
        modalOverlay.querySelector("[data-modal-close]").focus();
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
                entry.marker.setStyle(styleFor(false, false));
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

    function openSelectionPopup(sel) {
        var insideIds  = sel.insideIds;
        var outsideIds = sel.outsideIds;
        var count      = insideIds.length;
        var insideIncludedCount = count - sel.insideExcludedCount;

        console.log("[map] polygon popup opened:", count, "inside ("
            + insideIncludedCount + " included, " + sel.insideExcludedCount
            + " removed), " + outsideIds.length + " outside ("
            + sel.outsideIncludedCount + " included, "
            + (outsideIds.length - sel.outsideIncludedCount) + " removed)");

        var canExclude = insideIncludedCount > 0;
        var canIsolate = count > 0
            && (sel.outsideIncludedCount > 0 || sel.insideExcludedCount > 0);

        var body = document.createElement("div");
        body.className = "polygon-popup";

        var countLine = document.createElement("p");
        countLine.className = "polygon-popup-count";
        countLine.textContent = count
            ? count.toLocaleString("en-US") + " place" + (count === 1 ? "" : "s") + " in this area."
            : "No places in this area.";
        body.appendChild(countLine);

        if (count && !canExclude) {
            var excludeNote = document.createElement("p");
            excludeNote.className = "polygon-popup-note";
            excludeNote.textContent = "All already removed -- nothing to take out.";
            body.appendChild(excludeNote);
        }
        if (count && !canIsolate) {
            var isolateNote = document.createElement("p");
            isolateNote.className = "polygon-popup-note";
            isolateNote.textContent = "Already the only places showing.";
            body.appendChild(isolateNote);
        }

        if (count) {
            var actions = document.createElement("div");
            actions.className = "polygon-popup-actions";
            body.appendChild(actions);

            if (canExclude) {
                var excludeButton = document.createElement("button");
                excludeButton.type = "button";
                excludeButton.className = "action is-danger-outline";
                excludeButton.textContent = "Exclude selected";
                excludeButton.setAttribute("data-tip", "Removes just the places inside the shape.");
                excludeButton.addEventListener("click", function () {
                    console.log("[map] Exclude selected clicked, ids:", insideIds);
                    save(insideIds, true);
                    markDecided();
                    map.closePopup();
                });
                actions.appendChild(excludeButton);
            }

            if (canIsolate) {
                var includeButton = document.createElement("button");
                includeButton.type = "button";
                includeButton.className = "action primary";
                includeButton.textContent = "Include selected";
                includeButton.setAttribute("data-tip",
                    "Keeps only the places inside the shape -- removes everything else in view.");
                includeButton.addEventListener("click", function () {
                    console.log("[map] Include selected (isolate) clicked -- "
                        + "including", insideIds.length, "inside,",
                        "excluding", outsideIds.length, "outside");
                    var bounds = shape.getBounds();
                    save(insideIds, false);
                    save(outsideIds, true);
                    markDecided();
                    map.closePopup();
                    map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
                });
                actions.appendChild(includeButton);
            }

            var editButton = document.createElement("button");
            editButton.type = "button";
            editButton.className = "action";
            editButton.textContent = "Edit tags or lists";
            editButton.setAttribute("data-tip",
                "Add or remove tags, or file these places onto a list.");
            editButton.addEventListener("click", function () {
                console.log("[map] Edit tags or lists clicked, ids:", insideIds);
                var ids = insideIds.slice();
                map.closePopup();
                openBulkEditModal(ids);
            });
            actions.appendChild(editButton);
        }

        L.popup({
            className:    "polygon-popup-wrap",
            closeOnClick: false,
            maxWidth:     340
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
                entry.marker.setStyle(dimStyle(entry.excluded));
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

        openSelectionPopup({
            insideIds:            selectedIds,
            insideExcludedCount:  selectedExcludedCount,
            outsideIds:           outsideIds,
            outsideIncludedCount: outsideIncludedCount
        });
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
                    entry.marker.setStyle(styleFor(entry.excluded, false));
                }
            });
            activeSelection = null;
        }

        if (dimmedOutside) {
            dimmedOutside.forEach(function (id) {
                var entry = markers[id];
                if (entry) {
                    entry.marker.setStyle(styleFor(entry.excluded, false));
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
    }

    function setupPolygonSelect() {
        var LASSO_ICON =
            '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">'
            + '<path d="M12 3 21 9 18 20 6 20 3 9Z"/></svg>';

        var DrawControl = L.Control.extend({
            options: { position: "topright" },
            onAdd:   function () {
                var container = L.DomUtil.create("div", "map-draw-control");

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

        map.on("mousedown", function (e) {
            if (!drawing || activeSelection) {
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