/* ========================================================================
     Chat (the chatbot screen)
   ======================================================================== */

/* Posts each question to /api/chat/ and reads the response as
   server-sent events (a manual fetch + stream reader rather than the
   native EventSource, which can neither send a POST body nor carry the
   login cookie context the rest of this app already relies on, see
   blueprints/chat/routes.py:api_chat).

   Conversations ARE saved now, which reverses what this file used to do.
   The old version deliberately kept nothing: no thread id, and a reload
   started over. That kept the first version simple, at the cost of the
   thing being least useful exactly when it had just been most useful.
   The server owns the thread today (see services/chat_sessions.py),
   so this file sends a session id and renders whatever comes back, rather
   than carrying the conversation itself.

   Both halves of an answer arrive progressively: the text as it is
   written, and the result cards one at a time as the model finishes each
   (the `result` event, see services/chatbot.py:stream_ready_results).
   The `done` event carries the complete set, and rendering picks up from
   whatever already landed, so nothing is drawn twice and nothing is
   missed if a card never streamed.

   One rendering path, used twice: a saved thread arrives in the
   #chat-seed JSON block and is drawn by the same functions that draw a
   live answer, so a reopened conversation and a fresh one can never
   drift apart. */

(function () {
    "use strict";

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var pageEl = document.querySelector(".chat-page");
    var messagesEl = document.getElementById("chat-messages");
    var formEl = document.getElementById("chat-form");
    var inputEl = document.getElementById("chat-input");
    var sendEl = document.getElementById("chat-send");
    var scopeEl = document.getElementById("chat-scope");
    var locationEl = document.getElementById("chat-location");
    var emptyEl = document.querySelector(".chat-empty");
    var dockEl = document.querySelector(".chat-dock");

    if (!messagesEl || !formEl || !inputEl) return;

    /* Which saved conversation this page is, as its URL-facing token
       and never the row number. Empty until the first question creates one,
       at which point the server sends the token in its first event and
       the address bar is updated to match. */
    var sessionToken = (pageEl && pageEl.dataset.chatSession) || "";

    /* Every rendered result card, keyed by a made-up id so an add bar can
       look up what a checked box actually refers to */
    var resultsByKey = {};
    var nextResultKey = 1;

    /* ================================================
         Keeping the conversation clear of the dock
       ================================================ */

    /* The dock is fixed to the bottom of the viewport, so the page
       needs padding underneath the conversation to match its height */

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

    /* Runs once on load. A fresh chat seeds nothing and falls straight
       through to the empty state the template already rendered. */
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

    /* The suggested prompts on an empty conversation. They send straight
       away rather than only filling the box: a starter you still have to
       press send on is a starter that made you do two things. */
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
        return locationEl ? locationEl.value : "nyc";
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
            /* The index matters: the server counts results the model
               closed but that had nothing worth drawing, so its numbering
               and a running client-side tally are not the same thing */
            assistant.appendResult(evt.result, evt.index);
        } else if (evt.type === "done") {
            assistant.finish(evt.summary, evt.results || [], evt.tools_used || []);
        } else if (evt.type === "error") {
            assistant.setError(evt.text);
        }
    }

    /* The first question turned this page into a real, saved thread.
       Swapping the URL in place (rather than navigating) means a reload
       or a back-button return lands on the conversation instead of a
       blank one, without interrupting the answer still streaming in. */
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
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                message: message,
                scope: getScope(),
                location: getLocation(),
                session_token: sessionToken || null,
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

    /* Follows the newest content down the page.

       scrollIntoView({block: "end"}) lines an element up with the bottom
       of the VIEWPORT, which is the one place it cannot be seen: the
       dock is fixed over that. So the spinner appeared under the input
       bar and each streamed card slid in behind it, which read as
       nothing happening at all until the answer was finished and you
       scrolled down to it.

       Scrolls down only, and instantly. Down only, because dragging the
       view back to the bottom while someone is reading further up is
       rude. Instantly, because this runs once per streamed card, and
       smooth scrolls stack up into a fight when they arrive that fast. */
    function scrollToLatest(element) {
        var clearance = (dockEl ? dockEl.offsetHeight : 0) + 16;
        var limit = window.innerHeight - clearance;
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

    /* Returns a small controller object the streaming handler drives as
       events arrive, rather than re-querying the DOM on every event */
    function appendAssistantMessage() {
        var wrap = document.createElement("div");
        wrap.className = "chat-message is-assistant";

        /* Shown from the moment the question is sent, not just once a
           tool call starts. There's real network + model latency
           before the first token or tool call ever reaches the client,
           and leaving that gap blank is what "nothing, then boom" was
           about. The first bit of real content (a streamed chunk of
           text, or a tool starting) replaces "Thinking…" with whatever
           is actually happening. */
        var status = document.createElement("p");
        status.className = "chat-tool-status";
        status.appendChild(buildSpinner());
        var statusText = document.createElement("span");
        statusText.textContent = "Thinking…";
        status.appendChild(statusText);

        /* No bubble around an answer: it reads as the app talking back
           in its own voice rather than as the other half of a text
           message thread. The question above it keeps its bubble, which
           is what makes the two easy to tell apart at a glance. */
        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";

        /* What actually got searched, spelled out rather than left for
           the result badges to imply. The two menus are a promise
           about where the answer comes from, so this is the one place to
           confirm that promise was kept for this specific question */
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
            search_new_places: "Searching Google for new places",
        };

        var SEARCHED_LABELS = {
            search_saved_places: "your saved places",
            search_new_places: "Google Maps",
        };

        function setStatus(message) {
            statusText.textContent = message;
            status.hidden = false;
        }

        return {
            appendText: function (chunk) {
                /* Real answer text is now arriving, so "Thinking…" (or
                   whatever tool status was showing) has done its job */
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
            finish: function (summary, allResults, toolsUsed) {
                status.hidden = true;
                bubble.textContent = summary || "";

                var labels = (toolsUsed || []).map(function (tool) {
                    return SEARCHED_LABELS[tool];
                }).filter(Boolean);
                if (labels.length) {
                    searchedNote.textContent = "Searched " + labels.join(" and ") + ".";
                    searchedNote.hidden = false;
                }

                /* Whatever already streamed in stays put; this draws
                   the tail the `result` events did not cover, and takes
                   back anything that streamed but did not make the
                   final answer */
                results.reconcile(allResults);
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

    // The gold ring that spins while an answer is on its way
    function buildSpinner() {
        var spinner = document.createElement("span");
        spinner.className = "chat-spinner";
        spinner.setAttribute("aria-hidden", "true");
        return spinner;
    }

    /* ================================================
         Result cards
       ================================================ */

    /* Each answer owns its own block: its own Select all, its own
       checked set, and its own add bar sitting directly beneath its
       cards. Selection used to be one pool spanning the whole
       conversation, with the add controls parked in the dock, but
       the place you decide to save something is right under the list
       you just read, which is where these now are. */

    function buildResultsBlock() {
        var element = document.createElement("div");
        element.className = "chat-results";
        element.hidden = true;

        var selectAllLabel = document.createElement("label");
        selectAllLabel.className = "chat-select-all";
        selectAllLabel.hidden = true;

        /* A switch rather than a checkbox: the individual results carry
           checkboxes, and a control that turns all of them on at once is
           doing something different enough to look different */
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
        /* Cards by the index the server gave them, so a card that
           streamed and one that only arrives with the final answer can
           never be drawn twice for the same result */
        var cardsByIndex = {};
        var addBar = null;

        function selectableCheckboxes() {
            return Array.prototype.slice
                .call(list.querySelectorAll('input[type="checkbox"][data-result-key]'))
                .filter(function (cb) { return !cb.disabled; });
        }

        /* Keeps the Select all switch honest against its own checkboxes:
           on once every selectable box is, hidden entirely once nothing
           is left to select (everything here has been added already) */
        function syncSelectAll() {
            var boxes = selectableCheckboxes();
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

        /* Once places are filed they stop being selectable, so the bar
           and the Select all switch both need a fresh look at what is
           left */
        function onAdded() {
            syncSelectAll();
            syncAddBar();
        }

        selectAllBox.addEventListener("change", function () {
            /* Read the intent once, up front. Each result's own change
               handler calls syncSelectAll, which writes back to THIS
               box, so after the first card is ticked, and the batch is
               only part-selected, this box flips itself back off.
               Re-reading it inside the loop then compares every
               remaining card against the wrong answer and quietly stops
               after one. */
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

            /* Keep the cards in the model's own order even if one
               arrives out of turn, by slotting it before the first card
               with a higher index rather than always appending */
            var after = null;
            Object.keys(cardsByIndex).forEach(function (other) {
                if (Number(other) > Number(index)
                    && (after === null || Number(other) < Number(after))) {
                    after = other;
                }
            });
            list.insertBefore(card, after === null ? null : cardsByIndex[after].card);

            syncSelectAll();

            /* The add bar belongs under the cards, so a card arriving
               after it was opened goes above it */
            if (addBar) element.appendChild(addBar);
        }

        /* Takes a card back off the screen. Only used when the final
           answer turns out to be shorter than what streamed. */
        function removeAt(index) {
            var entry = cardsByIndex[index];
            if (!entry) return;

            entry.card.remove();
            delete selectedKeys[entry.key];
            delete resultsByKey[entry.key];
            delete cardsByIndex[index];
        }

        return {
            element: element,
            append: append,
            /* Squares what is on screen with the answer that actually
               landed. Usually that just means drawing the last card or
               two, which never streamed. But an answer can also come
               back SHORTER than what streamed (the model runs out of
               room mid-list, or the server truncates at MAX_RESULTS)
               and the extra cards have to go, or the screen would show
               places the saved thread does not have and offer to file
               them. */
            reconcile: function (allResults) {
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

    /* Where a result's name should link to. A saved place gets its own
       listing page, matching every other card in the app. A new one has
       no page yet, so it opens the same Google Maps deep link
       app.py's maps_link() builds server-side for a resolved place id,
       which is name plus query_place_id, which opens the real listing rather than
       a bare dropped pin. */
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
        /* A plain div, not a label wrapping everything. The name below
           is a real link (to the place's own page, or to Google Maps
           when it has none yet), and nesting a link inside a label would
           make clicking it also toggle the checkbox */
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
            /* A saved place's own page, or Google Maps for a new one.
               Either way this opens beside the chat rather than
               navigating away from a conversation in progress */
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

        /* A place filed since this answer was written comes back already
           marked (see chat_sessions._mark_already_saved), so reopening a
           thread never invites saving the same place a second time */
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

        /* The list picker and the button share one row. A count of what
           is selected used to lead the bar; the checked cards say that
           already, so the row spends its width on the controls instead. */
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

        var submit = document.createElement("button");
        submit.type = "button";
        submit.className = "chat-add-submit";
        submit.textContent = "Add to list";

        row.appendChild(select);
        row.appendChild(submit);

        var newList = document.createElement("input");
        newList.type = "text";
        newList.className = "chat-add-text";
        newList.placeholder = "or a new list name";
        newList.maxLength = 80;

        var note = document.createElement("input");
        note.type = "text";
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

        /* The button in the row above is a long way from here once the
           tag shelves are open, since you name a list, write a note, pick
           tags, and then have to go back up to the top to apply any of
           it. So the panel ends with the same action it needs. */
        var submitBelow = document.createElement("button");
        submitBelow.type = "button";
        submitBelow.className = "chat-add-submit is-block";
        submitBelow.textContent = "Add to list";
        more.appendChild(submitBelow);

        bar.appendChild(row);
        bar.appendChild(more);

        var buttons = [submit, submitBelow];

        buttons.forEach(function (button) {
            button.addEventListener("click", function () {
                submitAdd({
                    bar: bar,
                    buttons: buttons,
                    selectedKeys: selectedKeys,
                    listId: select.value,
                    newListName: newList.value.trim(),
                    note: note.value.trim(),
                    onAdded: onAdded,
                });
            });
        });

        return bar;
    }

    /* Reuses the exact shelf markup and .tag-chip/.is-on classes the
       tagging screen itself uses (see tag_place.html), cloned from the
       template chat.html renders once server-side. Clicking a chip
       here only toggles its own look, and nothing is applied until Add to
       list runs */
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
        var bar = options.bar;
        var buttons = options.buttons;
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

        var keys = Object.keys(selectedKeys);
        var tagSlugs = Array.prototype.map.call(
            bar.querySelectorAll(".tag-chip.is-on"),
            function (chip) { return chip.dataset.slug; }
        );

        var items = keys.map(function (key) {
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

        setButtons(true, "Adding…");

        fetch(APP_PREFIX + "/api/chat/add/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                items: items,
                list_id: options.listId || null,
                new_list_name: options.newListName || null,
                note: options.note || null,
                tags: tagSlugs,
                session_token: sessionToken || null,
            }),
        }).then(function (response) {
            /* A refused add still answers with JSON (400 "Pick a list
               first", 401 when the session has expired), so the status
               has to be checked before the body is trusted, since reading
               errors off a rejection body finds none, and marking every
               card "added" on the strength of that would claim work
               that never happened */
            return response.json().catch(function () { return {}; }).then(function (body) {
                if (!response.ok) {
                    throw new Error(body.error || "Request failed (" + response.status + ")");
                }
                return body;
            });
        }).then(function (body) {
            markAdded(keys, body.errors || []);
            keys.forEach(function (key) { delete selectedKeys[key]; });
            options.onAdded();

            if (body.errors && body.errors.length) {
                window.alert(
                    body.errors.length + " place(s) could not be added. See the console for details."
                );
                console.warn("chat add errors:", body.errors);
            }

            /* Anything whose note was appended to one already there
               comes back for a read-through. Already saved either way.
               See the note-merge section at the foot of this file. */
            openNoteMerge(body.merged || []);
        }).catch(function (error) {
            setButtons(false, "Add to list");
            window.alert(
                (error && error.message) || "Could not add these places. Try again."
            );
        });
    }

    /* Matches each key back to whether the server reported it as an
       error. Errors don't carry the original key, only the item, so
       this compares on place_id/google_place_id instead, the only
       reliable link back since a brand new place has no id of its own
       until it's actually written */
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

    /* Takes one result out of circulation: its box stops being
       selectable, and the card says why */
    function markCardAdded(checkbox) {
        checkbox.checked = false;
        checkbox.disabled = true;

        var card = checkbox.closest(".chat-result-card");
        if (!card || card.querySelector(".chat-result-badge.is-added")) return;

        var heading = card.querySelector(".chat-result-body h4");

        /* "not saved" stops being true the moment it is saved, so the
           new badge replaces it rather than sitting next to it
           contradicting it */
        var stale = heading.querySelector(".chat-result-badge.is-new");
        if (stale) stale.remove();

        var mark = document.createElement("span");
        mark.className = "chat-result-badge is-added";
        mark.textContent = "added";
        heading.appendChild(mark);
    }

    /* Disables each key's checkbox and, for whichever ones didn't fail,
       marks the card as added */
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
    }


    /* ========================================================================
         Note merge modal
       ======================================================================== */

    /* An add that carried a note onto a place which already had one
       appends rather than overwriting (services/notes.py), and says so
       by naming those places in the response's "merged" list. Two notes
       joined end to end rarely read as one, so this hands the joined
       text straight back.

       Nothing here is a save-or-lose-it prompt: the append is already
       written. Dismissing keeps it exactly as the app joined it, and
       Save replaces it with the version actually read through. That is
       why closing on Esc or the backdrop is safe and needs no confirm. */

    var noteMergeOverlay = document.getElementById("note-merge-overlay");
    var noteMergeList = noteMergeOverlay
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
            /* What was written, to compare against on save, since an
               untouched note is not worth a request */
            input.dataset.original = item.note || "";

            noteMergeList.appendChild(row);
        });

        noteMergeOverlay.hidden = false;

        var first = noteMergeList.querySelector("[data-note-merge-input]");
        if (first) {
            first.focus();
            /* Caret at the end, on the half just appended, rather than
               in front of text already read and settled */
            first.setSelectionRange(first.value.length, first.value.length);
        }
    }

    function closeNoteMerge() {
        if (!noteMergeOverlay) return;
        noteMergeOverlay.hidden = true;
        noteMergeList.textContent = "";
    }

    function saveNoteMerge(button) {
        var inputs = Array.prototype.slice.call(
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
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    place_id: parseInt(input.dataset.placeId, 10),
                    note: input.value,
                }),
            }).then(function (response) {
                if (!response.ok) throw new Error("Could not save that note");
                return response;
            });
        })).then(function () {
            closeNoteMerge();
        }).catch(function (error) {
            /* The joined note is still on the place, so nothing typed
               before this point is at risk, only this edit is */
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
