/* ========================================================================
     About This File
   ======================================================================== */

/* Front-end behavior: search, filters, the map, tagging, Quick Add, and
   the review and no-pin screens. Each section below is its own IIFE. */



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

    /**
     * Reads and removes the one-landing "cleared on purpose" flag
     *
     * Returns:
     *     bool: True when this page load is a deliberate clear
     */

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
                // Without storage, the landing starts Use my location
            }
        }
    });

    try {
        window.localStorage.removeItem(LOCATION_PREF_KEY);
    } catch (_) {
        // Nothing to clear when storage is blocked
    }

    /**
     * Reads whether Use my location was turned off during this visit
     *
     * Returns:
     *     bool: True when the cold-landing request should be skipped
     */

    function locationTurnedOff() {
        try {
            return window.sessionStorage.getItem(LOCATION_PREF_KEY) === "off";
        } catch (_) {
            return false;
        }
    }

    /**
     * Remembers the switch's position for the rest of this visit
     *
     * Args:
     *     on (bool): Whether Use my location is now on
     */

    function rememberLocationChoice(on) {
        try {
            if (on) {
                window.sessionStorage.removeItem(LOCATION_PREF_KEY);
            } else {
                window.sessionStorage.setItem(LOCATION_PREF_KEY, "off");
            }
        } catch (_) {
            // Not remembering is a smaller problem than not working
        }
    }

    /**
     * Shows or clears the locating state on the switch
     *
     * Args:
     *     locating (bool): Whether a location request is in flight
     */

    function setLocating(locating) {
        toggle.disabled = locating;

        if (toggleRow) {
            toggleRow.classList.toggle("is-locating", locating);
        }
    }

    var view = document.querySelector("[data-mapview]");

    /**
     * Drops the cold-landing spinner and reveals the rendered map
     */

    function revealDefaultView() {
        if (view) {
            view.classList.remove("pending-near-me");
        }
    }

    var SPINNER_LIMIT_MS = 9000;

    /**
     * Returns the hidden `near` field, recreated if the chip well removed it
     */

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

    var FIRST_TRY  = {enableHighAccuracy: false, timeout: 10000, maximumAge: 600000};
    var SECOND_TRY = {enableHighAccuracy: true, timeout: 20000, maximumAge: 0};

    var RETRY_PAUSE_MS = 400;

    var LINGER_MS = 25000;

    var PERMISSION_DENIED = 1;

    /**
     * Turns a fix into the Near me filter, then reloads through it
     *
     * Args:
     *     position (GeolocationPosition): The browser's answer
     */

    function useLocation(position) {
        var field = nearField();

        field.value = position.coords.latitude.toFixed(6)
            + "," + position.coords.longitude.toFixed(6);
        field.setAttribute("data-chip-label", "near me");
        field.setAttribute("data-chip-kind", "other");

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

    /**
     * Gives up on locating, once every pass has come back empty
     *
     * Args:
     *     silent (bool): Suppresses the alert (see requestNearMe())
     */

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

    /**
     * Closes the lingering ear, if one is open
     */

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

    /**
     * Keeps listening for a fix after both direct asks have failed
     */

    function lingerForLateFix() {
        // A watch that cannot be shut off again is worse than none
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

    /**
     * Prompts for the device's location and turns Near me on
     *
     * Args:
     *     silent (bool): Suppresses the failure alert. The automatic
     *         trigger is a background attempt nobody explicitly asked
     *         for on this particular visit, so it should fail quietly
     *         into the ordinary default view rather than interrupt
     *         with a popup; a manual tap earns the alert, since the
     *         person tapping is waiting on an answer.
     */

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
                if (error && error.code === PERMISSION_DENIED) {
                    giveUp(silent);
                    return;
                }

                window.setTimeout(function () {
                    navigator.geolocation.getCurrentPosition(
                        useLocation,
                        function (laterError) {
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

    /**
     * Turns Near me back off, which is the switch going off
     */

    function clearNearMe() {
        stopLingering();

        var field = form.querySelector('input[name="near"]');

        if (field) {
            field.parentNode.removeChild(field);
        }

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

    if (!window.location.search) {
        if (locationTurnedOff() || cleared) {
            revealDefaultView();
            return;
        }

        window.setTimeout(revealDefaultView, SPINNER_LIMIT_MS);
        requestNearMe(true);
    }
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

        // Leave modified clicks alone so open-in-new-tab still works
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

    /**
     * Wires one slider widget to the shared hidden min/max inputs
     *
     * Args:
     *     slider (Element): One [data-price-slider]
     */

    function setupSlider(slider) {
        var track     = slider.querySelector(".price-slider-track");
        var range     = slider.querySelector("[data-price-range]");
        var minHandle = slider.querySelector('[data-handle="min"]');
        var maxHandle = slider.querySelector('[data-handle="max"]');

        var minValue     = parseInt(slider.getAttribute("data-start-min"), 10) || 1;
        var maxValue     = parseInt(slider.getAttribute("data-start-max"), 10) || STEPS;
        var activeHandle = null;

        /**
         * Converts a step value (1-4) into a left-offset percentage
         */

        function percentFor(value) {
            return ((value - 1) / (STEPS - 1)) * 100;
        }

        /**
         * Positions both handles and the range between them
         */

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

        /**
         * Snaps a pointer's x position to the nearest price step
         */

        function stepFromPointer(clientX) {
            var rect  = track.getBoundingClientRect();
            var ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
            return Math.round(ratio * (STEPS - 1)) + 1;
        }

        /**
         * Writes the current values into the shared hidden fields
         */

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

            /**
             * Splits a pane into the runs of rows between its group headings
             *
             * Args:
             *     pane (Element): One [data-filter-pane]
             *
             * Returns:
             *     Array: Arrays of .dropdown-row elements
             */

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

            /**
             * Reorders every pane and Active group in this panel to the current setting
             */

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

            /**
             * Hides every unticked row when Only show active options is on
             */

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



/* ========================================================================
     Active filters
   ======================================================================== */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");

    if (!form) {
        return;
    }

    var minInput   = form.querySelector("[data-price-min-input]");
    var maxInput   = form.querySelector("[data-price-max-input]");
    var nearToggle = document.querySelector("[data-near-me-toggle]");
    var PANES      = ["lists", "tags", "other"];
    var dragging   = false;

    /**
     * Says whether a price bound is set, by the chip row's own test
     *
     * Returns:
     *     bool: True when either bound has a value
     */

    function priceIsSet() {
        if (!minInput || !maxInput) {
            return false;
        }

        return Boolean(
            parseInt(minInput.value, 10) || parseInt(maxInput.value, 10)
        );
    }

    /**
     * Says whether Near me is on
     *
     * Returns:
     *     bool: True when the switch is on
     */

    function nearIsOn() {
        return Boolean(nearToggle && nearToggle.checked);
    }

    /**
     * Builds one panel's Near me stand-in row
     *
     * Returns:
     *     Element|null: The switch's label, or null when the page has
     *     no Near me switch
     */

    function buildNearMirror() {
        if (!nearToggle) {
            return null;
        }

        var row    = document.createElement("label");
        var source = nearToggle.closest(".toggle-switch");

        row.className = "dropdown-row";
        row.setAttribute("data-label", "Near me");
        row.setAttribute("data-near-me-mirror", "");

        if (source && source.hasAttribute("data-tip")) {
            row.setAttribute("data-tip", source.getAttribute("data-tip"));
        }

        row.innerHTML = '<input type="checkbox" checked><span>Near me</span>';

        row.querySelector("input").addEventListener("change", function (event) {
            nearToggle.checked = event.target.checked;
            nearToggle.dispatchEvent(new Event("change", {bubbles: true}));
        });

        return row;
    }

    /**
     * Wires one filter panel's Active area and tab counts
     *
     * Args:
     *     panel (Element): One .dropdown-panel holding an Active area
     *
     * Returns:
     *     Function: Re-runs the layout, passing true to flash anything
     *     that moves
     */

    function setupPanel(panel) {
        var area       = panel.querySelector("[data-active-area]");
        var units      = [];
        var nearMirror = buildNearMirror();

        Array.prototype.forEach.call(
            panel.querySelectorAll("[data-filter-pane]"),
            function (pane) {
                var from = pane.getAttribute("data-filter-pane");

                Array.prototype.forEach.call(
                    pane.querySelectorAll(
                        ".dropdown-row, .filter-toggle-row, [data-cost-unit]"
                    ),
                    function (el) {
                        var home = document.createComment(" active-filter home ");

                        el.parentNode.insertBefore(home, el);
                        el.setAttribute("data-active-from", from);
                        units.push({el: el, home: home, from: from});
                    }
                );
            }
        );

        /**
         * Says whether one control is a filter that is on right now
         *
         * Args:
         *     unit (Object): One {el, home, from} entry
         *
         * Returns:
         *     bool: True when it belongs in the Active area
         */

        function isOn(unit) {
            if (unit.el.hasAttribute("data-cost-unit")) {
                var free = unit.el.querySelector('input[name="include_free"]');

                return priceIsSet() || Boolean(free && free.checked);
            }

            var box = unit.el.querySelector('input[type="checkbox"][name]');

            return Boolean(box && box.checked);
        }

        /**
         * Hides a heading or pane whose controls all moved to the Active area
         */

        function markEmptied() {
            Array.prototype.forEach.call(
                panel.querySelectorAll("[data-filter-pane]"),
                function (pane) {
                    Array.prototype.forEach.call(pane.children, function (heading) {
                        if (!heading.matches("p.dropdown-group")) {
                            return;
                        }

                        var node = heading.nextElementSibling;
                        var any  = false;

                        while (node && !node.matches(
                            "p.dropdown-group, .dropdown-group-row"
                        )) {
                            if (node.matches(
                                ".dropdown-row, .filter-toggle-row, [data-cost-unit]"
                            )) {
                                any = true;
                                break;
                            }
                            node = node.nextElementSibling;
                        }

                        heading.classList.toggle("is-emptied", !any);
                    });

                    var name    = pane.getAttribute("data-filter-pane");
                    var started = units.some(function (unit) {
                        return unit.from === name;
                    });

                    pane.classList.toggle(
                        "is-emptied",
                        name !== "other" && started
                            && !pane.querySelector(".dropdown-row")
                    );
                }
            );
        }

        /**
         * Shows the Active groups the current tab covers
         */

        function showForTab() {
            var tab  = panel.querySelector(".filter-tab.is-active");
            var name = tab ? tab.getAttribute("data-filter-tab") : "all";
            var any  = false;

            Array.prototype.forEach.call(
                area.querySelectorAll("[data-active-group]"),
                function (group) {
                    // The Near me group answers to Preferences' tab
                    var owner = group.getAttribute("data-active-tab")
                        || group.getAttribute("data-active-group");
                    var show  = (name === "all" || name === owner)
                        && group.children.length > 0;

                    group.hidden = !show;
                    any = any || show;
                }
            );

            area.hidden = !any;
        }

        /**
         * Fills in the count pill on each tab
         */

        function count() {
            var tally = {lists: 0, tags: 0, other: 0};

            Array.prototype.forEach.call(
                panel.querySelectorAll(
                    'input[type="checkbox"][name][data-chip-label]'
                ),
                function (box) {
                    var holder = box.closest("[data-active-from]");
                    var from   = holder && holder.getAttribute("data-active-from");

                    if (box.checked && tally.hasOwnProperty(from)) {
                        tally[from] += 1;
                    }
                }
            );

            if (priceIsSet() && panel.querySelector("[data-cost-unit]")) {
                tally.other += 1;
            }

            if (nearIsOn()) {
                tally.other += 1;
            }

            var total = tally.lists + tally.tags + tally.other;

            Array.prototype.forEach.call(
                panel.querySelectorAll("[data-filter-tab]"),
                function (tab) {
                    var pill = tab.querySelector("[data-tab-count]");
                    var name = tab.getAttribute("data-filter-tab");
                    var n    = name === "all" ? total : (tally[name] || 0);

                    if (!pill) {
                        return;
                    }

                    pill.textContent = n.toLocaleString("en-US");
                    pill.hidden = !n;
                }
            );
        }

        /**
         * Moves every control into place, then refreshes headings and counts
         *
         * Args:
         *     flash (bool): Briefly highlight whatever moved, which only
         *         earns its keep when the move answers your own tick
         */

        function layout(flash) {
            count();

            if (dragging) {
                return;
            }

            var focused = document.activeElement;
            var moved   = [];

            units.forEach(function (unit) {
                var on = isOn(unit);

                if (on === area.contains(unit.el)) {
                    return;
                }

                if (!on) {
                    unit.home.parentNode.insertBefore(unit.el, unit.home.nextSibling);
                }
                moved.push(unit);
            });

            units.forEach(function (unit) {
                if (isOn(unit)) {
                    area.querySelector(
                        '[data-active-group="' + unit.from + '"]'
                    ).appendChild(unit.el);
                }
            });

            if (moved.length) {
                panel.dispatchEvent(new CustomEvent("filters:resort"));
            }

            if (focused && moved.some(function (unit) {
                return unit.el.contains(focused);
            })) {
                focused.focus({preventScroll: true});
            }

            if (flash) {
                moved.forEach(function (unit) {
                    unit.el.classList.remove("is-arriving");

                    void unit.el.offsetWidth;
                    unit.el.classList.add("is-arriving");
                });
            }

            placeNearMirror(flash);
            markEmptied();
            showForTab();
        }

        /**
         * Puts the Near me stand-in at the top of the Active area while it is on
         *
         * Args:
         *     flash (bool): Highlight it when it arrives
         */

        function placeNearMirror(flash) {
            if (!nearMirror) {
                return;
            }

            var group = area.querySelector('[data-active-group="near"]');
            var on    = nearIsOn();
            var box   = nearMirror.querySelector("input");

            box.checked = on;

            if (!on) {
                if (nearMirror.parentNode) {
                    nearMirror.parentNode.removeChild(nearMirror);
                }
                return;
            }

            if (!group.contains(nearMirror)) {
                group.appendChild(nearMirror);

                if (flash) {
                    nearMirror.classList.remove("is-arriving");
                    void nearMirror.offsetWidth;
                    nearMirror.classList.add("is-arriving");
                }
            }
        }

        panel.addEventListener("animationend", function (event) {
            event.target.classList.remove("is-arriving");
        });

        panel.addEventListener("click", function (event) {
            if (event.target.closest("[data-filter-tab]")) {
                showForTab();
            }
        });

        layout(false);

        return layout;
    }

    var layouts = [];

    Array.prototype.forEach.call(
        document.querySelectorAll(".dropdown-panel"),
        function (panel) {
            if (panel.querySelector("[data-active-area]")) {
                layouts.push(setupPanel(panel));
            }
        }
    );

    if (!layouts.length) {
        return;
    }

    /**
     * Re-runs both panels' layouts, since the two share switches and prices
     *
     * Args:
     *     flash (bool): Highlight whatever moves
     */

    function layoutAll(flash) {
        layouts.forEach(function (layout) {
            layout(flash);
        });
    }

    form.addEventListener("change", function () {
        layoutAll(true);
    });
    form.addEventListener("price:change", function () {
        layoutAll(true);
    });
    form.addEventListener("price:reset", function () {
        layoutAll(false);
    });

    form.addEventListener("pointerdown", function (event) {
        if (event.target.closest(".price-slider")) {
            dragging = true;
        }
    }, true);

    ["pointerup", "pointercancel"].forEach(function (type) {
        window.addEventListener(type, function () {
            if (dragging) {
                dragging = false;
                layoutAll(true);
            }
        });
    });
}());



/* ========================================================================
     Place action tabs (tagging screen)
   ======================================================================== */

(function () {
    "use strict";

    var tabs = document.querySelectorAll("[data-action-tab]");

    if (!tabs.length) {
        return;
    }

    var panes = document.querySelectorAll("[data-action-pane]");

    Array.prototype.forEach.call(tabs, function (tab) {
        tab.addEventListener("click", function () {
            var name = tab.getAttribute("data-action-tab");

            Array.prototype.forEach.call(tabs, function (other) {
                other.classList.toggle("is-active", other === tab);
            });

            Array.prototype.forEach.call(panes, function (pane) {
                pane.hidden = pane.getAttribute("data-action-pane") !== name;
            });
        });
    });
}());



/* ========================================================================
     Restroom search
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    document.addEventListener("click", function (event) {
        var button = event.target.closest("[data-restroom-search-button]");

        if (!button) {
            return;
        }

        var wrap    = button.closest("[data-restroom-search]");
        var placeId = wrap.getAttribute("data-place-id");
        var result  = wrap.querySelector("[data-restroom-search-result]");
        var select  = wrap.parentElement.querySelector('select[name="restroom"]');

        button.disabled = true;
        button.textContent = "Searching...";
        result.hidden = true;

        fetch(APP_PREFIX + "/places/" + placeId + "/restroom/search/", {
            method:  "POST",
            headers: { "X-CSRFToken": CSRF_TOKEN }
        })
            .then(function (response) { return response.json(); })
            .then(function (data) {
                result.hidden = false;

                if (data.status !== "ok") {
                    result.textContent = "That search did not go through. "
                        + "Check the app is still running.";
                    return;
                }

                var labels = { yes: "Yes", no: "No", unclear: "Unclear" };
                result.textContent = "Claude says: " + labels[data.verdict]
                    + (data.note ? " -- " + data.note : "");

                if (data.applied && select) {
                    select.value = "yes";
                }
            })
            .catch(function () {
                result.hidden = false;
                result.textContent = "That search did not go through. "
                    + "Check the app is still running.";
            })
            .then(function () {
                button.disabled = false;
                button.textContent = "Search Google";
            });
    });
}());



/* ========================================================================
     Clearable filter inputs
   ======================================================================== */

(function () {
    "use strict";

    var inputs = document.querySelectorAll("[data-clearable-input]");

    Array.prototype.forEach.call(inputs, function (input) {
        var clearButton = input.parentElement.querySelector("[data-clearable-clear]");

        if (!clearButton) {
            return;
        }

        input.addEventListener("input", function () {
            clearButton.hidden = input.value.length === 0;
        });

        clearButton.addEventListener("click", function () {
            input.value = "";
            clearButton.hidden = true;
            input.focus();

            var form = input.closest("form");

            if (!form) {
                return;
            }

            var submitButton = form.querySelector('button[type="submit"]');

            if (submitButton) {
                submitButton.click();
            } else {
                form.submit();
            }
        });
    });
}());



/* ========================================================================
     Tagging
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    var tagger = document.querySelector("[data-tagger]");

    if (!tagger) {
        return;
    }

    var placeId = tagger.getAttribute("data-place-id");

    /**
     * Sends one toggle to the server and reconciles the UI with the result
     */

    function toggle(chip) {
        var slug         = chip.getAttribute("data-slug");
        var wasOn        = chip.classList.contains("is-on");
        var wasSuggested = chip.classList.contains("is-suggested");

        // Flip straight away so a fast tagging pass never feels laggy
        chip.classList.toggle("is-on");
        chip.classList.remove("is-suggested");
        chip.setAttribute("aria-pressed", wasOn ? "false" : "true");

        // Keepalive survives a back button pressed right after the tap
        fetch(APP_PREFIX + "/api/tags/toggle/", {
            method:    "POST",
            headers:   { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:      JSON.stringify({ place_id: placeId, slug: slug }),
            keepalive: true
        })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("save failed");
                }
                return response.json();
            })
            .then(function (data) {
                syncChip(slug, data.applied);

                // A child tag pulls its parent in, so show that happening
                (data.implied || []).forEach(function (impliedSlug) {
                    syncChip(impliedSlug, true);
                });

                updateProgress(data.progress);
            })
            .catch(function () {
                // Put it back the way it was and say so
                chip.classList.toggle("is-on", wasOn);
                if (wasSuggested) {
                    chip.classList.add("is-suggested");
                }
                chip.setAttribute("aria-pressed", wasOn ? "true" : "false");
                chip.title = "That did not save. Check the app is still running.";
            });
    }

    /**
     * Puts every chip for a slug into the given state
     */

    function syncChip(slug, isOn) {
        var chips = tagger.querySelectorAll('[data-slug="' + slug + '"]');

        Array.prototype.forEach.call(chips, function (chip) {
            chip.classList.toggle("is-on", isOn);
            chip.classList.remove("is-suggested");
            chip.setAttribute("aria-pressed", isOn ? "true" : "false");
        });
    }

    /**
     * Moves the progress bar without a page reload
     */

    function updateProgress(progress) {
        if (!progress) {
            return;
        }

        var bar = document.querySelector(".progress-bar span");
        if (bar) {
            bar.style.width = progress.percent + "%";
        }
    }

    tagger.addEventListener("click", function (event) {
        var chip = event.target.closest(".tag-chip");

        if (chip && !chip.classList.contains("is-static")) {
            event.preventDefault();
            toggle(chip);
        }
    });
}());



/* ========================================================================
     Check every suggested tag at once
   ======================================================================== */

document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-check-all-tags]");
    if (!button) {
        return;
    }

    event.preventDefault();

    var form = button.closest("form");
    if (!form) {
        return;
    }

    var boxes = form.querySelectorAll(
        ".quick-save-tags input[type=\"checkbox\"][data-suggested]"
    );
    Array.prototype.forEach.call(boxes, function (box) {
        box.checked = true;
    });
});



