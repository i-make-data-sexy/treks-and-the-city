/* ========================================================================
     About This File
   ======================================================================== */

/* The basemap and wheel zoom helpers every map shares. They load ahead
   of the maps that call them while the page loads. */



/* ========================================================================
     The basemap
   ======================================================================== */

function addBaseTiles(map) {
    return L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/"
        + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        {
            maxZoom:     16,
            attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, "
                + "FAO, NOAA, USGS, &copy; OpenStreetMap contributors, "
                + "and the GIS User Community"
        }
    ).addTo(map);
}



/* ========================================================================
     Zooming a map without the +/- buttons
   ======================================================================== */

// Zooms on Ctrl/Cmd scroll, hints on a plain scroll
function setupWheelZoom(map) {
    var container = map.getContainer();
    var hint      = null;
    var hideTimer = null;

    function showHint() {
        if (!hint) {
            hint = document.createElement("div");
            hint.className = "map-zoom-hint";
            hint.textContent = "Use Ctrl + scroll to zoom the map";
            hint.setAttribute("aria-hidden", "true");
            container.appendChild(hint);
        }

        hint.classList.add("is-visible");
        window.clearTimeout(hideTimer);
        hideTimer = window.setTimeout(function () {
            hint.classList.remove("is-visible");
        }, 1500);
    }

    function hideHint() {
        if (hint) {
            hint.classList.remove("is-visible");
        }
        window.clearTimeout(hideTimer);
    }

    container.addEventListener("wheel", function (event) {
        if (event.ctrlKey || event.metaKey) {
            event.preventDefault();
            map.scrollWheelZoom.enable();
            hideHint();
            return;
        }

        map.scrollWheelZoom.disable();
        showHint();
    }, { passive: false });
}