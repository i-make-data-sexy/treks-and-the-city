/* ========================================================================
     About This File
   ======================================================================== */

/* Match highlighting, the live filter chips, the searchable select, and
   the tag filter. Each section below is its own IIFE. */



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

    // Reads every control that should show as a chip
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

                                        // Resets any dependent UI, like the sort selects
                                        box.dispatchEvent(new Event("change", {bubbles: true}));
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

    // Returns the price chip's text, or none set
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

    // Drops the price bounds, resets the slider handles
    function clearPrice() {
        minInput.value = "";
        maxInput.value = "";
        form.dispatchEvent(new CustomEvent("price:reset", {bubbles: true}));
    }

    // Rebuilds the chip row and both dropdown counts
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
            if (match) {
                return match.text;
            }

            // An empty value reads the placeholder's own text
            var placeholder = Array.prototype.filter.call(
                select.options, function (opt) { return opt.value === ""; }
            )[0];
            if (placeholder) {
                return placeholder.text;
            }

            return options[0] ? options[0].text : "";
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

    // Lets code loaded later enhance a select too
    window.treksEnhanceSelect = enhance;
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

            // A shelf with no matching tags is a stray heading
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