/* ========================================================================
     List picker
   ======================================================================== */

(function () {
    "use strict";

    var picker = document.querySelector("[data-list-picker]");

    if (!picker) {
        return;
    }

    /**
     * Puts a row's styling and spelled-out state in step with its checkbox
     */

    function sync(row) {
        var box   = row.querySelector('input[type="checkbox"]');
        var state = row.querySelector(".picker-state");

        row.classList.toggle("is-on", box.checked);

        if (state) {
            state.textContent = box.checked ? "in the app" : "hidden";
        }
    }

    /**
     * Recounts what is ticked for the running total
     */

    function updateSummary() {
        var rows  = picker.querySelectorAll(".picker-row");
        var lists = 0;

        var seen   = Object.create(null);
        var places = 0;

        Array.prototype.forEach.call(rows, function (row) {
            if (!row.querySelector('input[type="checkbox"]').checked) {
                return;
            }

            lists += 1;
            var ids = (row.getAttribute("data-place-ids") || "").split(",");

            ids.forEach(function (id) {
                if (id && !seen[id]) {
                    seen[id] = true;
                    places += 1;
                }
            });
        });

        var listOut  = picker.querySelector("[data-lists]");
        var placeOut = picker.querySelector("[data-places-total]");

        if (listOut) {
            listOut.textContent = lists.toLocaleString("en-US");
        }
        if (placeOut) {
            placeOut.textContent = places.toLocaleString("en-US");
        }
    }

    picker.addEventListener("change", function (event) {
        var row = event.target.closest(".picker-row");
        if (row) {
            sync(row);
            updateSummary();
        }
    });

    picker.addEventListener("click", function (event) {
        var global = event.target.closest("[data-all-global]");

        if (global) {
            event.preventDefault();
            var on = global.getAttribute("data-all-global") === "1";

            Array.prototype.forEach.call(
                picker.querySelectorAll(".picker-row"),
                function (row) {
                    row.querySelector('input[type="checkbox"]').checked = on;
                    sync(row);
                }
            );

            updateSummary();
            return;
        }

        var button = event.target.closest("[data-all]");

        if (!button) {
            return;
        }

        event.preventDefault();
        var wanted = button.getAttribute("data-all") === "1";
        var bucket = button.closest(".picker-bucket");
        var rows   = bucket.querySelectorAll(".picker-row");

        Array.prototype.forEach.call(rows, function (row) {
            row.querySelector('input[type="checkbox"]').checked = wanted;
            sync(row);
        });

        updateSummary();
    });

    updateSummary();
}());



