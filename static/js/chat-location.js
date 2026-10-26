/* ========================================================================
     About This File
   ======================================================================== */

/* Resolves the Chat page's "Near me" Location option to real coordinates
   via the browser's own geolocation. Mirrors the map view's own Near me
   (search-controls.js): a quick low-accuracy try, a slower high-accuracy
   retry, then a short wait for a late fix, falling back to the default
   region with a plain explanation if none of that ever lands. */



/* ========================================================================
     Near Me
   ======================================================================== */

(function () {
    "use strict";

    var locationEl = document.getElementById("chat-location");
    var statusEl   = document.querySelector(".chat-location-status");
    if (!locationEl) return;

    var FIRST_TRY         = {enableHighAccuracy: false, timeout: 10000, maximumAge: 600000};
    var SECOND_TRY        = {enableHighAccuracy: true, timeout: 20000, maximumAge: 0};
    var RETRY_PAUSE_MS    = 400;
    var LINGER_MS         = 25000;
    var PERMISSION_DENIED = 1;

    var coords      = null;
    var watchId     = null;
    var lingerTimer = null;

    function setStatus(text) {
        if (!statusEl) return;
        statusEl.textContent = text || "";
        statusEl.hidden = !text;
    }

    function stopLingering() {
        if (lingerTimer !== null) {
            window.clearTimeout(lingerTimer);
            lingerTimer = null;
        }
        if (watchId !== null && navigator.geolocation) {
            navigator.geolocation.clearWatch(watchId);
            watchId = null;
        }
    }

    function usePosition(position) {
        stopLingering();
        coords = position.coords.latitude.toFixed(6)
            + "," + position.coords.longitude.toFixed(6);
        setStatus("");
    }

    function giveUp() {
        stopLingering();
        coords = null;
        locationEl.value = "nyc";
        setStatus("");
        window.alert(
            "Couldn't get your location. Check that this site has "
            + "permission to see it, then pick Near me again."
        );
    }

    // Keeps listening a little longer for a late fix
    function lingerForLateFix() {
        if (!navigator.geolocation.watchPosition
                || !navigator.geolocation.clearWatch) {
            return;
        }

        stopLingering();
        lingerTimer = window.setTimeout(stopLingering, LINGER_MS);

        watchId = navigator.geolocation.watchPosition(
            usePosition,
            function (error) {
                if (error && error.code === PERMISSION_DENIED) stopLingering();
            },
            {enableHighAccuracy: false, maximumAge: 600000, timeout: LINGER_MS}
        );
    }

    function requestLocation() {
        if (!navigator.geolocation) {
            locationEl.value = "nyc";
            window.alert("This browser can't share your location.");
            return;
        }

        stopLingering();
        setStatus("Finding your location…");

        navigator.geolocation.getCurrentPosition(
            usePosition,
            function (error) {
                if (error && error.code === PERMISSION_DENIED) {
                    giveUp();
                    return;
                }

                window.setTimeout(function () {
                    navigator.geolocation.getCurrentPosition(
                        usePosition,
                        function (laterError) {
                            giveUp();
                            if (!laterError || laterError.code !== PERMISSION_DENIED) {
                                lingerForLateFix();
                            }
                        },
                        SECOND_TRY
                    );
                }, RETRY_PAUSE_MS);
            },
            FIRST_TRY
        );
    }

    locationEl.addEventListener("change", function () {
        stopLingering();
        coords = null;
        setStatus("");

        if (locationEl.value === "near") requestLocation();
    });

    // chat.js reads this while near is picked
    window.chatNearMeCoords = function () {
        return coords;
    };
})();