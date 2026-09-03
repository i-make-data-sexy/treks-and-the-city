/* ========================================================================
   Ask -- the chatbot screen

   Posts each question to /api/chat/ and reads the response as
   server-sent events (a manual fetch + stream reader rather than the
   native EventSource, which can neither send a POST body nor carry the
   login cookie context the rest of this app already relies on -- see
   blueprints/chat/routes.py:api_chat).

   The conversation is intentionally NOT persisted anywhere -- no thread
   id, nothing written until a place is actually added. A page reload
   starts a fresh conversation. See the plan this shipped from for why:
   cross-page thread persistence is exactly the kind of complexity that
   is easy to get wrong the first time.
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var messagesEl = document.getElementById("chat-messages");
    var formEl = document.getElementById("chat-form");
    var inputEl = document.getElementById("chat-input");
    var sendEl = document.getElementById("chat-send");

    if (!messagesEl || !formEl || !inputEl) return;

    // The whole conversation so far, in the shape the API expects --
    // just role/content pairs. Only the visible summary of each answer
    // goes in here, not the tool calls that produced it, which keeps
    // every later turn cheap rather than re-billing the whole search
    // history on every question.
    var history = [];

    // Every rendered result card, keyed by a made-up id so the add bar
    // can look up what a checked box actually refers to. Cleared for
    // nothing -- results from earlier in the conversation stay
    // selectable for as long as the page is open.
    var resultsByKey = {};
    var nextResultKey = 1;
    var selectedKeys = {};

    var addBarEl = null;

    /* ================================================
         Sending a question
       ================================================ */

    formEl.addEventListener("submit", function (event) {
        event.preventDefault();

        var message = inputEl.value.trim();
        if (!message) return;

        var scope = getScope();

        appendUserMessage(message);
        inputEl.value = "";
        inputEl.disabled = true;
        sendEl.disabled = true;

        var assistant = appendAssistantMessage();

        postChat(message, history, scope, function (evt) {
            handleEvent(evt, assistant);
        }).catch(function (error) {
            assistant.setError(error.message || "Something went wrong.");
        }).then(function () {
            inputEl.disabled = false;
            sendEl.disabled = false;
            inputEl.focus();
        });
    });

    function getScope() {
        var checked = document.querySelector('input[name="chat-scope"]:checked');
        return checked ? checked.value : "saved";
    }

    function handleEvent(evt, assistant) {
        if (evt.type === "text") {
            assistant.appendText(evt.text);
        } else if (evt.type === "tool_status") {
            assistant.setToolStatus(evt.tool, evt.status);
        } else if (evt.type === "done") {
            assistant.finish(evt.summary, evt.results || [], evt.tools_used || []);
            history.push({ role: "user", content: getLastUserMessage() });
            history.push({ role: "assistant", content: evt.summary || "" });
        } else if (evt.type === "error") {
            assistant.setError(evt.text);
        }
    }

    var lastUserMessage = "";
    function getLastUserMessage() {
        return lastUserMessage;
    }

    /* ================================================
         Streaming the response
       ================================================ */

    function postChat(message, priorHistory, scope, onEvent) {
        lastUserMessage = message;

        return fetch(APP_PREFIX + "/api/chat/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: message, history: priorHistory, scope: scope }),
        }).then(function (response) {
            if (!response.ok) {
                return response.json().catch(function () { return {}; }).then(function (body) {
                    throw new Error(body.error || "Request failed (" + response.status + ")");
                });
            }

            var reader = response.body.getReader();
            var decoder = new TextDecoder();
            var buffer = "";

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

    function appendUserMessage(text) {
        var wrap = document.createElement("div");
        wrap.className = "chat-message is-user";

        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";
        bubble.textContent = text;

        wrap.appendChild(bubble);
        messagesEl.appendChild(wrap);
        wrap.scrollIntoView({ behavior: "smooth", block: "end" });
    }

    // Returns a small controller object the streaming handler drives as
    // events arrive, rather than re-querying the DOM on every event.
    function appendAssistantMessage() {
        var wrap = document.createElement("div");
        wrap.className = "chat-message is-assistant";

        // Shown from the moment the question is sent, not just once a
        // tool call starts -- there's real network + model latency
        // before the first token or tool call ever reaches the client,
        // and leaving that gap blank is what "nothing, then boom" was
        // about. The first bit of real content (a streamed chunk of
        // text, or a tool starting) replaces "Thinking…" with whatever
        // is actually happening.
        var status = document.createElement("p");
        status.className = "chat-tool-status";
        status.textContent = "Thinking…";
        status.hidden = false;

        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";

        // What actually got searched, spelled out rather than left for
        // the result badges to imply -- flipping "All listings" on is a
        // promise that Google gets checked too, so this is the one place
        // to confirm that promise was kept for this specific question.
        var searchedNote = document.createElement("p");
        searchedNote.className = "chat-searched-note";
        searchedNote.hidden = true;

        var resultsEl = document.createElement("div");
        resultsEl.className = "chat-results";

        wrap.appendChild(status);
        wrap.appendChild(bubble);
        wrap.appendChild(searchedNote);
        wrap.appendChild(resultsEl);
        messagesEl.appendChild(wrap);

        var text = "";

        var TOOL_LABELS = {
            search_saved_places: "Searching your saved places",
            search_new_places: "Searching Google for new places",
        };

        var SEARCHED_LABELS = {
            search_saved_places: "your saved places",
            search_new_places: "Google Maps",
        };

        return {
            appendText: function (chunk) {
                // Real answer text is now arriving -- "Thinking…" (or
                // whatever tool status was showing) has done its job.
                status.hidden = true;
                text += chunk;
                bubble.textContent = text;
                wrap.scrollIntoView({ behavior: "smooth", block: "end" });
            },
            setToolStatus: function (tool, state) {
                if (state === "start") {
                    status.textContent = (TOOL_LABELS[tool] || "Searching") + "...";
                    status.hidden = false;
                } else {
                    status.hidden = true;
                }
                wrap.scrollIntoView({ behavior: "smooth", block: "end" });
            },
            finish: function (summary, results, toolsUsed) {
                status.hidden = true;
                bubble.textContent = summary || "";

                var labels = (toolsUsed || []).map(function (tool) {
                    return SEARCHED_LABELS[tool];
                }).filter(Boolean);
                if (labels.length) {
                    searchedNote.textContent = "Searched " + labels.join(" and ") + ".";
                    searchedNote.hidden = false;
                }

                renderResults(resultsEl, results);
                wrap.scrollIntoView({ behavior: "smooth", block: "end" });
            },
            setError: function (message) {
                status.hidden = true;
                wrap.className = "chat-message is-assistant is-error";
                bubble.textContent = message;
                wrap.scrollIntoView({ behavior: "smooth", block: "end" });
            },
        };
    }

    /* ================================================
         Result cards
       ================================================ */

    // Where a result's name should link to. A saved place gets its own
    // listing page, matching every other card in the app. A new one has
    // no page yet, so it opens the same Google Maps deep link
    // app.py's maps_link() builds server-side for a resolved place id --
    // name plus query_place_id, which opens the real listing rather than
    // a bare dropped pin.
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

    function renderResults(container, results) {
        if (!results.length) return;

        // Scoped to this one answer's results, not the whole conversation
        // -- a later question's results get their own Select all, so
        // checking it never reaches back into an earlier answer.
        var selectAll = document.createElement("label");
        selectAll.className = "chat-select-all";

        var selectAllBox = document.createElement("input");
        selectAllBox.type = "checkbox";

        var selectAllText = document.createElement("span");
        selectAllText.textContent = "Select all";

        selectAll.appendChild(selectAllBox);
        selectAll.appendChild(selectAllText);
        container.appendChild(selectAll);

        selectAllBox.addEventListener("change", function () {
            selectableCheckboxes(container).forEach(function (cb) {
                if (cb.checked !== selectAllBox.checked) {
                    cb.checked = selectAllBox.checked;
                    cb.dispatchEvent(new Event("change"));
                }
            });
        });

        results.forEach(function (result) {
            var key = String(nextResultKey++);
            resultsByKey[key] = result;

            // A plain div, not a label wrapping everything -- the name
            // below is a real link (to the place's own page, or to
            // Google Maps when it has none yet), and nesting a link
            // inside a label would make clicking it also toggle the
            // checkbox.
            var card = document.createElement("div");
            card.className = "chat-result-card";

            var checkbox = document.createElement("input");
            checkbox.type = "checkbox";
            checkbox.dataset.resultKey = key;
            checkbox.setAttribute("aria-label", "Select " + (result.name || "this place"));
            checkbox.addEventListener("change", function () {
                if (checkbox.checked) {
                    selectedKeys[key] = true;
                } else {
                    delete selectedKeys[key];
                }
                updateAddBar();
                syncSelectAll(container);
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
                // A saved place's own page, or Google Maps for a new
                // one -- either way this opens beside the chat rather
                // than navigating away from it, since the conversation
                // itself is not saved anywhere (see the module docstring).
                nameEl.target = "_blank";
                nameEl.rel = "noopener";
            } else {
                nameEl = document.createElement("span");
            }
            nameEl.textContent = result.name || "Untitled place";
            heading.appendChild(nameEl);

            var badge = document.createElement("span");
            badge.className = "chat-result-badge " + (result.source === "new" ? "is-new" : "is-saved");
            badge.textContent = result.source === "new" ? "not saved yet" : "saved";
            heading.appendChild(badge);

            var meta = document.createElement("p");
            meta.className = "chat-result-meta";
            meta.textContent = [
                result.address,
                result.rating ? "★ " + result.rating : null,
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
            container.appendChild(card);
        });

        syncSelectAll(container);
    }

    // The boxes Select all should actually touch -- once a result is
    // added it's disabled and unchecked (see markAdded), and it has no
    // business being swept back in by a later Select all click.
    function selectableCheckboxes(container) {
        return Array.prototype.slice
            .call(container.querySelectorAll('input[type="checkbox"][data-result-key]'))
            .filter(function (cb) { return !cb.disabled; });
    }

    // Keeps one results block's Select all box honest against its own
    // checkboxes -- checked once every selectable box is, indeterminate
    // while only some are, and hidden entirely once nothing is left to
    // select (every result in this batch has already been added).
    function syncSelectAll(container) {
        var selectAllBox = container.querySelector(".chat-select-all input");
        if (!selectAllBox) return;

        var boxes = selectableCheckboxes(container);
        var checkedCount = boxes.filter(function (cb) { return cb.checked; }).length;

        selectAllBox.closest(".chat-select-all").hidden = boxes.length === 0;
        selectAllBox.checked = boxes.length > 0 && checkedCount === boxes.length;
        selectAllBox.indeterminate = checkedCount > 0 && checkedCount < boxes.length;
    }

    /* ================================================
         Add bar
       ================================================ */

    function updateAddBar() {
        var count = Object.keys(selectedKeys).length;

        if (count === 0) {
            if (addBarEl) {
                addBarEl.remove();
                addBarEl = null;
            }
            return;
        }

        if (!addBarEl) {
            addBarEl = buildAddBar();
            formEl.parentNode.insertBefore(addBarEl, formEl);
        }

        addBarEl.querySelector(".chat-add-count").textContent =
            count + (count === 1 ? " place selected" : " places selected");
    }

    function buildAddBar() {
        var bar = document.createElement("div");
        bar.className = "chat-add-bar";

        var count = document.createElement("span");
        count.className = "chat-add-count";

        var select = document.createElement("select");
        select.id = "chat-add-list";
        var placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Choose a list…";
        select.appendChild(placeholder);

        var template = document.getElementById("list-options-template");
        if (template) {
            select.appendChild(template.content.cloneNode(true));
        }

        var newList = document.createElement("input");
        newList.type = "text";
        newList.id = "chat-add-new-list";
        newList.placeholder = "or a new list name";
        newList.maxLength = 80;

        var note = document.createElement("input");
        note.type = "text";
        note.id = "chat-add-note";
        note.placeholder = "note for all (optional)";
        note.maxLength = 240;

        var submit = document.createElement("button");
        submit.type = "button";
        submit.className = "action primary";
        submit.textContent = "Add to list";
        submit.addEventListener("click", function () {
            submitAdd(bar, submit);
        });

        // The alternative to adding straight into the app: log the not-
        // yet-saved ones in Quick Add instead, so you can open them on
        // Google Maps and save them there yourself, then file them into
        // the app whenever you get to it. Only makes sense for "new"
        // results -- a "saved" one is already in the library, so
        // submitQuickSave() below skips (and reports) any of those.
        var quickSave = document.createElement("button");
        quickSave.type = "button";
        quickSave.className = "action";
        quickSave.textContent = "Send to Quick Add instead";
        quickSave.addEventListener("click", function () {
            submitQuickSave(bar, quickSave);
        });

        bar.appendChild(count);
        bar.appendChild(select);
        bar.appendChild(newList);
        bar.appendChild(note);
        bar.appendChild(buildTagsDisclosure());
        bar.appendChild(submit);
        bar.appendChild(quickSave);

        return bar;
    }

    // A collapsed-by-default picker so the bar itself stays one line
    // until someone actually wants to tag the batch. Reuses the exact
    // shelf markup and .tag-chip/.is-on classes the tagging screen
    // itself uses (see tag_place.html), cloned from the template
    // ask.html renders once server-side -- clicking a chip here only
    // toggles its own look; nothing is applied until Add to list runs.
    function buildTagsDisclosure() {
        var details = document.createElement("details");
        details.className = "chat-add-tags";

        var summary = document.createElement("summary");
        summary.textContent = "Tags (optional)";
        details.appendChild(summary);

        var template = document.getElementById("tag-shelves-template");
        if (template) {
            details.appendChild(template.content.cloneNode(true));
        }

        details.addEventListener("click", function (event) {
            var chip = event.target.closest(".tag-chip");
            if (!chip) return;

            var isOn = chip.classList.toggle("is-on");
            chip.setAttribute("aria-pressed", isOn ? "true" : "false");
        });

        return details;
    }

    function submitAdd(bar, submitButton) {
        var listId = bar.querySelector("#chat-add-list").value;
        var newListName = bar.querySelector("#chat-add-new-list").value.trim();
        var note = bar.querySelector("#chat-add-note").value.trim();
        var tagSlugs = Array.prototype.map.call(
            bar.querySelectorAll(".tag-chip.is-on"),
            function (chip) { return chip.dataset.slug; }
        );

        if (!listId && !newListName) {
            window.alert("Choose a list, or name a new one.");
            return;
        }

        var items = Object.keys(selectedKeys).map(function (key) {
            var result = resultsByKey[key];
            return {
                source: result.source,
                place_id: result.place_id,
                google_place_id: result.google_place_id,
                name: result.name,
                address: result.address,
                lat: result.lat,
                lng: result.lng,
            };
        });

        submitButton.disabled = true;
        submitButton.textContent = "Adding…";

        fetch(APP_PREFIX + "/api/chat/add/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                items: items,
                list_id: listId || null,
                new_list_name: newListName || null,
                note: note || null,
                tags: tagSlugs,
            }),
        }).then(function (response) {
            return response.json();
        }).then(function (body) {
            markAdded(Object.keys(selectedKeys), body.errors || []);
            selectedKeys = {};
            updateAddBar();

            if (body.errors && body.errors.length) {
                window.alert(
                    body.errors.length + " place(s) could not be added. See the console for details."
                );
                console.warn("chat add errors:", body.errors);
            }
        }).catch(function () {
            submitButton.disabled = false;
            submitButton.textContent = "Add to list";
            window.alert("Could not add these places. Try again.");
        });
    }

    function submitQuickSave(bar, submitButton) {
        var newListName = bar.querySelector("#chat-add-new-list").value.trim();
        var listSelect = bar.querySelector("#chat-add-list");
        var listOption = listSelect.options[listSelect.selectedIndex];
        // The <select>'s own label carries a "(N places)" suffix that has
        // no business showing up as a Quick Add list hint -- data-name is
        // the bare name (see ask.html's list-options-template).
        var listHint = newListName || (listOption && listOption.dataset.name) || "";
        var note = bar.querySelector("#chat-add-note").value.trim();

        var newKeys = Object.keys(selectedKeys).filter(function (key) {
            return resultsByKey[key].source === "new";
        });
        var skippedCount = Object.keys(selectedKeys).length - newKeys.length;

        if (!newKeys.length) {
            window.alert(
                "Nothing not-yet-saved is selected. Quick Add is for places "
                + "that aren't in the app yet -- an already-saved result has "
                + "nothing to queue."
            );
            return;
        }

        var items = newKeys.map(function (key) {
            var result = resultsByKey[key];
            return { source: "new", google_place_id: result.google_place_id, name: result.name };
        });

        submitButton.disabled = true;
        submitButton.textContent = "Sending…";

        fetch(APP_PREFIX + "/api/chat/quick-save/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ items: items, list_hint: listHint || null, note: note || null }),
        }).then(function (response) {
            return response.json();
        }).then(function (body) {
            markQueued(newKeys, body.errors || []);
            newKeys.forEach(function (key) { delete selectedKeys[key]; });
            updateAddBar();

            var problems = (body.errors || []).length + skippedCount;
            if (problems) {
                window.alert(
                    skippedCount
                        ? skippedCount + " already-saved result(s) were left alone -- only "
                          + "not-yet-saved places go to Quick Add."
                        : problems + " place(s) could not be queued. See the console for details."
                );
                if (body.errors && body.errors.length) console.warn("quick-save errors:", body.errors);
            }
        }).catch(function () {
            submitButton.disabled = false;
            submitButton.textContent = "Send to Quick Add instead";
            window.alert("Could not send these to Quick Add. Try again.");
        });
    }

    // Matches each key back to whether the server reported it as an
    // error -- errors don't carry the original key, only the item, so
    // this compares on place_id/google_place_id instead, the only
    // reliable link back since a brand new place has no id of its own
    // until it's actually written. Shared by markAdded and markQueued.
    function _failedKeys(keys, errors) {
        var failed = {};
        errors.forEach(function (err) {
            keys.forEach(function (key) {
                var result = resultsByKey[key];
                if (result && err.item && (
                    (result.place_id && result.place_id === err.item.place_id) ||
                    (result.google_place_id && result.google_place_id === err.item.google_place_id)
                )) {
                    failed[key] = true;
                }
            });
        });
        return failed;
    }

    // Disables each key's checkbox and, for whichever ones didn't fail,
    // marks the card with a small badge -- "added" once it's a real
    // place in the library, "queued" once it's sitting in Quick Add.
    // Either way the card stops being selectable, so every results
    // block on the page gets a resync (one Add or Send can span several
    // questions' worth of checked boxes).
    function _markHandled(keys, failedKeys, badgeText) {
        keys.forEach(function (key) {
            var checkbox = document.querySelector('input[data-result-key="' + key + '"]');
            if (!checkbox) return;

            checkbox.checked = false;
            checkbox.disabled = true;

            var card = checkbox.closest(".chat-result-card");
            if (card && !failedKeys[key]) {
                var mark = document.createElement("span");
                mark.className = "chat-result-badge is-saved";
                mark.textContent = badgeText;
                card.querySelector(".chat-result-body h4").appendChild(mark);
            }
        });

        Array.prototype.forEach.call(
            document.querySelectorAll(".chat-results"), syncSelectAll
        );
    }

    function markAdded(keys, errors) {
        _markHandled(keys, _failedKeys(keys, errors), "added");
    }

    function markQueued(keys, errors) {
        _markHandled(keys, _failedKeys(keys, errors || []), "in Quick Add");
    }
})();