/* ========================================================================
     No Pin bulk select
   ======================================================================== */

(function () {
    "use strict";

    var bar = document.querySelector("[data-bulk-remove]");

    if (!bar) {
        return;
    }

    var form         = document.querySelector("[data-bulk-remove-form]");
    var selectAll    = bar.querySelector("[data-bulk-select-all]");
    var countOut     = bar.querySelector("[data-bulk-count]");
    var submitButton = bar.querySelector("[data-bulk-submit]");

    function boxes() {
        return document.querySelectorAll("[data-bulk-checkbox]");
    }

    /**
     * Puts the count, button, confirm message, and Select all in step with the ticks
     */

    function refresh() {
        var all     = boxes();
        var checked = 0;

        Array.prototype.forEach.call(all, function (box) {
            if (box.checked) {
                checked += 1;
            }
        });

        if (countOut) {
            countOut.textContent = checked.toLocaleString("en-US") + " selected";
        }

        if (submitButton) {
            submitButton.disabled = checked === 0;
        }

        if (form) {
            form.setAttribute(
                "data-confirm-remove",
                "Remove " + checked.toLocaleString("en-US")
                    + (checked === 1 ? " place" : " places")
                    + " from the app for good? There is no undo."
            );
        }

        if (selectAll) {
            selectAll.checked = all.length > 0 && checked === all.length;
        }
    }

    document.addEventListener("change", function (event) {
        if (event.target.closest && event.target.closest("[data-bulk-checkbox]")) {
            refresh();
        }
    });

    if (selectAll) {
        selectAll.addEventListener("change", function () {
            var wanted = selectAll.checked;
            Array.prototype.forEach.call(boxes(), function (box) {
                box.checked = wanted;
            });
            refresh();
        });
    }

    refresh();
}());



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

    var host          = document.getElementById("list-map");
    var data          = document.getElementById("map-data");
    var nearPointData = document.getElementById("near-point");
    var mapViewData   = document.getElementById("map-view");
    var markers       = {};
    var map           = null;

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

    var IN_COLOR  = "#1D3557";
    var OUT_COLOR = "#9aa3ac";

    var NEAR_ME_COLOR = "#613D8F";

    // How close a tap has to land on the first vertex to close the shape
    var CLOSE_RADIUS = 12;

    // Movement before a press counts as a drag instead of a click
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
                L.circleMarker(nearPoint, {
                    radius:      8,
                    weight:      2,
                    color:       "#fff",
                    fillColor:   NEAR_ME_COLOR,
                    fillOpacity: 1
                }).bindTooltip("You are here").addTo(map);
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

        // Keepalive survives a back button pressed right after the click
        fetch(APP_PREFIX + "/api/places/exclude/", {
            method:    "POST",
            headers:   { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:      JSON.stringify({ ids: ids, excluded: excluded }),
            keepalive: true
        }).then(function (response) {
            // A 4xx/5xx still resolves; check response.ok explicitly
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

        if (canExclude || canIsolate) {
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



/* ========================================================================
     Empty results notice
   ======================================================================== */

(function () {
    "use strict";

    var view    = document.querySelector("[data-mapview]");
    var overlay = document.getElementById("empty-results-notice");

    if (!view || !overlay || view.dataset.resultsEmpty !== "1") {
        return;
    }

    var dismissButton = overlay.querySelector("[data-notice-dismiss]");

    function closeModal() {
        overlay.hidden = true;
    }

    overlay.hidden = false;
    dismissButton.focus();

    dismissButton.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (event) {
        if (event.target === overlay) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !overlay.hidden) {
            closeModal();
        }
    });
}());



/* ========================================================================
     Listing pin map
   ======================================================================== */

(function () {
    "use strict";

    var host = document.getElementById("listing-map");

    if (!host || typeof L === "undefined") {
        return;
    }

    var lat = parseFloat(host.getAttribute("data-lat"));
    var lng = parseFloat(host.getAttribute("data-lng"));

    if (isNaN(lat) || isNaN(lng)) {
        return;
    }

    var map = L.map(host, {
        scrollWheelZoom:     false,
        wheelPxPerZoomLevel: 120
    }).setView([lat, lng], 15);

    map.attributionControl.setPrefix(false);

    addBaseTiles(map);

    L.circleMarker([lat, lng], {
        radius:      9,
        weight:      2,
        color:       "#1D3557",
        fillColor:   "#1D3557",
        fillOpacity: 0.65
    }).addTo(map);

    setupWheelZoom(map);
}());



/* ========================================================================
     Tooltips
   ======================================================================== */

(function () {
    "use strict";

    var MARGIN = 10;
    var GAP    = 8;

    var bubble  = null;
    var current = null;

    function ensureBubble() {
        if (bubble) {
            return bubble;
        }

        bubble = document.createElement("div");
        bubble.className = "tip";
        bubble.setAttribute("role", "tooltip");
        bubble.hidden = true;
        document.body.appendChild(bubble);

        return bubble;
    }

    /**
     * Places the bubble beside its trigger, clamped inside its box
     */

    function position(target) {
        var tip = ensureBubble();
        var r   = target.getBoundingClientRect();

        var box     = target.closest(".options-panel, .card, .picker-bucket, .wrap");
        var rect    = box ? box.getBoundingClientRect() : null;
        var inPanel = Boolean(box && box.classList.contains("options-panel"));

        var minLeft   = Math.max(MARGIN, rect ? rect.left + MARGIN : MARGIN);
        var maxRight  = Math.min(window.innerWidth - MARGIN,
                                 rect ? rect.right - MARGIN : window.innerWidth - MARGIN);
        var minTop    = Math.max(MARGIN, inPanel ? rect.top + MARGIN : MARGIN);
        var maxBottom = Math.min(window.innerHeight - MARGIN,
                                 inPanel ? rect.bottom - MARGIN : window.innerHeight - MARGIN);

        tip.style.maxWidth = "";
        if (tip.offsetWidth > maxRight - minLeft) {
            tip.style.maxWidth = (maxRight - minLeft) + "px";
        }

        var tw = tip.offsetWidth;
        var th = tip.offsetHeight;

        // Prefer below, flip above when it would run off the bottom
        var top = r.bottom + GAP;
        if (top + th > maxBottom) {
            top = r.top - GAP - th;
        }

        top = Math.min(top, maxBottom - th);

        var left = r.left + r.width / 2 - tw / 2;
        left = Math.max(minLeft, Math.min(left, maxRight - tw));

        tip.style.top = Math.max(minTop, top) + "px";
        tip.style.left = left + "px";
    }

    function show(target) {
        if (document.documentElement.classList.contains("tooltips-disabled")) {
            return;
        }

        if (window.matchMedia && window.matchMedia("(hover: none)").matches) {
            return;
        }

        var text = target.getAttribute("data-tip");

        if (!text) {
            return;
        }

        var owner = target.closest("details");

        if (target.tagName === "SUMMARY" && owner && owner.open) {
            return;
        }

        var tip = ensureBubble();
        tip.textContent = text;
        tip.hidden = false;

        // Measure with the real text in place, then position
        tip.style.left = "-9999px";
        tip.style.top = "0";
        position(target);

        current = target;
    }

    function hide() {
        if (bubble) {
            bubble.hidden = true;
        }
        current = null;
    }

    document.addEventListener("mouseover", function (event) {
        var target = event.target.closest("[data-tip]");
        if (target && target !== current) {
            show(target);
        }
    });

    document.addEventListener("mouseout", function (event) {
        var target = event.target.closest("[data-tip]");
        if (target && target === current) {
            hide();
        }
    });

    // Keyboard users get the same bubble
    document.addEventListener("focusin", function (event) {
        var target = event.target.closest("[data-tip]");
        if (target) {
            show(target);
        }
    });

    document.addEventListener("focusout", hide);

    document.addEventListener("toggle", function (event) {
        if (event.target.tagName === "DETAILS" && event.target.open) {
            hide();
        }
    }, true);

    // A stranded bubble reads as a bug, so drop it whenever things move
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") { hide(); }
    });
}());



