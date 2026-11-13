/* ========================================================================
     About This File
   ======================================================================== */

/* Draws a walk's stops as numbered pins, joined by the real walking
   route when one was computed, or a straight line otherwise. Shared by
   the public walk page and the editor, which calls window.walkMap.render()
   again after every reorder, add, or remove so the map stays in sync
   with the list below it; the editor never has a route, so it always
   falls back to the straight line. */



/* ========================================================================
     Walk Map
   ======================================================================== */

(function () {
    "use strict";

    var view = document.querySelector("[data-walkview]");

    if (!view || typeof L === "undefined") {
        return;
    }

    var host    = document.getElementById("walk-map");
    var dataEl  = document.getElementById("walk-stops-data");
    var routeEl = document.getElementById("walk-route-data");

    if (!host) {
        return;
    }

    // Hand-synced with --color-navy
    var LINE_COLOR = "#1D3557";

    // Hand-synced with --color-gold
    var RING_COLOR = "#E9A23B";

    var map           = null;
    var line          = null;
    var markers       = [];
    var highlightLine = null;

    function pinIcon(number) {
        var size = 24;
        var html = '<div class="walk-pin" style="width:' + size + 'px;height:' + size + 'px">'
            + '<span>' + number + '</span></div>';

        return L.divIcon({
            className:  "walk-pin-icon",
            html:       html,
            iconSize:   [size, size],
            iconAnchor: [size / 2, size / 2]
        });
    }

    function clear() {
        markers.forEach(function (marker) { map.removeLayer(marker); });
        markers = [];
        if (line) {
            map.removeLayer(line);
            line = null;
        }
    }

    function render(stops) {
        var pinned = (stops || []).filter(function (stop) {
            return stop.lat != null && stop.lng != null;
        });

        if (!map) {
            if (!pinned.length) {
                return;
            }
            map = L.map(host, { scrollWheelZoom: false, zoomSnap: 0.25 });
            map.attributionControl.setPrefix(false);
            addBaseTiles(map);
        }

        clear();

        if (!pinned.length) {
            return;
        }

        var points = [];
        pinned.forEach(function (stop, index) {
            var marker = L.marker([stop.lat, stop.lng], {
                icon: pinIcon(index + 1)
            }).bindTooltip(stop.name).addTo(map);

            markers.push(marker);
            points.push([stop.lat, stop.lng]);
        });

        var routePoints = routePolyline.length > 1 ? routePolyline : points;

        line = L.polyline(routePoints, {
            color:   LINE_COLOR,
            weight:  3,
            opacity: 0.55
        }).addTo(map);

        map.fitBounds(points.length > 1 ? points : [points[0], points[0]], { padding: [32, 32], maxZoom: 16 });
    }

    // Jumps the map to one step's own path
    function selectStep(button, step) {
        document.querySelectorAll(".walk-step.is-active").forEach(function (active) {
            active.classList.remove("is-active");
        });
        button.classList.add("is-active");

        if (!map || !step.polyline || !step.polyline.length) {
            return;
        }

        if (highlightLine) {
            map.removeLayer(highlightLine);
        }

        var points = step.polyline.length > 1 ? step.polyline : [step.polyline[0], step.polyline[0]];
        highlightLine = L.polyline(points, {
            color:   RING_COLOR,
            weight:  5,
            opacity: 0.9
        }).addTo(map);

        map.flyToBounds(L.latLngBounds(points), { padding: [48, 48], maxZoom: 18 });
        host.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    var initial = [];
    if (dataEl) {
        try {
            initial = JSON.parse(dataEl.textContent) || [];
        } catch (error) {
            initial = [];
        }
    }

    var routePolyline = [];
    if (routeEl) {
        try {
            routePolyline = JSON.parse(routeEl.textContent) || [];
        } catch (error) {
            routePolyline = [];
        }
    }

    render(initial);

    // Matches the template's stop-then-step order
    var flatSteps = [];
    initial.forEach(function (stop) {
        var leg = stop.leg_to_next;
        if (leg && leg.steps) {
            flatSteps = flatSteps.concat(leg.steps);
        }
    });

    document.querySelectorAll(".walk-leg-steps .walk-step").forEach(function (button, index) {
        var step = flatSteps[index];
        if (step) {
            button.addEventListener("click", function () { selectStep(button, step); });
        }
    });

    window.walkMap = { render: render };
}());