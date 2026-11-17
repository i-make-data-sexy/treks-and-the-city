/* ========================================================================
     About This File
   ======================================================================== */

/* Applies a server-rendered value through the CSSOM instead of a style=
   attribute, so a policy without 'unsafe-inline' in style-src still
   allows it */



/* ========================================================================
     Inline Styles
   ======================================================================== */

(function () {
    "use strict";

    // The star rating's fill
    Array.prototype.forEach.call(document.querySelectorAll("[data-fill]"), function (el) {
        el.style.setProperty("--fill", el.getAttribute("data-fill") + "%");
    });

    // The tagging progress bar's width
    Array.prototype.forEach.call(document.querySelectorAll("[data-percent]"), function (el) {
        el.style.setProperty("width", el.getAttribute("data-percent") + "%");
    });
}());