/* ========================================================================
     An info-icon inside a <summary> doesn't toggle it
   ======================================================================== */

(function () {
    "use strict";

    document.addEventListener("click", function (event) {
        var icon = event.target.closest(".info-icon");

        if (icon && icon.closest("summary")) {
            event.preventDefault();
        }
    });
}());



/* ========================================================================
     The Include and Exclude dropdowns
   ======================================================================== */

(function () {
    "use strict";

    var dropdowns = Array.prototype.slice.call(
        document.querySelectorAll("[data-filter-dropdown]")
    );

    if (!dropdowns.length) {
        return;
    }

    dropdowns.forEach(function (dropdown) {
        setupDropdown(dropdown);

        // Opening one closes the other, so their panels never overlap
        dropdown.addEventListener("toggle", function () {
            if (!dropdown.open) {
                return;
            }
            dropdowns.forEach(function (other) {
                if (other !== dropdown) {
                    other.open = false;
                }
            });
        });
    });

    document.addEventListener("click", function (event) {
        dropdowns.forEach(function (dropdown) {
            if (dropdown.open && !dropdown.contains(event.target)) {
                dropdown.open = false;
            }
        });
    });

    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape") {
            return;
        }
        dropdowns.forEach(function (dropdown) {
            dropdown.open = false;
        });
    });

    /**
     * Hides headings and sections a search has emptied
     *
     * Args:
     *     dropdown (Element): The <details> the search box lives in
     */

    function hideEmptyHeadings(dropdown) {
        Array.prototype.forEach.call(
            dropdown.querySelectorAll("[data-group]"),
            function (heading) {
                var node = heading.nextElementSibling;
                var any  = false;

                while (node && !node.hasAttribute("data-group")) {
                    if (node.classList.contains("dropdown-row")
                            && !node.classList.contains("is-hidden")) {
                        any = true;
                        break;
                    }
                    node = node.nextElementSibling;
                }

                heading.classList.toggle("is-hidden", !any);
            }
        );

        Array.prototype.forEach.call(
            dropdown.querySelectorAll("[data-filter-pane]"),
            function (pane) {
                var rows = pane.querySelectorAll(".dropdown-row");

                if (!rows.length
                        || pane.querySelector(".toggle-switch, .price-filter")) {
                    return;
                }

                var any = Array.prototype.some.call(rows, function (row) {
                    return !row.classList.contains("is-hidden");
                });

                pane.classList.toggle("is-hidden", !any);
            }
        );
    }

    /**
     * Wires one dropdown's type-to-filter box, when it has one
     *
     * Args:
     *     dropdown (Element): The <details> holding the panel
     */

    function setupDropdown(dropdown) {
    var search = dropdown.querySelector("[data-dropdown-search]");

    if (search) {
        search.addEventListener("input", function () {
            var needle = search.value.trim().toLowerCase();
            var rows   = dropdown.querySelectorAll(".dropdown-row");

            Array.prototype.forEach.call(rows, function (row) {
                var label = (row.getAttribute("data-label") || "").toLowerCase();

                var checked = row.querySelector("input").checked;
                row.classList.toggle(
                    "is-hidden", Boolean(needle) && !checked
                        && label.indexOf(needle) === -1
                );
            });

            hideEmptyHeadings(dropdown);
        });

        // Typing should not be swallowed by the summary's toggle handling
        search.addEventListener("keydown", function (event) {
            if (event.key === " ") {
                event.stopPropagation();
            }
        });
    }
    }
}());



/* ========================================================================
     The options menu
   ======================================================================== */

