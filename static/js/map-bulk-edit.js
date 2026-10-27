/* ========================================================================
     About This File
   ======================================================================== */

/* The map's bulk edit panel: tag and list actions across every place
   inside a lassoed shape. Opened by map.js, which owns the shape. */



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

    function buildBulkTagsSection(ids, setStatus) {
        var section = document.createElement("section");
        section.className = "bulk-edit-section";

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

        // Add or remove, depending on the mode
        var mode = "add";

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

        function setMode(next) {
            mode = next;
            addModeBtn.classList.toggle("is-on", mode === "add");
            removeModeBtn.classList.toggle("is-on", mode === "remove");
        }

        addModeBtn.addEventListener("click", function () { setMode("add"); });
        removeModeBtn.addEventListener("click", function () { setMode("remove"); });

        modeRow.appendChild(addModeBtn);
        modeRow.appendChild(removeModeBtn);
        section.appendChild(modeRow);

        var hint = document.createElement("p");
        hint.className = "bulk-edit-hint";
        hint.textContent = "Tap a tag to add or remove it for every place selected.";
        section.appendChild(hint);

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
                var chip = document.createElement("button");
                chip.type = "button";
                chip.className = "tag-chip";
                chip.textContent = tag.name;
                chip.setAttribute("aria-pressed", "false");

                chip.addEventListener("click", function () {
                    var removing = mode === "remove";
                    chip.disabled = true;

                    console.log("[map] bulk tag", removing ? "remove" : "add",
                        tag.slug, "on", ids.length, "places");

                    fetch(APP_PREFIX + "/api/places/tags/", {
                        method:  "POST",
                        headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
                        body:    JSON.stringify({ ids: ids, slugs: [tag.slug], remove: removing })
                    }).then(function (response) {
                        return response.json().then(function (body) {
                            if (!response.ok) {
                                throw new Error(body.error || ("HTTP " + response.status));
                            }
                            return body;
                        });
                    }).then(function () {
                        chip.disabled = false;

                        // Matches .tag-chip.is-on used elsewhere for tags
                        chip.classList.toggle("is-on", !removing);
                        chip.setAttribute("aria-pressed", removing ? "false" : "true");

                        setStatus((removing ? "Removed ‘" : "Added ‘") + tag.name
                            + (removing ? "’ from " : "’ to ")
                            + ids.length.toLocaleString("en-US") + " "
                            + placeWord(ids.length) + ".");
                    }).catch(function (error) {
                        console.error("[map] bulk tag update failed:", error);
                        chip.disabled = false;
                        setStatus("Couldn't save that: " + error.message);
                    });
                });

                row.appendChild(chip);
            });

            shelf.appendChild(row);
            section.appendChild(shelf);
        });

        return section;
    }

    function buildBulkListsSection(ids, setStatus) {
        var section = document.createElement("section");
        section.className = "bulk-edit-section";

        var heading = document.createElement("h3");
        heading.textContent = "Lists";
        section.appendChild(heading);

        function postLists(body, onDone) {
            fetch(APP_PREFIX + "/api/places/lists/", {
                method:  "POST",
                headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
                body:    JSON.stringify(Object.assign({ ids: ids }, body))
            }).then(function (response) {
                return response.json().then(function (responseBody) {
                    if (!response.ok) {
                        throw new Error(responseBody.error || ("HTTP " + response.status));
                    }
                    return responseBody;
                });
            }).then(onDone).catch(function (error) {
                console.error("[map] bulk list update failed:", error);
                setStatus("Couldn't save that: " + error.message);
            });
        }

        if (bulkLists.length) {
            var addRow = document.createElement("div");
            addRow.className = "bulk-edit-list-row";

            var addSelect = document.createElement("select");
            addSelect.className = "search-input";
            bulkLists.forEach(function (list) {
                var option = document.createElement("option");
                option.value = list.id;
                option.textContent = list.name;
                addSelect.appendChild(option);
            });

            var addButton = document.createElement("button");
            addButton.type = "button";
            addButton.className = "action primary";
            addButton.textContent = "Add to list";
            addButton.addEventListener("click", function () {
                var name = addSelect.options[addSelect.selectedIndex].textContent;
                postLists({ action: "add", list_id: addSelect.value }, function () {
                    setStatus("Added " + ids.length.toLocaleString("en-US") + " "
                        + placeWord(ids.length) + " to ‘" + name + "’.");
                });
            });

            addRow.appendChild(addSelect);
            addRow.appendChild(addButton);
            section.appendChild(addRow);

            var removeRow = document.createElement("div");
            removeRow.className = "bulk-edit-list-row";

            var removeSelect = addSelect.cloneNode(true);

            var removeButton = document.createElement("button");
            removeButton.type = "button";
            removeButton.className = "action is-danger-outline";
            removeButton.textContent = "Remove from list";
            removeButton.addEventListener("click", function () {
                var name = removeSelect.options[removeSelect.selectedIndex].textContent;
                postLists({ action: "remove", list_id: removeSelect.value }, function (responseBody) {
                    setStatus("Took " + responseBody.removed.toLocaleString("en-US")
                        + " of " + ids.length.toLocaleString("en-US") + " "
                        + placeWord(ids.length) + " off ‘" + name + "’.");
                });
            });

            removeRow.appendChild(removeSelect);
            removeRow.appendChild(removeButton);
            section.appendChild(removeRow);
        }

        var createRow = document.createElement("div");
        createRow.className = "bulk-edit-list-row";

        var createInput = document.createElement("input");
        createInput.type = "text";
        createInput.className = "search-input";
        createInput.placeholder = "or a brand new list";
        createInput.maxLength = 80;
        createInput.autocomplete = "off";

        var createButton = document.createElement("button");
        createButton.type = "button";
        createButton.className = "action";
        createButton.textContent = "Create and add all";
        createButton.addEventListener("click", function () {
            var name = createInput.value.trim();
            if (!name) {
                setStatus("Give the new list a name first.");
                return;
            }
            postLists({ action: "create", new_list: name }, function (responseBody) {
                var verb = responseBody.existed
                    ? "Added"
                    : "Created ‘" + responseBody.name + "’ and added";
                setStatus(verb + " " + ids.length.toLocaleString("en-US") + " "
                    + placeWord(ids.length)
                    + (responseBody.existed ? " to ‘" + responseBody.name + "’." : "."));
                createInput.value = "";
            });
        });

        createRow.appendChild(createInput);
        createRow.appendChild(createButton);
        section.appendChild(createRow);

        return section;
    }

    function openBulkEditModal(ids) {
        if (!ids || !ids.length) {
            return;
        }

        console.log("[map] opening bulk edit for", ids.length, "places:", ids);

        var panel = document.createElement("div");
        panel.className = "bulk-edit-panel";

        var title = document.createElement("h2");
        title.className = "bulk-edit-title";
        title.textContent = "Edit " + ids.length.toLocaleString("en-US")
            + " " + placeWord(ids.length);
        panel.appendChild(title);

        var statusLine = document.createElement("p");
        statusLine.className = "bulk-edit-status";
        statusLine.setAttribute("role", "status");
        statusLine.setAttribute("aria-live", "polite");
        panel.appendChild(statusLine);

        function setStatus(message) {
            statusLine.textContent = message;
        }

        panel.appendChild(buildBulkTagsSection(ids, setStatus));
        panel.appendChild(buildBulkListsSection(ids, setStatus));

        modalBody.innerHTML = "";
        modalBody.appendChild(panel);
        modalOverlay.hidden = false;
        document.body.classList.add("has-modal");
        modalOverlay.querySelector("[data-modal-close]").focus();
    }

    window.mapBulkEdit = { open: openBulkEditModal };
})();