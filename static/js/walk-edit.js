/* ========================================================================
     About This File
   ======================================================================== */

/* The walk editor: drag or arrow a stop into a new order, drop one, and
   search Google Maps to add another, all without leaving the page. Every
   action posts straight to the server and redraws from its answer, same
   idiom as queue.js, so the list and the map above it never drift out of
   sync with what is actually saved on the walk. */



/* ========================================================================
     Setup
   ======================================================================== */

(function () {
    "use strict";

    var root = document.querySelector("[data-walkedit]");

    if (!root) {
        return;
    }

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]')  || {}).content || "";
    var EDIT_BASE  = root.getAttribute("data-walkedit");

    var listEl      = document.getElementById("walk-stop-list");
    var addBtn      = document.getElementById("walk-add-stop-btn");
    var overlay     = document.getElementById("walk-add-stop-overlay");
    var closeBtn    = document.getElementById("walk-add-stop-close");
    var searchInput = document.getElementById("walk-search-input");
    var searchBtn   = document.getElementById("walk-search-action-btn");
    var resultsEl   = document.getElementById("walk-search-results");
    var confirmEl   = document.getElementById("walk-confirm-list");

    if (!listEl) {
        return;
    }

    function postJson(path, payload) {
        return fetch(APP_PREFIX + EDIT_BASE + path, {
            method:  "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:    JSON.stringify(payload || {})
        }).then(function (response) {
            return response.json().then(function (data) {
                if (!response.ok) {
                    throw new Error(data.error || ("HTTP " + response.status));
                }
                return data;
            });
        });
    }

    function escapeHtml(value) {
        return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
            return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
        });
    }



/* ========================================================================
     Rendering the Stop List
   ======================================================================== */

    function distanceLabel(stop) {
        if (stop.distance_from_last == null) {
            return stop.position === 0 || stop.position == null ? "Starting point" : "Distance unknown";
        }
        return stop.distance_from_last.toFixed(1) + " mi from last stop";
    }

    function renderList(stops) {
        listEl.innerHTML = (stops || []).map(function (stop, index) {
            return (
                '<li class="walk-stop-row" draggable="true" data-stop-id="' + stop.id + '">'
                + '<span class="walk-stop-move">'
                + '<button type="button" data-move="up" aria-label="Move ' + escapeHtml(stop.name) + ' up"' + (index === 0 ? " disabled" : "") + '>&#9650;</button>'
                + '<button type="button" data-move="down" aria-label="Move ' + escapeHtml(stop.name) + ' down"' + (index === stops.length - 1 ? " disabled" : "") + '>&#9660;</button>'
                + '</span>'
                + '<span class="walk-stop-number">' + (index + 1) + '</span>'
                + '<span class="walk-stop-info">'
                + '<span class="walk-stop-name">' + escapeHtml(stop.name) + '</span>'
                + '<span class="walk-stop-distance">' + escapeHtml(distanceLabel(stop)) + '</span>'
                + '</span>'
                + '<button type="button" class="walk-stop-remove" data-remove aria-label="Remove ' + escapeHtml(stop.name) + ' from this walk">&times;</button>'
                + '</li>'
            );
        }).join("");
    }

    function applyResult(data) {
        renderList(data.stops);
        if (window.walkMap) {
            window.walkMap.render(data.stops);
        }
        var totalEl = document.getElementById("walk-total-miles");
        if (totalEl) {
            totalEl.textContent = data.total_miles == null ? "Distance unknown" : data.total_miles + " mi total";
        }
        var countEl = document.getElementById("walk-stop-count");
        if (countEl) {
            countEl.textContent = (data.stops || []).length;
        }
    }



/* ========================================================================
     Reorder and Remove
   ======================================================================== */

    function currentOrder() {
        return Array.prototype.map.call(
            listEl.querySelectorAll("[data-stop-id]"),
            function (row) { return row.getAttribute("data-stop-id"); }
        );
    }

    function sendReorder() {
        postJson("reorder/", { place_ids: currentOrder() }).then(applyResult);
    }

    listEl.addEventListener("click", function (event) {
        var moveBtn = event.target.closest && event.target.closest("[data-move]");
        if (moveBtn) {
            var row = moveBtn.closest("[data-stop-id]");
            if (moveBtn.getAttribute("data-move") === "up" && row.previousElementSibling) {
                row.parentNode.insertBefore(row, row.previousElementSibling);
            } else if (moveBtn.getAttribute("data-move") === "down" && row.nextElementSibling) {
                row.parentNode.insertBefore(row.nextElementSibling, row);
            }
            sendReorder();
            return;
        }

        var removeBtn = event.target.closest && event.target.closest("[data-remove]");
        if (removeBtn) {
            var stopId = removeBtn.closest("[data-stop-id]").getAttribute("data-stop-id");
            postJson("remove/", { place_id: stopId }).then(applyResult);
        }
    });

    var dragSource = null;

    listEl.addEventListener("dragstart", function (event) {
        var row = event.target.closest && event.target.closest("[data-stop-id]");
        if (row) {
            dragSource = row;
            row.classList.add("is-dragging");
        }
    });

    listEl.addEventListener("dragover", function (event) {
        var row = event.target.closest && event.target.closest("[data-stop-id]");
        if (!row || row === dragSource) {
            return;
        }
        event.preventDefault();
        var rect   = row.getBoundingClientRect();
        var before = (event.clientY - rect.top) < rect.height / 2;
        row.parentNode.insertBefore(dragSource, before ? row : row.nextSibling);
    });

    listEl.addEventListener("dragend", function () {
        if (dragSource) {
            dragSource.classList.remove("is-dragging");
            dragSource = null;
            sendReorder();
        }
    });