(function () {
    "use strict";

    var menu = document.querySelector("[data-options-menu]");

    if (!menu) {
        return;
    }

    var sideButtons = menu.querySelectorAll("[data-filter-side]");
    var dropdowns   = menu.querySelectorAll("[data-filter-dropdown][data-side]");

    /**
     * Shows the dropdown for one side and hides the other
     *
     * Args:
     *     side (str): "in" for Include or "out" for Exclude
     */

    function showSide(side) {
        Array.prototype.forEach.call(sideButtons, function (button) {
            var active = button.getAttribute("data-filter-side") === side;

            button.classList.toggle("is-active", active);
            button.setAttribute("aria-pressed", active ? "true" : "false");
        });

        Array.prototype.forEach.call(dropdowns, function (dropdown) {
            var shown = dropdown.getAttribute("data-side") === side;

            dropdown.hidden = !shown;

            dropdown.open = shown;
        });
    }

    Array.prototype.forEach.call(sideButtons, function (button) {
        button.addEventListener("click", function (event) {
            event.stopPropagation();
            showSide(button.getAttribute("data-filter-side"));
        });
    });

    document.addEventListener("click", function (event) {
        if (menu.open && !menu.contains(event.target)) {
            menu.open = false;
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && menu.open) {
            menu.open = false;
            menu.querySelector("summary").focus();
        }
    });

    var closeButton = menu.querySelector("[data-options-close]");

    if (closeButton) {
        closeButton.addEventListener("click", function () {
            menu.open = false;
            menu.querySelector("summary").focus();
        });
    }

    var summary = menu.querySelector("summary");
    var modes   = menu.querySelectorAll("[data-search-mode]");

    /**
     * Reports whether any of the three search switches is on
     *
     * Returns:
     *     bool: True when Match case, whole word, or regex is ticked
     */

    function anyModeOn() {
        return Array.prototype.some.call(modes, function (mode) {
            return mode.checked;
        });
    }

    /**
     * Adds or removes the dot on the options button to match the switches
     */

    function updateDot() {
        var dot = summary.querySelector(".options-dot");

        if (anyModeOn() && !dot) {
            dot = document.createElement("span");
            dot.className = "options-dot";
            dot.setAttribute("aria-hidden", "true");
            summary.appendChild(dot);
        } else if (!anyModeOn() && dot) {
            dot.parentNode.removeChild(dot);
        }
    }

    Array.prototype.forEach.call(modes, function (box) {
        box.addEventListener("change", updateDot);
    });

    var advanced      = menu.querySelector("[data-advanced-toggle]");
    var advancedModes = menu.querySelector("[data-advanced-modes]");
    var ADVANCED_KEY  = "treks:advanced-search";

    try {
        window.localStorage.removeItem(ADVANCED_KEY);
    } catch (_) {
        // Nothing to clear when storage is blocked
    }

    if (advanced && advancedModes) {
        try {
            if (window.sessionStorage.getItem(ADVANCED_KEY) === "on") {
                advanced.checked = true;
                advancedModes.hidden = false;
            }
        } catch (_) {
            // Storage blocked reads as the default, which is off
        }

        advanced.addEventListener("change", function () {
            advancedModes.hidden = !advanced.checked;

            try {
                if (advanced.checked) {
                    window.sessionStorage.setItem(ADVANCED_KEY, "on");
                } else {
                    window.sessionStorage.removeItem(ADVANCED_KEY);
                }
            } catch (_) {
                // Not remembering is a smaller problem than not working
            }

            if (advanced.checked || !anyModeOn()) {
                return;
            }

            Array.prototype.forEach.call(modes, function (mode) {
                mode.checked = false;
            });
            updateDot();

            var text = document.querySelector(".search-input");
            if (text && text.value.trim()) {
                menu.dispatchEvent(new CustomEvent("search:rerun", {bubbles: true}));
            }
        });
    }
}());



/* ========================================================================
     The basemap
   ======================================================================== */

function addBaseTiles(map) {
    return L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/"
        + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        {
            maxZoom:     16,
            attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, "
                + "FAO, NOAA, USGS, &copy; OpenStreetMap contributors, "
                + "and the GIS User Community"
        }
    ).addTo(map);
}



/* ========================================================================
     Zooming a map without the +/- buttons
   ======================================================================== */

/**
 * Zooms the map on Ctrl/Cmd plus scroll and hints on a plain scroll
 *
 * Args:
 *     map (L.Map): A map constructed with scrollWheelZoom: false. This
 *         is what turns it selectively back on.
 */

function setupWheelZoom(map) {
    var container = map.getContainer();
    var hint      = null;
    var hideTimer = null;

    function showHint() {
        if (!hint) {
            hint = document.createElement("div");
            hint.className = "map-zoom-hint";
            hint.textContent = "Use Ctrl + scroll to zoom the map";
            hint.setAttribute("aria-hidden", "true");
            container.appendChild(hint);
        }

        hint.classList.add("is-visible");
        window.clearTimeout(hideTimer);
        hideTimer = window.setTimeout(function () {
            hint.classList.remove("is-visible");
        }, 1500);
    }

    function hideHint() {
        if (hint) {
            hint.classList.remove("is-visible");
        }
        window.clearTimeout(hideTimer);
    }

    container.addEventListener("wheel", function (event) {
        if (event.ctrlKey || event.metaKey) {
            event.preventDefault();
            map.scrollWheelZoom.enable();
            hideHint();
            return;
        }

        map.scrollWheelZoom.disable();
        showHint();
    }, { passive: false });
}



/* ========================================================================
     The search-box switches
   ======================================================================== */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");

    if (!form) {
        return;
    }

    Array.prototype.forEach.call(
        form.querySelectorAll("[data-search-mode]"),
        function (box) {
            box.addEventListener("change", function () {
                var text = form.querySelector(".search-input");

                if (text && text.value.trim()) {
                    form.dispatchEvent(new CustomEvent("search:rerun", {bubbles: true}));
                }
            });
        }
    );
}());



/* ========================================================================
     The sort toggle
   ======================================================================== */

(function () {
    "use strict";

    var form      = document.querySelector("[data-search-form]");
    var enable    = form && form.querySelector("[data-sort-enable]");
    var fields    = form && form.querySelector("[data-sort-fields]");
    var bySelect  = form && form.querySelector("[data-sort-by]");
    var dirSelect = form && form.querySelector("[data-sort-dir]");

    if (!enable || !fields || !bySelect || !dirSelect) {
        return;
    }

    var DEFAULT_DIR = {count: "desc", name: "asc", date: "desc"};

    function rerun() {
        form.dispatchEvent(new CustomEvent("options:rerun", {bubbles: true}));
    }

    enable.addEventListener("change", function () {
        fields.hidden = !enable.checked;
        bySelect.disabled = !enable.checked;
        dirSelect.disabled = !enable.checked;

        if (enable.checked) {
            bySelect.value = "count";
            dirSelect.value = "desc";
        }

        rerun();
    });

    bySelect.addEventListener("change", function () {
        dirSelect.value = DEFAULT_DIR[bySelect.value] || "desc";
        rerun();
    });

    dirSelect.addEventListener("change", rerun);
}());



/* ========================================================================
     The Sort + Near me notice
   ======================================================================== */

(function () {
    "use strict";

    var sortEnable = document.querySelector("[data-sort-enable]");
    var nearToggle = document.querySelector("[data-near-me-toggle]");
    var notice     = document.querySelector("[data-sort-near-notice]");

    if (!sortEnable || !nearToggle || !notice) {
        return;
    }

    function hideIfEitherIsOff() {
        if (!sortEnable.checked || !nearToggle.checked) {
            notice.hidden = true;
        }
    }

    sortEnable.addEventListener("change", hideIfEitherIsOff);
    nearToggle.addEventListener("change", hideIfEitherIsOff);
}());



/* ========================================================================
     Applying a filter
   ======================================================================== */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");

    if (!form) {
        return;
    }

    var TICK_DELAY = 400;

    var SCROLL_KEY = "treks:dropdown-scroll";
    var pending    = null;

    /**
     * Reads the form's current state into a query string
     *
     * Returns:
     *     URLSearchParams: The cleaned-up query string to navigate to
     */

    function paramsFromForm() {
        var params = new URLSearchParams();

        for (var entry of new FormData(form).entries()) {
            var value = entry[1];

            if (typeof value === "string" && value !== ""
                    && params.getAll(entry[0]).indexOf(value) === -1) {
                params.append(entry[0], value);
            }
        }

        return params;
    }

    /**
     * Navigates to the form's current state
     *
     * Args:
     *     reopen (str): "in" or "out" to reopen the options menu with
     *         that dropdown open on the next page, "opts" to reopen the
     *         menu alone, or null to leave everything closed
     */

    function apply(reopen) {
        var params = paramsFromForm();

        if (!params.toString()) {
            try {
                window.sessionStorage.setItem("treks:cleared-filters", "1");
            } catch (_) {
                // Without storage, the landing starts Use my location
            }
        }

        if (reopen) {
            params.set("open", reopen);
            stashScroll(reopen);
        }

        var qs = params.toString();

        window.location.href =
            (form.getAttribute("action") || window.location.pathname)
            + (qs ? "?" + qs : "");
    }

    /**
     * Remembers how far down the open dropdown is scrolled
     *
     * Args:
     *     side (str): "in" or "out", the dropdown being reopened
     */

    function stashScroll(side) {
        var open = form.querySelector(".filter-dropdown[open] .dropdown-scroll");

        try {
            window.sessionStorage.setItem(
                SCROLL_KEY, JSON.stringify({side: side, top: open ? open.scrollTop : 0})
            );
        } catch (_) {
        }
    }

    /**
     * Puts a reopened dropdown back where it was scrolled to
     */

    function restoreScroll() {
        var saved;

        try {
            saved = JSON.parse(window.sessionStorage.getItem(SCROLL_KEY) || "null");
            window.sessionStorage.removeItem(SCROLL_KEY);
        } catch (_) {
            return;
        }

        if (!saved || !saved.top) {
            return;
        }

        var open = form.querySelector(".filter-dropdown[open] .dropdown-scroll");

        if (open) {
            open.scrollTop = saved.top;
        }
    }

    /**
     * Drops the Near me filter
     */

    function dropNearMeForSearch() {
        var field = form.querySelector('input[name="near"]');

        if (field) {
            field.parentNode.removeChild(field);
        }

        var nearMeToggle = document.querySelector("[data-near-me-toggle]");
        if (nearMeToggle) {
            nearMeToggle.checked = false;
        }
    }

    // Apply and Go: whatever is ticked, applied now, dropdowns closed
    Array.prototype.forEach.call(
        form.querySelectorAll('button[type="submit"]'),
        function (button) {
            button.addEventListener("click", function (event) {
                event.preventDefault();
                window.clearTimeout(pending);

                if (button.classList.contains("search-button")) {
                    var searchBox = form.querySelector(".search-input");

                    if (searchBox && searchBox.value.trim()) {
                        dropNearMeForSearch();
                    }
                }

                apply(null);
            });
        }
    );

    form.addEventListener("change", function (event) {
        var box = event.target;

        if (box.type !== "checkbox" || !box.name) {
            return;
        }

        var dropdown = box.closest("[data-filter-dropdown]");

        if (!dropdown) {
            return;
        }

        var side = dropdown.querySelector('[data-chip-count="out"]') ? "out" : "in";

        window.clearTimeout(pending);
        pending = window.setTimeout(function () {
            apply(side);
        }, TICK_DELAY);
    });

    form.addEventListener("search:rerun", function () {
        window.clearTimeout(pending);
        dropNearMeForSearch();
        apply("opts");
    });

    form.addEventListener("options:rerun", function () {
        window.clearTimeout(pending);
        apply("opts");
    });

    form.addEventListener("filters:apply", function () {
        var menu   = document.querySelector("[data-options-menu]");
        var reopen = menu && menu.open ? "opts" : null;

        window.clearTimeout(pending);
        pending = window.setTimeout(function () {
            apply(reopen);
        }, TICK_DELAY);
    });

    /**
     * Strips ?open= from the address bar after its one reload
     */

    function cleanReopenParam() {
        var url = new URL(window.location.href);

        if (!url.searchParams.has("open")) {
            return;
        }

        url.searchParams.delete("open");
        window.history.replaceState(null, "", url);

        var cleanNext = url.pathname + url.search;
        Array.prototype.forEach.call(
            document.querySelectorAll('input[name="next"]'),
            function (input) { input.value = cleanNext; }
        );
    }

    if (document.readyState === "complete") {
        restoreScroll();
        cleanReopenParam();
    } else {
        window.addEventListener("load", restoreScroll);
        window.addEventListener("load", cleanReopenParam);
    }
}());



