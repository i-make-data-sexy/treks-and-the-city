/* ========================================================================
     Link Shortcut
   ======================================================================== */

/* Ctrl-K / Command-K inside a text box marked data-link-shortcut opens a
   small popover that asks for a web address, then writes the selection
   as [words](address). The linkify filter in app.py turns that into an
   anchor that opens in a new tab wherever the note is shown. The box
   itself still holds plain text, so it saves and searches exactly as it
   did before. Ported from the same feature in Recipe Roundup.

   Desktop only, per Annie's request: a Ctrl/Cmd-K combo needs a physical
   keyboard, which a touch device doesn't have, so the guard below just
   makes that explicit rather than leaning on it by accident.

   The shortcut is delegated on document rather than bound to each box
   found at load time, so a box that appears after the page loads -- the
   chat screen's note-merge editor is cloned from a <template> once a
   merge happens -- is covered with no extra wiring. */

(function () {
    "use strict";

    if (window.matchMedia
            && window.matchMedia("(hover: none), (pointer: coarse)").matches) {
        return;
    }

    // ================================================
    //   The Popover
    // ================================================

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
    var urlInput = popover.querySelector(".link-popover-url");

    // The box and selection the popover will write back into
    var target = null;
    var start = 0;
    var end = 0;

    function looksLikeUrl(value) {
        return /^(https?:\/\/|www\.)\S+$/i.test(value.trim());
    }

    /* Adds https:// when it was left off, and encodes parentheses so a
       Wikipedia-style address can't close the (address) part early */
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

        // A selected address is the link itself, so ask for the words instead
        if (looksLikeUrl(selected)) {
            textInput.value = "";
            urlInput.value = selected.trim();
        } else {
            textInput.value = selected;
            urlInput.value = "";
        }

        /* The popover sits right under its box. A box wrapped in its own
           label gets the popover after the label, since the popover's
           own fields can't sit inside another label. */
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
        // Brackets inside the words would break the [words](address) form
        var words = textInput.value.replace(/[\[\]\n]/g, " ").trim();
        var link = words ? "[" + words + "](" + url + ")" : url;

        var box = target;
        popover.hidden = true;
        target = null;
        box.focus();
        box.setSelectionRange(start, end);

        /* execCommand keeps the change on the box's undo stack, so
           Ctrl-Z takes the link back out. Where it isn't supported,
           setRangeText writes it and an input event still marks the
           form (and any data-autogrow box) as having changed. */
        if (!document.execCommand || !document.execCommand("insertText", false, link)) {
            box.setRangeText(link, start, end, "end");
            box.dispatchEvent(new Event("input", { bubbles: true }));
        }
    }

    popover.querySelector(".link-popover-add").addEventListener("click", insert);
    popover.querySelector(".link-popover-cancel").addEventListener("click", close);

    // Typing in the popover isn't an edit to the note until the link is added
    popover.addEventListener("input", function (event) {
        event.stopPropagation();
    });

    popover.addEventListener("keydown", function (event) {
        if (event.key === "Enter") {
            // Enter adds the link rather than submitting the form underneath
            event.preventDefault();
            insert();
        } else if (event.key === "Escape") {
            event.preventDefault();
            close();
        }
    });

    // Clicking anywhere else closes the popover without adding anything
    document.addEventListener("mousedown", function (event) {
        if (!popover.hidden && !popover.contains(event.target)) {
            popover.hidden = true;
            target = null;
        }
    });

    // ================================================
    //   The Shortcut
    // ================================================

    document.addEventListener("keydown", function (event) {
        var box = event.target.closest
            && event.target.closest("textarea[data-link-shortcut]");
        if (!box) return;
        if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        if (!event.key || event.key.toLowerCase() !== "k") return;
        // Takes the place of the browser's own Ctrl-K, which jumps to its search bar
        event.preventDefault();
        open(box);
    });
}());
