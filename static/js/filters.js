/* ========================================================================
     About This File
   ======================================================================== */

/* The active filter row, the place action tabs, restroom search, and the
   clearable filter inputs. Each section below is its own IIFE. */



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

    // Says whether a price bound is set
    function priceIsSet() {
        if (!minInput || !maxInput) {
            return false;
        }

        return Boolean(
            parseInt(minInput.value, 10) || parseInt(maxInput.value, 10)
        );
    }

    // Says whether Near me is on
    function nearIsOn() {
        return Boolean(nearToggle && nearToggle.checked);
    }

    // Builds one panel's Near me stand-in row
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

    // Wires one panel's Active area and tab counts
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

        // Says whether a control is a filter on right now
        function isOn(unit) {
            if (unit.el.hasAttribute("data-cost-unit")) {
                var free = unit.el.querySelector('input[name="include_free"]');

                return priceIsSet() || Boolean(free && free.checked);
            }

            var box = unit.el.querySelector('input[type="checkbox"][name]');

            return Boolean(box && box.checked);
        }

        // Hides a heading or pane fully moved to Active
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

        // Shows the Active groups the current tab covers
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

        // Fills in the count pill on each tab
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

        // Moves controls into place, refreshes headings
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

        // Puts the Near me stand-in atop Active while on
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

    // Re-runs both panels' layouts, which share state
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