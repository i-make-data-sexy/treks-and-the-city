/* ========================================================================
     About This File
   ======================================================================== */

/* A small popover that turns selected text into a markdown link, wired to
   Ctrl-K. */



/* ========================================================================
     Link Shortcut
   ======================================================================== */

(function () {
    "use strict";

    if (window.matchMedia
            && window.matchMedia("(hover: none), (pointer: coarse)").matches) {
        return;
    }

    var popover = document.createElement("div");
    popover.className = "link-popover";
    popover.hidden = true;
    popover.setAttribute("role", "dialog");
    popover.setAttribute("aria-label", "Add a link");
    popover.innerHTML =
        '<label class="link-popover-field">Text' +
        '<input type="text" class="link-popover-text" autocomplete="off"></label>' +
        '<label class="link-popover-field">Link' +
        '<input type="url" class="link-popover-url" placeholder="https://" autocomplete="off"></label>' +
        '<div class="link-popover-actions">' +
        '<button type="button" class="action primary link-popover-add">Add link</button>' +
        '<button type="button" class="link-button link-popover-cancel">Cancel</button>' +
        "</div>";

    var textInput = popover.querySelector(".link-popover-text");
    var urlInput  = popover.querySelector(".link-popover-url");

    // The box and selection to write the link back into
    var target = null;
    var start  = 0;
    var end    = 0;

    function looksLikeUrl(value) {
        return /^(https?:\/\/|www\.)\S+$/i.test(value.trim());
    }

    function cleanUrl(value) {
        var url = value.trim();
        if (!url) return "";
        if (!/^https?:\/\//i.test(url)) url = "https://" + url;
        return url.replace(/\(/g, "%28").replace(/\)/g, "%29").replace(/\s/g, "%20");
    }

    function open(box) {
        target = box;
        start = box.selectionStart;
        end = box.selectionEnd;
        var selected = box.value.slice(start, end);

        // A selected address is already the link
        if (looksLikeUrl(selected)) {
            textInput.value = "";
            urlInput.value = selected.trim();
        } else {
            textInput.value = selected;
            urlInput.value = "";
        }

        (box.closest("label") || box).insertAdjacentElement("afterend", popover);
        popover.hidden = false;
        (textInput.value ? urlInput : textInput).focus();
    }

    function close() {
        popover.hidden = true;
        if (target) {
            target.focus();
            target.setSelectionRange(start, end);
        }
        target = null;
    }

    function insert() {
        var url = cleanUrl(urlInput.value);
        if (!url) {
            urlInput.focus();
            return;
        }

        // Brackets in the words would break the link syntax
        var words = textInput.value.replace(/[\[\]\n]/g, " ").trim();
        var link  = words ? "[" + words + "](" + url + ")" : url;

        var box = target;
        popover.hidden = true;
        target = null;
        box.focus();
        box.setSelectionRange(start, end);

        if (!document.execCommand || !document.execCommand("insertText", false, link)) {
            box.setRangeText(link, start, end, "end");
            box.dispatchEvent(new Event("input", { bubbles: true }));
        }
    }

    popover.querySelector(".link-popover-add").addEventListener("click", insert);
    popover.querySelector(".link-popover-cancel").addEventListener("click", close);

    // Typing here isn't a note edit until added
    popover.addEventListener("input", function (event) {
        event.stopPropagation();
    });

    popover.addEventListener("keydown", function (event) {
        if (event.key === "Enter") {
            // Enter adds the link, not the form underneath
            event.preventDefault();
            insert();
        } else if (event.key === "Escape") {
            event.preventDefault();
            close();
        }
    });

    // Clicking elsewhere closes it, adding nothing
    document.addEventListener("mousedown", function (event) {
        if (!popover.hidden && !popover.contains(event.target)) {
            popover.hidden = true;
            target = null;
        }
    });

    document.addEventListener("keydown", function (event) {
        var box = event.target.closest
            && event.target.closest("textarea[data-link-shortcut]");
        if (!box) return;
        if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        if (!event.key || event.key.toLowerCase() !== "k") return;

        // Replaces the browser's own Ctrl-K search shortcut
        event.preventDefault();
        open(box);
    });
}());