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
    var emptyNoteEl = document.getElementById("chat-empty-note");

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

        if (emptyNoteEl) {
            emptyNoteEl.hidden = true;
        }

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
            assistant.finish(evt.summary, evt.results || []);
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

        var status = document.createElement("p");
        status.className = "chat-tool-status";
        status.hidden = true;

        var bubble = document.createElement("p");
        bubble.className = "chat-message-text";

        var resultsEl = document.createElement("div");
        resultsEl.className = "chat-results";

        wrap.appendChild(status);
        wrap.appendChild(bubble);
        wrap.appendChild(resultsEl);
        messagesEl.appendChild(wrap);

        var text = "";

        var TOOL_LABELS = {
            search_saved_places: "Searching your saved places",
            search_new_places: "Searching Google for new places",
        };

        return {
            appendText: function (chunk) {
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
            finish: function (summary, results) {
                status.hidden = true;
                bubble.textContent = summary || "";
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

    function renderResults(container, results) {
        results.forEach(function (result) {
            var key = String(nextResultKey++);
            resultsByKey[key] = result;

            var card = document.createElement("label");
            card.className = "chat-result-card";

            var checkbox = document.createElement("input");
            checkbox.type = "checkbox";
            checkbox.dataset.resultKey = key;
            checkbox.addEventListener("change", function () {
                if (checkbox.checked) {
                    selectedKeys[key] = true;
                } else {
                    delete selectedKeys[key];
                }
                updateAddBar();
            });

            var body = document.createElement("div");
            body.className = "chat-result-body";

            var heading = document.createElement("h4");
            heading.textContent = result.name || "Untitled place";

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

        bar.appendChild(count);
        bar.appendChild(select);
        bar.appendChild(newList);
        bar.appendChild(note);
        bar.appendChild(submit);

        return bar;
    }

    function submitAdd(bar, submitButton) {
        var listId = bar.querySelector("#chat-add-list").value;
        var newListName = bar.querySelector("#chat-add-new-list").value.trim();
        var note = bar.querySelector("#chat-add-note").value.trim();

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

    function markAdded(keys, errors) {
        var failedKeys = {};
        // Errors don't carry back the original key, only the item -- match
        // on object identity against resultsByKey, which is the only
        // reliable link back since result rows have no id of their own
        // yet at this point for a brand new place.
        errors.forEach(function (err) {
            keys.forEach(function (key) {
                var result = resultsByKey[key];
                if (result && err.item && (
                    (result.place_id && result.place_id === err.item.place_id) ||
                    (result.google_place_id && result.google_place_id === err.item.google_place_id)
                )) {
                    failedKeys[key] = true;
                }
            });
        });

        keys.forEach(function (key) {
            var checkbox = document.querySelector('input[data-result-key="' + key + '"]');
            if (!checkbox) return;

            checkbox.checked = false;
            checkbox.disabled = true;

            var card = checkbox.closest(".chat-result-card");
            if (card && !failedKeys[key]) {
                var mark = document.createElement("span");
                mark.className = "chat-result-badge is-saved";
                mark.textContent = "added";
                card.querySelector(".chat-result-body h4").appendChild(mark);
            }
        });
    }
})();