/* ========================================================================
     Add a Stop
   ======================================================================== */

    if (addBtn && overlay && searchInput && searchBtn && resultsEl && confirmEl) {
        var checked  = {};
        var searched = false;

        function resetModal() {
            searched = false;
            checked  = {};
            searchInput.value = "";
            resultsEl.innerHTML = "";
            confirmEl.innerHTML = "";
            confirmEl.hidden = true;
            resultsEl.hidden = true;
            updateSearchButton();
        }

        function updateSearchButton() {
            var count = Object.keys(checked).filter(function (id) { return checked[id]; }).length;

            if (!searched || count === 0) {
                searchBtn.textContent = "Search";
                searchBtn.disabled    = searched && count === 0;
            } else {
                searchBtn.textContent = count === 1 ? "Log it" : ("Log " + count + " places");
                searchBtn.disabled    = false;
            }
        }

        function renderResults(candidates) {
            resultsEl.hidden = false;
            resultsEl.innerHTML = candidates.map(function (candidate) {
                var facts = [];
                if (candidate.rating) {
                    facts.push("★" + candidate.rating + (candidate.rating_count ? " (" + candidate.rating_count + ")" : ""));
                }
                if (candidate.type_label) {
                    facts.push(candidate.type_label);
                }

                return (
                    '<label class="walk-search-result">'
                    + '<input type="checkbox" data-place-id="' + escapeHtml(candidate.place_id) + '">'
                    + '<span class="walk-search-result-info">'
                    + '<span class="walk-search-result-name">' + escapeHtml(candidate.name) + '</span>'
                    + '<span class="walk-search-result-facts">' + escapeHtml(facts.join(" · ")) + '</span>'
                    + '<span class="walk-search-result-address">' + escapeHtml(candidate.address || "") + '</span>'
                    + '</span></label>'
                );
            }).join("");
        }

        function renderConfirm(picks) {
            confirmEl.hidden = false;
            confirmEl.innerHTML = picks.map(function (pick) {
                var detail = pick.in_library
                    ? '<span class="walk-confirm-library">Already in your library</span>'
                    : '<input type="text" class="walk-confirm-note" placeholder="Add a note (optional)">';

                return (
                    '<div class="walk-confirm-card" data-save-id="' + pick.save_id + '">'
                    + '<span class="walk-confirm-name">' + escapeHtml(pick.name) + '</span>'
                    + detail
                    + '<button type="button" class="action primary" data-commit>Add to this walk</button>'
                    + '<span class="walk-confirm-error" hidden></span>'
                    + '</div>'
                );
            }).join("");
        }

        addBtn.addEventListener("click", function () {
            resetModal();
            overlay.hidden = false;
            searchInput.focus();
        });

        closeBtn.addEventListener("click", function () {
            overlay.hidden = true;
        });

        searchInput.addEventListener("keydown", function (event) {
            if (event.key === "Enter" && !searched) {
                event.preventDefault();
                searchBtn.click();
            }
        });

        resultsEl.addEventListener("change", function (event) {
            var box = event.target.closest && event.target.closest("input[data-place-id]");
            if (box) {
                checked[box.getAttribute("data-place-id")] = box.checked;
                updateSearchButton();
            }
        });

        searchBtn.addEventListener("click", function () {
            if (!searched) {
                var query = searchInput.value.trim();
                if (!query) {
                    return;
                }
                fetch(APP_PREFIX + "/manage/quick-add/search/?q=" + encodeURIComponent(query))
                    .then(function (response) { return response.json(); })
                    .then(function (data) {
                        searched = true;
                        renderResults(data.candidates || []);
                        updateSearchButton();
                    });
                return;
            }

            var placeIds = Object.keys(checked).filter(function (id) { return checked[id]; });
            if (!placeIds.length) {
                return;
            }

            postJson("log/", { place_ids: placeIds }).then(function (data) {
                resultsEl.hidden = true;
                renderConfirm(data.picks || []);
            });
        });

        confirmEl.addEventListener("click", function (event) {
            var button = event.target.closest && event.target.closest("[data-commit]");
            if (!button) {
                return;
            }
            var card    = button.closest(".walk-confirm-card");
            var noteEl  = card.querySelector(".walk-confirm-note");
            var errorEl = card.querySelector(".walk-confirm-error");
            var listEl  = document.getElementById("walk-file-list");

            button.disabled    = true;
            button.textContent = "Adding…";
            errorEl.hidden     = true;

            postJson("commit/", {
                save_id: Number(card.getAttribute("data-save-id")),
                note:    noteEl ? noteEl.value : null,
                list_id: listEl ? listEl.value : null
            })
                .then(function (data) {
                    applyResult(data);
                    button.textContent = "Added to this walk ✓";
                    card.classList.add("is-added");
                })
                .catch(function (error) {
                    button.disabled     = false;
                    button.textContent  = "Add to this walk";
                    errorEl.textContent = error.message;
                    errorEl.hidden      = false;
                });
        });
    }
}());