/* ========================================================================
     Highlighting the matched words
   ======================================================================== */

(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        var root = document.querySelector("[data-search-terms]");

        if (!root || typeof Mark === "undefined") {
            return;
        }

        var terms = (root.getAttribute("data-search-terms") || "")
            .split("|")
            .filter(Boolean);

        if (!terms.length) {
            return;
        }

        var options = {
            separateWordSearch: false,
            acrossElements:     true,
            caseSensitive:      root.getAttribute("data-mark-case") === "1",

            accuracy:           root.getAttribute("data-mark-word") === "1"
                ? "exactly"
                : "partially"
        };

        var useRegex = root.getAttribute("data-mark-regex") === "1";

        Array.prototype.forEach.call(
            root.querySelectorAll("[data-mark]"),
            function (node) {
                var marker = new Mark(node);

                if (!useRegex) {
                    marker.mark(terms, options);
                    return;
                }

                try {
                    marker.markRegExp(
                        new RegExp(terms[0], options.caseSensitive ? "g" : "gi"),
                        {acrossElements: true}
                    );
                } catch (_) {
                }
            }
        );
    });
}());



/* ========================================================================
     Live filter chips
   ======================================================================== */

(function () {
    "use strict";

    var row  = document.querySelector("[data-filter-chips]");
    var form = document.querySelector("[data-search-form]");

    if (!row || !form) {
        return;
    }

    var CHIP_CLASS = {
        list:   "chip-kind-list",
        tag:    "chip-kind-tag",
        source: "chip-kind-source",
        other:  "chip-kind-other"
    };

    var CHIP_ORDER = ["list", "tag", "source", "other"];

    var LEADING_FIELD = "near";

    var minInput = form.querySelector("[data-price-min-input]");
    var maxInput = form.querySelector("[data-price-max-input]");
    var counts   = Array.prototype.slice.call(
        form.querySelectorAll("[data-chip-count]")
    );

    /**
     * Reads every control that should show as a chip right now
     *
     * Returns:
     *     Array: {label, kind, clear} objects, in markup order
     */

    function collect() {
        var picked = [];

        var seen = {};

        Array.prototype.forEach.call(
            form.querySelectorAll("[data-chip-label]"),
            function (input) {
                if (input.type === "checkbox" && !input.checked) {
                    return;
                }

                var key = input.name + "|" + input.value + "|"
                    + (input.getAttribute("data-chip-side") || "in");

                if (input.type === "checkbox" && input.name) {
                    if (seen[key]) {
                        return;
                    }
                    seen[key] = true;
                }

                picked.push({
                    label:       input.getAttribute("data-chip-label"),
                    kind:        input.getAttribute("data-chip-kind") || "list",
                    leads:       input.name === LEADING_FIELD,
                    side:        input.getAttribute("data-chip-side") || "in",
                    countExempt: input.hasAttribute("data-chip-no-count"),
                    clear:       function () {
                        if (input.type === "checkbox") {
                            Array.prototype.forEach.call(
                                form.querySelectorAll('input[type="checkbox"]'),
                                function (box) {
                                    var boxKey = box.name + "|" + box.value + "|"
                                        + (box.getAttribute("data-chip-side") || "in");

                                    if (box === input || (input.name && boxKey === key)) {
                                        box.checked = false;
                                    }
                                }
                            );
                        } else {
                            input.parentNode.removeChild(input);

                            var companion = form.querySelector(
                                '[data-chip-companion="' + input.name + '"]'
                            );
                            if (companion) {
                                companion.parentNode.removeChild(companion);
                            }
                        }
                    }
                });
            }
        );

        var price = priceLabel();

        if (price) {
            picked.push({label: price, kind: "other", side: "in", clear: clearPrice});
        }

        return picked.sort(function (a, b) {
            if (Boolean(a.leads) !== Boolean(b.leads)) {
                return a.leads ? -1 : 1;
            }
            return CHIP_ORDER.indexOf(a.kind) - CHIP_ORDER.indexOf(b.kind);
        });
    }

    /**
     * Returns the price chip's text, or "" when no bound is set
     */

    function priceLabel() {
        if (!minInput || !maxInput) {
            return "";
        }

        var low  = parseInt(minInput.value, 10);
        var high = parseInt(maxInput.value, 10);

        if (!low && !high) {
            return "";
        }

        return "$".repeat(low || 1) + "\u2013" + "$".repeat(high || 4);
    }

    /**
     * Drops the price bounds and tells the slider to reset its handles
     */

    function clearPrice() {
        minInput.value = "";
        maxInput.value = "";
        form.dispatchEvent(new CustomEvent("price:reset", {bubbles: true}));
    }

    /**
     * Rebuilds the chip row and the two dropdown counts
     */

    function render() {
        var picked = collect();

        row.textContent = "";
        row.hidden = !picked.length;

        picked.forEach(function (item) {
            var chip = document.createElement("button");

            chip.type = "button";
            chip.className = "chip "
                + (CHIP_CLASS[item.kind] || "chip-kind-other")
                + (item.side === "out" ? " chip-side-out" : " chip-side-in");

            var mark = document.createElement("span");

            mark.className = "chip-mark";
            mark.setAttribute("aria-hidden", "true");
            chip.appendChild(mark);
            chip.appendChild(
                document.createTextNode(item.label + " \u00d7")
            );
            chip.setAttribute(
                "aria-label", "Stop filtering by " + item.label
            );
            chip.addEventListener("click", function () {
                item.clear();
                render();

                form.dispatchEvent(
                    new CustomEvent("filters:apply", {bubbles: true})
                );
            });
            row.appendChild(chip);
        });

        var clearUrl = row.getAttribute("data-clear-url");

        if (picked.length && clearUrl) {
            var clearAll = document.createElement("a");

            clearAll.className = "chip-well-clear";
            clearAll.setAttribute("data-clear-all", "");
            clearAll.href = clearUrl;
            clearAll.setAttribute("data-tip", "Clear all filters");
            clearAll.setAttribute("aria-label", "Clear all filters");
            var clearIcon = document.getElementById("clear-icon-template");

            if (clearIcon) {
                clearAll.appendChild(clearIcon.content.cloneNode(true));
            } else {
                clearAll.textContent = "×";
            }
            row.appendChild(clearAll);
        }

        counts.forEach(function (badge) {
            var wanted = badge.getAttribute("data-chip-count");
            var total  = picked.filter(function (item) {
                return !item.countExempt
                    && (item.side === "out") === (wanted === "out");
            }).length;

            badge.textContent = total.toLocaleString("en-US");
            badge.hidden = !total;
        });
    }

    form.addEventListener("change", render);
    form.addEventListener("price:change", render);
    render();
}());



/* ========================================================================
     Searchable select
   ======================================================================== */

