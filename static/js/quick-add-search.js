/* ========================================================================
     About This File
   ======================================================================== */

/* Quick Add's search by name. A typed name searches Google instead of
   logging, the matches show as checkboxes, and Look up posts the checked
   places. A pasted Google Maps link still logs straight away. */



/* ========================================================================
     Place Search
   ======================================================================== */

(function () {
    "use strict";

    var form = document.querySelector("[data-place-search-form]");
    if (!form) return;

    var input     = form.querySelector("[data-place-search-input]");
    var results   = form.querySelector("[data-place-search-results]");
    var button    = form.querySelector("[data-place-search-submit]");
    var searchUrl = form.getAttribute("data-search-url");

    var MESSAGES = {
        too_short:    "Type at least two letters of the name.",
        too_long:     "That's a long name. Try just the place's name.",
        no_key:       "Searching by name needs the Google key, which isn't set up here. Paste a Google Maps link instead.",
        rate_limited: "Google is busy. Try again in a minute.",
        error:        "Google's search didn't answer. Try again, or paste a Google Maps link."
    };

    // Newest search wins over a slower earlier one
    var searchSeq = 0;

    function looksLikeLink(value) {
        return /^(https?:\/\/|www\.|maps\.app\.goo\.gl|goo\.gl)/i.test(value);
    }

    function checkedCount() {
        return results.querySelectorAll('input[name="pick"]:checked').length;
    }

    function updateButton() {
        var value = input.value.trim();
        var count = checkedCount();

        if (count) {
            button.textContent = count === 1 ? "Look up" : "Look up " + count + " places";
        } else if (value && !looksLikeLink(value)) {
            button.textContent = "Look up";
        } else {
            button.textContent = "Look up";
        }
    }

    function clearResults() {
        searchSeq += 1;
        results.replaceChildren();
        results.hidden = true;
        updateButton();
    }

    function showMessage(text) {
        var line = document.createElement("p");
        line.className = "place-search-status";
        line.textContent = text;
        results.replaceChildren(line);
        results.hidden = false;
    }

    function addText(parent, tag, className, text) {
        var el = document.createElement(tag);
        el.className = className;
        el.textContent = text;
        parent.appendChild(el);
        return el;
    }

    function factsLine(hit) {
        var facts = [];
        if (hit.type_label) facts.push(hit.type_label);
        if (hit.rating !== null && hit.rating !== undefined) {
            var stars = "★" + Number(hit.rating).toFixed(1);
            if (hit.rating_count) {
                stars += " (" + Number(hit.rating_count).toLocaleString("en-US") + ")";
            }
            facts.push(stars);
        }
        return facts.join(" · ");
    }

    function buildHit(hit) {
        var label = document.createElement("label");
        label.className = "place-search-hit";

        var box = document.createElement("input");
        box.type = "checkbox";
        box.name = "pick";
        box.value = hit.place_id;
        label.appendChild(box);

        var body = document.createElement("span");
        body.className = "place-search-body";
        label.appendChild(body);

        addText(body, "span", "place-search-name", hit.name);

        var facts = factsLine(hit);
        if (facts) addText(body, "span", "place-search-facts", facts);
        if (hit.address) addText(body, "span", "place-search-address", hit.address);

        var badges = document.createElement("span");
        badges.className = "place-search-badges";

        if (hit.in_library) {
            var mine = hit.in_library.url
                ? document.createElement("a")
                : document.createElement("span");
            mine.className = "place-search-badge is-mine";
            mine.textContent = "In your library";
            if (hit.in_library.url) {
                mine.href = hit.in_library.url;
                mine.target = "_blank";
                mine.rel = "noopener";
            }
            badges.appendChild(mine);
        }
        if (hit.waiting) addText(badges, "span", "place-search-badge is-waiting", "Already waiting below");
        if (hit.closed) addText(badges, "span", "place-search-badge is-closed", hit.closed);

        if (badges.childNodes.length) body.appendChild(badges);

        return label;
    }

    function render(query, data) {
        if (!data || data.status !== "ok") {
            showMessage(MESSAGES[(data && data.status) || "error"] || MESSAGES.error);
            return;
        }

        if (!data.candidates.length) {
            showMessage("Google found nothing called “" + query
                + "”. Try adding the neighborhood, e.g. “" + query + " Astoria”.");
            return;
        }

        var count = data.candidates.length;
        var intro = document.createElement("p");
        intro.className = "place-search-status";
        intro.textContent = count === 1
            ? "One match. Check it's the right place, then Look up."
            : count + " matches. Check the one you mean, or several for a chain's locations.";

        var list = document.createElement("div");
        list.className = "place-search-list";
        data.candidates.forEach(function (hit) {
            list.appendChild(buildHit(hit));
        });

        results.replaceChildren(intro, list);
        results.hidden = false;

        // A lone match is almost certainly the one
        if (count === 1) list.querySelector('input[name="pick"]').checked = true;

        updateButton();
    }

    function runSearch(query) {
        if (query.length < 2) {
            showMessage(MESSAGES.too_short);
            return;
        }

        searchSeq += 1;
        var mySeq = searchSeq;
        showMessage("Searching Google for “" + query + "”…");
        button.disabled = true;

        fetch(searchUrl + "?q=" + encodeURIComponent(query), {
            credentials: "same-origin",
            headers:     { "Accept": "application/json" }
        })
            .then(function (response) { return response.json(); })
            .then(function (data)     { if (mySeq === searchSeq) render(query, data); })
            .catch(function ()        { if (mySeq === searchSeq) render(query, null); })
            .then(function ()         { button.disabled = false; });
    }

    // Editing the box starts a fresh search
    input.addEventListener("input", function () {
        if (!results.hidden) clearResults();
        updateButton();
    });

    results.addEventListener("change", updateButton);

    form.addEventListener("submit", function (event) {
        var value = input.value.trim();
        if (looksLikeLink(value) || checkedCount()) return;

        event.preventDefault();
        runSearch(value);
    });
}());