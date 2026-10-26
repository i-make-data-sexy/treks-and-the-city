/* ========================================================================
     About This File
   ======================================================================== */

/* Adds a List/Map toggle, a Rating/Distance sort, and a "10 more by
   distance" button above each chat answer's result cards. chat.js calls
   setup() once a turn finishes, passing the results object it already
   builds so new cards reuse its own checkbox/add-to-list wiring. */



/* ========================================================================
     Results View
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    // Hand-synced with --color-navy
    var MARKER_COLOR = "#1D3557";

    function escapeHtml(text) {
        var div = document.createElement("div");
        div.textContent = text || "";
        return div.innerHTML;
    }

    function setup(results, allResults, searchContext) {
        if (!results || !allResults || !allResults.length) return;
        if (results.element.querySelector(".chat-results-bar")) return;

        var list       = results.element.querySelector(".chat-result-list");
        var selectAll  = results.element.querySelector(".chat-select-all");
        if (!list) return;

        var liveResults   = allResults.slice();
        var shownPlaceIds = liveResults
            .filter(function (r) { return r.source === "saved" && r.place_id; })
            .map(function (r) { return r.place_id; });
        var hasDistance = liveResults.some(function (r) { return typeof r.distance_miles === "number"; });

        var bar = buildBar(hasDistance);
        results.element.insertBefore(bar.element, list);

        var mapHolder = document.createElement("div");
        mapHolder.className = "chat-results-map";
        mapHolder.hidden = true;
        results.element.insertBefore(mapHolder, list);

        var map = null;

        function cardAt(index) {
            return list.querySelector('[data-result-index="' + index + '"]');
        }

        function applySort() {
            var key     = bar.sortSelect.value;
            var ordered = liveResults.map(function (result, index) {
                return { result: result, index: index };
            });

            ordered.sort(function (a, b) {
                if (key === "distance") {
                    var distA = typeof a.result.distance_miles === "number" ? a.result.distance_miles : Infinity;
                    var distB = typeof b.result.distance_miles === "number" ? b.result.distance_miles : Infinity;
                    return distA - distB;
                }
                var ratingA = typeof a.result.rating === "number" ? a.result.rating : -Infinity;
                var ratingB = typeof b.result.rating === "number" ? b.result.rating : -Infinity;
                return ratingB - ratingA;
            });

            ordered.forEach(function (entry) {
                var card = cardAt(entry.index);
                if (card) list.appendChild(card);
            });
        }

        bar.sortSelect.addEventListener("change", applySort);
        applySort();

        function showList() {
            list.hidden = false;
            mapHolder.hidden = true;
            if (selectAll) selectAll.style.display = "";
            bar.setActiveTab("list");
        }

        function showMap() {
            list.hidden = true;
            mapHolder.hidden = false;
            if (selectAll) selectAll.style.display = "none";
            bar.setActiveTab("map");

            if (!map) {
                map = buildMap(mapHolder, liveResults);
            } else {
                window.setTimeout(function () { map.invalidateSize(); }, 0);
            }
        }

        bar.onListTab(showList);
        bar.onMapTab(showMap);

        if (searchContext) wireLoadMore(results, searchContext, liveResults, shownPlaceIds, applySort);
    }

    function wireLoadMore(results, searchContext, liveResults, shownPlaceIds, applySort) {
        var moreBar = buildMoreButton();
        results.element.appendChild(moreBar.element);

        moreBar.button.addEventListener("click", function () {
            moreBar.setBusy(true);

            fetchMore(searchContext, shownPlaceIds).then(function (newResults) {
                moreBar.setBusy(false);

                if (!newResults.length) {
                    moreBar.setExhausted();
                    return;
                }

                newResults.forEach(function (result) {
                    if (result.source === "saved" && result.place_id) {
                        shownPlaceIds.push(result.place_id);
                    }
                    liveResults.push(result);
                    results.appendExtra(result);
                });

                applySort();
            }).catch(function () {
                moreBar.setBusy(false);
                window.alert("Couldn't load more places. Try again.");
            });
        });
    }

    function buildBar(hasDistance) {
        var element = document.createElement("div");
        element.className = "chat-results-bar";

        var tabs = document.createElement("div");
        tabs.className = "chat-view-tabs";

        var listTab = document.createElement("button");
        listTab.type = "button";
        listTab.className = "chat-view-tab is-active";
        listTab.textContent = "List view";

        var mapTab = document.createElement("button");
        mapTab.type = "button";
        mapTab.className = "chat-view-tab";
        mapTab.textContent = "Map view";

        tabs.appendChild(listTab);
        tabs.appendChild(mapTab);

        var sortLabel = document.createElement("label");
        sortLabel.className = "chat-sort-label";

        var sortText = document.createElement("span");
        sortText.textContent = "Sort";

        var sortSelect = document.createElement("select");
        sortSelect.className = "chat-sort-select";
        sortSelect.appendChild(buildOption("rating", "Rating"));
        if (hasDistance) sortSelect.appendChild(buildOption("distance", "Distance"));

        sortLabel.appendChild(sortText);
        sortLabel.appendChild(sortSelect);

        element.appendChild(tabs);
        element.appendChild(sortLabel);

        function setActiveTab(which) {
            listTab.classList.toggle("is-active", which === "list");
            mapTab.classList.toggle("is-active", which === "map");
        }

        return {
            element:      element,
            sortSelect:   sortSelect,
            setActiveTab: setActiveTab,
            onListTab:    function (fn) { listTab.addEventListener("click", fn); },
            onMapTab:     function (fn) { mapTab.addEventListener("click", fn); },
        };
    }

    function buildOption(value, label) {
        var option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        return option;
    }

    function buildMoreButton() {
        var element = document.createElement("div");
        element.className = "chat-more-row";

        var button = document.createElement("button");
        button.type = "button";
        button.className = "action chat-more-button";
        button.textContent = "10 more by distance";

        element.appendChild(button);

        return {
            element: element,
            button:  button,
            setBusy: function (busy) {
                button.disabled = busy;
                button.textContent = busy ? "Loading…" : "10 more by distance";
            },
            setExhausted: function () {
                button.disabled = true;
                button.textContent = "No more nearby";
            },
        };
    }

    function buildMap(container, results) {
        var points = results.filter(function (result) {
            return typeof result.lat === "number" && typeof result.lng === "number";
        });

        if (!points.length) {
            container.textContent = "No locations to show on a map yet.";
            return null;
        }

        var map = L.map(container, { scrollWheelZoom: false });
        addBaseTiles(map);

        var markers = points.map(function (result) {
            var marker = L.circleMarker([result.lat, result.lng], {
                radius:      7,
                weight:      2,
                color:       MARKER_COLOR,
                fillColor:   MARKER_COLOR,
                fillOpacity: 0.65
            }).addTo(map);
            marker.bindPopup(
                "<strong>" + escapeHtml(result.name) + "</strong>"
                + (result.address ? "<br>" + escapeHtml(result.address) : "")
            );
            return marker;
        });

        var group = L.featureGroup(markers);
        map.fitBounds(group.getBounds().pad(0.2));

        return map;
    }

    function fetchMore(searchContext, excludePlaceIds) {
        return fetch(APP_PREFIX + "/api/chat/more/", {
            method:  "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:    JSON.stringify({
                search_context:    searchContext,
                exclude_place_ids: excludePlaceIds,
            }),
        }).then(function (response) {
            return response.json().then(function (body) {
                if (!response.ok) throw new Error(body.error || "Request failed");
                return body.results || [];
            });
        });
    }

    window.chatResultsView = { setup: setup };
})();