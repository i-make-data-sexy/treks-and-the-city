/* ========================================================================
     About This File
   ======================================================================== */

/* The personal priority queue: the flag toggle on every card, and the
   modal opened from the Manage menu's "My Queue" row. Toggling a flag,
   moving a row, or removing one all post straight to the server and
   re-render from its answer, so the modal and every flag icon on the
   page stay in sync with each other. Admin sessions also get a date on
   each queued place and a button to sync dated ones to Google
   Calendar. */



/* ========================================================================
     Setup
   ======================================================================== */

(function () {
    "use strict";

    var overlay      = document.getElementById("queue-overlay");
    var closeBtn     = document.getElementById("queue-modal-close");
    var rowsEl       = document.getElementById("queue-modal-rows");
    var dataEl       = document.getElementById("queue-items-data");
    var selectAll    = document.getElementById("queue-select-all");
    var removeBtn    = document.getElementById("queue-remove-selected");
    var menuTrigger  = document.querySelector("[data-queue-menu-trigger]");
    var labelEl      = menuTrigger ? menuTrigger.querySelector(".manage-text") : null;
    var navManage    = document.querySelector("[data-nav-manage]");

    var calendarDataEl = document.getElementById("queue-calendar-data");
    var dateCountEl    = document.getElementById("queue-date-count");
    var syncBtn        = document.getElementById("queue-sync-btn");
    var syncStatusEl   = document.getElementById("queue-sync-status");

    if (!overlay || !rowsEl || !menuTrigger || !labelEl) {
        return;
    }

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]')  || {}).content || "";

    function postJson(path, payload) {
        return fetch(APP_PREFIX + path, {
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

    var calendarMeta = { connected: false, isAdmin: false };
    if (calendarDataEl) {
        try { calendarMeta = JSON.parse(calendarDataEl.textContent) || calendarMeta; } catch (e) { /* defaults stand */ }
    }


    /* ================================================
         Planned dates
       ================================================ */

    function formatPlannedDate(iso) {
        var parts = (iso || "").split("-");
        if (parts.length !== 3) return iso;

        // Avoids new Date(iso), which prints a day early
        var when = new Date(+parts[0], +parts[1] - 1, +parts[2]);
        return when.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
    }

    function dateChipHtml(item) {
        if (!item.planned_date) {
            return '<span class="date-chip is-unset" data-queue-date-chip data-place-id="' + item.place_id + '" data-date="" role="button" tabindex="0">+ date</span>';
        }

        var label = (item.is_synced ? "✓ " : "") + formatPlannedDate(item.planned_date);
        return '<span class="date-chip is-set' + (item.is_synced ? ' is-synced' : '') + '" data-queue-date-chip data-place-id="' + item.place_id + '" data-date="' + item.planned_date + '" role="button" tabindex="0">' + escapeHtml(label) + '</span>';
    }


    /* ================================================
         Rendering the modal
       ================================================ */

    function rowHtml(item, index, total) {
        var href = item.slug
            ? APP_PREFIX + "/listing/" + encodeURIComponent(item.slug) + "/"
            : null;
        var meta = [item.address, item.primary_type_label].filter(Boolean).join(" · ");

        return (
            '<div class="queue-row">' +
                '<input type="checkbox" class="queue-row-check" data-place-id="' + item.place_id + '" aria-label="Select ' + escapeHtml(item.name) + '">' +
                '<span class="queue-rank">' + (index + 1) + '</span>' +
                '<div class="queue-row-body">' +
                    (href
                        ? '<strong><a href="' + href + '">' + escapeHtml(item.name) + '</a></strong>'
                        : '<strong>' + escapeHtml(item.name) + '</strong>') +
                    (meta ? '<span class="queue-row-meta">' + escapeHtml(meta) + '</span>' : '') +
                '</div>' +
                (calendarMeta.isAdmin ? dateChipHtml(item) : '') +
                '<div class="queue-row-actions">' +
                    '<button type="button" class="icon-btn" data-queue-act="up" data-place-id="' + item.place_id + '" aria-label="Move up"' + (index === 0 ? " disabled" : "") + '>' +
                        '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5"/><path d="M5 12l7-7 7 7"/></svg>' +
                    '</button>' +
                    '<button type="button" class="icon-btn" data-queue-act="down" data-place-id="' + item.place_id + '" aria-label="Move down"' + (index === total - 1 ? " disabled" : "") + '>' +
                        '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14"/><path d="M5 12l7 7 7-7"/></svg>' +
                    '</button>' +
                    '<button type="button" class="icon-btn icon-remove" data-queue-act="remove" data-place-id="' + item.place_id + '" aria-label="Remove from queue">' +
                        '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>' +
                    '</button>' +
                '</div>' +
            '</div>'
        );
    }

    function syncCardFlags(items) {
        var queuedIds = {};
        items.forEach(function (item) { queuedIds[item.place_id] = true; });

        document.querySelectorAll("[data-queue-toggle]").forEach(function (btn) {
            var isOn = !!queuedIds[btn.getAttribute("data-place-id")];
            btn.classList.toggle("is-active", isOn);
            btn.setAttribute("aria-pressed", isOn ? "true" : "false");
            var label = isOn ? "Remove from my queue" : "Add to my queue";
            btn.setAttribute("aria-label", label);
            btn.setAttribute("data-tip", label);
        });
    }

    function updateBulkButton() {
        if (!removeBtn) return;
        removeBtn.disabled = !rowsEl.querySelector(".queue-row-check:checked");
    }

    function renderFooter(items) {
        if (!calendarMeta.isAdmin) return;

        var dated = items.filter(function (item) { return !!item.planned_date; });

        if (dateCountEl) {
            dateCountEl.textContent = items.length
                ? dated.length + " of " + items.length + " have a date"
                : "";
        }
        if (syncBtn) syncBtn.disabled = dated.length === 0;
    }

    // Keeps every card's calendar icon in sync
    function syncCardDates(items) {
        var dates = {};
        items.forEach(function (item) { dates[item.place_id] = item.planned_date || ""; });

        document.querySelectorAll("[data-queue-date-toggle]").forEach(function (btn) {
            var planned = dates[btn.getAttribute("data-place-id")] || "";
            btn.classList.toggle("is-active", !!planned);
            btn.setAttribute("data-date", planned);
            var label = planned ? "Change planned date" : "Set a date";
            btn.setAttribute("aria-label", label);
            btn.setAttribute("data-tip", label);
        });
    }

    // Absent at zero, like every nav badge, not hidden
    function renderCountBadge(count) {
        var existing = document.getElementById("queue-menu-badge");

        if (count > 0) {
            if (existing) {
                existing.textContent = count;
            } else {
                var badge = document.createElement("span");
                badge.className   = "nav-badge is-mine";
                badge.id          = "queue-menu-badge";
                badge.textContent = count;
                labelEl.insertAdjacentElement("afterend", badge);
            }
        } else if (existing) {
            existing.remove();
        }
    }

    function renderQueue(items) {
        if (!items.length) {
            rowsEl.innerHTML = '<p class="queue-modal-empty">Nothing queued yet. Click the flag icon on a listing to add it here.</p>';
        } else {
            rowsEl.innerHTML = items.map(function (item, index) {
                return rowHtml(item, index, items.length);
            }).join("");
        }

        renderCountBadge(items.length);
        if (selectAll) selectAll.checked = false;

        syncCardFlags(items);
        syncCardDates(items);
        renderFooter(items);
        updateBulkButton();
    }


    /* ================================================
         Opening and closing the modal
       ================================================ */

    function openModal() {
        if (navManage) navManage.open = false;
        overlay.hidden = false;
        if (closeBtn) closeBtn.focus();
    }

    function closeModal() {
        overlay.hidden = true;
    }

    menuTrigger.addEventListener("click", openModal);
    if (closeBtn) closeBtn.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (e) {
        if (e.target === overlay) closeModal();
    });

    document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !overlay.hidden) closeModal();
    });


    /* ================================================
         Flagging a place from any card on the page
       ================================================ */

    document.addEventListener("click", function (e) {
        var btn = e.target.closest("[data-queue-toggle]");
        if (!btn || btn.disabled) return;

        btn.disabled = true;
        postJson("/queue/toggle/" + btn.getAttribute("data-place-id") + "/", {})
            .then(function (data) { renderQueue(data.queue); })
            .catch(function (error) { console.error("Queue toggle failed", error); })
            .finally(function () { btn.disabled = false; });
    });


    /* ================================================
         Reordering and removing from inside the modal
       ================================================ */

    rowsEl.addEventListener("click", function (e) {
        var btn = e.target.closest("[data-queue-act]");
        if (!btn || btn.disabled) return;

        var act     = btn.getAttribute("data-queue-act");
        var placeId = btn.getAttribute("data-place-id");

        if (act === "up" || act === "down") {
            postJson("/queue/move/" + placeId + "/", { direction: act === "up" ? -1 : 1 })
                .then(function (data) { renderQueue(data.queue); })
                .catch(function (error) { console.error("Queue reorder failed", error); });
        } else if (act === "remove") {
            postJson("/queue/remove/" + placeId + "/", {})
                .then(function (data) { renderQueue(data.queue); })
                .catch(function (error) { console.error("Queue remove failed", error); });
        }
    });


    /* ================================================
         Selecting several rows to clear at once
       ================================================ */

    if (selectAll) {
        selectAll.addEventListener("change", function () {
            rowsEl.querySelectorAll(".queue-row-check").forEach(function (cb) {
                cb.checked = selectAll.checked;
            });
            updateBulkButton();
        });
    }

    rowsEl.addEventListener("change", function (e) {
        if (e.target.classList.contains("queue-row-check")) updateBulkButton();
    });

    if (removeBtn) {
        removeBtn.addEventListener("click", function () {
            var ids = Array.prototype.map.call(
                rowsEl.querySelectorAll(".queue-row-check:checked"),
                function (cb) { return cb.getAttribute("data-place-id"); }
            );
            if (!ids.length) return;

            removeBtn.disabled = true;
            postJson("/queue/remove-many/", { place_ids: ids })
                .then(function (data) { renderQueue(data.queue); })
                .catch(function (error) { console.error("Queue bulk remove failed", error); })
                .finally(function () { removeBtn.disabled = false; });
        });
    }


    /* ================================================
         Setting a date from a card icon or a modal chip
       ================================================ */

    var dateInputEl = null;

    function closeDateInput() {
        if (dateInputEl && dateInputEl.parentNode) dateInputEl.parentNode.removeChild(dateInputEl);
        dateInputEl = null;
    }

    function openDateInput(anchor, placeId, currentValue) {
        closeDateInput();

        var input = document.createElement("input");
        input.type      = "date";
        input.className = "date-input-popover";
        input.value      = currentValue || "";
        document.body.appendChild(input);
        dateInputEl = input;

        var rect = anchor.getBoundingClientRect();
        input.style.top  = (rect.bottom + 6) + "px";
        input.style.left = Math.max(10, Math.min(rect.left, window.innerWidth - 150)) + "px";

        input.focus();
        if (input.showPicker) { try { input.showPicker(); } catch (e) { /* older browsers lack it */ } }

        input.addEventListener("change", function () {
            var value = input.value || null;
            closeDateInput();
            postJson("/queue/date/" + placeId + "/", { date: value })
                .then(function (data) { renderQueue(data.queue); })
                .catch(function (error) { console.error("Set date failed", error); });
        });
    }

    document.addEventListener("click", function (e) {
        var trigger = e.target.closest("[data-queue-date-toggle], [data-queue-date-chip]");

        if (trigger) {
            openDateInput(trigger, trigger.getAttribute("data-place-id"), trigger.getAttribute("data-date"));
            return;
        }

        if (dateInputEl && e.target !== dateInputEl) closeDateInput();
    });

    document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && dateInputEl) closeDateInput();
    });


    /* ================================================
         Syncing dated items to Google Calendar
       ================================================ */

    if (syncBtn) {
        syncBtn.addEventListener("click", function () {
            syncBtn.disabled = true;
            if (syncStatusEl) syncStatusEl.hidden = true;

            postJson("/queue/sync/", {})
                .then(function (data) {
                    renderQueue(data.queue);
                    if (!syncStatusEl) return;

                    if (!data.connected) {
                        syncStatusEl.textContent = "Your Google Calendar connection has expired. Reconnect it from the Manage menu.";
                    } else if (data.failed && data.failed.length) {
                        syncStatusEl.textContent = "Synced " + data.synced + ", but " + data.failed.length + " didn't go through. Try again in a moment.";
                    } else {
                        syncStatusEl.textContent = "Synced " + data.synced + " to Google Calendar.";
                    }
                    syncStatusEl.hidden = false;
                })
                .catch(function (error) {
                    console.error("Queue sync failed", error);
                    if (syncStatusEl) {
                        syncStatusEl.textContent = "Sync didn't go through. Try again in a moment.";
                        syncStatusEl.hidden = false;
                    }
                })
                .finally(function () { syncBtn.disabled = false; });
        });
    }


    /* ================================================
         A one-time note after returning from Connect
       ================================================ */

    (function () {
        var params = new URLSearchParams(window.location.search);
        var note   = null;

        if (params.has("calendar_connected")) {
            note = "Google Calendar connected. Set a date on a queued place, then sync it over.";
        } else if (params.has("calendar_error")) {
            note = "That didn't connect -- choose the same Google account you're already signed in as.";
        }

        if (note) {
            params.delete("calendar_connected");
            params.delete("calendar_error");
            var query = params.toString();
            window.history.replaceState({}, "", window.location.pathname + (query ? "?" + query : ""));

            if (syncStatusEl) {
                syncStatusEl.textContent = note;
                syncStatusEl.hidden = false;
                openModal();
            }
        }
    })();


    /* ================================================
         First render
       ================================================ */

    var initial = [];
    if (dataEl) {
        try { initial = JSON.parse(dataEl.textContent) || []; } catch (e) { initial = []; }
    }
    renderQueue(initial);
})();