/* ========================================================================
     About This File
   ======================================================================== */

/* Draws a walk's stops as numbered pins, joined by the real walking
   route when one was computed, or a straight line otherwise. Shared by
   the public walk page and the editor, which calls window.walkMap.render()
   again after every reorder, add, or remove so the map stays in sync
   with the list below it; the editor never has a route, so it always
   falls back to the straight line. Also runs live walking mode: tracks
   the phone's GPS, follows it on the map, and advances the directions
   banner as each turn is reached. */



/* ========================================================================
     Walk Map
   ======================================================================== */

(function () {
    "use strict";

    var view = document.querySelector("[data-walkview]");

    if (!view || typeof L === "undefined") {
        return;
    }

    var host          = document.getElementById("walk-map");
    var dataEl        = document.getElementById("walk-stops-data");
    var routeEl       = document.getElementById("walk-route-data");
    var startButton   = document.getElementById("walk-start-nav");
    var banner        = document.getElementById("walk-nav-banner");
    var exitButton    = document.getElementById("walk-nav-exit");
    var instructionEl = banner ? banner.querySelector(".walk-nav-instruction") : null;
    var nextEl        = banner ? banner.querySelector(".walk-nav-next")        : null;

    if (!host) {
        return;
    }

    // Hand-synced with --color-navy
    var LINE_COLOR = "#1D3557";

    // Hand-synced with --color-gold
    var RING_COLOR = "#E9A23B";

    // Hand-synced with --color-violet
    var HERE_COLOR = "#613D8F";

    // How close counts as "arrived" at a turn
    var ARRIVAL_METERS = 20;

    var map           = null;
    var line          = null;
    var markers       = [];
    var highlightLine = null;
    var hereMarker    = null;
    var watchId       = null;
    var navStepIndex  = 0;
    var stepButtons   = [];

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
            color:     LINE_COLOR,
            weight:    4,
            opacity:   0.6,
            dashArray: "1, 12",
            lineCap:   "round"
        }).addTo(map);

        map.fitBounds(points.length > 1 ? points : [points[0], points[0]], { padding: [32, 32], maxZoom: 16 });
    }

    function markActiveStep(button) {
        document.querySelectorAll(".walk-step.is-active").forEach(function (active) {
            active.classList.remove("is-active");
        });
        if (button) {
            button.classList.add("is-active");
        }
    }

    // Jumps the map to one step's own path
    function selectStep(button, step) {
        markActiveStep(button);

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

    // Shows one turn in the overlay banner
    function renderBanner(stepList, index) {
        var step = stepList[index];
        if (!step || !instructionEl) {
            return;
        }

        instructionEl.textContent = step.instruction;
        nextEl.textContent        = stepList[index + 1]
            ? "Then: " + stepList[index + 1].instruction
            : "You've arrived at the last stop.";

        markActiveStep(stepButtons[index]);
    }

    // Tracks live position, advances on arrival
    function onPosition(stepList, position) {
        if (!map) {
            return;
        }

        var here = L.latLng(position.coords.latitude, position.coords.longitude);

        if (hereMarker) {
            hereMarker.setLatLng(here);
        } else {
            hereMarker = L.circleMarker(here, {
                radius:      9,
                color:       "#fff",
                weight:      3,
                fillColor:   HERE_COLOR,
                fillOpacity: 1
            }).addTo(map);
        }

        map.panTo(here, { animate: true });

        var step   = stepList[navStepIndex];
        var target = step && step.polyline && step.polyline.length
            ? step.polyline[step.polyline.length - 1]
            : null;

        if (target && here.distanceTo(target) < ARRIVAL_METERS && navStepIndex < stepList.length - 1) {
            navStepIndex += 1;
            renderBanner(stepList, navStepIndex);
        }
    }

    function onPositionError(error) {
        if (!instructionEl) {
            return;
        }
        instructionEl.textContent = "Couldn't get your location. Check that this site can "
            + "use location in your phone's settings.";
        nextEl.textContent = "";
        if (error.code === error.PERMISSION_DENIED) {
            stopNavigation();
            banner.hidden = false;
        }
    }

    function stopNavigation() {
        if (watchId != null) {
            navigator.geolocation.clearWatch(watchId);
            watchId = null;
        }
        if (hereMarker && map) {
            map.removeLayer(hereMarker);
            hereMarker = null;
        }
        if (banner) {
            banner.hidden = true;
        }
        if (startButton) {
            startButton.hidden = false;
        }
        markActiveStep(null);
    }

    function startNavigation(stepList) {
        if (!navigator.geolocation || !stepList.length) {
            if (instructionEl && banner) {
                instructionEl.textContent = "This browser can't share your location.";
                nextEl.textContent        = "";
                banner.hidden             = false;
            }
            return;
        }

        navStepIndex = 0;
        banner.hidden       = false;
        startButton.hidden  = true;
        renderBanner(stepList, 0);

        // Centers on the route's start, for now
        if (map && routePolyline.length) {
            map.setView(routePolyline[0], 17);
        }

        watchId = navigator.geolocation.watchPosition(
            function (position) { onPosition(stepList, position); },
            onPositionError,
            { enableHighAccuracy: true, maximumAge: 5000, timeout: 15000 }
        );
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
            stepButtons.push(button);
            button.addEventListener("click", function () { selectStep(button, step); });
        }
    });

    if (startButton) {
        startButton.addEventListener("click", function () { startNavigation(flatSteps); });
    }
    if (exitButton) {
        exitButton.addEventListener("click", stopNavigation);
    }

    window.walkMap = { render: render };
}());