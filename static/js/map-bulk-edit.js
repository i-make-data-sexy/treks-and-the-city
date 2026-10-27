/* ========================================================================
     About This File
   ======================================================================== */

/* The map's bulk edit panel: pick Add or Remove, select tags and lists
   as chips, then Apply commits the whole pass in one action. Opened by
   map.js, which owns the lassoed shape. */



/* ========================================================================
     Bulk Edit Panel
   ======================================================================== */

(function () {
    "use strict";

    var modalOverlay = document.getElementById("place-modal");
    var modalBody    = modalOverlay
        ? modalOverlay.querySelector("[data-modal-body]")
        : null;

    if (!modalOverlay || !modalBody) {
        return;
    }

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    var tagGroupsData = document.getElementById("tag-groups-data");
    var bulkListsData = document.getElementById("bulk-lists-data");

    var tagGroups = [];
    if (tagGroupsData) {
        try {
            tagGroups = JSON.parse(tagGroupsData.textContent) || [];
        } catch (error) {
            tagGroups = [];
        }
    }

    var bulkLists = [];
    if (bulkListsData) {
        try {
            bulkLists = JSON.parse(bulkListsData.textContent) || [];
        } catch (error) {
            bulkLists = [];
        }
    }

    function placeWord(count) {
        return count === 1 ? "place" : "places";
    }

    function setDisabled(container, disabled) {
        Array.prototype.forEach.call(
            container.querySelectorAll("input, button"),
            function (el) { el.disabled = disabled; }
        );
    }

    function postJson(path, body) {
        return fetch(APP_PREFIX + path, {
            method:  "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:    JSON.stringify(body)
        }).then(function (response) {
            return response.json().then(function (data) {
                if (!response.ok) {
                    throw new Error(data.error || ("HTTP " + response.status));
                }
                return data;
            });
        });
    }

    function buildBulkTagsSection(onChange) {
        var section = document.createElement("section");
        section.className = "bulk-edit-section bulk-edit-tags";

        var heading = document.createElement("h3");
        heading.textContent = "Tags";
        section.appendChild(heading);

        if (!tagGroups.length) {
            var none = document.createElement("p");
            none.className = "bulk-edit-hint";
            none.textContent = "No tags to apply yet.";
            section.appendChild(none);
            return section;
        }

        tagGroups.forEach(function (group) {
            var shelf = document.createElement("div");
            shelf.className = "tag-shelf c-" + group.color;

            var shelfTitle = document.createElement("h4");
            shelfTitle.className = "shelf-title";
            shelfTitle.textContent = group.name;
            shelf.appendChild(shelfTitle);

            var row = document.createElement("div");
            row.className = "tag-row";

            group.tags.forEach(function (tag) {
                var chip = document.createElement("label");
                chip.className = "tag-chip is-checkbox";

                var input = document.createElement("input");
                input.type = "checkbox";
                input.value = tag.slug;
                input.addEventListener("change", onChange);
                chip.appendChild(input);
                chip.appendChild(document.createTextNode(tag.name));

                row.appendChild(chip);
            });

            shelf.appendChild(row);
            section.appendChild(shelf);
        });

        return section;
    }

    function buildBulkListsSection(onChange) {
        var section = document.createElement("section");
        section.className = "bulk-edit-section bulk-edit-lists";

        var heading = document.createElement("h3");
        heading.textContent = "Lists";
        section.appendChild(heading);

        if (bulkLists.length) {
            var shelf = document.createElement("div");
            shelf.className = "tag-shelf";

            var row = document.createElement("div");
            row.className = "tag-row";

            bulkLists.forEach(function (list) {
                var chip = document.createElement("label");
                chip.className = "tag-chip is-checkbox";

                var input = document.createElement("input");
                input.type = "checkbox";
                input.value = list.id;
                input.addEventListener("change", onChange);
                chip.appendChild(input);
                chip.appendChild(document.createTextNode(list.name));

                row.appendChild(chip);
            });

            shelf.appendChild(row);
            section.appendChild(shelf);
        } else {
            var none = document.createElement("p");
            none.className = "bulk-edit-hint";
            none.textContent = "No lists yet.";
            section.appendChild(none);
        }

        var createRow = document.createElement("div");
        createRow.className = "bulk-edit-list-row";

        var createInput = document.createElement("input");
        createInput.type = "text";
        createInput.className = "search-input";
        createInput.placeholder = "or a brand new list";
        createInput.maxLength = 80;
        createInput.autocomplete = "off";
        createInput.addEventListener("input", onChange);
        createRow.appendChild(createInput);

        section.appendChild(createRow);

        return { section: section, createRow: createRow, createInput: createInput };
    }

    function applyAll(ids, mode, slugs, listIds, newName) {
        var tasks = [];

        if (slugs.length) {
            tasks.push(
                postJson("/api/places/tags/", { ids: ids, slugs: slugs, remove: mode === "remove" })
                    .then(function () {
                        var word = slugs.length === 1 ? "tag" : "tags";
                        return {
                            ok:   true,
                            text: (mode === "remove" ? "Removed " : "Added ") + slugs.length + " " + word
                                + (mode === "remove" ? " from " : " to ")
                                + ids.length.toLocaleString("en-US") + " " + placeWord(ids.length) + "."
                        };
                    })
                    .catch(function (error) {
                        return { ok: false, text: "Couldn’t update tags: " + error.message };
                    })
            );
        }

        listIds.forEach(function (listId) {
            var match = bulkLists.filter(function (list) {
                return String(list.id) === String(listId);
            })[0];
            var name = match ? match.name : "that list";

            tasks.push(
                postJson("/api/places/lists/", { ids: ids, action: mode, list_id: listId })
                    .then(function (body) {
                        if (mode === "remove") {
                            return {
                                ok:   true,
                                text: "Took " + body.removed + " of " + ids.length.toLocaleString("en-US") + " "
                                    + placeWord(ids.length) + " off ‘" + name + "’."
                            };
                        }
                        return {
                            ok:   true,
                            text: "Added " + ids.length.toLocaleString("en-US") + " " + placeWord(ids.length)
                                + " to ‘" + name + "’."
                        };
                    })
                    .catch(function (error) {
                        return { ok: false, text: "Couldn’t update ‘" + name + "’: " + error.message };
                    })
            );
        });

        if (newName) {
            tasks.push(
                postJson("/api/places/lists/", { ids: ids, action: "create", new_list: newName })
                    .then(function (body) {
                        var verb = body.existed ? "Added" : "Created ‘" + body.name + "’ and added";
                        return {
                            ok:   true,
                            text: verb + " " + ids.length.toLocaleString("en-US") + " " + placeWord(ids.length)
                                + (body.existed ? " to ‘" + body.name + "’." : ".")
                        };
                    })
                    .catch(function (error) {
                        return { ok: false, text: "Couldn’t create that list: " + error.message };
                    })
            );
        }

        return Promise.all(tasks);
    }

    function renderResult(ids, lines) {
        var allOk = lines.every(function (line) { return line.ok; });

        var panel = document.createElement("div");
        panel.className = "bulk-edit-panel bulk-edit-result";

        var title = document.createElement("h2");
        title.className = "bulk-edit-title";
        title.textContent = allOk
            ? "Updated " + ids.length.toLocaleString("en-US") + " " + placeWord(ids.length)
            : "Some changes didn’t save";
        panel.appendChild(title);

        lines.forEach(function (line) {
            var p = document.createElement("p");
            p.className = "bulk-edit-result-line" + (line.ok ? "" : " is-error");
            p.textContent = line.text;
            panel.appendChild(p);
        });

        var actions = document.createElement("div");
        actions.className = "bulk-edit-result-actions";

        var keepEditingBtn = document.createElement("button");
        keepEditingBtn.type = "button";
        keepEditingBtn.className = "action";
        keepEditingBtn.textContent = "Keep editing";
        keepEditingBtn.addEventListener("click", function () {
            renderPanel(ids);
        });

        var closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "action primary";
        closeBtn.textContent = "Close";
        closeBtn.setAttribute("data-modal-close", "");

        actions.appendChild(keepEditingBtn);
        actions.appendChild(closeBtn);
        panel.appendChild(actions);

        modalBody.innerHTML = "";
        modalBody.appendChild(panel);
        modalBody.scrollTop = 0;
        closeBtn.focus();
    }

    var ADD_HINT    = "Tap tags and lists to add them to every place selected.";
    var REMOVE_HINT = "Tags and lists already on these places are checked. "
        + "Uncheck any you want to keep, then Apply.";

    function renderPanel(ids) {
        var mode             = "add";
        var createInput      = null;
        var createRow        = null;
        var currentSelection = null;

        postJson("/api/places/current-selection/", { ids: ids })
            .then(function (data) {
                currentSelection = {
                    tagSlugs: new Set(data.tag_slugs || []),
                    listIds:  new Set(data.list_ids || [])
                };
                syncRemoveDefaults();
            })
            .catch(function () {
                currentSelection = { tagSlugs: new Set(), listIds: new Set() };
            });

        var panel = document.createElement("div");
        panel.className = "bulk-edit-panel";

        var title = document.createElement("h2");
        title.className = "bulk-edit-title";
        title.textContent = "Edit " + ids.length.toLocaleString("en-US") + " " + placeWord(ids.length);
        panel.appendChild(title);

        var statusLine = document.createElement("p");
        statusLine.className = "bulk-edit-status";
        statusLine.setAttribute("role", "status");
        statusLine.setAttribute("aria-live", "polite");
        panel.appendChild(statusLine);

        function setStatus(message) {
            statusLine.textContent = message || "";
        }

        var modeRow = document.createElement("div");
        modeRow.className = "bulk-edit-mode";

        var addModeBtn = document.createElement("button");
        addModeBtn.type = "button";
        addModeBtn.className = "bulk-edit-mode-btn is-on";
        addModeBtn.textContent = "Add";

        var removeModeBtn = document.createElement("button");
        removeModeBtn.type = "button";
        removeModeBtn.className = "bulk-edit-mode-btn";
        removeModeBtn.textContent = "Remove";

        function selectedSlugs() {
            return Array.prototype.map.call(
                panel.querySelectorAll(".bulk-edit-tags input[type=\"checkbox\"]:checked"),
                function (input) { return input.value; }
            );
        }

        function selectedListIds() {
            return Array.prototype.map.call(
                panel.querySelectorAll(".bulk-edit-lists input[type=\"checkbox\"]:checked"),
                function (input) { return input.value; }
            );
        }

        function newListName() {
            return (createInput && mode === "add") ? createInput.value.trim() : "";
        }

        function updateApplyState() {
            applyButton.disabled = !(
                selectedSlugs().length || selectedListIds().length || newListName()
            );
        }

        function clearAllChips() {
            Array.prototype.forEach.call(
                panel.querySelectorAll("input[type=\"checkbox\"]"),
                function (input) { input.checked = false; }
            );
        }

        function syncRemoveDefaults() {
            if (mode !== "remove" || !currentSelection) {
                return;
            }
            Array.prototype.forEach.call(
                panel.querySelectorAll(".bulk-edit-tags input[type=\"checkbox\"]"),
                function (input) { input.checked = currentSelection.tagSlugs.has(input.value); }
            );
            Array.prototype.forEach.call(
                panel.querySelectorAll(".bulk-edit-lists input[type=\"checkbox\"]"),
                function (input) { input.checked = currentSelection.listIds.has(input.value); }
            );
            updateApplyState();
        }

        function setMode(next) {
            mode = next;
            addModeBtn.classList.toggle("is-on", mode === "add");
            removeModeBtn.classList.toggle("is-on", mode === "remove");
            if (createRow) {
                createRow.hidden = mode !== "add";
            }
            if (mode === "add") {
                clearAllChips();
                modeHint.textContent = ADD_HINT;
            } else {
                modeHint.textContent = REMOVE_HINT;
                syncRemoveDefaults();
            }
            updateApplyState();
        }

        addModeBtn.addEventListener("click", function () { setMode("add"); });
        removeModeBtn.addEventListener("click", function () { setMode("remove"); });
        modeRow.appendChild(addModeBtn);
        modeRow.appendChild(removeModeBtn);
        panel.appendChild(modeRow);

        var modeHint = document.createElement("p");
        modeHint.className = "bulk-edit-hint";
        modeHint.textContent = ADD_HINT;
        panel.appendChild(modeHint);

        var applyButton = document.createElement("button");
        applyButton.type = "button";
        applyButton.className = "action primary bulk-edit-apply";
        applyButton.textContent = "Apply to " + ids.length.toLocaleString("en-US") + " " + placeWord(ids.length);
        applyButton.disabled = true;

        var tagsSection  = buildBulkTagsSection(updateApplyState);
        var listsResult  = buildBulkListsSection(updateApplyState);
        createRow   = listsResult.createRow;
        createInput = listsResult.createInput;
        createRow.hidden = mode !== "add";

        panel.appendChild(tagsSection);
        panel.appendChild(listsResult.section);

        applyButton.addEventListener("click", function () {
            var slugs   = selectedSlugs();
            var listIds = selectedListIds();
            var newName = newListName();

            if (!slugs.length && !listIds.length && !newName) {
                return;
            }

            setDisabled(panel, true);
            setStatus("Applying…");

            applyAll(ids, mode, slugs, listIds, newName).then(function (lines) {
                renderResult(ids, lines);
            });
        });

        panel.appendChild(applyButton);

        modalBody.innerHTML = "";
        modalBody.appendChild(panel);
        modalBody.scrollTop = 0;
    }

    function openBulkEditModal(ids) {
        if (!ids || !ids.length) {
            return;
        }

        console.log("[map] opening bulk edit for", ids.length, "places:", ids);

        renderPanel(ids);
        modalOverlay.hidden = false;
        document.body.classList.add("has-modal");
        modalOverlay.querySelector("[data-modal-close]").focus();
    }

    window.mapBulkEdit = { open: openBulkEditModal };
})();