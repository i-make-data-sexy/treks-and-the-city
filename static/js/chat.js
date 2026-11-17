/* ========================================================================
     About This File
   ======================================================================== */

/* The chatbot screen. Streams each answer, draws the result cards, and
   saves places, lists, and notes from them. */



/* ========================================================================
     Chat Screen
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var CSRF_TOKEN = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    var pageEl     = document.querySelector(".chat-page");
    var messagesEl = document.getElementById("chat-messages");
    var formEl     = document.getElementById("chat-form");
    var inputEl    = document.getElementById("chat-input");
    var sendEl     = document.getElementById("chat-send");
    var scopeEl    = document.getElementById("chat-scope");
    var locationEl = document.getElementById("chat-location");
    var emptyEl    = document.querySelector(".chat-empty");
    var dockEl     = document.querySelector(".chat-dock");

    if (!messagesEl || !formEl || !inputEl) return;

    var sessionToken = (pageEl && pageEl.dataset.chatSession) || "";

    var resultsByKey  = {};
    var nextResultKey = 1;


    /* ================================================
         Keeping the conversation clear of the dock
       ================================================ */

    function syncDockSpace() {
        if (!dockEl || !pageEl) return;
        pageEl.style.paddingBottom = (dockEl.offsetHeight + 24) + "px";
    }

    if (window.ResizeObserver && dockEl) {
        new ResizeObserver(syncDockSpace).observe(dockEl);
    } else {
        window.addEventListener("resize", syncDockSpace);
    }
    syncDockSpace();


    /* ================================================
         Drawing a saved conversation
       ================================================ */

    (function renderSeed() {
        var seedEl = document.getElementById("chat-seed");
        if (!seedEl) return;

        var seed;
        try {
            seed = JSON.parse(seedEl.textContent || "[]");
        } catch (err) {
            return;
        }
        if (!seed.length) return;

        seed.forEach(function (message) {
            if (message.role === "user") {
                appendUserMessage(message.content);
                return;
            }

            var assistant = appendAssistantMessage();
            assistant.finish(
                message.content, message.results || [], message.tools_used || []
            );
        });

        hideEmptyState();
    })();


    /* ================================================
         Sending a question
       ================================================ */

    formEl.addEventListener("submit", function (event) {
        event.preventDefault();
        ask(inputEl.value);
    });

    Array.prototype.forEach.call(
        document.querySelectorAll("[data-prompt]"),
        function (button) {
            button.addEventListener("click", function () {
                var text = button.querySelector(".chat-prompt-text");
                ask(text ? text.textContent : "");
            });
        }
    );

    function ask(rawMessage) {
        var message = (rawMessage || "").trim();
        if (!message || inputEl.disabled) return;

        hideEmptyState();
        appendUserMessage(message);
        inputEl.value = "";
        setBusy(true);

        var assistant = appendAssistantMessage();

        postChat(message, function (evt) {
            handleEvent(evt, assistant);
        }).catch(function (error) {
            assistant.setError(error.message || "Something went wrong.");
        }).then(function () {
            setBusy(false);
            inputEl.focus();
        });
    }

    function setBusy(busy) {
        inputEl.disabled = busy;
        sendEl.disabled = busy;
        sendEl.classList.toggle("is-busy", busy);
    }

    function getScope() {
        return scopeEl ? scopeEl.value : "new";
    }

    function getLocation() {
        if (!locationEl) return "nyc";
        // chat-location.js resolves Near me to coordinates
        if (locationEl.value === "near") {
            return (window.chatNearMeCoords && window.chatNearMeCoords()) || "nyc";
        }
        return locationEl.value;
    }

    function hideEmptyState() {
        if (emptyEl) emptyEl.hidden = true;
    }

    function handleEvent(evt, assistant) {
        if (evt.type === "session") {
            adoptSession(evt);
        } else if (evt.type === "text") {
            assistant.appendText(evt.text);
        } else if (evt.type === "tool_status") {
            assistant.setToolStatus(evt.tool, evt.status);
        } else if (evt.type === "result") {
            assistant.appendResult(evt.result, evt.index);
        } else if (evt.type === "done") {
            assistant.finish(
                evt.summary, evt.results || [], evt.tools_used || [], evt.search_context || null
            );
        } else if (evt.type === "error") {
            assistant.setError(evt.text);
        }
    }

    function adoptSession(evt) {
        if (!evt.token) return;

        sessionToken = evt.token;
        if (pageEl) pageEl.dataset.chatSession = sessionToken;

        if (evt.url && window.history && window.history.replaceState) {
            window.history.replaceState({}, "", evt.url);
        }
        if (evt.title) {
            document.title = evt.title + " · Treks and the City";
            var headingEl = document.querySelector(".page-heading h1");
            if (headingEl) headingEl.textContent = evt.title;
        }
    }


    /* ================================================
         Streaming the response
       ================================================ */

    function postChat(message, onEvent) {
        return fetch(APP_PREFIX + "/api/chat/", {
            method:  "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:    JSON.stringify({
                message:       message,
                scope:         getScope(),
                location:      getLocation(),
                session_token: sessionToken || null,
            }),
        }).then(function (response) {
            if (!response.ok) {
                return response.json().catch(function () { return {}; }).then(function (body) {
                    throw new Error(body.error || "Request failed (" + response.status + ")");
                });
            }

            var reader  = response.body.getReader();
            var decoder = new TextDecoder();
            var buffer  = "";

            function pump() {
                return reader.read().then(function (chunk) {
                    if (chunk.done) return;

                    buffer += decoder.decode(chunk.value, { stream: true });
                    var parts = buffer.split("\n\n");
                    buffer = parts.pop() || "";

                    parts.forEach(function (part) {
                        var line = part.trim();
                        if (line.indexOf("data: ") !== 0) return;

                        var parsed;
                        try {
                            parsed = JSON.parse(line.slice(6));
                        } catch (err) {
                            return;
                        }
                        onEvent(parsed);
                    });

                    return pump();
                });
            }

            return pump();
        });
    }


    /* ================================================
         Rendering messages
       ================================================ */

    function scrollToLatest(element) {
        var clearance = (dockEl ? dockEl.offsetHeight : 0) + 16;
        var limit     = window.innerHeight - clearance;
        var overshoot = element.getBoundingClientRect().bottom - limit;

        if (overshoot > 0) window.scrollBy(0, overshoot);
    }

    function appendUserMessage(text) {
        var wrap = document.createElement("div");
        wrap.className = "chat-message is-user";

        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";
        bubble.textContent = text;

        wrap.appendChild(bubble);
        messagesEl.appendChild(wrap);
        scrollToLatest(wrap);
    }

    function appendAssistantMessage() {
        var wrap = document.createElement("div");
        wrap.className = "chat-message is-assistant";

        var status = document.createElement("p");
        status.className = "chat-tool-status";
        status.appendChild(buildSpinner());
        var statusText = document.createElement("span");
        statusText.textContent = "Thinking…";
        status.appendChild(statusText);

        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";

        var searchedNote = document.createElement("p");
        searchedNote.className = "chat-searched-note";
        searchedNote.hidden = true;

        var results = buildResultsBlock();

        wrap.appendChild(status);
        wrap.appendChild(bubble);
        wrap.appendChild(searchedNote);
        wrap.appendChild(results.element);
        messagesEl.appendChild(wrap);
        scrollToLatest(wrap);

        var text = "";

        var TOOL_LABELS = {
            search_saved_places: "Searching your saved places",
            search_new_places:   "Searching Google for new places",
        };

        var SEARCHED_LABELS = {
            search_saved_places: "your saved places",
            search_new_places:   "Google Maps",
        };

        function setStatus(message) {
            statusText.textContent = message;
            status.hidden = false;
        }

        return {
            appendText: function (chunk) {
                status.hidden = true;
                text += chunk;
                bubble.textContent = text;
                scrollToLatest(wrap);
            },
            setToolStatus: function (tool, state) {
                if (state === "start") {
                    setStatus((TOOL_LABELS[tool] || "Searching") + "…");
                } else {
                    status.hidden = true;
                }
                scrollToLatest(wrap);
            },
            // One card, the moment the model finishes writing it
            appendResult: function (result, index) {
                status.hidden = true;
                results.append(result, index);
                scrollToLatest(wrap);
            },
            finish: function (summary, allResults, toolsUsed, searchContext) {
                status.hidden = true;
                bubble.textContent = summary || "";

                var labels = (toolsUsed || []).map(function (tool) {
                    return SEARCHED_LABELS[tool];
                }).filter(Boolean);
                if (labels.length) {
                    searchedNote.textContent = "Searched " + labels.join(" and ") + ".";
                    searchedNote.hidden = false;
                }

                results.reconcile(allResults);
                if (window.chatResultsView) {
                    window.chatResultsView.setup(results, allResults, searchContext || null);
                }
                scrollToLatest(wrap);
            },
            setError: function (message) {
                status.hidden = true;
                wrap.className = "chat-message is-assistant is-error";
                bubble.textContent = message;
                scrollToLatest(wrap);
            },
        };
    }

    // The gold ring that spins while an answer loads
    function buildSpinner() {
        var spinner = document.createElement("span");
        spinner.className = "chat-spinner";
        spinner.setAttribute("aria-hidden", "true");
        return spinner;
    }


    /* ================================================
         Result cards
       ================================================ */

    function buildResultsBlock() {
        var element = document.createElement("div");
        element.className = "chat-results";
        element.hidden = true;

        var selectAllLabel = document.createElement("label");
        selectAllLabel.className = "chat-select-all";
        selectAllLabel.hidden = true;

        var selectAllBox = document.createElement("input");
        selectAllBox.type = "checkbox";
        selectAllBox.className = "chat-toggle-input";

        var track = document.createElement("span");
        track.className = "chat-toggle";
        track.setAttribute("aria-hidden", "true");

        var knob = document.createElement("span");
        knob.className = "chat-toggle-knob";
        track.appendChild(knob);

        var selectAllText = document.createElement("span");
        selectAllText.textContent = "Select all";

        selectAllLabel.appendChild(selectAllBox);
        selectAllLabel.appendChild(track);
        selectAllLabel.appendChild(selectAllText);

        var list = document.createElement("div");
        list.className = "chat-result-list";

        element.appendChild(selectAllLabel);
        element.appendChild(list);

        var selectedKeys = {};
        var cardsByIndex = {};
        var addBar       = null;

        function selectableCheckboxes() {
            return Array.prototype.slice
                .call(list.querySelectorAll('input[type="checkbox"][data-result-key]'))
                .filter(function (cb) { return !cb.disabled; });
        }

        function syncSelectAll() {
            var boxes   = selectableCheckboxes();
            var checked = boxes.filter(function (cb) { return cb.checked; }).length;

            selectAllLabel.hidden = boxes.length < 2;
            selectAllBox.checked = boxes.length > 0 && checked === boxes.length;
        }

        function selectedCount() {
            return Object.keys(selectedKeys).length;
        }

        function syncAddBar() {
            if (selectedCount() === 0) {
                if (addBar) {
                    addBar.remove();
                    addBar = null;
                }
                return;
            }
            if (!addBar) {
                addBar = buildAddBar(selectedKeys, onAdded);
                element.appendChild(addBar);
            }
        }

        function onAdded() {
            syncSelectAll();
            syncAddBar();
        }

        selectAllBox.addEventListener("change", function () {
            var shouldCheck = selectAllBox.checked;

            selectableCheckboxes().forEach(function (cb) {
                if (cb.checked !== shouldCheck) {
                    cb.checked = shouldCheck;
                    cb.dispatchEvent(new Event("change"));
                }
            });

            syncSelectAll();
        });

        function append(result, index) {
            if (!result || !result.name) return;
            if (cardsByIndex[index]) return;

            element.hidden = false;

            var key = String(nextResultKey++);
            resultsByKey[key] = result;

            var card = buildResultCard(key, result, function (checked) {
                if (checked) {
                    selectedKeys[key] = true;
                } else {
                    delete selectedKeys[key];
                }
                syncAddBar();
                syncSelectAll();
            });
            card.dataset.resultIndex = index;
            cardsByIndex[index] = { card: card, key: key };

            var after = null;
            Object.keys(cardsByIndex).forEach(function (other) {
                if (Number(other) > Number(index)
                    && (after === null || Number(other) < Number(after))) {
                    after = other;
                }
            });
            list.insertBefore(card, after === null ? null : cardsByIndex[after].card);

            syncSelectAll();

            if (addBar) element.appendChild(addBar);
        }

        function removeAt(index) {
            var entry = cardsByIndex[index];
            if (!entry) return;

            entry.card.remove();
            delete selectedKeys[entry.key];
            delete resultsByKey[entry.key];
            delete cardsByIndex[index];
        }

        // A "10 more" card, wired through the same append()
        function appendExtra(result) {
            var nextIndex = Object.keys(cardsByIndex).reduce(function (max, key) {
                return Math.max(max, Number(key));
            }, -1) + 1;
            append(result, nextIndex);
            return nextIndex;
        }

        return {
            element:     element,
            append:      append,
            appendExtra: appendExtra,
            reconcile:   function (allResults) {
                var results = allResults || [];

                Object.keys(cardsByIndex).forEach(function (index) {
                    if (Number(index) >= results.length) removeAt(index);
                });

                results.forEach(append);

                if (!Object.keys(cardsByIndex).length) element.hidden = true;
                syncSelectAll();
                syncAddBar();
            },
        };
    }

    function resultLink(result) {
        if (result.source === "saved" && result.slug) {
            return APP_PREFIX + "/listing/" + encodeURIComponent(result.slug) + "/";
        }
        if (result.source === "new" && result.google_place_id) {
            return "https://www.google.com/maps/search/?api=1&query="
                + encodeURIComponent(result.name || "")
                + "&query_place_id=" + encodeURIComponent(result.google_place_id);
        }
        return null;
    }

    function buildResultCard(key, result, onToggle) {
        var card = document.createElement("div");
        card.className = "chat-result-card";

        var checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.dataset.resultKey = key;
        checkbox.setAttribute("aria-label", "Select " + (result.name || "this place"));
        checkbox.addEventListener("change", function () {
            onToggle(checkbox.checked);
        });

        var body = document.createElement("div");
        body.className = "chat-result-body";

        var heading = document.createElement("h4");

        var link = resultLink(result);
        var nameEl;
        if (link) {
            nameEl = document.createElement("a");
            nameEl.className = "chat-result-link";
            nameEl.href = link;
            nameEl.target = "_blank";
            nameEl.rel = "noopener";
        } else {
            nameEl = document.createElement("span");
        }
        nameEl.textContent = result.name || "Untitled place";
        heading.appendChild(nameEl);

        var badge = document.createElement("span");
        badge.className = "chat-result-badge " + (result.source === "new" ? "is-new" : "is-saved");
        badge.textContent = result.source === "new" ? "not saved" : "saved";
        heading.appendChild(badge);

        var ratingText = result.rating
            ? "★ " + result.rating + (result.rating_count ? " (" + result.rating_count + ")" : "")
            : null;

        var meta = document.createElement("p");
        meta.className = "chat-result-meta";
        meta.textContent = [
            result.address,
            ratingText,
            result.price_level ? "$".repeat(result.price_level) : null,
        ].filter(Boolean).join(" · ");

        var why = document.createElement("p");
        why.className = "chat-result-why";
        why.textContent = result.why_matched || "";

        body.appendChild(heading);
        if (meta.textContent) body.appendChild(meta);
        if (why.textContent) body.appendChild(why);

        card.appendChild(checkbox);
        card.appendChild(body);

        if (result.added) {
            markCardAdded(checkbox);
        }

        return card;
    }


    /* ================================================
         Add bar
       ================================================ */

    function buildAddBar(selectedKeys, onAdded) {
        var bar = document.createElement("div");
        bar.className = "chat-add-bar";

        var row = document.createElement("div");
        row.className = "chat-add-row";

        var select = document.createElement("select");
        select.className = "chat-add-select";
        select.setAttribute("aria-label", "List to add to");
        var placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Choose a list…";
        select.appendChild(placeholder);

        var template = document.getElementById("list-options-template");
        if (template) {
            select.appendChild(template.content.cloneNode(true));
        }

        var orLabel = document.createElement("span");
        orLabel.className = "chat-add-or";
        orLabel.textContent = "or";

        var newList = document.createElement("input");
        newList.type = "text";
        newList.className = "chat-add-text";
        newList.placeholder = "new list name";
        newList.maxLength = 80;

        row.appendChild(select);

        // Same type-to-filter combo as Include/Exclude
        if (window.treksEnhanceSelect) {
            window.treksEnhanceSelect(select);
        }

        row.appendChild(orLabel);
        row.appendChild(newList);

        var more = document.createElement("div");
        more.className = "chat-add-more";
        more.appendChild(buildTagShelves());

        var submit = document.createElement("button");
        submit.type = "button";
        submit.className = "chat-add-submit";
        submit.textContent = "Add to app";

        bar.appendChild(row);
        bar.appendChild(more);
        bar.appendChild(submit);

        var buttons = [submit];

        buttons.forEach(function (button) {
            button.addEventListener("click", function () {
                submitAdd({
                    bar:          bar,
                    buttons:      buttons,
                    selectedKeys: selectedKeys,
                    listId:       select.value,
                    newListName:  newList.value.trim(),
                    onAdded:      onAdded,
                });
            });
        });

        return bar;
    }

    function buildTagShelves() {
        var holder = document.createElement("div");
        holder.className = "chat-add-tags";

        var template = document.getElementById("tag-shelves-template");
        if (template) {
            holder.appendChild(template.content.cloneNode(true));
        }

        holder.addEventListener("click", function (event) {
            var chip = event.target.closest(".tag-chip");
            if (!chip) return;

            var isOn = chip.classList.toggle("is-on");
            chip.setAttribute("aria-pressed", isOn ? "true" : "false");
        });

        return holder;
    }

    function submitAdd(options) {
        var bar          = options.bar;
        var buttons      = options.buttons;
        var selectedKeys = options.selectedKeys;

        function setButtons(disabled, label) {
            buttons.forEach(function (button) {
                button.disabled = disabled;
                button.textContent = label;
            });
        }

        if (!options.listId && !options.newListName) {
            window.alert("Choose a list, or name a new one.");
            return;
        }

        var keys     = Object.keys(selectedKeys);
        var tagSlugs = Array.prototype.map.call(
            bar.querySelectorAll(".tag-chip.is-on"),
            function (chip) { return chip.dataset.slug; }
        );

        var items = keys.map(function (key) {
            var result = resultsByKey[key];
            return {
                source:          result.source,
                place_id:        result.place_id,
                google_place_id: result.google_place_id,
                name:            result.name,
                address:         result.address,
                lat:             result.lat,
                lng:             result.lng,
            };
        });

        setButtons(true, "Adding…");

        fetch(APP_PREFIX + "/api/chat/add/", {
            method:  "POST",
            headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
            body:    JSON.stringify({
                items:         items,
                list_id:       options.listId || null,
                new_list_name: options.newListName || null,
                note:          options.note || null,
                tags:          tagSlugs,
                session_token: sessionToken || null,
            }),
        }).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (body) {
                if (!response.ok) {
                    throw new Error(body.error || "Request failed (" + response.status + ")");
                }
                return body;
            });
        }).then(function (body) {
            var listName = body.list_name || options.newListName || null;

            // Lines up with the server's per-item outcome
            keys.forEach(function (key, index) {
                var outcome  = (body.added_detail || [])[index];
                var checkbox = document.querySelector('input[data-result-key="' + key + '"]');

                if (outcome && outcome.ok) {
                    var result = resultsByKey[key];
                    if (result) {
                        // Now saved, so a later pass skips the Google lookup
                        result.source   = outcome.source || "saved";
                        result.place_id = outcome.place_id;
                    }
                    if (checkbox) noteCardAddedToList(checkbox, listName);
                } else if (checkbox) {
                    checkbox.checked = false;
                }

                delete selectedKeys[key];
            });

            options.onAdded();

            if (body.errors && body.errors.length) {
                window.alert(
                    body.errors.length + " place(s) could not be added. See the console for details."
                );
                console.warn("chat add errors:", body.errors);
            }

            openNoteMerge(body.merged || []);
        }).catch(function (error) {
            setButtons(false, "Add to list");
            window.alert(
                (error && error.message) || "Could not add these places. Try again."
            );
        });
    }

    // Un-checks a card but keeps it selectable
    function markCardAdded(checkbox) {
        checkbox.checked = false;

        var card = checkbox.closest(".chat-result-card");
        if (!card) return;

        var heading = card.querySelector(".chat-result-body h4");

        var stale = heading.querySelector(".chat-result-badge.is-new");
        if (stale) stale.remove();

        if (!heading.querySelector(".chat-result-badge.is-saved")) {
            var mark = document.createElement("span");
            mark.className = "chat-result-badge is-saved";
            mark.textContent = "saved";
            heading.appendChild(mark);
        }
    }

    // Adds a list this card has now been filed on
    function noteCardAddedToList(checkbox, listName) {
        markCardAdded(checkbox);
        if (!listName) return;

        var card = checkbox.closest(".chat-result-card");
        if (!card) return;

        var line = card.querySelector(".chat-result-lists");
        if (!line) {
            line = document.createElement("p");
            line.className = "chat-result-lists";
            line.dataset.names = "[]";
            card.querySelector(".chat-result-body").appendChild(line);
        }

        var names = JSON.parse(line.dataset.names);
        if (names.indexOf(listName) === -1) names.push(listName);
        line.dataset.names = JSON.stringify(names);
        line.textContent = "On " + names.join(", ");
    }



    /* ========================================================================
         Note merge modal
       ======================================================================== */

    var noteMergeOverlay  = document.getElementById("note-merge-overlay");
    var noteMergeList     = noteMergeOverlay
        && noteMergeOverlay.querySelector("[data-note-merge-list]");
    var noteMergeTemplate = document.getElementById("note-merge-item-template");

    function openNoteMerge(mergedItems) {
        if (!noteMergeOverlay || !noteMergeList || !noteMergeTemplate) return;
        if (!mergedItems.length) return;

        noteMergeList.textContent = "";

        mergedItems.forEach(function (item) {
            var row = noteMergeTemplate.content.firstElementChild.cloneNode(true);
            row.querySelector("[data-note-merge-name]").textContent = item.name;

            var input = row.querySelector("[data-note-merge-input]");
            input.value = item.note || "";
            input.dataset.placeId = item.place_id;
            input.dataset.original = item.note || "";

            noteMergeList.appendChild(row);
        });

        noteMergeOverlay.hidden = false;

        var first = noteMergeList.querySelector("[data-note-merge-input]");
        if (first) {
            first.focus();
            first.setSelectionRange(first.value.length, first.value.length);
        }
    }

    function closeNoteMerge() {
        if (!noteMergeOverlay) return;
        noteMergeOverlay.hidden = true;
        noteMergeList.textContent = "";
    }

    function saveNoteMerge(button) {
        var inputs  = Array.prototype.slice.call(
            noteMergeList.querySelectorAll("[data-note-merge-input]")
        );
        var changed = inputs.filter(function (input) {
            return input.value !== input.dataset.original;
        });

        if (!changed.length) {
            closeNoteMerge();
            return;
        }

        button.disabled = true;
        button.textContent = "Saving\u2026";

        Promise.all(changed.map(function (input) {
            return fetch(APP_PREFIX + "/api/chat/note/", {
                method:  "POST",
                headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF_TOKEN },
                body:    JSON.stringify({
                    place_id: parseInt(input.dataset.placeId, 10),
                    note:     input.value,
                }),
            }).then(function (response) {
                if (!response.ok) throw new Error("Could not save that note");
                return response;
            });
        })).then(function () {
            closeNoteMerge();
        }).catch(function (error) {
            window.alert(
                (error && error.message) || "Could not save these notes. Try again."
            );
        }).then(function () {
            button.disabled = false;
            button.textContent = "Save notes";
        });
    }

    if (noteMergeOverlay) {
        noteMergeOverlay.addEventListener("click", function (event) {
            if (event.target.closest("[data-note-merge-save]")) {
                saveNoteMerge(event.target.closest("[data-note-merge-save]"));
                return;
            }
            if (event.target.closest("[data-note-merge-dismiss]")) {
                closeNoteMerge();
                return;
            }

            // The backdrop itself, not the sheet sitting on it
            if (event.target === noteMergeOverlay) closeNoteMerge();
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && !noteMergeOverlay.hidden) closeNoteMerge();
        });
    }
})();