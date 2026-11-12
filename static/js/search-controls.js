/* ========================================================================
     About This File
   ======================================================================== */

/* Search form controls: service worker registration, Near me, the facet
   badges, the price slider, the filter panel tabs, and option sorting.
   Each section below is its own IIFE. */



/* ========================================================================
     Front End Behavior
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";


    /* ================================================
         Service worker registration
       ================================================ */

    if ("serviceWorker" in navigator) {
        window.addEventListener("load", function () {
            navigator.serviceWorker.register(APP_PREFIX + "/sw.js", { scope: APP_PREFIX + "/" })
                .catch(function (error) {
                    // A failed registration should never break the page
                    console.warn("Service worker registration failed", error);
                });
        });

        var reloadedForUpdate = false;
        navigator.serviceWorker.addEventListener("controllerchange", function () {
            if (reloadedForUpdate) {
                return;
            }
            reloadedForUpdate = true;
            window.location.reload();
        });
    }
}());



/* ========================================================================
     Near me
   ======================================================================== */

(function () {
    "use strict";

    var form   = document.querySelector("[data-search-form]");
    var toggle = document.querySelector("[data-near-me-toggle]");

    if (!form || !toggle) {
        return;
    }

    var toggleRow = toggle.closest(".toggle-switch");

    var LOCATION_PREF_KEY = "treks:use-location";

    var CLEARED_KEY = "treks:cleared-filters";

    // Reads and clears the cleared-on-purpose flag
    function takeClearedFlag() {
        try {
            var cleared = window.sessionStorage.getItem(CLEARED_KEY) === "1";

            window.sessionStorage.removeItem(CLEARED_KEY);
            return cleared;
        } catch (_) {
            return false;
        }
    }

    var cleared = takeClearedFlag();

    var landing = new URL(window.location.href);

    if (landing.searchParams.has("all")) {
        landing.searchParams.delete("all");
        window.history.replaceState(null, "", landing);
        cleared = true;
    }

    document.addEventListener("click", function (event) {
        if (event.target.closest("[data-clear-all]")) {
            try {
                window.sessionStorage.setItem(CLEARED_KEY, "1");
            } catch (_) {
                // Without storage, landing starts Use my location
            }
        }
    });

    try {
        window.localStorage.removeItem(LOCATION_PREF_KEY);
    } catch (_) {
        // Nothing to clear when storage is blocked
    }

    // Says whether Use my location was turned off
    function locationTurnedOff() {
        try {
            return window.sessionStorage.getItem(LOCATION_PREF_KEY) === "off";
        } catch (_) {
            return false;
        }
    }

    // Remembers the switch's position for this visit
    function rememberLocationChoice(on) {
        try {
            if (on) {
                window.sessionStorage.removeItem(LOCATION_PREF_KEY);
            } else {
                window.sessionStorage.setItem(LOCATION_PREF_KEY, "off");
            }
        } catch (_) {
            // Not remembering is smaller than not working
        }
    }

    // Shows or clears the locating state on the switch
    function setLocating(locating) {
        toggle.disabled = locating;

        if (toggleRow) {
            toggleRow.classList.toggle("is-locating", locating);
        }
    }

    var view = document.querySelector("[data-mapview]");

    // Drops the cold-landing spinner, reveals the map
    function revealDefaultView() {
        if (view) {
            view.classList.remove("pending-near-me");
        }
    }

    var SPINNER_LIMIT_MS = 9000;

    // Returns the hidden near field, remade if missing
    function nearField() {
        var input = form.querySelector('input[name="near"]');

        if (!input) {
            input = document.createElement("input");
            input.type = "hidden";
            input.name = "near";
            form.appendChild(input);
        }

        return input;
    }

    // Drops a stale label from the address search
    function clearNearLabel() {
        var field = form.querySelector('input[name="near_label"]');

        if (field) {
            field.value = "";
        }
    }

    var FIRST_TRY  = {enableHighAccuracy: false, timeout: 10000, maximumAge: 600000};
    var SECOND_TRY = {enableHighAccuracy: true, timeout: 20000, maximumAge: 0};

    var RETRY_PAUSE_MS = 400;

    var LINGER_MS = 25000;

    var PERMISSION_DENIED = 1;

    // Turns a fix into the Near me filter, then reloads
    function useLocation(position) {
        var field = nearField();

        field.value = position.coords.latitude.toFixed(6)
            + "," + position.coords.longitude.toFixed(6);
        field.setAttribute("data-chip-label", "near me");
        field.setAttribute("data-chip-kind", "other");

        clearNearLabel();

        var viewportField = form.querySelector('input[name="viewport"]');
        if (viewportField) {
            viewportField.parentNode.removeChild(viewportField);
        }
        var viewField = form.querySelector('input[name="view"]');
        if (viewField) {
            viewField.parentNode.removeChild(viewField);
        }

        setLocating(false);
        toggle.checked = true;

        field.dispatchEvent(new Event("change", {bubbles: true}));
        form.dispatchEvent(new CustomEvent("filters:apply", {bubbles: true}));
    }

    // Gives up once every locate pass comes up empty
    function giveUp(silent) {
        setLocating(false);
        toggle.checked = false;
        revealDefaultView();
        if (!silent) {
            window.alert(
                "Couldn't get your location. Check that this site "
                + "has permission to see it and try again."
            );
        }
    }

    var lingerWatchId = null;
    var lingerTimer   = null;

    // Closes the lingering ear, if one is open
    function stopLingering() {
        if (lingerTimer !== null) {
            window.clearTimeout(lingerTimer);
            lingerTimer = null;
        }
        if (lingerWatchId !== null && navigator.geolocation) {
            navigator.geolocation.clearWatch(lingerWatchId);
            lingerWatchId = null;
        }
    }

    // Keeps listening for a fix after both asks fail
    function lingerForLateFix() {
        // An uncancelable watch is worse than none
        if (!navigator.geolocation.watchPosition
                || !navigator.geolocation.clearWatch) {
            return;
        }

        stopLingering();

        lingerTimer = window.setTimeout(stopLingering, LINGER_MS);

        lingerWatchId = navigator.geolocation.watchPosition(
            function (position) {
                stopLingering();
                useLocation(position);
            },
            function (error) {
                if (error && error.code === PERMISSION_DENIED) {
                    stopLingering();
                }
            },
            {enableHighAccuracy: false, maximumAge: 600000, timeout: LINGER_MS}
        );
    }

    // Skips the alert for the automatic attempt
    function requestNearMe(silent) {
        if (!navigator.geolocation) {
            revealDefaultView();
            if (!silent) {
                window.alert("This browser can't share your location.");
            }
            return;
        }

        stopLingering();

        setLocating(true);

        navigator.geolocation.getCurrentPosition(
            useLocation,
            function (error) {
                logLocationError("first try", error);

                if (error && error.code === PERMISSION_DENIED) {
                    giveUp(silent);
                    return;
                }

                window.setTimeout(function () {
                    navigator.geolocation.getCurrentPosition(
                        useLocation,
                        function (laterError) {
                            logLocationError("retry", laterError);
                            giveUp(silent);

                            if (!laterError
                                    || laterError.code !== PERMISSION_DENIED) {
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

    // Logs why a location request failed
    function logLocationError(stage, error) {
        var codes = {1: "PERMISSION_DENIED", 2: "POSITION_UNAVAILABLE", 3: "TIMEOUT"};
        var code  = error && codes[error.code];

        console.warn(
            "Near me (" + stage + "): "
            + (code || "unknown") + " -- "
            + (error && error.message)
        );
    }

    // Turns Near me back off, the switch going off
    function clearNearMe() {
        stopLingering();

        var field = form.querySelector('input[name="near"]');

        if (field) {
            field.parentNode.removeChild(field);
        }

        clearNearLabel();

        toggle.checked = false;
        form.dispatchEvent(new CustomEvent("filters:apply", {bubbles: true}));
    }

    toggle.addEventListener("change", function () {
        rememberLocationChoice(toggle.checked);

        if (!toggle.checked) {
            clearNearMe();
            return;
        }

        requestNearMe(false);
    });

    // Starts the cold-landing geolocation pass
    function startColdLanding() {
        if (!window.location.search) {
            if (locationTurnedOff() || cleared) {
                revealDefaultView();
                return;
            }

            window.setTimeout(revealDefaultView, SPINNER_LIMIT_MS);
            requestNearMe(true);
        }
    }

    // Waits for scripts to finish loading first
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", startColdLanding);
    } else {
        startColdLanding();
    }
}());



/* ========================================================================
     Near an address or listing
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var form  = document.querySelector("[data-search-form]");
    var input = document.querySelector("[data-near-search-input]");
    var go    = document.querySelector("[data-near-search-go]");

    if (!form || !input || !go) {
        return;
    }

    // Sends the current filters to the resolve step
    function goToNearSearch() {
        var query = input.value.trim();

        if (!query) {
            input.focus();
            return;
        }

        var params = new URLSearchParams();

        for (var entry of new FormData(form).entries()) {
            if (typeof entry[1] === "string" && entry[1] !== "") {
                params.append(entry[0], entry[1]);
            }
        }

        window.location.href = APP_PREFIX + "/near/?" + params.toString();
    }

    go.addEventListener("click", goToNearSearch);

    input.addEventListener("keydown", function (event) {
        if (event.key === "Enter") {
            event.preventDefault();
            goToNearSearch();
        }
    });
}());



/* ========================================================================
     Facet badges
   ======================================================================== */

(function () {
    "use strict";

    document.addEventListener("click", function (event) {
        var button = event.target.closest("[data-facet-btn]");

        if (!button) {
            return;
        }

        var card   = button.closest(".card");
        var badges = card && card.querySelector("[data-badges]");

        if (!badges) {
            return;
        }

        badges.setAttribute("data-facet", button.getAttribute("data-facet-btn"));

        Array.prototype.forEach.call(
            card.querySelectorAll("[data-facet-btn]"),
            function (el) {
                var active = el === button;
                el.classList.toggle("is-active", active);
                el.setAttribute("aria-pressed", active ? "true" : "false");
            }
        );
    });

    document.addEventListener("click", function (event) {
        var button = event.target.closest("[data-edit-toggle]");

        if (!button) {
            return;
        }

        var card   = button.closest(".card");
        var editor = card && card.querySelector(
            "." + button.getAttribute("data-edit-toggle"));

        if (!editor) {
            return;
        }

        editor.open = !editor.open;
        button.setAttribute("aria-expanded", editor.open ? "true" : "false");
        button.classList.toggle("is-editing", editor.open);

        if (editor.open) {
            var field = editor.querySelector("input, textarea, select");
            if (field) {
                field.focus();
            }
        }
    });

    document.addEventListener("click", function (event) {
        var chip = event.target.closest("[data-chip]");

        if (!chip || !chip.closest('[data-chip-mode="filter"]')) {
            return;
        }

        // Leave modified clicks alone for open-in-new-tab
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
            return;
        }

        event.preventDefault();

        var key    = chip.getAttribute("data-chip");
        var value  = chip.getAttribute("data-chip-value");
        var params = new URLSearchParams(window.location.search);

        var values = params.getAll(key);
        params.delete(key);

        var at = values.indexOf(value);
        if (at === -1) {
            values.push(value);
        } else {
            values.splice(at, 1);
        }

        values.forEach(function (v) { params.append(key, v); });

        var qs = params.toString();
        window.location.href = window.location.pathname + (qs ? "?" + qs : "");
    });
}());



/* ========================================================================
     Price tier slider
   ======================================================================== */

(function () {
    "use strict";

    var sliders = document.querySelectorAll("[data-price-slider]");
    if (!sliders.length) {
        return;
    }

    var form     = document.querySelector("[data-search-form]");
    var minInput = form.querySelector("[data-price-min-input]");
    var maxInput = form.querySelector("[data-price-max-input]");

    var STEPS = 4;

    // Wires a slider to the hidden min/max inputs
    function setupSlider(slider) {
        var track     = slider.querySelector(".price-slider-track");
        var range     = slider.querySelector("[data-price-range]");
        var minHandle = slider.querySelector('[data-handle="min"]');
        var maxHandle = slider.querySelector('[data-handle="max"]');

        var minValue     = parseInt(slider.getAttribute("data-start-min"), 10) || 1;
        var maxValue     = parseInt(slider.getAttribute("data-start-max"), 10) || STEPS;
        var activeHandle = null;

        // Converts a step (1-4) to a left-offset percent
        function percentFor(value) {
            return ((value - 1) / (STEPS - 1)) * 100;
        }

        // Positions both handles and the range between them
        function render() {
            var minPercent = percentFor(minValue);
            var maxPercent = percentFor(maxValue);

            minHandle.style.left = minPercent + "%";
            maxHandle.style.left = maxPercent + "%";
            range.style.left = minPercent + "%";
            range.style.width = (maxPercent - minPercent) + "%";

            minHandle.setAttribute("aria-valuenow", minValue);
            maxHandle.setAttribute("aria-valuenow", maxValue);
        }

        // Snaps a pointer's x to the nearest price step
        function stepFromPointer(clientX) {
            var rect  = track.getBoundingClientRect();
            var ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
            return Math.round(ratio * (STEPS - 1)) + 1;
        }

        // Writes the current values into the hidden fields
        function commit() {
            minInput.value = minValue;
            maxInput.value = maxValue;

            form.dispatchEvent(new CustomEvent("price:change", {bubbles: true}));
        }

        form.addEventListener("price:change", function () {
            var fromMin = parseInt(minInput.value, 10);
            var fromMax = parseInt(maxInput.value, 10);

            minValue = fromMin >= 1 && fromMin <= STEPS ? fromMin : 1;
            maxValue = fromMax >= 1 && fromMax <= STEPS ? fromMax : STEPS;
            render();
        });

        form.addEventListener("price:reset", function () {
            minValue = 1;
            maxValue = STEPS;
            render();
        });

        function bindHandle(handle, isMin) {
            handle.addEventListener("pointerdown", function (event) {
                activeHandle = isMin ? "min" : "max";

                try {
                    handle.setPointerCapture(event.pointerId);
                } catch (_) {
                }

                event.preventDefault();
            });

            handle.addEventListener("keydown", function (event) {
                var delta = 0;

                if (event.key === "ArrowLeft" || event.key === "ArrowDown") {
                    delta = -1;
                } else if (event.key === "ArrowRight" || event.key === "ArrowUp") {
                    delta = 1;
                } else {
                    return;
                }

                event.preventDefault();

                var next = Math.max(1, Math.min(STEPS, (isMin ? minValue : maxValue) + delta));

                if (isMin) {
                    minValue = Math.min(next, maxValue);
                } else {
                    maxValue = Math.max(next, minValue);
                }

                render();
                commit();
            });
        }

        bindHandle(minHandle, true);
        bindHandle(maxHandle, false);

        slider.addEventListener("pointermove", function (event) {
            if (!activeHandle) {
                return;
            }

            var value = stepFromPointer(event.clientX);

            if (activeHandle === "min") {
                minValue = Math.min(value, maxValue);
            } else {
                maxValue = Math.max(value, minValue);
            }

            render();
        });

        function releaseHandle() {
            if (!activeHandle) {
                return;
            }

            activeHandle = null;
            commit();
        }

        slider.addEventListener("pointerup", releaseHandle);
        slider.addEventListener("pointercancel", releaseHandle);

        render();
    }

    Array.prototype.forEach.call(sliders, setupSlider);
}());



/* ========================================================================
     Duplicate controls stay in sync
   ======================================================================== */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");
    if (!form) {
        return;
    }

    form.addEventListener("change", function (event) {
        var target = event.target;

        if (target.type !== "checkbox" || !target.name) {
            return;
        }

        var siblings = form.querySelectorAll(
            'input[type="checkbox"][name="' + target.name + '"][value="' + target.value + '"]'
        );

        if (siblings.length < 2) {
            return;
        }

        Array.prototype.forEach.call(siblings, function (input) {
            if (input !== target) {
                input.checked = target.checked;
            }
        });
    });
}());



/* ========================================================================
     Disable tooltips
   ======================================================================== */

(function () {
    "use strict";

    var STORAGE_KEY = "tatc-tooltips-disabled";
    var toggles     = document.querySelectorAll("[data-disable-tooltips] input");

    if (!toggles.length) {
        return;
    }

    function apply(disabled) {
        document.documentElement.classList.toggle("tooltips-disabled", disabled);
        Array.prototype.forEach.call(toggles, function (input) {
            input.checked = disabled;
        });
    }

    var stored = null;
    try {
        stored = window.localStorage.getItem(STORAGE_KEY);
    } catch (_) {
    }

    apply(stored === "1");

    Array.prototype.forEach.call(toggles, function (input) {
        input.addEventListener("change", function () {
            apply(input.checked);

            try {
                window.localStorage.setItem(STORAGE_KEY, input.checked ? "1" : "0");
            } catch (_) {
            }
        });
    });
}());



/* ========================================================================
     Clamped long-form text
   ======================================================================== */

(function () {
    "use strict";

    var blocks = document.querySelectorAll("[data-clamp]");

    Array.prototype.forEach.call(blocks, function (block) {
        var toggle = block.querySelector("[data-clamp-toggle]");

        if (!toggle) {
            return;
        }

        toggle.addEventListener("click", function () {
            var open = block.classList.toggle("is-open");
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
            toggle.querySelector("[data-clamp-more]").hidden = open;
            toggle.querySelector("[data-clamp-less]").hidden = !open;
        });
    });
}());



/* ========================================================================
     Filter panel tabs
   ======================================================================== */

(function () {
    "use strict";

    Array.prototype.forEach.call(
        document.querySelectorAll(".dropdown-panel"),
        function (panel) {
            var tabs = panel.querySelectorAll("[data-filter-tab]");

            if (!tabs.length) {
                return;
            }

            var panes  = panel.querySelectorAll("[data-filter-pane]");
            var titles = panel.querySelectorAll("[data-section-title]");

            Array.prototype.forEach.call(tabs, function (tab) {
                tab.addEventListener("click", function () {
                    var name    = tab.getAttribute("data-filter-tab");
                    var showAll = name === "all";

                    Array.prototype.forEach.call(tabs, function (other) {
                        other.classList.toggle("is-active", other === tab);
                    });

                    Array.prototype.forEach.call(panes, function (pane) {
                        pane.hidden = !showAll
                            && pane.getAttribute("data-filter-pane") !== name;
                    });

                    Array.prototype.forEach.call(titles, function (title) {
                        title.hidden = !showAll;
                    });

                });
            });
        }
    );
}());



/* ========================================================================
     Sorting the options inside a filter panel
   ======================================================================== */

(function () {
    "use strict";

    Array.prototype.forEach.call(
        document.querySelectorAll(".dropdown-panel"),
        function (panel) {
            var controls = panel.querySelector("[data-sort-key]");

            if (!controls) {
                return;
            }

            var key = "count";
            var dir = "desc";

            // Splits a pane into runs between its group headings
            function blocks(pane) {
                var runs = [];
                var run  = [];

                Array.prototype.forEach.call(pane.children, function (node) {
                    if (node.hasAttribute("data-group")) {
                        if (run.length) {
                            runs.push(run);
                        }
                        run = [];
                        return;
                    }
                    if (node.classList.contains("dropdown-row")) {
                        run.push(node);
                    }
                });

                if (run.length) {
                    runs.push(run);
                }

                return runs;
            }

            // Reorders panes and Active groups to the setting
            function apply() {
                Array.prototype.forEach.call(
                    panel.querySelectorAll(
                        "[data-filter-pane], "
                        + '[data-active-group="lists"], [data-active-group="tags"]'
                    ),
                    function (pane) {
                        blocks(pane).forEach(function (rows) {
                            var anchor = rows[rows.length - 1].nextSibling;

                            rows.slice().sort(function (a, b) {
                                var result;

                                if (key === "abc") {
                                    result = (a.getAttribute("data-label") || "")
                                        .localeCompare(
                                            b.getAttribute("data-label") || "",
                                            undefined,
                                            {sensitivity: "base"}
                                        );
                                } else {
                                    result =
                                        parseInt(a.getAttribute("data-count"), 10)
                                        - parseInt(b.getAttribute("data-count"), 10);
                                }

                                return dir === "desc" ? -result : result;
                            }).forEach(function (row) {
                                pane.insertBefore(row, anchor);
                            });
                        });
                    }
                );
            }

            var onlyActive = panel.querySelector("[data-only-active] input");

            // Hides unticked rows when Only active is on
            function applyOnlyActive() {
                var on = onlyActive && onlyActive.checked;

                Array.prototype.forEach.call(
                    panel.querySelectorAll(".dropdown-row"),
                    function (row) {
                        var box = row.querySelector("input");
                        row.classList.toggle(
                            "is-inactive", Boolean(on) && box && !box.checked
                        );
                    }
                );

                Array.prototype.forEach.call(
                    panel.querySelectorAll("[data-group]"),
                    function (heading) {
                        var node = heading.nextElementSibling;
                        var any  = false;

                        while (node && !node.hasAttribute("data-group")) {
                            if (node.classList.contains("dropdown-row")
                                    && !node.classList.contains("is-inactive")) {
                                any = true;
                                break;
                            }
                            node = node.nextElementSibling;
                        }

                        heading.classList.toggle("is-inactive", Boolean(on) && !any);
                    }
                );
            }

            if (onlyActive) {
                onlyActive.addEventListener("change", applyOnlyActive);

                panel.addEventListener("change", function (event) {
                    if (event.target.type === "checkbox") {
                        applyOnlyActive();
                    }
                });
            }

            panel.addEventListener("click", function (event) {
                var button = event.target.closest("[data-sort-key], [data-sort-dir]");

                if (!button || !panel.contains(button)) {
                    return;
                }

                var group = button.parentNode;

                Array.prototype.forEach.call(
                    group.querySelectorAll(".sort-btn"),
                    function (other) {
                        other.classList.toggle("is-active", other === button);
                    }
                );

                if (button.hasAttribute("data-sort-key")) {
                    key = button.getAttribute("data-sort-key");
                } else {
                    dir = button.getAttribute("data-sort-dir");
                }

                apply();
            });

            panel.addEventListener("filters:resort", apply);

            apply();
        }
    );
}());