(function () {
    "use strict";

    var MIN_OPTIONS_TO_ENHANCE = 4;

    function enhance(select) {
        var options = Array.prototype.filter.call(
            select.options, function (opt) { return opt.value !== ""; }
        );

        if (options.length <= MIN_OPTIONS_TO_ENHANCE) {
            return;
        }

        var wrapper = document.createElement("div");
        wrapper.className = "combo-select";

        var trigger = document.createElement("button");
        trigger.type = "button";
        trigger.className = "search-input combo-trigger";

        var panel = document.createElement("div");
        panel.className = "dropdown-panel combo-panel";
        panel.hidden = true;

        var search = document.createElement("input");
        search.type = "search";
        search.className = "search-input dropdown-search";
        search.placeholder = "Search";
        search.setAttribute("autocomplete", "off");

        var scroll = document.createElement("div");
        scroll.className = "dropdown-scroll";

        var rows = options.map(function (opt) {
            var row = document.createElement("button");
            row.type = "button";
            row.className = "dropdown-row combo-row";
            row.textContent = opt.text;
            row.dataset.value = opt.value;
            return row;
        });

        rows.forEach(function (row) { scroll.appendChild(row); });
        panel.appendChild(search);
        panel.appendChild(scroll);

        function labelFor(value) {
            var match = options.filter(function (opt) { return opt.value === value; })[0];
            return match ? match.text : (options[0] ? options[0].text : "");
        }

        function markActive() {
            rows.forEach(function (row) {
                row.classList.toggle("is-active", row.dataset.value === select.value);
            });
        }

        function open() {
            panel.hidden = false;
            search.value = "";
            rows.forEach(function (row) { row.classList.remove("is-hidden"); });
            markActive();
            search.focus();
        }

        function close() {
            panel.hidden = true;
        }

        trigger.addEventListener("click", function () {
            if (panel.hidden) { open(); } else { close(); }
        });

        search.addEventListener("input", function () {
            var needle = search.value.trim().toLowerCase();
            rows.forEach(function (row) {
                row.classList.toggle(
                    "is-hidden",
                    Boolean(needle)
                        && row.textContent.toLowerCase().indexOf(needle) === -1
                );
            });
        });

        search.addEventListener("keydown", function (event) {
            if (event.key === "Enter") { event.preventDefault(); }
        });

        rows.forEach(function (row) {
            row.addEventListener("click", function () {
                select.value = row.dataset.value;
                select.dispatchEvent(new Event("change", { bubbles: true }));
                trigger.textContent = row.textContent;
                markActive();
                close();
            });
        });

        document.addEventListener("click", function (event) {
            if (!panel.hidden && !wrapper.contains(event.target)) {
                close();
            }
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && !panel.hidden) {
                close();
                trigger.focus();
            }
        });

        select.addEventListener("change", function () {
            trigger.textContent = labelFor(select.value);
        });

        trigger.textContent = labelFor(select.value);
        select.hidden = true;
        select.insertAdjacentElement("afterend", wrapper);
        wrapper.appendChild(trigger);
        wrapper.appendChild(panel);
        wrapper.appendChild(select);
    }

    Array.prototype.forEach.call(document.querySelectorAll("select"), enhance);
}());



/* ========================================================================
     Tag filter
   ======================================================================== */

(function () {
    "use strict";

    var boxes = document.querySelectorAll("[data-tag-filter]");

    if (!boxes.length) {
        return;
    }

    Array.prototype.forEach.call(boxes, function (box) {
        var panel = box.closest(".more-tags");

        box.addEventListener("input", function () {
            var needle = box.value.trim().toLowerCase();
            var chips  = panel.querySelectorAll(".tag-chip");

            Array.prototype.forEach.call(chips, function (chip) {
                var checked = chip.querySelector("input").checked;
                var label   = chip.textContent.trim().toLowerCase();

                chip.classList.toggle(
                    "is-hidden",
                    Boolean(needle) && !checked && label.indexOf(needle) === -1
                );
            });

            // A shelf whose tags are all filtered out is just a stray heading
            Array.prototype.forEach.call(
                panel.querySelectorAll(".shelf-title"),
                function (title) {
                    var row = title.nextElementSibling;
                    if (!row) {
                        return;
                    }
                    var left = row.querySelectorAll(".tag-chip:not(.is-hidden)");
                    title.classList.toggle("is-hidden", left.length === 0);
                }
            );
        });
    });
}());



/* ========================================================================
     Manage menu
   ======================================================================== */

(function () {
    "use strict";

    var menu  = document.querySelector("[data-nav-manage]");
    var panel = menu ? menu.querySelector(".manage-panel") : null;

    if (!menu || !panel) {
        return;
    }

    var margin = 16;

    function positionPanel() {
        var summary   = menu.querySelector("summary");
        var rect      = summary.getBoundingClientRect();
        var panelRect = panel.getBoundingClientRect();

        var left = rect.right - panelRect.width;
        left = Math.max(margin, Math.min(left, window.innerWidth - panelRect.width - margin));

        panel.style.left = left + "px";
        panel.style.top = (rect.bottom + 6) + "px";
    }

    menu.addEventListener("toggle", function () {
        if (menu.open) {
            positionPanel();
        } else {
            closeSubmenu();
        }
    });

    window.addEventListener("resize", function () {
        if (menu.open) {
            positionPanel();
            if (openTrigger) {
                positionSubmenu(openTrigger);
            }
        }
    });

    window.addEventListener("scroll", function () {
        if (menu.open) {
            menu.open = false;
        }
    }, true);

    document.addEventListener("click", function (event) {
        if (menu.open && !menu.contains(event.target)) {
            menu.open = false;
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && menu.open) {
            if (openTrigger) {
                closeSubmenu();
            } else {
                menu.open = false;
            }
        }
    });



    /* ========================================================================
         Submenus (Listings / Metadata / Chat)
       ======================================================================== */

    var triggers    = menu.querySelectorAll("[data-manage-submenu-trigger]");
    var openTrigger = null;

    var canHover = window.matchMedia
        && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

    function submenuFor(trigger) {
        var id = trigger.getAttribute("aria-controls");
        return id ? document.getElementById(id) : null;
    }

    function positionSubmenu(trigger) {
        var submenu = submenuFor(trigger);
        if (!submenu) {
            return;
        }

        var triggerRect = trigger.getBoundingClientRect();
        var panelRect   = panel.getBoundingClientRect();
        var submenuRect = submenu.getBoundingClientRect();
        var gap         = 6;

        var left, top, isOver;
        if (panelRect.right + gap + submenuRect.width <= window.innerWidth - margin) {
            // Room to the right, the natural cascading direction
            left = panelRect.right + gap;
            isOver = false;
        } else if (panelRect.left - gap - submenuRect.width >= margin) {
            left = panelRect.left - gap - submenuRect.width;
            isOver = false;
        } else {
            left = panelRect.left;
            isOver = true;
        }

        var firstRow = submenu.querySelector("a, button");
        var rowInset = firstRow
            ? firstRow.getBoundingClientRect().top - submenuRect.top
            : 0;
        top = isOver
            ? panelRect.top
            : Math.min(triggerRect.top - rowInset,
                       window.innerHeight - submenuRect.height - margin);

        submenu.style.left = left + "px";
        submenu.style.top = Math.max(margin, top) + "px";
    }

    var closeTimer = null;

    function cancelPendingClose() {
        if (closeTimer) {
            clearTimeout(closeTimer);
            closeTimer = null;
        }
    }

    function closeSubmenu() {
        cancelPendingClose();

        if (!openTrigger) {
            return;
        }

        var submenu = submenuFor(openTrigger);
        if (submenu) {
            submenu.hidden = true;
        }
        openTrigger.setAttribute("aria-expanded", "false");
        openTrigger = null;
    }

    function reallyOpenSubmenu(trigger) {
        cancelPendingClose();

        if (trigger === openTrigger) {
            return;
        }

        closeSubmenu();

        var submenu = submenuFor(trigger);
        if (!submenu) {
            return;
        }

        submenu.hidden = false;
        trigger.setAttribute("aria-expanded", "true");
        openTrigger = trigger;
        positionSubmenu(trigger);
    }

    function openSubmenu(trigger) {
        if (!canHover && trigger === openTrigger) {
            closeSubmenu();
            return;
        }

        reallyOpenSubmenu(trigger);
    }

    Array.prototype.forEach.call(triggers, function (trigger) {
        trigger.addEventListener("click", function () {
            openSubmenu(trigger);
        });
    });



    /* ========================================================================
         Hover, for anything with a real pointer (canHover, above)
       ======================================================================== */

    if (canHover) {
        var CLOSE_DELAY = 200;

        Array.prototype.forEach.call(triggers, function (trigger) {
            trigger.addEventListener("mouseenter", function () {
                reallyOpenSubmenu(trigger);
            });
            trigger.addEventListener("mouseleave", function () {
                closeTimer = setTimeout(closeSubmenu, CLOSE_DELAY);
            });
        });

        Array.prototype.forEach.call(
            menu.querySelectorAll("[data-manage-submenu]"),
            function (submenu) {
                submenu.addEventListener("mouseenter", cancelPendingClose);
                submenu.addEventListener("mouseleave", function () {
                    closeTimer = setTimeout(closeSubmenu, CLOSE_DELAY);
                });
            }
        );
    }
}());



/* ========================================================================
     Suggested tag bulk select
   ======================================================================== */

(function () {
    "use strict";

    var buttons = document.querySelectorAll("[data-suggest-all]");

    if (!buttons.length) {
        return;
    }

    Array.prototype.forEach.call(buttons, function (button) {
        button.addEventListener("click", function (event) {
            event.preventDefault();

            var card = button.closest(".bulk-row");
            var row  = card ? card.querySelector("[data-suggested-row]") : null;

            if (!row) {
                return;
            }

            var wanted = button.getAttribute("data-suggest-all") === "1";
            var boxes  = row.querySelectorAll('input[type="checkbox"]');

            Array.prototype.forEach.call(boxes, function (box) {
                box.checked = wanted;
            });
        });
    });
}());



