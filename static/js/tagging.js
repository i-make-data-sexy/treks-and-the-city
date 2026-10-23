/* ========================================================================
     About This File
   ======================================================================== */

/* The tagging screen, the suggested tag check-all, the list picker, and
   No Pin bulk select. Each section below is its own IIFE. */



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

    // Sends one toggle to the server, syncs the UI
    function toggle(chip) {
        var slug         = chip.getAttribute("data-slug");
        var wasOn        = chip.classList.contains("is-on");
        var wasSuggested = chip.classList.contains("is-suggested");

        // Flip now so a fast tagging pass never feels laggy
        chip.classList.toggle("is-on");
        chip.classList.remove("is-suggested");
        chip.setAttribute("aria-pressed", wasOn ? "false" : "true");

        // Keepalive: survives a back tap right after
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

                // Shows a child tag pulling its parent in too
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

    // Puts every chip for a slug into the given state
    function syncChip(slug, isOn) {
        var chips = tagger.querySelectorAll('[data-slug="' + slug + '"]');

        Array.prototype.forEach.call(chips, function (chip) {
            chip.classList.toggle("is-on", isOn);
            chip.classList.remove("is-suggested");
            chip.setAttribute("aria-pressed", isOn ? "true" : "false");
        });
    }

    // Moves the progress bar without a page reload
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

    // Puts a row's style in step with its checkbox
    function sync(row) {
        var box   = row.querySelector('input[type="checkbox"]');
        var state = row.querySelector(".picker-state");

        row.classList.toggle("is-on", box.checked);

        if (state) {
            state.textContent = box.checked ? "in the app" : "hidden";
        }
    }

    // Recounts what is ticked for the running total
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

    // Puts the count, button, and Select all in step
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