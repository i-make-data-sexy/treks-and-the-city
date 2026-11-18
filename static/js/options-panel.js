/* ========================================================================
     About This File
   ======================================================================== */

/* The empty results notice, dismissing a did-you-mean suggestion, the
   listing pin map, tooltips, the Include and Exclude dropdowns, the
   options menu, the search-box switches, the sort toggle, and applying
   a filter. Each section below is its own IIFE. */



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
     Did you mean, dismissed
   ======================================================================== */

(function () {
    "use strict";

    var banner = document.querySelector("[data-search-suggest]");
    var no     = banner && banner.querySelector("[data-search-suggest-no]");

    if (!no) {
        return;
    }

    no.addEventListener("click", function () {
        banner.remove();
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

    var markerColor = cssToken("--color-navy");

    L.circleMarker([lat, lng], {
        radius:      9,
        weight:      2,
        color:       markerColor,
        fillColor:   markerColor,
        fillOpacity: 0.65
    }).addTo(map);

    setupWheelZoom(map);
}());



/* ========================================================================
     Tooltips
   ======================================================================== */

(function () {
    "use strict";

    // Required clear space from every container edge
    var MARGIN = 10;

    // Space between the trigger and the bubble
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

    // Places the bubble beside its trigger, clamped in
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

        // Prefer below, flip above near the bottom edge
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

    // A stranded bubble reads as a bug; drop it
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

        // Opening one closes the other to avoid overlap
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

    // Hides headings and sections a search has emptied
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

    // Wires one dropdown's type-to-filter box, if any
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

        // Typing should not trigger the summary's toggle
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

    // Shows the dropdown for one side, hides the other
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

    // Reports whether any search switch is on
    function anyModeOn() {
        return Array.prototype.some.call(modes, function (mode) {
            return mode.checked;
        });
    }

    // Dots the options button to match the switches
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
                // Not remembering is smaller than not working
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

    var DEFAULT_DIR = {name: "asc", date: "desc", rating: "desc"};

    function rerun() {
        form.dispatchEvent(new CustomEvent("options:rerun", {bubbles: true}));
    }

    enable.addEventListener("change", function () {
        fields.hidden = !enable.checked;
        bySelect.disabled = !enable.checked;
        dirSelect.disabled = !enable.checked;

        if (enable.checked) {
            bySelect.value = "name";
            dirSelect.value = DEFAULT_DIR.name;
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

    // Reads the form's current state into a query string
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

    // Navigates to the form's current state
    function apply(reopen) {
        var params = paramsFromForm();

        if (!params.toString()) {
            try {
                window.sessionStorage.setItem("treks:cleared-filters", "1");
            } catch (_) {
                // Without storage, landing starts Use my location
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

    // Remembers how far the open dropdown is scrolled
    function stashScroll(side) {
        var open = form.querySelector(".filter-dropdown[open] .dropdown-scroll");

        try {
            window.sessionStorage.setItem(
                SCROLL_KEY, JSON.stringify({side: side, top: open ? open.scrollTop : 0})
            );
        } catch (_) {
        }
    }

    // Puts a reopened dropdown back where it scrolled to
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

    // Drops the Near me filter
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

    // Apply and Go: apply ticks, close dropdowns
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
        // Reopens the panel only if it is open
        var menu   = document.querySelector("[data-options-menu]");
        var reopen = menu && menu.open ? "opts" : null;

        window.clearTimeout(pending);
        apply(reopen);
    });

    form.addEventListener("filters:apply", function () {
        var menu   = document.querySelector("[data-options-menu]");
        var reopen = menu && menu.open ? "opts" : null;

        window.clearTimeout(pending);
        pending = window.setTimeout(function () {
            apply(reopen);
        }, TICK_DELAY);
    });

    // Strips ?open= from the address bar after reload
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