/* ========================================================================
     Confirm all suggestions
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    var tagger = document.querySelector("[data-tagger]");
    var button = document.querySelector("[data-confirm-all]");

    if (!tagger || !button) {
        return;
    }

    button.addEventListener("click", function (event) {
        event.preventDefault();

        var chips = tagger.querySelectorAll(".tag-chip.is-suggested");
        var slugs = Array.prototype.map.call(chips, function (chip) {
            return chip.getAttribute("data-slug");
        });

        if (!slugs.length) {
            return;
        }

        button.disabled = true;

        // Keepalive survives navigating away right after a batch confirm
        fetch(APP_PREFIX + "/api/tags/apply/", {
            method:    "POST",
            headers:   { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:      JSON.stringify({
                place_id: tagger.getAttribute("data-place-id"),
                slugs:    slugs
            }),
            keepalive: true
        })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("save failed");
                }
                return response.json();
            })
            .then(function (data) {
                data.applied.forEach(function (slug) {
                    var matches = tagger.querySelectorAll(
                        '[data-slug="' + slug + '"]'
                    );
                    Array.prototype.forEach.call(matches, function (chip) {
                        chip.classList.add("is-on");
                        chip.classList.remove("is-suggested");
                        chip.setAttribute("aria-pressed", "true");
                    });
                });

                var bar = document.querySelector(".progress-bar span");
                if (bar && data.progress) {
                    bar.style.width = data.progress.percent + "%";
                }

                // The shelf has nothing left to confirm
                var shelf = button.closest(".shelf-head");
                if (shelf) {
                    shelf.querySelector(".shelf-tools").hidden = true;
                }
            })
            .catch(function () {
                button.disabled = false;
                button.title = "That did not save. Check the app is still running.";
            });
    });
}());



/* ========================================================================
     Confirm modal
   ======================================================================== */

(function () {
    "use strict";

    var overlay = document.getElementById("confirm-overlay");

    if (!overlay) {
        return;
    }

    var messageEl    = overlay.querySelector(".confirm-modal-message");
    var okButton     = overlay.querySelector("[data-confirm-ok]");
    var cancelButton = overlay.querySelector("[data-confirm-cancel]");
    var pendingForm  = null;

    function openModal(form) {
        pendingForm = form;
        messageEl.textContent = form.getAttribute("data-confirm-remove");
        okButton.textContent = form.getAttribute("data-confirm-ok-label") || "Continue";
        overlay.hidden = false;
        okButton.focus();
    }

    function closeModal() {
        overlay.hidden = true;
        pendingForm = null;
    }

    document.addEventListener("submit", function (event) {
        var form    = event.target;
        var message = form.getAttribute && form.getAttribute("data-confirm-remove");

        if (message) {
            event.preventDefault();
            openModal(form);
        }
    });

    okButton.addEventListener("click", function () {
        var form = pendingForm;
        closeModal();

        if (form) {
            form.submit();
        }
    });

    cancelButton.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (event) {
        if (event.target === overlay) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !overlay.hidden) {
            closeModal();
        }
    });
}());



/* ========================================================================
     Daily review
   ======================================================================== */

(function () {
    "use strict";

    var overlay = document.getElementById("daily-review-overlay");

    if (!overlay || overlay.dataset.showDailyReview !== "1") {
        return;
    }

    var APP_PREFIX    = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var list          = overlay.querySelector("[data-daily-review-list]");
    var emptyMessage  = overlay.querySelector("[data-daily-review-empty]");
    var dismissButton = overlay.querySelector("[data-daily-review-dismiss]");

    function closeModal() {
        overlay.hidden = true;
    }

    /**
     * Renders one task as a linked list item
     *
     * Args:
     *     task (object): {label, count, url, description}
     *
     * Returns:
     *     Element: The <li> to append
     */

    function taskItem(task) {
        var item = document.createElement("li");
        var link = document.createElement("a");
        link.href = task.url;

        var count = document.createElement("span");
        count.className = "daily-review-count";
        count.textContent = task.count.toLocaleString("en-US");

        var text  = document.createElement("span");
        var label = document.createElement("strong");
        label.textContent = task.label;
        text.appendChild(label);
        text.appendChild(document.createTextNode(" — " + task.description));

        link.appendChild(count);
        link.appendChild(text);
        item.appendChild(link);

        return item;
    }

    fetch(APP_PREFIX + "/api/daily-review/", { credentials: "same-origin" })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
            var tasks = (data && data.tasks) || [];

            if (tasks.length) {
                tasks.forEach(function (task) { list.appendChild(taskItem(task)); });
            } else {
                emptyMessage.hidden = false;
            }

            overlay.hidden = false;
            dismissButton.focus();
        })
        .catch(function () {
        });

    dismissButton.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (event) {
        if (event.target === overlay) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !overlay.hidden) {
            closeModal();
        }
    });
}());



/* ========================================================================
     Note fields that grow to fit
   ======================================================================== */

(function () {
    "use strict";

    var fields = document.querySelectorAll("textarea[data-autogrow]");

    if (!fields.length) {
        return;
    }

    var MAX_HEIGHT = 320;

    function fit(field) {
        field.style.height = "auto";

        var styles  = window.getComputedStyle(field);
        var borders = parseFloat(styles.borderTopWidth) +
                      parseFloat(styles.borderBottomWidth);

        field.style.height =
            Math.min(field.scrollHeight + borders, MAX_HEIGHT) + "px";
    }

    Array.prototype.forEach.call(fields, function (field) {
        fit(field);
        field.addEventListener("input", function () {
            fit(field);
        });
    });
}());



/* ========================================================================
     List picker, on Quick Add
   ======================================================================== */

(function () {
    "use strict";

    var pickers = document.querySelectorAll("[data-list-picker]");

    if (!pickers.length) {
        return;
    }

    /**
     * Shows what is checked on the closed control's label
     *
     * Args:
     *     picker (Element): The <details data-list-picker>
     */

    function updateSummary(picker) {
        var summary     = picker.querySelector("summary");
        var placeholder = summary.getAttribute("data-placeholder") || "";
        var checked     = picker.querySelectorAll(".dropdown-row input:checked");

        if (!checked.length) {
            summary.textContent = placeholder;
        } else if (checked.length === 1) {
            summary.textContent =
                checked[0].closest(".dropdown-row").getAttribute("data-label");
        } else {
            summary.textContent = checked.length + " lists";
        }
    }

    Array.prototype.forEach.call(pickers, function (picker) {
        var search    = picker.querySelector("[data-list-picker-search]");
        var addButton = picker.querySelector("[data-list-picker-add]");
        var addName   = picker.querySelector("[data-list-picker-add-name]");
        var rows      = picker.querySelector("[data-list-picker-rows]");
        var empty     = picker.querySelector("[data-list-picker-empty]");
        var fieldName = picker.getAttribute("data-field-name");

        updateSummary(picker);

        /**
         * True once a row already carries this name, ignoring case
         *
         * Args:
         *     name (str): The name to check for, already trimmed
         *
         * Returns:
         *     bool: Whether a row with that name already exists
         */

        function alreadyExists(name) {
            var needle = name.toLowerCase();
            return Array.prototype.some.call(
                picker.querySelectorAll(".dropdown-row"),
                function (row) {
                    return (row.getAttribute("data-label") || "")
                        .toLowerCase() === needle;
                }
            );
        }

        /**
         * Shows or hides the "+ Add list" row to match whatever's typed
         */

        function refreshAddRow() {
            var typed = search.value.trim();
            var offer = Boolean(typed) && !alreadyExists(typed);

            addButton.hidden = !offer;
            if (offer) {
                addName.textContent = typed;
            }
        }

        /**
         * Turns what is typed into a new, checked row
         */

        function commitAdd() {
            var typed = search.value.trim();
            if (!typed || alreadyExists(typed)) {
                return;
            }

            var row = document.createElement("label");
            row.className = "dropdown-row";
            row.setAttribute("data-label", typed);

            var box = document.createElement("input");
            box.type = "checkbox";
            box.name = fieldName;
            box.value = typed;
            box.checked = true;

            var text = document.createElement("span");
            text.textContent = typed;

            row.appendChild(box);
            row.appendChild(text);
            rows.insertBefore(row, rows.firstChild);

            if (empty) {
                empty.hidden = true;
            }

            updateSummary(picker);

            search.value = "";
            search.dispatchEvent(new Event("input", { bubbles: true }));
            search.focus();
        }

        search.addEventListener("input", refreshAddRow);

        search.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                event.preventDefault();
                commitAdd();
            }
        });

        addButton.addEventListener("click", commitAdd);

        picker.addEventListener("change", function (event) {
            if (event.target.matches('input[type="checkbox"]')) {
                updateSummary(picker);
            }
        });

        picker.addEventListener("toggle", function () {
            if (picker.open) {
                search.focus();
            }
        });
    });
}());



/* ========================================================================
     Land on the card you just pasted, on Quick Add
   ======================================================================== */

document.addEventListener("DOMContentLoaded", function () {
    var url     = new URL(window.location.href);
    var addedId = url.searchParams.get("added");
    if (!addedId) {
        return;
    }

    var card = document.getElementById("save-" + addedId);
    if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "start" });
        card.classList.add("is-just-added");
    }

    url.searchParams.delete("added");
    window.history.replaceState(null, "", url);
});