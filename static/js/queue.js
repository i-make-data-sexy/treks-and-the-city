/* ========================================================================
     About This File
   ======================================================================== */

/* The personal priority queue: the flag toggle on every card, and the
   modal opened from the Manage menu's "My Queue" row. Toggling a flag,
   moving a row, or removing one all post straight to the server and
   re-render from its answer, so the modal and every flag icon on the
   page stay in sync with each other. */



/* ========================================================================
     Setup
   ======================================================================== */

(function () {
    "use strict";

    var overlay     = document.getElementById("queue-overlay");
    var closeBtn    = document.getElementById("queue-modal-close");
    var rowsEl      = document.getElementById("queue-modal-rows");
    var dataEl      = document.getElementById("queue-items-data");
    var selectAll   = document.getElementById("queue-select-all");
    var removeBtn   = document.getElementById("queue-remove-selected");
    var menuTrigger = document.querySelector("[data-queue-menu-trigger]");
    var labelEl     = menuTrigger ? menuTrigger.querySelector(".manage-text") : null;
    var navManage   = document.querySelector("[data-nav-manage]");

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
         First render
       ================================================ */

    var initial = [];
    if (dataEl) {
        try { initial = JSON.parse(dataEl.textContent) || []; } catch (e) { initial = []; }
    }
    renderQueue(initial);
})();