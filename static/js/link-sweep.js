/* ========================================================================
     About This File
   ======================================================================== */

/* The link sweep dashboard: select all, select none, and marking a row
   verified and hidden */



/* ========================================================================
     Link Sweep
   ======================================================================== */

(function () {
    "use strict";

    var form      = document.querySelector("[data-sweep-form]");
    var csrfToken = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";

    // Checks or unchecks every rewrite box at once
    function setAll(checked) {
        if (!form) {
            return;
        }
        var boxes = form.querySelectorAll('input[name="place_id"]');
        Array.prototype.forEach.call(boxes, function (box) {
            box.checked = checked;
        });
    }

    var selectAll  = document.querySelector("[data-sweep-select-all]");
    var selectNone = document.querySelector("[data-sweep-select-none]");

    if (selectAll) {
        selectAll.addEventListener("click", function () { setAll(true); });
    }
    if (selectNone) {
        selectNone.addEventListener("click", function () { setAll(false); });
    }

    var countEl     = document.querySelector("[data-sweep-count]");
    var unhideForm  = document.querySelector("[data-sweep-unhide]");
    var emptyEl     = document.querySelector("[data-sweep-empty]");

    // Nudges a running count up or down by delta
    function bump(el, delta) {
        if (el) {
            el.textContent = String(parseInt(el.textContent.replace(/,/g, ""), 10) + delta);
        }
    }

    document.addEventListener("change", function (event) {
        var box = event.target;
        if (!box.matches || !box.matches("[data-sweep-qa]") || !box.checked) {
            return;
        }
        box.disabled = true;

        fetch(box.getAttribute("data-qa-url"), { method: "POST", headers: { "X-CSRFToken": csrfToken } })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("save failed");
                }
                var row = box.closest("[data-sweep-row]");
                if (row) {
                    row.parentNode.removeChild(row);
                }
                bump(countEl, -1);

                bump(document.querySelector("[data-sweep-verified]"), 1);
                var verifiedWrap = document.querySelector("[data-sweep-verified-wrap]");
                if (verifiedWrap) {
                    verifiedWrap.hidden = false;
                }
                if (unhideForm) {
                    unhideForm.hidden = false;
                }
                if (!document.querySelector("[data-sweep-row]") && emptyEl) {
                    if (form) {
                        form.hidden = true;
                    }
                    emptyEl.hidden = false;
                }
            })
            .catch(function () {
                box.checked = false;
                box.disabled = false;
                alert("That didn't save. Try again.");
            });
    });
}());