/* ========================================================================
     About This File
   ======================================================================== */

/* The Manage menu, suggested tag bulk select and confirm, the confirm
   modal, the daily review, growing note fields, and Quick Add. Each
   section below is its own IIFE. */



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
     Selection tool toggle
   ======================================================================== */

(function () {
    "use strict";

    var menu   = document.querySelector("[data-nav-manage]");
    var toggle = document.querySelector("[data-selection-tool-toggle]");

    if (!menu || !toggle) {
        return;
    }

    var label = toggle.querySelector("[data-selection-tool-label]");

    // Show only on map pages, label matches the tool
    function sync() {
        var tool = window.mapSelectionTool;

        toggle.hidden = !tool;
        if (tool) {
            label.textContent = tool.isShown() ? "Hide Selection tool" : "Show Selection tool";
        }
    }

    menu.addEventListener("toggle", function () {
        if (menu.open) {
            sync();
        }
    });

    toggle.addEventListener("click", function () {
        var tool = window.mapSelectionTool;

        if (!tool) {
            return;
        }

        tool.setShown(!tool.isShown());
        sync();
        menu.open = false;
    });

    sync();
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

        // Keepalive survives navigating right after confirm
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

    // Renders one task as a linked list item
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

    // The lists page form shares the attribute
    var pickers = document.querySelectorAll("details[data-list-picker]");

    if (!pickers.length) {
        return;
    }

    // Shows checked items on the closed control's label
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

        // True once a row already carries this name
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

        // Shows or hides the Add list row to match typing
        function refreshAddRow() {
            var typed = search.value.trim();
            var offer = Boolean(typed) && !alreadyExists(typed);

            addButton.hidden = !offer;
            if (offer) {
                addName.textContent = typed;
            }
        }

        // Turns what is typed into a new, checked row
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

    // A name search can log several at once
    var cards = addedId.split(",").map(function (id) {
        return document.getElementById("save-" + id.trim());
    }).filter(Boolean);

    cards.forEach(function (card) {
        card.classList.add("is-just-added");
    });
    if (cards.length) {
        cards[0].scrollIntoView({ behavior: "smooth", block: "start" });
    }

    url.searchParams.delete("added");
    window.history.replaceState(null, "", url);
});