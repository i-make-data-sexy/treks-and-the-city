/* ========================================================================
   Chat -- the chatbot screen

   Posts each question to /api/chat/ and reads the response as
   server-sent events (a manual fetch + stream reader rather than the
   native EventSource, which can neither send a POST body nor carry the
   login cookie context the rest of this app already relies on -- see
   blueprints/chat/routes.py:api_chat).

   Conversations ARE saved now, which reverses what this file used to do.
   The old version deliberately kept nothing: no thread id, and a reload
   started over. That kept the first version simple, at the cost of the
   thing being least useful exactly when it had just been most useful.
   The server owns the thread today (see services/chat_sessions.py) --
   this file sends a session id and renders whatever comes back, rather
   than carrying the conversation itself.

   One rendering path, used twice: a saved thread arrives in the
   #chat-seed JSON block and is drawn by the same functions that draw a
   live answer, so a reopened conversation and a fresh one can never
   drift apart.
   ======================================================================== */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var pageEl = document.querySelector(".chat-page");
    var messagesEl = document.getElementById("chat-messages");
    var formEl = document.getElementById("chat-form");
    var inputEl = document.getElementById("chat-input");
    var sendEl = document.getElementById("chat-send");
    var emptyEl = document.querySelector(".chat-empty");
    var dockEl = document.querySelector(".chat-dock");

    if (!messagesEl || !formEl || !inputEl) return;

    // Which saved conversation this page is. Empty until the first
    // question creates one, at which point the server tells us the id in
    // its first event and the address bar is updated to match.
    var sessionId = (pageEl && pageEl.dataset.chatSession) || "";

    // Every rendered result card, keyed by a made-up id so the add bar
    // can look up what a checked box actually refers to. Cleared for
    // nothing -- results from earlier in the conversation stay
    // selectable for as long as the page is open.
    var resultsByKey = {};
    var nextResultKey = 1;
    var selectedKeys = {};

    var addBarEl = null;

    /* ================================================
         Keeping the conversation clear of the dock

         The dock is fixed to the bottom of the viewport and changes
         height -- the add bar appears when something is checked, and
         grows again when its extra fields are opened. A fixed padding
         guess would either waste space or, worse, hide the newest
         answer behind the bar the moment it appeared.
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

    // Runs once on load. A fresh chat seeds nothing and falls straight
    // through to the empty state the template already rendered.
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

    // The suggested prompts on an empty conversation. They send straight
    // away rather than only filling the box: a starter you still have to
    // press send on is a starter that made you do two things.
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

        var scope = getScope();

        hideEmptyState();
        appendUserMessage(message);
        inputEl.value = "";
        setBusy(true);

        var assistant = appendAssistantMessage();

        postChat(message, scope, function (evt) {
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
    }

    function getScope() {
        var checked = document.querySelector('input[name="chat-scope"]:checked');
        return checked ? checked.value : "new";
    }

    function hideEmptyState() {
        if (emptyEl) emptyEl.hidden = true;
    }

    // Keeps the segmented control's own look in step with the radio that
    // actually carries the value.
    Array.prototype.forEach.call(
        document.querySelectorAll('input[name="chat-scope"]'),
        function (radio) {
            radio.addEventListener("change", paintScope);
        }
    );

    function paintScope() {
        Array.prototype.forEach.call(
            document.querySelectorAll(".chat-scope-seg"),
            function (segment) {
                var radio = segment.querySelector('input[name="chat-scope"]');
                segment.classList.toggle("is-on", Boolean(radio && radio.checked));
            }
        );
    }

    function handleEvent(evt, assistant) {
        if (evt.type === "session") {
            adoptSession(evt);
        } else if (evt.type === "text") {
            assistant.appendText(evt.text);
        } else if (evt.type === "tool_status") {
            assistant.setToolStatus(evt.tool, evt.status);
        } else if (evt.type === "done") {
            assistant.finish(evt.summary, evt.results || [], evt.tools_used || []);
        } else if (evt.type === "error") {
            assistant.setError(evt.text);
        }
    }

    // The first question turned this page into a real, saved thread.
    // Swapping the URL in place (rather than navigating) means a reload
    // or a back-button return lands on the conversation instead of a
    // blank one, without interrupting the answer still streaming in.
    function adoptSession(evt) {
        if (!evt.id) return;

        sessionId = String(evt.id);
        if (pageEl) pageEl.dataset.chatSession = sessionId;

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

    function postChat(message, scope, onEvent) {
        return fetch(APP_PREFIX + "/api/chat/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                message: message,
                scope: scope,
                session_id: sessionId || null,
            }),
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

    function scrollToLatest(element) {
        element.scrollIntoView({ behavior: "smooth", block: "end" });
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

        // No bubble around an answer: it reads as the app talking back
        // in its own voice rather than as the other half of a text
        // message thread. The question above it keeps its bubble, which
        // is what makes the two easy to tell apart at a glance.
        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";

        // What actually got searched, spelled out rather than left for
        // the result badges to imply -- switching scope is a promise
        // about where the answer comes from, so this is the one place to
        // confirm that promise was kept for this specific question.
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
                scrollToLatest(wrap);
            },
            setToolStatus: function (tool, state) {
                if (state === "start") {
                    status.textContent = (TOOL_LABELS[tool] || "Searching") + "...";
                    status.hidden = false;
                } else {
                    status.hidden = true;
                }
                scrollToLatest(wrap);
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
        // toggling it never reaches back into an earlier answer.
        var selectAll = document.createElement("label");
        selectAll.className = "chat-select-all";

        // A switch rather than a checkbox: the individual results carry
        // checkboxes, and a control that turns all of them on at once is
        // doing something different enough to look different.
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

        selectAll.appendChild(selectAllBox);
        selectAll.appendChild(track);
        selectAll.appendChild(selectAllText);
        container.appendChild(selectAll);

        selectAllBox.addEventListener("change", function () {
            // Read the intent once, up front. Each result's own change
            // handler calls syncSelectAll, which writes back to THIS
            // box -- so after the first card is ticked, and the batch is
            // only part-selected, this box flips itself back off.
            // Re-reading it inside the loop then compares every
            // remaining card against the wrong answer and quietly stops
            // after one.
            var shouldCheck = selectAllBox.checked;

            selectableCheckboxes(container).forEach(function (cb) {
                if (cb.checked !== shouldCheck) {
                    cb.checked = shouldCheck;
                    cb.dispatchEvent(new Event("change"));
                }
            });

            syncSelectAll(container);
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
                // than navigating away from a conversation in progress.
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

            // A place filed since this answer was written comes back
            // already marked (see chat_sessions._mark_already_saved), so
            // reopening a thread never invites saving the same place a
            // second time.
            if (result.added) {
                markCardAdded(checkbox);
            }
        });

        syncSelectAll(container);
    }

    // The boxes Select all should actually touch -- once a result is
    // added it's disabled and unchecked (see markCardAdded), and it has
    // no business being swept back in by a later Select all.
    function selectableCheckboxes(container) {
        return Array.prototype.slice
            .call(container.querySelectorAll('input[type="checkbox"][data-result-key]'))
            .filter(function (cb) { return !cb.disabled; });
    }

    // Keeps one results block's Select all switch honest against its own
    // checkboxes -- on once every selectable box is, and hidden entirely
    // once nothing is left to select (every result in this batch has
    // already been added).
    function syncSelectAll(container) {
        var selectAllBox = container.querySelector(".chat-select-all input");
        if (!selectAllBox) return;

        var boxes = selectableCheckboxes(container);
        var checkedCount = boxes.filter(function (cb) { return cb.checked; }).length;

        selectAllBox.closest(".chat-select-all").hidden = boxes.length === 0;
        selectAllBox.checked = boxes.length > 0 && checkedCount === boxes.length;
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
            // Above the input rather than in the flow of the
            // conversation, so it stays reachable however far back the
            // checked results have scrolled.
            (dockEl || formEl.parentNode).insertBefore(addBarEl, formEl);
        }
    }

    function buildAddBar() {
        var bar = document.createElement("div");
        bar.className = "chat-add-bar";

        // The list picker and the button share one row. A count of what
        // is selected used to lead the bar; the checked cards say that
        // already, so the row spends its width on the controls instead.
        var row = document.createElement("div");
        row.className = "chat-add-row";

        var select = document.createElement("select");
        select.id = "chat-add-list";
        select.className = "chat-add-select";
        var placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Choose a list…";
        select.appendChild(placeholder);

        var template = document.getElementById("list-options-template");
        if (template) {
            select.appendChild(template.content.cloneNode(true));
        }

        var submit = document.createElement("button");
        submit.type = "button";
        submit.className = "chat-add-submit";
        submit.textContent = "Add to list";
        submit.addEventListener("click", function () {
            submitAdd(bar, submit);
        });

        row.appendChild(select);
        row.appendChild(submit);

        var newList = document.createElement("input");
        newList.type = "text";
        newList.id = "chat-add-new-list";
        newList.className = "chat-add-text";
        newList.placeholder = "or a new list name";
        newList.maxLength = 80;

        var note = document.createElement("input");
        note.type = "text";
        note.id = "chat-add-note";
        note.className = "chat-add-text";
        note.placeholder = "note for all (optional)";
        note.maxLength = 240;

        var more = document.createElement("details");
        more.className = "chat-add-more";
        var moreSummary = document.createElement("summary");
        moreSummary.textContent = "New list, note, tags";
        more.appendChild(moreSummary);
        more.appendChild(newList);
        more.appendChild(note);
        more.appendChild(buildTagShelves());

        bar.appendChild(row);
        bar.appendChild(more);

        return bar;
    }

    // Reuses the exact shelf markup and .tag-chip/.is-on classes the
    // tagging screen itself uses (see tag_place.html), cloned from the
    // template chat.html renders once server-side -- clicking a chip
    // here only toggles its own look; nothing is applied until Add to
    // list runs.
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
                session_id: sessionId || null,
            }),
        }).then(function (response) {
            // A refused add still answers with JSON (400 "Pick a list
            // first", 401 when the session has expired), so the status
            // has to be checked before the body is trusted -- reading
            // errors off a rejection body finds none, and marking every
            // card "added" on the strength of that would claim work
            // that never happened.
            return response.json().catch(function () { return {}; }).then(function (body) {
                if (!response.ok) {
                    throw new Error(body.error || "Request failed (" + response.status + ")");
                }
                return body;
            });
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
        }).catch(function (error) {
            submitButton.disabled = false;
            submitButton.textContent = "Add to list";
            window.alert(
                (error && error.message) || "Could not add these places. Try again."
            );
        });
    }

    // Matches each key back to whether the server reported it as an
    // error -- errors don't carry the original key, only the item, so
    // this compares on place_id/google_place_id instead, the only
    // reliable link back since a brand new place has no id of its own
    // until it's actually written.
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

    // Takes one result out of circulation: its box stops being
    // selectable, and the card says why.
    function markCardAdded(checkbox) {
        checkbox.checked = false;
        checkbox.disabled = true;

        var card = checkbox.closest(".chat-result-card");
        if (!card || card.querySelector(".chat-result-badge.is-added")) return;

        var mark = document.createElement("span");
        mark.className = "chat-result-badge is-added";
        mark.textContent = "added";
        card.querySelector(".chat-result-body h4").appendChild(mark);
    }

    // Disables each key's checkbox and, for whichever ones didn't fail,
    // marks the card as added. Either way the card stops being
    // selectable, so every results block on the page gets a resync (one
    // Add can span several questions' worth of checked boxes).
    function markAdded(keys, errors) {
        var failedKeys = _failedKeys(keys, errors);

        keys.forEach(function (key) {
            var checkbox = document.querySelector('input[data-result-key="' + key + '"]');
            if (!checkbox) return;

            if (failedKeys[key]) {
                checkbox.checked = false;
                checkbox.disabled = true;
                return;
            }
            markCardAdded(checkbox);
        });

        Array.prototype.forEach.call(
            document.querySelectorAll(".chat-results"), syncSelectAll
        );
    }
})();
