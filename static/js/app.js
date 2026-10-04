/* ========================================================================
     Front end behavior
   ======================================================================== */

/* Registers the service worker, wires the near-me toggle to the device
   geolocation, and drives the search form itself. List and tag filters
   are ordinary query parameters; see "Submitting the filter form
   ourselves" below for why that is a JS-built navigation rather than a
   native GET submit. */

(function () {
    "use strict";

    /* Staging/prod serve this app behind a path prefix (e.g.
       /tools/treks-and-the-city/); locally there is none. Every
       absolute-path fetch() and the service worker registration below
       need this prepended, or they hit the domain root instead of this
       app once deployed. base.html sets the meta tag from
       request.script_root. */
    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    /* ================================================
         Service worker registration
       ================================================ */

    if ("serviceWorker" in navigator) {
        window.addEventListener("load", function () {
            navigator.serviceWorker.register(APP_PREFIX + "/sw.js", { scope: APP_PREFIX + "/" })
                .catch(function (error) {
                    // A failed registration should never break the page
                    console.warn("Service worker registration failed", error);
                });
        });

        /* sw.js updating in the background never rewrites the JS a tab
           is already running. That stays whatever was loaded when the
           tab was last opened, forever, until something reloads it. The
           moment a new worker actually takes over (skipWaiting +
           clients.claim in sw.js make that automatic, no user action
           needed), reload once so an old tab picks up the code that
           shipped instead of silently running stale JS against fresh
           markup. Guarded so the reload fires exactly once per takeover. */
        var reloadedForUpdate = false;
        navigator.serviceWorker.addEventListener("controllerchange", function () {
            if (reloadedForUpdate) {
                return;
            }
            reloadedForUpdate = true;
            window.location.reload();
        });
    }
}());


/* ========================================================================
     Near me
   ======================================================================== */

/* Asks the browser for the device's own coordinates and writes them
   into a hidden `near` field as "lat,lng" (see mapview.parse_near on
   the server), then applies through the same debounced-apply path
   every other filter uses (see "Applying a filter" further down) so it
   composes with whatever else is already ticked instead of navigating
   on its own. Turning the switch off, or pulling the chip from the
   well like any other filter, turns it back off; data-chip-label below
   is what earns it a chip.

   It used to be a pin button beside Go and is now the "Use my
   location" switch in the options menu. It defaults to on: turning it
   off holds for the rest of this visit (see LOCATION_PREF_KEY), so the
   plain address it lands on does not start it straight back up, and
   the next fresh visit starts on again.

   The narrowing and the map's zoom to fit the result both happen
   server-side (see mapview.near_me_matches() and render_map(). This
   file's only job is getting the coordinates and handing them off. The
   one piece that IS client-side is the "You are here" marker, in the
   map-init section further down. There used to be a fixed page of 10
   with Closer/Farther paging through the rest; that paging is gone,
   and so is the fixed-headcount cap that replaced it for a while
   after. Near me now searches an actual radius around the device,
   widening on its own until something's inside it, the same "narrow
   to a box, uncapped" engine Update's viewport already uses (see
   near_me_matches()'s own docstring).

   A plain click handler, not a form "submit" listener: Go and Apply
   don't fire a native submit at all any more (see "Submitting the
   filter form ourselves"), so a submit listener here would never run.

   Near me's map-side twin is Update (see the "Search this area"
   section further down), which anchors the same closest-first sort to
   the map's own current bounds instead of the device's location. The
   two are alternate ways to answer the same question, so turning one
   on drops the other rather than leaving the server to guess which
   point to sort from.

   A cold landing (a bare "/", no filters at all, the exact case
   render_map() itself treats as the default) starts Near me
   automatically rather than waiting for a tap, on every device. See
   the bottom of this file for that. */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");
    var toggle = document.querySelector("[data-near-me-toggle]");

    if (!form || !toggle) {
        return;
    }

    /* The switch's own row, which carries the locating state (dimmed,
       wait cursor) while a request is in flight */
    var toggleRow = toggle.closest(".toggle-switch");

    /* "off" when you turned Use my location off during this visit.
       Absent means the default, on. sessionStorage, not localStorage:
       the switch defaults to on, so turning it off must not outlive the
       visit. A remembered "off" would keep every later visit from
       starting on. */
    var LOCATION_PREF_KEY = "treks:use-location";

    /* Set just before landing on a bare "/" on purpose, from Clear all
       or from unticking the last filter, so that one landing reads as
       "show me everything" rather than as a cold open that starts Use my
       location. It replaces the ?all=1 marker that used to ride in the
       URL for the same job. Read and removed on the
       very next page load, whatever that page is, so a later reload or a
       fresh visit to "/" starts Use my location as usual. The apply
       code in "Submitting the filter form ourselves" writes the same
       key. */
    var CLEARED_KEY = "treks:cleared-filters";

    /**
     * Reads and removes the one-landing "cleared on purpose" flag.
     *
     * Returns:
     *     bool: True when this page load is a deliberate clear
     */
    function takeClearedFlag() {
        try {
            var cleared = window.sessionStorage.getItem(CLEARED_KEY) === "1";

            window.sessionStorage.removeItem(CLEARED_KEY);
            return cleared;
        } catch (_) {
            return false;
        }
    }

    var cleared = takeClearedFlag();

    /* A link or bookmark from before the flag still carries ?all=1.
       Treat it as the deliberate clear it always meant and take it off
       the address bar, so it never gets copied into a new link. */
    var landing = new URL(window.location.href);

    if (landing.searchParams.has("all")) {
        landing.searchParams.delete("all");
        window.history.replaceState(null, "", landing);
        cleared = true;
    }

    /* Every Clear all control (both dropdowns' links and the well's
       button, which app.js builds later) lands on a bare "/" */
    document.addEventListener("click", function (event) {
        if (event.target.closest("[data-clear-all]")) {
            try {
                window.sessionStorage.setItem(CLEARED_KEY, "1");
            } catch (_) {
                /* Without storage, the landing starts Use my location */
            }
        }
    });

    /* The first version kept "off" in localStorage, where it never
       expired. Clearing it lets any browser that picked one up start on
       again. */
    try {
        window.localStorage.removeItem(LOCATION_PREF_KEY);
    } catch (_) {
        /* Nothing to clear when storage is blocked */
    }

    /**
     * Reads whether Use my location was turned off during this visit.
     *
     * Returns:
     *     bool: True when the cold-landing request should be skipped
     */
    function locationTurnedOff() {
        try {
            return window.sessionStorage.getItem(LOCATION_PREF_KEY) === "off";
        } catch (_) {
            /* Storage blocked (private mode, site data cleared) reads
               as the default, which is on */
            return false;
        }
    }

    /**
     * Remembers the switch's position for the rest of this visit.
     *
     * Args:
     *     on (bool): Whether Use my location is now on
     */
    function rememberLocationChoice(on) {
        try {
            if (on) {
                window.sessionStorage.removeItem(LOCATION_PREF_KEY);
            } else {
                window.sessionStorage.setItem(LOCATION_PREF_KEY, "off");
            }
        } catch (_) {
            /* Not remembering is a smaller problem than not working */
        }
    }

    /**
     * Shows or clears the locating state on the switch.
     *
     * Args:
     *     locating (bool): Whether a location request is in flight
     */
    function setLocating(locating) {
        toggle.disabled = locating;

        if (toggleRow) {
            toggleRow.classList.toggle("is-locating", locating);
        }
    }

    /* Set server-side on <main> only for a cold "/" landing (see the
       pending-near-me comment on <main> in map.html. The CSS keyed
       off it is what hides the all-pins map and gallery behind a
       spinner instead of ever painting them, so the automatic Near me
       attempt below can swap straight to the near-me view instead of
       flashing the default one first. Harmless to look up on every
       page this file runs on; the class simply won't be there. */
    var view = document.querySelector("[data-mapview]");

    /**
     * Drops the cold-landing spinner and reveals whatever render_map()
     * already rendered underneath it.
     *
     * Only ever needed when the automatic attempt (see the bottom of
     * this section) comes up empty (geolocation denied, unsupported,
     * or timed out). A successful attempt never calls this: it queues
     * the near-me reload instead (see the success handler below), and
     * that reload replaces this whole document a moment later, so
     * there's nothing left to reveal by then.
     */
    function revealDefaultView() {
        if (view) {
            view.classList.remove("pending-near-me");
        }
    }

    /* How long the cold-landing spinner is allowed to sit there before
       revealDefaultView() runs regardless. A cap on the WAIT, not on
       the search: a pass below may well still be running, and a fix
       that lands after this still navigates to the near-me view. Past
       this point a spinner reads as hung, and the likeliest reason to
       still be waiting is an unanswered permission prompt, where
       nothing is actually wrong, and no geolocation timeout is running
       either, since that clock only starts once the prompt is answered. */
    var SPINNER_LIMIT_MS = 9000;

    /**
     * Returns the hidden `near` field, recreated if the chip well removed it.
     *
     * A chip's generic clear() deletes a non-checkbox input from the
     * DOM outright rather than blanking it (see "Live filter chips"),
     * so a second tap on Near me has to be able to bring the field
     * back rather than assume it's still there.
     */
    function nearField() {
        var input = form.querySelector('input[name="near"]');

        if (!input) {
            input = document.createElement("input");
            input.type = "hidden";
            input.name = "near";
            form.appendChild(input);
        }

        return input;
    }

    /* What we ask the browser for, in the order we ask it.

       The COARSE pass goes first, deliberately. Near me searches
       outward from a 0.75-mile radius, widening until something is
       inside it (see near_me_matches() in services/mapview.py), so a
       fix a few hundred metres off, or a few minutes stale, answers
       "what is near me" exactly as well as a perfect one, and a
       high-accuracy request is precisely what makes a desktop slow and
       failure-prone at this. Chrome prints the failure in the console
       as "CoreLocation framework reported a kCLErrorLocationUnknown
       failure" and hands the page a bare POSITION_UNAVAILABLE; Safari
       on the same Mac instead sits and thinks for a very long time
       before coming back with nothing (both in an ordinary window).
       Asking for the cheapest answer that settles the question is what
       avoids both. The generous maximumAge is part of the same idea: a
       fix the browser is already holding beats any fresh acquisition,
       however it would have been made.

       The precise pass is kept as a SECOND attempt rather than dropped,
       since a device whose coarse provider has nothing to offer can
       still answer through the precise one. It can afford to be patient
       where the old single attempt could not: by the time it runs the
       map is on screen regardless (see SPINNER_LIMIT_MS above), so its
       timeout no longer decides how long anyone stares at a spinner. */
    var FIRST_TRY = {enableHighAccuracy: false, timeout: 10000, maximumAge: 600000};
    var SECOND_TRY = {enableHighAccuracy: true, timeout: 20000, maximumAge: 0};

    /* Apple documents kCLErrorLocationUnknown as a temporary
       cannot-answer-yet rather than an answer, so the second pass waits
       a beat instead of asking again in the same breath. Safari is
       unhappy with back-to-back geolocation calls besides. */
    var RETRY_PAUSE_MS = 400;

    /* How long the third phase (see lingerForLateFix() below) keeps an
       ear open after both direct asks have failed. Long enough for Core
       Location to shake off the transient sulk that produced the
       failures, short enough that a late fix still reads as the page
       finishing what it started rather than yanking someone away from
       a map they have settled into reading. */
    var LINGER_MS = 25000;

    /* GeolocationPositionError.PERMISSION_DENIED, the one failure not
       worth a second pass: the browser is not struggling to answer
       there, it has been told not to */
    var PERMISSION_DENIED = 1;

    /**
     * Turns a fix into the Near me filter, then reloads through it.
     *
     * Shared by both passes, so which one actually came back with the
     * coordinates makes no difference from here on.
     *
     * Args:
     *     position (GeolocationPosition): The browser's answer
     */
    function useLocation(position) {
        var field = nearField();

        field.value = position.coords.latitude.toFixed(6)
            + "," + position.coords.longitude.toFixed(6);
        field.setAttribute("data-chip-label", "near me");
        field.setAttribute("data-chip-kind", "other");

        /* Near me and Update anchor the same closest-page view to two
           different points. Drop Update's viewport field (and its
           view companion, the exact camera; see the "Search this
           area" section further down for where that's written) so the
           two can't both be on at once */
        var viewportField = form.querySelector('input[name="viewport"]');
        if (viewportField) {
            viewportField.parentNode.removeChild(viewportField);
        }
        var viewField = form.querySelector('input[name="view"]');
        if (viewField) {
            viewField.parentNode.removeChild(viewField);
        }

        setLocating(false);
        toggle.checked = true;

        /* Sets .value directly rather than through user input, so
           nothing fires a native change event on its own. This is
           what tells the chip well (see Live filter chips) to redraw
           right away instead of waiting for the reload the line below
           queues up */
        field.dispatchEvent(new Event("change", {bubbles: true}));
        form.dispatchEvent(new CustomEvent("filters:apply", {bubbles: true}));
    }

    /**
     * Gives up on locating, once every pass has come back empty.
     *
     * Args:
     *     silent (bool): Suppresses the alert (see requestNearMe())
     */
    function giveUp(silent) {
        /* Denied, unavailable, or timed out (nothing to sort by), so
           say so rather than leaving the switch on with nothing
           behind it */
        setLocating(false);
        toggle.checked = false;
        revealDefaultView();
        if (!silent) {
            window.alert(
                "Couldn't get your location. Check that this site "
                + "has permission to see it and try again."
            );
        }
    }

    /* The linger phase's watch handle and its shut-off timer, or null
       when no ear is open. Module-level so a fresh attempt (another tap
       on Near me) or turning Near me off can cancel a leftover watch
       instead of racing it. */
    var lingerWatchId = null;
    var lingerTimer = null;

    /**
     * Closes the lingering ear, if one is open.
     *
     * Safe to call at any time. It is a no-op when nothing lingers,
     * which is what lets requestNearMe() and clearNearMe() both call it
     * unconditionally.
     */
    function stopLingering() {
        if (lingerTimer !== null) {
            window.clearTimeout(lingerTimer);
            lingerTimer = null;
        }
        if (lingerWatchId !== null && navigator.geolocation) {
            navigator.geolocation.clearWatch(lingerWatchId);
            lingerWatchId = null;
        }
    }

    /**
     * Keeps listening for a fix after both direct asks have failed.
     *
     * The failure both asks actually get on a Mac is Core Location's
     * kCLErrorLocationUnknown, which Apple documents as "cannot answer
     * RIGHT NOW, keep waiting", and Chrome proves the point by
     * refusing both passes in under half a second on a machine that
     * had answered fine minutes earlier (with
     * permission granted throughout). getCurrentPosition() hangs up
     * after each refusal; watchPosition() is the API shape that
     * matches Apple's advice, since the request stays open and Core
     * Location keeps trying behind it. So once the direct asks are
     * spent, this leaves a watch running for up to LINGER_MS: the map
     * is already showing by now (giveUp() ran first), and if a fix
     * turns up the page still finishes what the cold landing started
     * and reloads into the near-me view.
     *
     * Never called after a denial, since that is an answer, not a sulk,
     * and listening harder cannot change it. A denial arriving
     * mid-watch shuts the ear for the same reason; the other error
     * codes just mean "nothing yet" and leave it open.
     */
    function lingerForLateFix() {
        // A watch that cannot be shut off again is worse than none
        if (!navigator.geolocation.watchPosition
                || !navigator.geolocation.clearWatch) {
            return;
        }

        stopLingering();

        /* watchPosition's own timeout option restarts per attempt, so
           the overall cap has to be a plain timer of our own */
        lingerTimer = window.setTimeout(stopLingering, LINGER_MS);

        lingerWatchId = navigator.geolocation.watchPosition(
            function (position) {
                stopLingering();
                useLocation(position);
            },
            function (error) {
                /* Any other code just means "nothing yet" and leaves
                   the ear open (see the docstring above) */
                if (error && error.code === PERMISSION_DENIED) {
                    stopLingering();
                }
            },
            {enableHighAccuracy: false, maximumAge: 600000, timeout: LINGER_MS}
        );
    }

    /**
     * Prompts for the device's location and turns Near me on.
     *
     * Shared by the click handler below and the automatic default
     * further down this file, so both go through the exact same
     * success/failure handling, the retry included.
     *
     * Args:
     *     silent (bool): Suppresses the failure alert. The automatic
     *         trigger is a background attempt nobody explicitly asked
     *         for on this particular visit, so it should fail quietly
     *         into the ordinary default view rather than interrupt
     *         with a popup; a manual tap earns the alert, since the
     *         person tapping is waiting on an answer.
     */
    function requestNearMe(silent) {
        if (!navigator.geolocation) {
            revealDefaultView();
            if (!silent) {
                window.alert("This browser can't share your location.");
            }
            return;
        }

        /* A fresh attempt owns the field, since a leftover ear from an
           earlier failed one would race it (see lingerForLateFix()) */
        stopLingering();

        setLocating(true);

        navigator.geolocation.getCurrentPosition(
            useLocation,
            function (error) {
                if (error && error.code === PERMISSION_DENIED) {
                    giveUp(silent);
                    return;
                }

                /* The second pass described above FIRST_TRY. The switch
                   stays disabled and locating across both, since to the
                   person watching this is still the one search they
                   asked for rather than a new one. */
                window.setTimeout(function () {
                    navigator.geolocation.getCurrentPosition(
                        useLocation,
                        function (laterError) {
                            giveUp(silent);

                            /* giveUp() first, linger second: the map is
                               shown and the switch freed either way, and
                               the ear only stays open for the failures
                               Apple calls temporary, never for a denial */
                            if (!laterError
                                    || laterError.code !== PERMISSION_DENIED) {
                                lingerForLateFix();
                            }
                        },
                        SECOND_TRY
                    );
                }, RETRY_PAUSE_MS);
            },
            FIRST_TRY
        );
    }

    /**
     * Turns Near me back off, which is the switch going off.
     *
     * Same effect as pulling the chip from the well (see Live filter
     * chips further down): drop the field, drop the class, reload
     * through the normal debounced-apply path. Reachable from the
     * switch itself too, rather than only from the chip.
     */
    function clearNearMe() {
        /* Turning Near me off is also a "stop looking". A late fix
           arriving after this would turn it right back on */
        stopLingering();

        var field = form.querySelector('input[name="near"]');

        if (field) {
            field.parentNode.removeChild(field);
        }

        toggle.checked = false;
        form.dispatchEvent(new CustomEvent("filters:apply", {bubbles: true}));
    }

    toggle.addEventListener("change", function () {
        rememberLocationChoice(toggle.checked);

        if (!toggle.checked) {
            clearNearMe();
            return;
        }

        requestNearMe(false);
    });

    /* The default described in this section's header comment, on every
       device, not just a narrow one. window.location.search is the
       client-side read of the exact condition render_map() itself
       checks server-side ("if not request.args") for its own cold-open
       defaults, so this only ever fires alongside that, never on top of
       an existing search or filter.

       Fires on every bare "/" landing, not just the first one per
       browser session. A once-per-session sessionStorage guard used
       to live here, but it meant the FIRST load in a tab was the only
       one that ever asked; every reload after that (or a second visit
       in the same tab) silently did nothing, which read as "it just
       doesn't default any more" on desktop. That guard was solving a
       problem the browser already solves better: once you answer the
       permission prompt (Allow or Block), the browser remembers that
       choice itself and won't ask again on its own. Calling this every
       time only re-prompts for someone who hasn't answered yet, which
       is the one case where asking again is correct, not a nuisance. */
    if (!window.location.search) {
        /* Turned off on this device, so no request, and nothing to wait
           for behind the spinner either */
        if (locationTurnedOff() || cleared) {
            revealDefaultView();
            return;
        }

        window.setTimeout(revealDefaultView, SPINNER_LIMIT_MS);
        requestNearMe(true);
    }
}());


/* ========================================================================
     Facet badges
   ======================================================================== */

/* Each card's badge row shows one facet at a time (List, Tag, or
   Source), picked by the small toggle above it. The chips themselves
   are filters: on a filter surface (search, map) a tap toggles that
   value in the current URL's query string, composing with whatever is
   already selected. Everywhere else the chip is a plain link straight
   to a search filtered by it, so no handler is needed there. */

(function () {
    "use strict";

    /* The 3-way toggle. Delegated so cards added or re-rendered later
       are covered with no per-card wiring. */
    document.addEventListener("click", function (event) {
        var button = event.target.closest("[data-facet-btn]");

        if (!button) {
            return;
        }

        var card = button.closest(".card");
        var badges = card && card.querySelector("[data-badges]");

        if (!badges) {
            return;
        }

        badges.setAttribute("data-facet", button.getAttribute("data-facet-btn"));

        Array.prototype.forEach.call(
            card.querySelectorAll("[data-facet-btn]"),
            function (el) {
                var active = el === button;
                el.classList.toggle("is-active", active);
                el.setAttribute("aria-pressed", active ? "true" : "false");
            }
        );
    });

    /* Inline edit pencils (the tagging screen). Each pencil names the
       class of the editor it opens, looked up inside its own card so
       the shared editor partials never need page-unique ids. The
       editors are <details> elements with their summaries hidden, so
       toggling .open is all it takes. */
    document.addEventListener("click", function (event) {
        var button = event.target.closest("[data-edit-toggle]");

        if (!button) {
            return;
        }

        var card = button.closest(".card");
        var editor = card && card.querySelector(
            "." + button.getAttribute("data-edit-toggle"));

        if (!editor) {
            return;
        }

        editor.open = !editor.open;
        button.setAttribute("aria-expanded", editor.open ? "true" : "false");
        button.classList.toggle("is-editing", editor.open);

        if (editor.open) {
            var field = editor.querySelector("input, textarea, select");
            if (field) {
                field.focus();
            }
        }
    });

    /* Chip taps on filter surfaces toggle that value in the current
       URL, so several chips can be active at once and tapping an
       active one turns it back off. The chip's own href (a fresh
       search filtered by just that chip) stays as the fallback for
       open-in-new-tab and for surfaces without data-chip-mode. */
    document.addEventListener("click", function (event) {
        var chip = event.target.closest("[data-chip]");

        if (!chip || !chip.closest('[data-chip-mode="filter"]')) {
            return;
        }

        // Leave modified clicks alone so open-in-new-tab still works
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
            return;
        }

        event.preventDefault();

        var key = chip.getAttribute("data-chip");
        var value = chip.getAttribute("data-chip-value");
        var params = new URLSearchParams(window.location.search);

        var values = params.getAll(key);
        params.delete(key);

        var at = values.indexOf(value);
        if (at === -1) {
            values.push(value);
        } else {
            values.splice(at, 1);
        }

        values.forEach(function (v) { params.append(key, v); });

        var qs = params.toString();
        window.location.href = window.location.pathname + (qs ? "?" + qs : "");
    });
}());


/* ========================================================================
     Price tier slider
   ======================================================================== */

/* A dual-handle range slider for Google's own $ tier (1 through 4). It
   lives inside the filter dropdown's Preferences tab, so it never
   submits the form itself. Dragging or arrow keys write the chosen
   bounds into the hidden price fields, and the panel's Apply button is
   the one submit, same as every other control in the panel.

   There is exactly one price range, but two widgets showing it. Cost
   now renders inside both Include's and Exclude's own Preferences pane
   (see map.html), both reading and writing the same shared hidden
   min/max inputs. Each widget is wired independently by setupSlider()
   below, and every widget re-renders itself on the shared price:change /
   price:reset events, whichever widget actually caused them, so dragging
   one moves the other's handles too rather than leaving it stale. */

(function () {
    "use strict";

    var sliders = document.querySelectorAll("[data-price-slider]");
    if (!sliders.length) {
        return;
    }

    var form = document.querySelector("[data-search-form]");
    var minInput = form.querySelector("[data-price-min-input]");
    var maxInput = form.querySelector("[data-price-max-input]");

    var STEPS = 4; // $, $$, $$$, $$$$

    /**
     * Wires one slider widget to the shared hidden min/max inputs.
     *
     * Args:
     *     slider (Element): One [data-price-slider]
     */
    function setupSlider(slider) {
        var track = slider.querySelector(".price-slider-track");
        var range = slider.querySelector("[data-price-range]");
        var minHandle = slider.querySelector('[data-handle="min"]');
        var maxHandle = slider.querySelector('[data-handle="max"]');

        var minValue = parseInt(slider.getAttribute("data-start-min"), 10) || 1;
        var maxValue = parseInt(slider.getAttribute("data-start-max"), 10) || STEPS;
        var activeHandle = null;

        /**
         * Converts a step value (1-4) into a left-offset percentage
         */
        function percentFor(value) {
            return ((value - 1) / (STEPS - 1)) * 100;
        }

        /**
         * Positions both handles and the highlighted range between them
         * to match the current minValue/maxValue
         */
        function render() {
            var minPercent = percentFor(minValue);
            var maxPercent = percentFor(maxValue);

            minHandle.style.left = minPercent + "%";
            maxHandle.style.left = maxPercent + "%";
            range.style.left = minPercent + "%";
            range.style.width = (maxPercent - minPercent) + "%";

            minHandle.setAttribute("aria-valuenow", minValue);
            maxHandle.setAttribute("aria-valuenow", maxValue);
        }

        /**
         * Reads a pointer's x position and snaps it to the nearest of
         * the four price steps
         */
        function stepFromPointer(clientX) {
            var rect = track.getBoundingClientRect();
            var ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
            return Math.round(ratio * (STEPS - 1)) + 1;
        }

        /**
         * Writes the current values into the shared hidden fields. The
         * panel's Apply button does the actual submitting, so moving the
         * slider and then closing the panel without applying costs
         * nothing.
         */
        function commit() {
            minInput.value = minValue;
            maxInput.value = maxValue;

            /* The chip row is built from these bounds, and a hidden
               input fires no change event of its own, so say so
               explicitly. Every widget, this one included, listens for
               it below and re-renders from these same fields. */
            form.dispatchEvent(new CustomEvent("price:change", {bubbles: true}));
        }

        /* Whichever widget the shared bounds actually changed through,
           every widget re-reads them here and redraws, so both stay in
           agreement regardless of which one you dragged */
        form.addEventListener("price:change", function () {
            var fromMin = parseInt(minInput.value, 10);
            var fromMax = parseInt(maxInput.value, 10);

            minValue = fromMin >= 1 && fromMin <= STEPS ? fromMin : 1;
            maxValue = fromMax >= 1 && fromMax <= STEPS ? fromMax : STEPS;
            render();
        });

        /* Removing the price chip clears the bounds; the handles have to
           come back to the full range or the panel and the chips disagree */
        form.addEventListener("price:reset", function () {
            minValue = 1;
            maxValue = STEPS;
            render();
        });

        function bindHandle(handle, isMin) {
            handle.addEventListener("pointerdown", function (event) {
                activeHandle = isMin ? "min" : "max";

                try {
                    handle.setPointerCapture(event.pointerId);
                } catch (_) {
                    /* Some older mobile browsers throw here; the drag
                       still works without capture, it just tolerates the
                       pointer leaving the handle a little less gracefully */
                }

                event.preventDefault();
            });

            handle.addEventListener("keydown", function (event) {
                var delta = 0;

                if (event.key === "ArrowLeft" || event.key === "ArrowDown") {
                    delta = -1;
                } else if (event.key === "ArrowRight" || event.key === "ArrowUp") {
                    delta = 1;
                } else {
                    return;
                }

                event.preventDefault();

                var next = Math.max(1, Math.min(STEPS, (isMin ? minValue : maxValue) + delta));

                if (isMin) {
                    minValue = Math.min(next, maxValue);
                } else {
                    maxValue = Math.max(next, minValue);
                }

                render();
                commit();
            });
        }

        bindHandle(minHandle, true);
        bindHandle(maxHandle, false);

        slider.addEventListener("pointermove", function (event) {
            if (!activeHandle) {
                return;
            }

            var value = stepFromPointer(event.clientX);

            if (activeHandle === "min") {
                minValue = Math.min(value, maxValue);
            } else {
                maxValue = Math.max(value, minValue);
            }

            render();
        });

        function releaseHandle() {
            if (!activeHandle) {
                return;
            }

            activeHandle = null;
            commit();
        }

        slider.addEventListener("pointerup", releaseHandle);
        slider.addEventListener("pointercancel", releaseHandle);

        render();
    }

    Array.prototype.forEach.call(sliders, setupSlider);
}());


/* ========================================================================
     Duplicate controls stay in sync
   ======================================================================== */

/* Cost's "Include free" toggle renders once inside each of Include's and
   Exclude's own Preferences pane (see map.html. Two <input>s sharing
   one name and value so only one is ever submitted, whichever you
   ticked. Nothing else keeps two same-named checkboxes visually in
   agreement on its own (the price slider handles this itself, above),
   so this does: ticking one copies its checked state onto every other
   checkbox sharing its exact name AND value.

   Matching on name alone would be wrong, since every tag checkbox shares
   name="tag" too, just with a different value per tag, and syncing by
   name alone would tick every tag at once the moment you ticked one. */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");
    if (!form) {
        return;
    }

    form.addEventListener("change", function (event) {
        var target = event.target;

        if (target.type !== "checkbox" || !target.name) {
            return;
        }

        var siblings = form.querySelectorAll(
            'input[type="checkbox"][name="' + target.name + '"][value="' + target.value + '"]'
        );

        if (siblings.length < 2) {
            return;
        }

        Array.prototype.forEach.call(siblings, function (input) {
            if (input !== target) {
                input.checked = target.checked;
            }
        });
    });
}());


/* ========================================================================
     Disable tooltips
   ======================================================================== */

/* A personal preference, not a filter, like "Only show active
   options", the checkbox carries no name and never rides in the URL.
   Two copies exist (Include's Preferences pane and Exclude's, next to
   each side's own Location heading), both driving and reading the same
   tooltips-disabled class on <html> and the same localStorage key, so
   ticking either one ticks both and the choice survives a reload.

   The tooltip engine checks that class at the top of show() (see the
   Tooltips section above) rather than this section adding or removing
   listeners, so flipping the switch takes effect on the very next hover
   with nothing else to coordinate. */

(function () {
    "use strict";

    var STORAGE_KEY = "tatc-tooltips-disabled";
    var toggles = document.querySelectorAll("[data-disable-tooltips] input");

    if (!toggles.length) {
        return;
    }

    function apply(disabled) {
        document.documentElement.classList.toggle("tooltips-disabled", disabled);
        Array.prototype.forEach.call(toggles, function (input) {
            input.checked = disabled;
        });
    }

    var stored = null;
    try {
        stored = window.localStorage.getItem(STORAGE_KEY);
    } catch (_) {
        /* Private browsing, or a browser blocking storage entirely. The
           toggle still works for the rest of this visit, it just starts
           back at off next time instead of remembering */
    }

    apply(stored === "1");

    Array.prototype.forEach.call(toggles, function (input) {
        input.addEventListener("change", function () {
            apply(input.checked);

            try {
                window.localStorage.setItem(STORAGE_KEY, input.checked ? "1" : "0");
            } catch (_) {
                /* Same fallback as above. The preference just won't stick
                   past this visit */
            }
        });
    });
}());


/* ========================================================================
     Clamped long-form text
   ======================================================================== */

/* Whether a block clamps AT ALL is decided server-side by text length
   (_google_details.html): short text renders as a plain paragraph with
   no wrapper and no button, so a phantom Show more is impossible by
   construction, since no runtime measurement is involved anymore. The only
   job left here is flipping an earned toggle open and closed. */

(function () {
    "use strict";

    var blocks = document.querySelectorAll("[data-clamp]");

    Array.prototype.forEach.call(blocks, function (block) {
        var toggle = block.querySelector("[data-clamp-toggle]");

        if (!toggle) {
            return;
        }

        toggle.addEventListener("click", function () {
            var open = block.classList.toggle("is-open");
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
            toggle.querySelector("[data-clamp-more]").hidden = open;
            toggle.querySelector("[data-clamp-less]").hidden = !open;
        });
    });
}());


/* ========================================================================
     Filter panel tabs
   ======================================================================== */

/* All, Lists, Tags, and Preferences inside each filter dropdown. All is
   the default and shows every pane at once, sectioned off by the dotted
   rule between them (.dropdown-section-title, styled in app.css). A tab
   only narrows down from there, so picking one is never required before
   you can see or search anything. Pure show/hide either way. Every
   pane's inputs stay in the form whether visible or not, so switching
   tabs never loses a choice made on another tab. The type-to-filter box
   scans every row in the panel regardless of which panes are showing
   (see its own section below), so it already searches across whatever
   the current tab reveals. It stays visible on the Preferences tab too.
   Location's rows are searchable, Cost and Experience aren't, but
   hiding the box there would also strand a search typed on another tab
   with no way to see or clear it without switching away first.

   Scoped per panel: Include and Exclude both have a full set of tabs
   now, and a document-wide query drove them as if they were one. */

(function () {
    "use strict";

    Array.prototype.forEach.call(
        document.querySelectorAll(".dropdown-panel"),
        function (panel) {
            var tabs = panel.querySelectorAll("[data-filter-tab]");

            if (!tabs.length) {
                return;
            }

            var panes = panel.querySelectorAll("[data-filter-pane]");
            var titles = panel.querySelectorAll("[data-section-title]");

            Array.prototype.forEach.call(tabs, function (tab) {
                tab.addEventListener("click", function () {
                    var name = tab.getAttribute("data-filter-tab");
                    var showAll = name === "all";

                    Array.prototype.forEach.call(tabs, function (other) {
                        other.classList.toggle("is-active", other === tab);
                    });

                    Array.prototype.forEach.call(panes, function (pane) {
                        pane.hidden = !showAll
                            && pane.getAttribute("data-filter-pane") !== name;
                    });

                    /* The per-pane heading only earns its keep when more
                       than one section is on screen at once. On a single
                       picked tab it would just repeat what the tab itself
                       already says */
                    Array.prototype.forEach.call(titles, function (title) {
                        title.hidden = !showAll;
                    });

                    /* The search box itself stays put on every tab,
                       Preferences included (see the comment above) */
                });
            });
        }
    );
}());


/* ========================================================================
     Sorting the options inside a filter panel
   ======================================================================== */

/* Two toggles at the foot of each panel: what to sort on (the count of
   places, or the name) and which way. Count descending is the default,
   since the filter worth reaching for is almost always a big one.

   Purely a display preference, so the rows are reordered in place rather
   than round-tripped to the server. Tags arrive grouped, and a group
   heading marks where one sortable block ends and the next begins, so a
   sort reorders within each group instead of scattering it. */

(function () {
    "use strict";

    Array.prototype.forEach.call(
        document.querySelectorAll(".dropdown-panel"),
        function (panel) {
            var controls = panel.querySelector("[data-sort-key]");

            if (!controls) {
                return;
            }

            var key = "count";
            var dir = "desc";

            /**
             * Splits a pane into the runs of rows between its group
             * headings, so each run can be sorted on its own.
             *
             * Args:
             *     pane (Element): One [data-filter-pane]
             *
             * Returns:
             *     Array: Arrays of .dropdown-row elements
             */
            function blocks(pane) {
                var runs = [];
                var run = [];

                Array.prototype.forEach.call(pane.children, function (node) {
                    if (node.hasAttribute("data-group")) {
                        if (run.length) {
                            runs.push(run);
                        }
                        run = [];
                        return;
                    }
                    if (node.classList.contains("dropdown-row")) {
                        run.push(node);
                    }
                });

                if (run.length) {
                    runs.push(run);
                }

                return runs;
            }

            /**
             * Reorders every pane in this panel to the current setting,
             * plus the Lists and Tags groups of the panel's Active area
             * (see "Active filters" below), so a ticked row keeps to the
             * same order up there as it would have in its pane.
             * Preferences' Active group stays in markup order: its rows
             * sit beside toggles and the Cost block, which don't sort.
             */
            function apply() {
                Array.prototype.forEach.call(
                    panel.querySelectorAll(
                        "[data-filter-pane], "
                        + '[data-active-group="lists"], [data-active-group="tags"]'
                    ),
                    function (pane) {
                        blocks(pane).forEach(function (rows) {
                            var anchor = rows[rows.length - 1].nextSibling;

                            rows.slice().sort(function (a, b) {
                                var result;

                                if (key === "abc") {
                                    result = (a.getAttribute("data-label") || "")
                                        .localeCompare(
                                            b.getAttribute("data-label") || "",
                                            undefined,
                                            {sensitivity: "base"}
                                        );
                                } else {
                                    result =
                                        parseInt(a.getAttribute("data-count"), 10)
                                        - parseInt(b.getAttribute("data-count"), 10);
                                }

                                return dir === "desc" ? -result : result;
                            }).forEach(function (row) {
                                pane.insertBefore(row, anchor);
                            });
                        });
                    }
                );
            }

            var onlyActive = panel.querySelector("[data-only-active] input");

            /**
             * Hides every unticked row when "Only show active options"
             * is on. Uses the same .is-hidden class the type-to-filter
             * box uses, so the two compose rather than fighting: a row
             * hidden by either stays hidden.
             */
            function applyOnlyActive() {
                var on = onlyActive && onlyActive.checked;

                Array.prototype.forEach.call(
                    panel.querySelectorAll(".dropdown-row"),
                    function (row) {
                        var box = row.querySelector("input");
                        row.classList.toggle(
                            "is-inactive", Boolean(on) && box && !box.checked
                        );
                    }
                );

                /* A group heading with nothing left under it is a label
                   for an empty space */
                Array.prototype.forEach.call(
                    panel.querySelectorAll("[data-group]"),
                    function (heading) {
                        var node = heading.nextElementSibling;
                        var any = false;

                        while (node && !node.hasAttribute("data-group")) {
                            if (node.classList.contains("dropdown-row")
                                    && !node.classList.contains("is-inactive")) {
                                any = true;
                                break;
                            }
                            node = node.nextElementSibling;
                        }

                        heading.classList.toggle("is-inactive", Boolean(on) && !any);
                    }
                );
            }

            if (onlyActive) {
                onlyActive.addEventListener("change", applyOnlyActive);

                /* Unticking a row while the toggle is on should drop it
                   out of the list, not leave it sitting there unticked */
                panel.addEventListener("change", function (event) {
                    if (event.target.type === "checkbox") {
                        applyOnlyActive();
                    }
                });
            }

            panel.addEventListener("click", function (event) {
                var button = event.target.closest("[data-sort-key], [data-sort-dir]");

                if (!button || !panel.contains(button)) {
                    return;
                }

                var group = button.parentNode;

                Array.prototype.forEach.call(
                    group.querySelectorAll(".sort-btn"),
                    function (other) {
                        other.classList.toggle("is-active", other === button);
                    }
                );

                if (button.hasAttribute("data-sort-key")) {
                    key = button.getAttribute("data-sort-key");
                } else {
                    dir = button.getAttribute("data-sort-dir");
                }

                apply();
            });

            /* Raised by "Active filters" below whenever it moves a row
               into or out of the Active area, so the row lands in sort
               order rather than wherever it was dropped */
            panel.addEventListener("filters:resort", apply);

            apply();
        }
    );
}());


/* ========================================================================
     Active filters
   ======================================================================== */

/* Two ways of seeing what is on inside each filter panel, since a long
   panel made it easy to lose track of what was ticked.

   1. A count pill on every tab: Lists, Tags, and Preferences each count
      the filters on in that tab, and All counts them all. Tallied from
      what is ticked right now, like the summary's own count, so it moves
      the moment you tick rather than waiting for the reload.
   2. An Active area at the top of the panel's scroll list. A ticked row
      floats up into it, out of its pane, and drops back to exactly where
      it came from when unticked. A comment node left at each row's
      starting spot marks the way home, and since a comment is not an
      element, the sort, search, and "Only show active options" code,
      which all walk elements, never notice it is there.

   The Active area holds one group per pane, so a single picked tab shows
   only its own active filters and the All tab shows every one, Lists
   first. Preferences moves whole controls rather than rows: a Location
   row, an Experience switch, or the Cost block (heading, slider, and
   Include free together), which counts as on once a price bound or
   Include free is set.

   Near me is the one exception to "a ticked row floats up". Its real
   switch lives in the options menu, not in either panel, so each
   panel's Active area gets a stand-in "Near me" checkbox row, at the
   very top, while it is on. It shows on the tabs Preferences does. The
   stand-in has no name, so it never submits or applies on its own;
   unticking it flips the real switch, which does the work.

   Moving a control out of the DOM and back in drops keyboard focus, so
   whatever had focus gets it back afterward, without scrolling the list
   up to where it landed. A Cost block never moves mid-drag either. It
   waits for the pointer to come up, since yanking the slider out from
   under a finger ends the drag. */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");

    if (!form) {
        return;
    }

    var minInput = form.querySelector("[data-price-min-input]");
    var maxInput = form.querySelector("[data-price-max-input]");
    var nearToggle = document.querySelector("[data-near-me-toggle]");
    var PANES = ["lists", "tags", "other"];
    var dragging = false;

    /**
     * Says whether a price bound is set, by the same test the chip row
     * uses, so the count and the chip never disagree
     *
     * Returns:
     *     bool: True when either bound has a value
     */
    function priceIsSet() {
        if (!minInput || !maxInput) {
            return false;
        }

        return Boolean(
            parseInt(minInput.value, 10) || parseInt(maxInput.value, 10)
        );
    }

    /**
     * Says whether Near me is on, read from its real switch in the
     * options menu
     *
     * Returns:
     *     bool: True when the switch is on
     */
    function nearIsOn() {
        return Boolean(nearToggle && nearToggle.checked);
    }

    /**
     * Builds one panel's "Near me" stand-in, a checkbox row like every
     * other active filter
     *
     * No name on the checkbox, so neither the apply code nor the URL
     * ever sees it. Flipping it hands the change to the real switch,
     * whose own change handler turns Near me off (or back on).
     *
     * Returns:
     *     Element|null: The switch's label, or null when the page has
     *     no Near me switch
     */
    function buildNearMirror() {
        if (!nearToggle) {
            return null;
        }

        var row = document.createElement("label");
        var source = nearToggle.closest(".toggle-switch");

        row.className = "dropdown-row";
        row.setAttribute("data-label", "Near me");
        row.setAttribute("data-near-me-mirror", "");

        if (source && source.hasAttribute("data-tip")) {
            row.setAttribute("data-tip", source.getAttribute("data-tip"));
        }

        row.innerHTML = '<input type="checkbox" checked><span>Near me</span>';

        row.querySelector("input").addEventListener("change", function (event) {
            nearToggle.checked = event.target.checked;
            nearToggle.dispatchEvent(new Event("change", {bubbles: true}));
        });

        return row;
    }

    /**
     * Wires one filter panel's Active area and tab counts.
     *
     * Args:
     *     panel (Element): One .dropdown-panel holding an Active area
     *
     * Returns:
     *     Function: Re-runs the layout, passing true to flash anything
     *     that moves
     */
    function setupPanel(panel) {
        var area = panel.querySelector("[data-active-area]");
        var units = [];
        var nearMirror = buildNearMirror();

        /* Every movable control, in markup order, each with a marker
           left where it started */
        Array.prototype.forEach.call(
            panel.querySelectorAll("[data-filter-pane]"),
            function (pane) {
                var from = pane.getAttribute("data-filter-pane");

                Array.prototype.forEach.call(
                    pane.querySelectorAll(
                        ".dropdown-row, .filter-toggle-row, [data-cost-unit]"
                    ),
                    function (el) {
                        var home = document.createComment(" active-filter home ");

                        el.parentNode.insertBefore(home, el);
                        el.setAttribute("data-active-from", from);
                        units.push({el: el, home: home, from: from});
                    }
                );
            }
        );

        /**
         * Says whether one control is a filter that is on right now
         *
         * Args:
         *     unit (Object): One {el, home, from} entry
         *
         * Returns:
         *     bool: True when it belongs in the Active area
         */
        function isOn(unit) {
            if (unit.el.hasAttribute("data-cost-unit")) {
                var free = unit.el.querySelector('input[name="include_free"]');

                return priceIsSet() || Boolean(free && free.checked);
            }

            var box = unit.el.querySelector('input[type="checkbox"][name]');

            return Boolean(box && box.checked);
        }

        /**
         * Hides a group heading, or a whole Lists or Tags pane, that has
         * had every control under it float up into the Active area
         */
        function markEmptied() {
            Array.prototype.forEach.call(
                panel.querySelectorAll("[data-filter-pane]"),
                function (pane) {
                    Array.prototype.forEach.call(pane.children, function (heading) {
                        if (!heading.matches("p.dropdown-group")) {
                            return;
                        }

                        var node = heading.nextElementSibling;
                        var any = false;

                        while (node && !node.matches(
                            "p.dropdown-group, .dropdown-group-row"
                        )) {
                            if (node.matches(
                                ".dropdown-row, .filter-toggle-row, [data-cost-unit]"
                            )) {
                                any = true;
                                break;
                            }
                            node = node.nextElementSibling;
                        }

                        heading.classList.toggle("is-emptied", !any);
                    });

                    /* Preferences always keeps its Location row (it
                       carries the Disable tooltips switch), so only
                       Lists and Tags can empty out completely */
                    var name = pane.getAttribute("data-filter-pane");
                    var started = units.some(function (unit) {
                        return unit.from === name;
                    });

                    pane.classList.toggle(
                        "is-emptied",
                        name !== "other" && started
                            && !pane.querySelector(".dropdown-row")
                    );
                }
            );
        }

        /**
         * Shows the Active groups the current tab covers and hides the
         * whole area when none of them has anything in it
         */
        function showForTab() {
            var tab = panel.querySelector(".filter-tab.is-active");
            var name = tab ? tab.getAttribute("data-filter-tab") : "all";
            var any = false;

            Array.prototype.forEach.call(
                area.querySelectorAll("[data-active-group]"),
                function (group) {
                    /* The Near me group answers to Preferences' tab */
                    var owner = group.getAttribute("data-active-tab")
                        || group.getAttribute("data-active-group");
                    var show = (name === "all" || name === owner)
                        && group.children.length > 0;

                    group.hidden = !show;
                    any = any || show;
                }
            );

            area.hidden = !any;
        }

        /**
         * Fills in the count pill on each tab
         */
        function count() {
            var tally = {lists: 0, tags: 0, other: 0};

            Array.prototype.forEach.call(
                panel.querySelectorAll(
                    'input[type="checkbox"][name][data-chip-label]'
                ),
                function (box) {
                    var holder = box.closest("[data-active-from]");
                    var from = holder && holder.getAttribute("data-active-from");

                    if (box.checked && tally.hasOwnProperty(from)) {
                        tally[from] += 1;
                    }
                }
            );

            /* The price range is one filter however it is set, and it
               lives in Preferences on whichever panel shows a slider */
            if (priceIsSet() && panel.querySelector("[data-cost-unit]")) {
                tally.other += 1;
            }

            /* Near me is one more Preferences filter, shown by its
               stand-in in the Active area */
            if (nearIsOn()) {
                tally.other += 1;
            }

            var total = tally.lists + tally.tags + tally.other;

            Array.prototype.forEach.call(
                panel.querySelectorAll("[data-filter-tab]"),
                function (tab) {
                    var pill = tab.querySelector("[data-tab-count]");
                    var name = tab.getAttribute("data-filter-tab");
                    var n = name === "all" ? total : (tally[name] || 0);

                    if (!pill) {
                        return;
                    }

                    pill.textContent = n.toLocaleString("en-US");
                    pill.hidden = !n;
                }
            );
        }

        /**
         * Moves every control to where it belongs right now, then
         * refreshes the headings, the area, and the counts
         *
         * Args:
         *     flash (bool): Briefly highlight whatever moved, which only
         *         earns its keep when the move answers your own tick
         */
        function layout(flash) {
            count();

            if (dragging) {
                return;
            }

            var focused = document.activeElement;
            var moved = [];

            units.forEach(function (unit) {
                var on = isOn(unit);

                if (on === area.contains(unit.el)) {
                    return;
                }

                if (!on) {
                    unit.home.parentNode.insertBefore(unit.el, unit.home.nextSibling);
                }
                moved.push(unit);
            });

            /* Re-append everything that is on, in markup order, so the
               Active area reads in the same order as the panes. Lists
               and Tags then take the panel's sort setting on top. */
            units.forEach(function (unit) {
                if (isOn(unit)) {
                    area.querySelector(
                        '[data-active-group="' + unit.from + '"]'
                    ).appendChild(unit.el);
                }
            });

            if (moved.length) {
                panel.dispatchEvent(new CustomEvent("filters:resort"));
            }

            if (focused && moved.some(function (unit) {
                return unit.el.contains(focused);
            })) {
                focused.focus({preventScroll: true});
            }

            if (flash) {
                moved.forEach(function (unit) {
                    unit.el.classList.remove("is-arriving");

                    /* Reading a layout property restarts the animation
                       when the same row moves twice in quick succession */
                    void unit.el.offsetWidth;
                    unit.el.classList.add("is-arriving");
                });
            }

            placeNearMirror(flash);
            markEmptied();
            showForTab();
        }

        /**
         * Puts the Near me stand-in in its own group at the top of the
         * Active area while Near me is on, and takes it out when it is
         * off
         *
         * Taken out rather than hidden, since showForTab() reads an
         * empty group as one with nothing on.
         *
         * Args:
         *     flash (bool): Highlight it when it arrives
         */
        function placeNearMirror(flash) {
            if (!nearMirror) {
                return;
            }

            var group = area.querySelector('[data-active-group="near"]');
            var on = nearIsOn();
            var box = nearMirror.querySelector("input");

            box.checked = on;

            if (!on) {
                if (nearMirror.parentNode) {
                    nearMirror.parentNode.removeChild(nearMirror);
                }
                return;
            }

            if (!group.contains(nearMirror)) {
                group.appendChild(nearMirror);

                if (flash) {
                    nearMirror.classList.remove("is-arriving");
                    void nearMirror.offsetWidth;
                    nearMirror.classList.add("is-arriving");
                }
            }
        }

        panel.addEventListener("animationend", function (event) {
            event.target.classList.remove("is-arriving");
        });

        /* The tab wiring above flips is-active on its own click
           listener, which runs before this one bubbles up to the panel */
        panel.addEventListener("click", function (event) {
            if (event.target.closest("[data-filter-tab]")) {
                showForTab();
            }
        });

        layout(false);

        return layout;
    }

    var layouts = [];

    Array.prototype.forEach.call(
        document.querySelectorAll(".dropdown-panel"),
        function (panel) {
            if (panel.querySelector("[data-active-area]")) {
                layouts.push(setupPanel(panel));
            }
        }
    );

    if (!layouts.length) {
        return;
    }

    /**
     * Re-runs every panel's layout. Both panels, not just the one you
     * touched: the two Include free switches and the price bounds are
     * shared, so a change on one side moves the other side's Cost block
     * too.
     *
     * Args:
     *     flash (bool): Highlight whatever moves
     */
    function layoutAll(flash) {
        layouts.forEach(function (layout) {
            layout(flash);
        });
    }

    form.addEventListener("change", function () {
        layoutAll(true);
    });
    form.addEventListener("price:change", function () {
        layoutAll(true);
    });
    form.addEventListener("price:reset", function () {
        layoutAll(false);
    });

    form.addEventListener("pointerdown", function (event) {
        if (event.target.closest(".price-slider")) {
            dragging = true;
        }
    }, true);

    ["pointerup", "pointercancel"].forEach(function (type) {
        window.addEventListener(type, function () {
            if (dragging) {
                dragging = false;
                layoutAll(true);
            }
        });
    });
}());


/* ========================================================================
     Place action tabs (tagging screen)
   ======================================================================== */

/* Listing vs. Taxonomy on the per-place tagging card. Named separately
   from the filter-panel tabs above (data-action-tab/-pane rather than
   data-filter-tab/-pane) so a page could hold both without one query
   picking up the other's tabs. Same pure show/hide behavior. Every
   pane's forms stay in the DOM whether visible or not, so nothing typed
   into a hidden pane is lost by switching tabs before saving it. */

(function () {
    "use strict";

    var tabs = document.querySelectorAll("[data-action-tab]");

    if (!tabs.length) {
        return;
    }

    var panes = document.querySelectorAll("[data-action-pane]");

    Array.prototype.forEach.call(tabs, function (tab) {
        tab.addEventListener("click", function () {
            var name = tab.getAttribute("data-action-tab");

            Array.prototype.forEach.call(tabs, function (other) {
                other.classList.toggle("is-active", other === tab);
            });

            Array.prototype.forEach.call(panes, function (pane) {
                pane.hidden = pane.getAttribute("data-action-pane") !== name;
            });
        });
    });
}());


/* ========================================================================
     Restroom search
   ======================================================================== */

/* Asks Claude to search the web for whether this place has a restroom
   (tagging.search_restroom_ai). A real form submit would work too, but
   the request takes a few real seconds (a live web search, not a
   database write), so this stays a fetch with an inline "Searching..."
   state rather than a full page reload with nothing to look at
   meanwhile. On a Yes, the server already saved it. The select here
   is updated in place so the picker matches without waiting for a
   fresh page load. */

(function () {
    "use strict";

    /* Each IIFE in this file has its own function scope, so the read
       from the meta tag has to happen again here, since the copy at the
       top of this file (Service worker registration) only covers that
       one closure. Missing it is what silently threw "APP_PREFIX is
       not defined" on staging/prod, since this fetch below runs the
       moment the button is clicked. */
    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    document.addEventListener("click", function (event) {
        var button = event.target.closest("[data-restroom-search-button]");

        if (!button) {
            return;
        }

        var wrap = button.closest("[data-restroom-search]");
        var placeId = wrap.getAttribute("data-place-id");
        var result = wrap.querySelector("[data-restroom-search-result]");
        var select = wrap.parentElement.querySelector('select[name="restroom"]');

        button.disabled = true;
        button.textContent = "Searching...";
        result.hidden = true;

        fetch(APP_PREFIX + "/places/" + placeId + "/restroom/search/", { method: "POST" })
            .then(function (response) { return response.json(); })
            .then(function (data) {
                result.hidden = false;

                if (data.status !== "ok") {
                    result.textContent = "That search did not go through. "
                        + "Check the app is still running.";
                    return;
                }

                var labels = { yes: "Yes", no: "No", unclear: "Unclear" };
                result.textContent = "Claude says: " + labels[data.verdict]
                    + (data.note ? " -- " + data.note : "");

                if (data.applied && select) {
                    select.value = "yes";
                }
            })
            .catch(function () {
                result.hidden = false;
                result.textContent = "That search did not go through. "
                    + "Check the app is still running.";
            })
            .then(function () {
                button.disabled = false;
                button.textContent = "Search Google";
            });
    });
}());


/* ========================================================================
     Clearable filter inputs
   ======================================================================== */

/* The "x" is a real button, not the browser's native type="search"
   cancel button, which is inconsistent across browsers and does not
   reliably render inside the installed iOS home-screen app. It shows the
   moment a character is typed and clears + resubmits on click, so the
   results reset along with the field. */

(function () {
    "use strict";

    var inputs = document.querySelectorAll("[data-clearable-input]");

    Array.prototype.forEach.call(inputs, function (input) {
        var clearButton = input.parentElement.querySelector("[data-clearable-clear]");

        if (!clearButton) {
            return;
        }

        input.addEventListener("input", function () {
            clearButton.hidden = input.value.length === 0;
        });

        clearButton.addEventListener("click", function () {
            input.value = "";
            clearButton.hidden = true;
            input.focus();

            var form = input.closest("form");

            if (!form) {
                return;
            }

            /* The search form builds its own URL from a click on its
               submit button (see "Submitting the filter form ourselves"
               below) rather than a native submit, so route through that
               when there is one to keep this generic-clear-button
               component from re-introducing a raw, uncleaned submit */
            var submitButton = form.querySelector('button[type="submit"]');

            if (submitButton) {
                submitButton.click();
            } else {
                form.submit();
            }
        });
    });
}());


/* ========================================================================
     Tagging
   ======================================================================== */

/* Toggles save over fetch so a long tagging session never reloads. The
   chip flips immediately and rolls back if the save fails, since silently
   losing a tag is worse than a visible error. */

(function () {
    "use strict";

    /* See the restroom-search section above for why this has to be
       read again in every closure that needs it */
    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var tagger = document.querySelector("[data-tagger]");

    if (!tagger) {
        return;
    }

    var placeId = tagger.getAttribute("data-place-id");

    /**
     * Sends one toggle to the server and reconciles the UI with the result
     */
    function toggle(chip) {
        var slug = chip.getAttribute("data-slug");
        var wasOn = chip.classList.contains("is-on");
        var wasSuggested = chip.classList.contains("is-suggested");

        // Flip straight away so a fast tagging pass never feels laggy
        chip.classList.toggle("is-on");
        chip.classList.remove("is-suggested");
        chip.setAttribute("aria-pressed", wasOn ? "false" : "true");

        fetch(APP_PREFIX + "/api/tags/toggle/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ place_id: placeId, slug: slug }),
            /* Without this, tapping a chip and then immediately hitting
               the browser's back button can abort the request before it
               reaches the server. The chip flips on screen but the tag
               never actually saves. keepalive tells the browser to let a
               small in-flight request finish even after the page that
               sent it is gone, which is exactly this case. */
            keepalive: true
        })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("save failed");
                }
                return response.json();
            })
            .then(function (data) {
                syncChip(slug, data.applied);

                // A child tag pulls its parent in, so show that happening
                (data.implied || []).forEach(function (impliedSlug) {
                    syncChip(impliedSlug, true);
                });

                updateProgress(data.progress);
            })
            .catch(function () {
                // Put it back the way it was and say so
                chip.classList.toggle("is-on", wasOn);
                if (wasSuggested) {
                    chip.classList.add("is-suggested");
                }
                chip.setAttribute("aria-pressed", wasOn ? "true" : "false");
                chip.title = "That did not save. Check the app is still running.";
            });
    }


    /**
     * Puts every chip for a slug into the given state, since the same tag
     * can appear both as a suggestion and on its own shelf
     */
    function syncChip(slug, isOn) {
        var chips = tagger.querySelectorAll('[data-slug="' + slug + '"]');

        Array.prototype.forEach.call(chips, function (chip) {
            chip.classList.toggle("is-on", isOn);
            chip.classList.remove("is-suggested");
            chip.setAttribute("aria-pressed", isOn ? "true" : "false");
        });
    }


    /**
     * Moves the progress bar without a page reload
     */
    function updateProgress(progress) {
        if (!progress) {
            return;
        }

        var bar = document.querySelector(".progress-bar span");
        if (bar) {
            bar.style.width = progress.percent + "%";
        }
    }


    tagger.addEventListener("click", function (event) {
        var chip = event.target.closest(".tag-chip");

        if (chip && !chip.classList.contains("is-static")) {
            event.preventDefault();
            toggle(chip);
        }
    });
}());


/* ========================================================================
     Check every suggested tag at once
   ======================================================================== */

/* Quick Add's tag chips are plain checkboxes riding along in an
   ordinary form, with no live-toggle fetch like the tagging screen's own
   "Confirm all" (see the Tagging section above), since there's no place
   row yet for most of them to toggle a tag on. So this only has to
   check the right boxes in that same form; the form's existing submit
   (Add, or Apply tags) does the actual work.

   Scoped to [data-suggested], NOT to every checkbox in the form. The
   card shows the whole vocabulary now, so ticking all of it would tag a
   place with every word in the taxonomy. The button means the handful
   the guess turned up, which is what its label says.

   Delegated on the document rather than scoped to one container, since
   Quick Add can render this button once per pending save. */

document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-check-all-tags]");
    if (!button) {
        return;
    }

    event.preventDefault();

    var form = button.closest("form");
    if (!form) {
        return;
    }

    var boxes = form.querySelectorAll(
        ".quick-save-tags input[type=\"checkbox\"][data-suggested]"
    );
    Array.prototype.forEach.call(boxes, function (box) {
        box.checked = true;
    });
});


/* ========================================================================
     List picker
   ======================================================================== */

/* Keeps the violet "included" styling in step with the checkboxes, and
   wires the per-bucket All and None shortcuts */

(function () {
    "use strict";

    var picker = document.querySelector("[data-list-picker]");

    if (!picker) {
        return;
    }

    /**
     * Puts a row's styling and its spelled-out state in step with the
     * checkbox, so a row always says which way it means
     */
    function sync(row) {
        var box = row.querySelector('input[type="checkbox"]');
        var state = row.querySelector(".picker-state");

        row.classList.toggle("is-on", box.checked);

        if (state) {
            state.textContent = box.checked ? "in the app" : "hidden";
        }
    }


    /**
     * Recounts what is ticked, so the running total answers "what am I
     * about to save" without the user having to guess
     */
    function updateSummary() {
        var rows = picker.querySelectorAll(".picker-row");
        var lists = 0;

        /* A place can sit on several ticked lists, so summing the per-list
           counts overstates the total. Collect ids and count them once. */
        var seen = Object.create(null);
        var places = 0;

        Array.prototype.forEach.call(rows, function (row) {
            if (!row.querySelector('input[type="checkbox"]').checked) {
                return;
            }

            lists += 1;
            var ids = (row.getAttribute("data-place-ids") || "").split(",");

            ids.forEach(function (id) {
                if (id && !seen[id]) {
                    seen[id] = true;
                    places += 1;
                }
            });
        });

        var listOut = picker.querySelector("[data-lists]");
        var placeOut = picker.querySelector("[data-places-total]");

        if (listOut) {
            listOut.textContent = lists.toLocaleString("en-US");
        }
        if (placeOut) {
            placeOut.textContent = places.toLocaleString("en-US");
        }
    }

    picker.addEventListener("change", function (event) {
        var row = event.target.closest(".picker-row");
        if (row) {
            sync(row);
            updateSummary();
        }
    });

    picker.addEventListener("click", function (event) {
        var global = event.target.closest("[data-all-global]");

        if (global) {
            event.preventDefault();
            var on = global.getAttribute("data-all-global") === "1";

            Array.prototype.forEach.call(
                picker.querySelectorAll(".picker-row"),
                function (row) {
                    row.querySelector('input[type="checkbox"]').checked = on;
                    sync(row);
                }
            );

            updateSummary();
            return;
        }

        var button = event.target.closest("[data-all]");

        if (!button) {
            return;
        }

        event.preventDefault();
        var wanted = button.getAttribute("data-all") === "1";
        var bucket = button.closest(".picker-bucket");
        var rows = bucket.querySelectorAll(".picker-row");

        Array.prototype.forEach.call(rows, function (row) {
            row.querySelector('input[type="checkbox"]').checked = wanted;
            sync(row);
        });

        updateSummary();
    });


    updateSummary();
}());


/* ========================================================================
     No Pin bulk select
   ======================================================================== */

/* A per-card checkbox and a "Select all" toggle for the No Pin screen's
   bulk remove (see no_pin.html and tagging.remove_selected). Each
   checkbox points at the one outer form by id (the HTML "form"
   attribute), rather than living inside it, because the card's own
   single-remove form (the trash icon) can't nest inside another form.

   The submit button stays disabled until at least one card is ticked,
   and the confirm modal's message (see the Confirm modal section below)
   is kept in step with the live count, so "Remove selected" always
   confirms exactly how many are about to go for good. */

(function () {
    "use strict";

    var bar = document.querySelector("[data-bulk-remove]");

    if (!bar) {
        return;
    }

    var form = document.querySelector("[data-bulk-remove-form]");
    var selectAll = bar.querySelector("[data-bulk-select-all]");
    var countOut = bar.querySelector("[data-bulk-count]");
    var submitButton = bar.querySelector("[data-bulk-submit]");

    function boxes() {
        return document.querySelectorAll("[data-bulk-checkbox]");
    }

    /**
     * Puts the count, the submit button, the confirm message, and the
     * "Select all" box itself in step with whatever is actually ticked
     */
    function refresh() {
        var all = boxes();
        var checked = 0;

        Array.prototype.forEach.call(all, function (box) {
            if (box.checked) {
                checked += 1;
            }
        });

        if (countOut) {
            countOut.textContent = checked.toLocaleString("en-US") + " selected";
        }

        if (submitButton) {
            submitButton.disabled = checked === 0;
        }

        if (form) {
            form.setAttribute(
                "data-confirm-remove",
                "Remove " + checked.toLocaleString("en-US")
                    + (checked === 1 ? " place" : " places")
                    + " from the app for good? There is no undo."
            );
        }

        if (selectAll) {
            selectAll.checked = all.length > 0 && checked === all.length;
        }
    }

    document.addEventListener("change", function (event) {
        if (event.target.closest && event.target.closest("[data-bulk-checkbox]")) {
            refresh();
        }
    });

    if (selectAll) {
        selectAll.addEventListener("change", function () {
            var wanted = selectAll.checked;
            Array.prototype.forEach.call(boxes(), function (box) {
                box.checked = wanted;
            });
            refresh();
        });
    }

    refresh();
}());


/* ========================================================================
     Map view
   ======================================================================== */

/* Cards and pins are two views of the same place: a pin opens its card
   as a modal, and a card's "Show on map" walks back to its pin. The
   full card set stays folded behind the "View all cards" reveal.
   Including or excluding saves immediately and greys the pin, which is
   the point: you decide by looking at where a place is. */

(function () {
    "use strict";

    var view = document.querySelector("[data-mapview]");

    if (!view) {
        return;
    }

    /* See the restroom-search section (top of file) for why this has
       to be read again in every closure that needs it. This one big
       map-init IIFE is what the exclude and restore-filtered fetches
       further down both live inside */
    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var host = document.getElementById("list-map");
    var data = document.getElementById("map-data");
    var nearPointData = document.getElementById("near-point");
    var mapViewData = document.getElementById("map-view");
    var markers = {};
    var map = null;

    /* The count plaque's running total, tracked here rather than
       recounted from .place-card elements in the DOM (see recount()
       further down). The card gallery only ever holds one page of
       mapview.CARD_PAGE_SIZE places now, but a bulk polygon selection
       (see save()) can flip places well outside whichever page happens
       to be on screen, and this has to reflect all of them, not just
       the ones with a rendered card. Seeded from data-count, the same
       raw showing_count the server rendered the visible number from
       (see map.html); applyState() below is what keeps it moving. */
    var showingEl = view.querySelector("[data-showing-count]");
    var showingCount = showingEl
        ? parseInt(showingEl.getAttribute("data-count"), 10) || 0
        : 0;

    /* [lat, lng] while "near me" is on, else null. See the "You are
       here" section further down for how this folds into the map's
       fit bounds */
    var nearPoint = null;
    if (nearPointData) {
        try {
            nearPoint = JSON.parse(nearPointData.textContent) || null;
        } catch (error) {
            nearPoint = null;
        }
    }

    /* [lat, lng, zoom] right after Update, else null. See the
       map-init section further down for how this takes over from the
       usual fitBounds() call, and the "Search this area" section for
       where it's captured and written on the way out */
    var mapView = null;
    if (mapViewData) {
        try {
            mapView = JSON.parse(mapViewData.textContent) || null;
        } catch (error) {
            mapView = null;
        }
    }

    /* Brand navy for pins that pass the current filters, a muted gray for
       the rest. Kept in sync with --color-navy in variables.css by hand:
       Leaflet paints into SVG attributes, not CSS, so it cannot read the
       custom property. */
    var IN_COLOR = "#1D3557";
    var OUT_COLOR = "#9aa3ac";

    /* The "you are here" pin, in a colour no place pin uses, so it reads as
       its own kind of mark rather than one more navy dot */
    var NEAR_ME_COLOR = "#613D8F"; // --color-violet

    /* Polygon-select tuning, in on-screen pixels since these compare
       Leaflet containerPoints, not lat/lng. See the "Polygon select"
       section below for how they're used. */

    /* How close a tap has to land on the first vertex to close the shape */
    var CLOSE_RADIUS = 12;      // Pixels

    /* Movement before a press counts as a drag instead of a click */
    var DRAG_THRESHOLD = 6;     // Pixels

    /* Spacing between freehand-sampled vertices */
    var SAMPLE_MIN_DIST = 10;   // Pixels

    /* The polygon shape's own line and the SELECTED pin's fill (see
       styleFor below), the one accent against the navy/grey in-or-out
       colour the rest carry */
    var GOLD = "#E9A23B";       // --color-gold

    /* Gold darkened a step, so the selected pin's ring reads as an edge
       instead of melting into its own fill */
    var GOLD_STROKE = "#D29235"; // --color-gold, darkened

    var drawing = false;
    var vertices = [];
    var vertexMarkers = [];
    var rubberBand = null;
    var shape = null;
    var activeSelection = null;
    var dimmedOutside = null;
    var isPressed = false;
    var isDraggingPath = false;
    var pressStart = null;
    var pressLatLng = null;
    var lastSample = null;
    var toggleButton = null;
    var hintEl = null;

    /* An Exclude/Include click has landed since the tool was last armed.
       See markDecided() */
    var decided = false;


    /* ================================================
         Drawing
       ================================================ */

    /* The selected pin (its modal is open, or Show on map just walked
       here) is the same pin as every other, just gold and 3px larger,
       so it stands out against the sea of navy without reading as a
       different kind of mark */
    function styleFor(excluded, focused) {
        return {
            radius: focused ? 10 : 7,
            weight: 2,
            color: focused ? GOLD_STROKE : (excluded ? OUT_COLOR : IN_COLOR),
            fillColor: focused ? GOLD : (excluded ? OUT_COLOR : IN_COLOR),
            fillOpacity: excluded ? 0.25 : 0.65
        };
    }

    /* A third pin state, on top of in/out and focused: faded almost all
       the way out, for whatever a closed polygon did NOT catch. Keeps
       its own in/out colour underneath so the fade reads as "outside
       the shape" rather than overwriting what the pin already meant. */
    function dimStyle(excluded) {
        return {
            radius: 7,
            weight: 2,
            color: excluded ? OUT_COLOR : IN_COLOR,
            fillColor: excluded ? OUT_COLOR : IN_COLOR,
            fillOpacity: 0.12,
            opacity: 0.25
        };
    }

    if (host && data && typeof L !== "undefined") {
        var places;
        try {
            places = JSON.parse(data.textContent);
        } catch (error) {
            places = [];
        }

        /* Zero markers still gets a map, since `places` here is map-data's
           trusted-only list (see markers in render_map()), and
           render_map() always hands over a mapView whenever that list
           is empty (Update's own camera, or the standing
           DEFAULT_MAP_VIEW fallback; see map.html's map-view script
           tag and the trusted-marker note on resolved_map_view in
           render_map()), so there's always a real frame to open on
           even with no pins to fit bounds to below */
        if (places.length || mapView) {
            map = L.map(host, {
                scrollWheelZoom: false,
                /* Leaflet's default zoomSnap (1) forces fitBounds() to
                   settle on a whole zoom level, floored down far enough
                   to guarantee everything fits, which can leave up to
                   an entire zoom level (2x) of pure margin around a
                   cluster that would have fit closer at, say, 10.75.
                   0.25 lets it land on that in-between value instead,
                   which is most of what was behind the default view
                   still reading as loose after the padding pass below,
                   next to how tight a hand-zoom gets. zoomDelta is
                   left at its default (1) on purpose. The +/- buttons
                   should still feel like a normal single zoom step;
                   only the fit and the wheel/pinch below move in the
                   finer increment. */
                zoomSnap: 0.25,
                /* Slows Ctrl/Cmd-scroll and trackpad-pinch zoom (see
                   setupWheelZoom() below) so one gesture doesn't blow
                   past the level you meant to land on. The default
                   (60) reads as too twitchy on a trackpad to land on a
                   specific zoom */
                wheelPxPerZoomLevel: 120
            });

            /* Drops Leaflet's own "Leaflet | (flag)" mark from the front
               of the attribution, which Leaflet adds by default;
               the tile provider's own required credit (set in
               addBaseTiles()) still shows in full. The attributionControl
               map option only takes a Boolean (whether to add the control
               at all), not an options object, so this has to be set via
               setPrefix() on the control Leaflet already created. */
            map.attributionControl.setPrefix(false);

            addBaseTiles(map);

            var bounds = [];

            places.forEach(function (place) {
                var marker = L.circleMarker(
                    [place.lat, place.lng], styleFor(place.excluded, false)
                ).addTo(map);

                /* No popup on the pins any more. The modal IS the
                   pin's label now, and a gray Leaflet bubble opening
                   behind it just repeated the card's own first two
                   lines. (The polygon-select tool still uses its own
                   popup; that one is not bound to a marker.) */

                /* Clicking a pin opens that place's card as a modal.
                   The cards no longer sprawl below the map, so the pin
                   is the way in. See the "Pin modal" section below. */
                marker.on("click", function () {
                    /* Suppress the modal while a polygon is being drawn,
                       so clicking near an existing pin to place a vertex
                       doesn't also throw a card over the map */
                    if (drawing) {
                        return;
                    }
                    openCardModal(place.id);
                });

                /* The slug is what lets openCardModal() fall back to the
                   place's own permanent page for a pin whose card isn't
                   on this page of the gallery (see there for why) */
                markers[place.id] = {
                    marker: marker, excluded: place.excluded, slug: place.slug
                };
                bounds.push([place.lat, place.lng]);
            });

            /* "You are here" is a small violet dot for wherever Near me
               measured from, folded into the same bounds every place pin
               is, so the initial zoom (and fitToVisibleMarkers(),
               further down) frames you alongside whatever's closest
               rather than fitting the pins alone and leaving you
               off-screen */
            if (nearPoint) {
                L.circleMarker(nearPoint, {
                    radius: 8,
                    weight: 2,
                    color: "#fff",
                    fillColor: NEAR_ME_COLOR,
                    fillOpacity: 1
                }).bindTooltip("You are here").addTo(map);
                bounds.push(nearPoint);
            }

            /* Right after Update, put the camera back exactly where it
               was tapped from rather than re-deriving a view from the
               viewport box: fitBounds() pads the box out by 20px and
               picks whatever zoom level fits that padded box, which is
               reliably a little looser than the zoom the box came from
               in the first place, so the map visibly zooms out a bit.
               mapView can also arrive alongside Near me: a search that
               matched something too unreviewed to trust its geocode
               leaves zero trusted markers, so render_map() falls back to
               mapview.DEFAULT_MAP_VIEW so the map has somewhere to
               point at all. See the trusted-marker note on
               resolved_map_view there. That fallback is the standing
               wide five-borough view, so a real nearPoint marker still
               lands inside it in the ordinary case; it just isn't
               fitBounds()-framed tight around it the way a true Update
               camera is. */
            if (mapView) {
                map.setView([mapView[0], mapView[1]], mapView[2]);
            } else {
                /* 20px, not Leaflet's cushier default. Pins should
                   sit close to the frame's edge, not float in a wide
                   margin of empty ocean/sky. Leaflet's default padding
                   leaves the default-view zoom much too loose. */
                map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
            }
            setupWheelZoom(map);
            /* Select area is pulled for now. It broke somewhere along
               the way and isn't worth chasing this session. Everything
               it depends on (the "Drawing" var block above, setupPolygonSelect()
               and the whole draw/popup/save/restoreFiltered machinery
               it wires up further down) is left in place, just unused,
               so `drawing` simply stays false forever now, which the
               two guards above/below fall back to correctly. Re-enable
               by uncommenting this call once it's fixed.
               setupPolygonSelect(); */
            addSearchAreaControl();
        }
    }


    /* ================================================
         Pin modal
       ================================================ */

    /* Tapping a pin used to scroll the page down to that place's card
       in the long list. The list is folded away now (see the card
       gallery section further down), so the pin brings the card to
       you instead: its gallery card is CLONED into the #place-modal
       shell, which keeps the modal and the gallery one source, with the
       same forms (the trash icon's confirm included, via the
       document-level submit listener), the same links, no second
       template to drift. The clone drops the id so the gallery card
       keeps its anchor, and "Show on map" is hidden by CSS inside
       the modal since the pin is where you just came from.

       Clicking the card itself (anywhere that isn't a link, button,
       form, or the match-preview disclosure) routes to the listing
       page, read from data-detail-url on the card. */

    var modalOverlay = document.getElementById("place-modal");
    var modalBody = modalOverlay
        ? modalOverlay.querySelector("[data-modal-body]")
        : null;

    /* The currently selected listing's pin (its modal is open, or Show
       on map walked here). The gold is STICKY: it stays through a
       modal close and a mouse-over, and only goes back to navy when a
       different listing takes the selection or fitToVisibleMarkers()
       re-frames everything. An expiring highlight kept vanishing right
       as the eye and the mouse reached the pin it was pointing out. */
    var selectedEntry = null;

    function markSelected(placeId) {
        var entry = markers[placeId];

        if (selectedEntry && selectedEntry !== entry) {
            selectedEntry.marker.setStyle(
                styleFor(selectedEntry.excluded, false)
            );
        }

        selectedEntry = entry || null;

        if (entry) {
            entry.marker.setStyle(styleFor(entry.excluded, true));
        }
    }

    function clearSelected() {
        if (selectedEntry) {
            selectedEntry.marker.setStyle(
                styleFor(selectedEntry.excluded, false)
            );
            selectedEntry = null;
        }
    }

    function openCardModal(placeId) {
        var card = document.getElementById("place-" + placeId);

        if (!card) {
            /* Not on this page of the card gallery. Pagination only
               ever renders mapview.CARD_PAGE_SIZE cards at a time (see
               map.html), so there's nothing here for a modal to clone
               from the way there always used to be before pagination
               existed. Rather than the pin silently doing nothing, go
               straight to the place's own permanent page instead.
               Every card's own "View details" already points there, so
               this just gets you to the same place one tap sooner. */
            var entry = markers[placeId];
            if (entry && entry.slug) {
                window.location.href = APP_PREFIX + "/place/" + entry.slug + "/";
            }
            return;
        }

        if (!modalOverlay || !modalBody) {
            return;
        }

        /* The selected listing's pin goes gold, and stays gold after
           the modal closes so there is no doubt which dot you were
           just reading about */
        markSelected(placeId);

        var clone = card.cloneNode(true);
        clone.removeAttribute("id");
        modalBody.innerHTML = "";
        modalBody.appendChild(clone);
        modalOverlay.hidden = false;
        /* The page behind the overlay should not scroll under a wheel
           or a swipe while the modal has the screen */
        document.body.classList.add("has-modal");
        modalOverlay.querySelector("[data-modal-close]").focus();
    }

    function closeCardModal() {
        if (!modalOverlay || modalOverlay.hidden) {
            return;
        }
        /* Deliberately NOT clearSelected() here: the gold pin outlives
           its modal (see selectedEntry above) */
        modalOverlay.hidden = true;
        modalBody.innerHTML = "";
        document.body.classList.remove("has-modal");
    }

    if (modalOverlay) {
        modalOverlay.addEventListener("click", function (event) {
            /* The backdrop and the x both close; clicks inside the card
               fall through to the navigation delegate below */
            if (event.target === modalOverlay
                    || event.target.closest("[data-modal-close]")) {
                closeCardModal();
                return;
            }

            /* Anything interactive keeps its own behavior, like the title
               link, the action pills, the trash form, the match-preview
               disclosure. A click on the card's quiet parts selects the
               card, which means the listing page. */
            if (event.target.closest("a, button, form, details")) {
                return;
            }

            var cardEl = event.target.closest("[data-detail-url]");
            if (cardEl) {
                window.location.href = cardEl.getAttribute("data-detail-url");
            }
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && !modalOverlay.hidden) {
                closeCardModal();
            }
        });
    }


    /* ================================================
         Card and pin linking
       ================================================ */

    function focusPin(placeId) {
        var entry = markers[placeId];

        if (!entry || !map) {
            return;
        }

        /* The gold selected style STAYS until you select a different
           listing or the view gets re-framed (see fitToVisibleMarkers()).
           An expiring highlight (the original 2.2s timer) kept
           vanishing right as the eye and the mouse arrived at the pin
           it was pointing out */
        map.setView(entry.marker.getLatLng(), Math.max(map.getZoom(), 15));
        markSelected(placeId);
        host.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }


    /* ================================================
         Include and exclude
       ================================================ */

    function applyState(placeId, excluded) {
        var card = document.getElementById("place-" + placeId);

        if (!card) {
            console.warn("[map] applyState: no card in the DOM for place",
                placeId, "-- normal if it's not on this filtered page,",
                "but its pin still updates below if it exists.");
        }

        if (card) {
            card.classList.toggle("is-out", excluded);

            /* The per-card trash icon is a real form (see map.html /
               no_pin.html), submitting straight to exclude_place() so a
               remove actually deletes the row. See the "Confirm
               modal" section of this file for why that's the point. Its
               hidden excluded input always has to hold the OPPOSITE of
               the place's current state (remove when included, restore
               when excluded), so a bulk action that changes this place
               client-side (a polygon selection, say) has to keep the
               form in sync here, or a stale value would submit the wrong
               direction the next time this card's icon is clicked. */
            var form = card.querySelector("[data-toggle-place]");
            if (form) {
                var excludedInput = form.querySelector('input[name="excluded"]');
                if (excludedInput) {
                    excludedInput.value = excluded ? "0" : "1";
                }

                if (excluded) {
                    /* Restoring doesn't delete anything, so it needs no
                       confirmation */
                    form.removeAttribute("data-confirm-remove");
                    form.removeAttribute("data-confirm-ok-label");
                } else {
                    var placeName = card.getAttribute("data-place-name") || "this place";
                    form.setAttribute("data-confirm-remove",
                        "Remove " + placeName + " from the app for good? There is no undo.");
                    form.setAttribute("data-confirm-ok-label", "Remove");
                }

                var button = form.querySelector("button");
                if (button) {
                    var tip = excluded
                        ? "Put this place back"
                        : "Remove this place for good";
                    button.title = tip;
                    button.setAttribute("data-tip", tip);
                    button.setAttribute("aria-label", tip);
                }
            }
        }

        var entry = markers[placeId];
        if (entry) {
            /* The markers map holds every TRUSTED place that matched the current
               filters, regardless of which page of cards it's on (see
               #map-data in map.html), so this is reachable, and has to
               adjust showingCount, even for a place with no card in the
               DOM right now. Gated on an actual flip (not just called):
               save()'s revert-on-failure path (see below) calls this
               again with the OPPOSITE of what it just set, which is
               exactly the transition that should move the count back.
               An unconditional +/-1 here instead would double it. */
            if (entry.excluded !== excluded) {
                showingCount += excluded ? -1 : 1;
            }
            entry.excluded = excluded;
            if (excluded) {
                /* The server never sends a removed place a pin by
                   default (see render_map()), so removing one here
                   matches that immediately instead of leaving a grey
                   ghost pin that only actually disappears on the next
                   full page load */
                if (map.hasLayer(entry.marker)) {
                    map.removeLayer(entry.marker);
                }
            } else {
                entry.marker.setStyle(styleFor(false, false));
                if (!map.hasLayer(entry.marker)) {
                    entry.marker.addTo(map);
                }
            }
        } else {
            console.warn("[map] applyState: no marker for place", placeId,
                "-- its pin can't be re-styled because it isn't in the",
                "markers dict this page loaded with (id typo, or a place",
                "that was already off the map when the page rendered).");
        }
    }

    function recount() {
        /* showingCount is tracked incrementally, in applyState() above,
           rather than counted from .place-card elements in the DOM the
           way this used to work. The card gallery only ever holds one
           page of mapview.CARD_PAGE_SIZE places now, and a bulk polygon
           selection (see save()) can flip places well outside whichever
           page happens to be on screen, so counting only what's in the
           DOM would silently undercount the moment more than one page
           exists. See where showingCount is seeded, near the top of
           this file's map-init section. */
        if (!showingEl) {
            return;
        }

        /* The count plaque splits the number and the "Listing(s)" word
           into separate elements (see .map-counts-plaque in map.html),
           so both need updating here rather than one shared text node.

           Pinned to en-US rather than the browser's locale so this
           can't disagree with the comma the server rendered (some
           locales group with periods), or with the "5,000" in the cap
           notice. */
        showingEl.textContent = showingCount.toLocaleString("en-US");
        var plaque = showingEl.closest(".map-counts-plaque");
        var labelEl = plaque && plaque.querySelector(".map-counts-label");
        if (labelEl) {
            labelEl.textContent = showingCount === 1 ? "Listing" : "Listings";
        }
    }

    /* Reframes the map to whatever's actually showing right now, the
       same way a fresh page load already fits to whatever the filters
       above left standing (see render_map() -> map.fitBounds() near the
       top of this file). Filtering gets that for free from the reload;
       removing, restoring, or bulk-excluding never reloads the page, so
       this is what gives those the same "zoom to fit what's left"
       behavior instead of leaving the view framed around pins that are
       no longer there (or a lone pin now stranded off in a corner).
       Reads markers directly rather than trusting entry.excluded, so it
       reflects the map's actual current layers regardless of which
       caller changed them. A no-op with nothing left to fit around
       fitBounds([]) (fitBounds([]) throws), which leaves the view exactly where it
       was, the least surprising thing to do with an empty map. */
    function fitToVisibleMarkers() {
        if (!map) {
            return;
        }

        /* Re-framing everything ends any single-listing selection, so
           the sticky gold pin goes back to navy here rather than
           riding along indefinitely */
        clearSelected();

        var bounds = [];
        Object.keys(markers).forEach(function (id) {
            var entry = markers[id];
            if (map.hasLayer(entry.marker)) {
                bounds.push(entry.marker.getLatLng());
            }
        });

        /* Keeps you in the reframed view too, same as the initial fit.
           See the "You are here" comment above */
        if (nearPoint) {
            bounds.push(nearPoint);
        }

        if (bounds.length) {
            /* Once the fit settles, THAT frame is the new "everything
               in view" home, so Update can put itself away again (see
               rememberFittedView). If the view was already fitted,
               fitBounds moves nothing and moveend never fires, which
               is fine: the remembered frame is still the truth. */
            map.once("moveend", rememberFittedView);
            map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
        }
    }

    /* ================================================
         Update visibility
       ================================================ */

    /* Update only exists while there's something new for it to
       fetch: hidden whenever the map is sitting at its fitted
       everything-in-view frame (page load, or right after a
       search-this-area reload), shown the moment a pan, a zoom, or
       Show on map walks the view away from it. fittedView is the
       center/zoom of the last fit-everything frame; every moveend
       compares against it.

       A Reset view button used to live here too, sharing this exact
       signal (hidden/shown together, since there was nothing for
       either to do until the view had moved). It was removed, but the
       signal itself is still what drives Update on its own, so it
       stays. */

    /* Bare declarations on purpose: the map-init block above runs
       before this line does, and addSearchAreaControl() (called from
       it) already assigns both. An "= null" here would execute AFTER
       that and silently wipe the assignment. Hoisting of var covers the
       declaration, not an initializer. */
    var searchAreaButton;
    var fittedView;

    function rememberFittedView() {
        if (map) {
            fittedView = { center: map.getCenter(), zoom: map.getZoom() };
        }
        updateSearchAreaVisibility();
    }

    function viewIsFitted() {
        if (!map || !fittedView) {
            return false;
        }
        /* Zoom is the real tell; the center tolerance (in meters)
           absorbs the sub-pixel drift Leaflet's own rounding produces */
        return map.getZoom() === fittedView.zoom
            && map.getCenter().distanceTo(fittedView.center) < 10;
    }

    function updateSearchAreaVisibility() {
        if (searchAreaButton) {
            searchAreaButton.hidden = viewIsFitted();
        }
    }

    /* ================================================
         Search this area
       ================================================ */

    /* Google Maps' familiar move: pan or zoom away and a control
       offers to re-run the search against whatever's on screen now,
       rather than the frame the page loaded with. Its visibility
       rides the fitted-view signal above. There's nothing new to
       fetch until the view has actually moved (see
       updateSearchAreaVisibility()). A Reset view button used to
       share that exact signal, hidden and shown alongside Update;
       it was removed, leaving Update to track it alone. See
       addSearchAreaControl()'s own moveend wiring below for what used
       to be Reset view's job to set up.

       Unlike Near me this reads no device location at all. It
       narrows to everything inside the map's own current bounds,
       sorted from the bounds' own center outward (see
       mapview.viewport_matches() on the server, the map-side twin
       of nearest_matches()). No cap on how many that is; zooming the
       map before tapping this is what controls it. Tapping it
       applies through the same debounced path every other filter
       uses (see "Applying a filter" further down), same as Near me. */

    function searchThisArea() {
        if (!map) {
            return;
        }

        var form = document.querySelector("[data-search-form]");

        if (!form) {
            return;
        }

        var bounds = map.getBounds();
        var field = form.querySelector('input[name="viewport"]');

        if (!field) {
            field = document.createElement("input");
            field.type = "hidden";
            field.name = "viewport";
            form.appendChild(field);
        }

        field.value = [
            bounds.getSouth(), bounds.getWest(),
            bounds.getNorth(), bounds.getEast()
        ].map(function (n) { return n.toFixed(6); }).join(",");
        field.setAttribute("data-chip-label", "this area");
        field.setAttribute("data-chip-kind", "other");

        /* The exact camera at the moment of tapping, alongside the
           box above. See mapview.parse_map_view()'s own docstring
           for why a box alone (however faithfully re-filtered) can't
           reproduce the zoom it came from once fitBounds() gets
           involved again on the next load. No data-chip-label of its
           own: "this area" already says what's on, and a second chip
           repeating that would just be noise. data-chip-companion
           instead, so clearing the "this area" chip takes this along
           with it (see the Live filter chips section). */
        var center = map.getCenter();
        var viewField = form.querySelector('input[name="view"]');

        if (!viewField) {
            viewField = document.createElement("input");
            viewField.type = "hidden";
            viewField.name = "view";
            viewField.setAttribute("data-chip-companion", "viewport");
            form.appendChild(viewField);
        }

        viewField.value = [
            center.lat.toFixed(6), center.lng.toFixed(6), map.getZoom()
        ].join(",");

        /* Near me and this are alternate ways to anchor the same
           closest-page view. Drop near me's own field so the server
           never has to guess which point to sort from (see the Near
           me section above for the matching removal there). Named
           nearInput rather than nearField to keep it distinct from the
           unrelated nearField() helper in that earlier section.
           The two live in different closures, but there is no reason to court the confusion. */
        var nearInput = form.querySelector('input[name="near"]');
        if (nearInput) {
            nearInput.parentNode.removeChild(nearInput);
        }

        /* Same trick Near me uses: a synthetic change fires the chip
           well's redraw right away, ahead of the reload filters:apply
           queues up below */
        field.dispatchEvent(new Event("change", { bubbles: true }));
        form.dispatchEvent(new CustomEvent("filters:apply", { bubbles: true }));
    }

    /* Rendered on the map itself, in the same pill chrome as Select
       area, since the map is where "this area" means something */
    function addSearchAreaControl() {
        /* Two curved arrows chasing each other, the standard
           refresh/update glyph */
        var UPDATE_ICON =
            '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">'
            + '<path d="M23 4v6h-6"/><path d="M1 20v-6h6"/>'
            + '<path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36'
            + 'A9 9 0 0 0 20.49 15"/></svg>';

        var SearchAreaControl = L.Control.extend({
            options: { position: "topright" },
            onAdd: function () {
                var container = L.DomUtil.create("div", "map-search-area-control");
                var button = L.DomUtil.create(
                    "button", "action map-search-area-btn", container
                );

                button.type = "button";
                button.setAttribute("data-tip",
                    "Narrows the list to everything on screen right "
                    + "now, closest to the center first. Zoom in or "
                    + "out first to control how much that is.");
                button.innerHTML = UPDATE_ICON + "<span>Update</span>";

                /* Starts put away: the page just loaded, so the view
                   IS the fitted frame and there's nothing new to fetch
                   yet */
                button.hidden = true;
                searchAreaButton = button;

                /* Same guard as Select area: a click on the button
                   must not double as a map click underneath it */
                L.DomEvent.disableClickPropagation(container);
                L.DomEvent.on(button, "click", searchThisArea);
                return container;
            }
        });

        new SearchAreaControl().addTo(map);

        /* The load-time fitBounds already settled by the time this
           control exists, so the current frame is the fitted one.
           This used to be Reset view's job to establish (both buttons
           shared the one signal), but with Reset view gone Update has
           to set its own baseline and keep listening for itself */
        rememberFittedView();
        map.on("moveend", updateSearchAreaVisibility);
    }

    function save(ids, excluded) {
        console.log("[map] save() called:", { ids: ids, excluded: excluded });

        if (!ids || !ids.length) {
            console.warn("[map] save(): called with no ids, nothing to do.",
                "If this fired from a button click you expected to change",
                "pins, the id list built upstream (e.g. the polygon's",
                "selectedIds, or the bulk button's Object.keys(markers))",
                "came out empty -- that's the bug to chase, not this fetch.");
            return;
        }

        /* Move the UI first so a long list never feels unresponsive, then
           put it back if the save fails */
        ids.forEach(function (id) { applyState(id, excluded); });
        recount();
        fitToVisibleMarkers();

        fetch(APP_PREFIX + "/api/places/exclude/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ids: ids, excluded: excluded }),
            /* See the tag-toggle fetch above for why this matters: it
               lets the request survive a back button pressed right after
               the click, instead of the browser cancelling it mid-flight */
            keepalive: true
        }).then(function (response) {
            /* fetch() only rejects on a network failure. A 4xx/5xx
               still resolves here, so an unchecked response would treat
               a real server-side failure as a silent success and leave
               the optimistic UI update above unconfirmed by the DB */
            if (!response.ok) {
                return response.text().then(function (body) {
                    throw new Error(
                        "HTTP " + response.status + ": " + body.slice(0, 300)
                    );
                });
            }
            return response.json();
        }).then(function (data) {
            console.log("[map] save() succeeded:", data);
        }).catch(function (error) {
            console.error("[map] save() failed, reverting the optimistic UI update:", error);
            ids.forEach(function (id) { applyState(id, !excluded); });
            recount();
            fitToVisibleMarkers();
        });
    }

    /* Puts back every place matching the filters in the URL right now,
       regardless of whether this page ever loaded a marker or card for
       it. A removed place has neither by default, so save() (which
       only ever touches ids the client already knows about) can't reach
       it. This asks the server instead, then reloads, since the places
       it restores may be entirely new to this page and there's nothing
       in the DOM to patch them into.
       The map's own Clear selection button calls this once it's showing
       that (i.e. once a polygon-select decision has landed), undoing
       whatever Exclude/Include selected just did. */
    function restoreFiltered(button) {
        console.log("[map] restoreFiltered() called -- restoring everything"
            + " matching the current filters:", window.location.search);

        if (button) {
            button.disabled = true;
        }

        fetch(APP_PREFIX + "/api/places/restore-filtered/" + window.location.search, {
            method: "POST",
            keepalive: true
        }).then(function (response) {
            if (!response.ok) {
                return response.text().then(function (body) {
                    throw new Error(
                        "HTTP " + response.status + ": " + body.slice(0, 300)
                    );
                });
            }
            return response.json();
        }).then(function (data) {
            console.log("[map] restoreFiltered() succeeded:", data);
            window.location.reload();
        }).catch(function (error) {
            console.error("[map] restoreFiltered() failed:", error);
            if (button) {
                button.disabled = false;
            }
        });
    }


    /* ================================================
         Polygon select
       ================================================ */

    /* A toggle turns the map into a lasso: click to lay down one
       vertex at a time, drag to sketch several at once, and close
       the shape by clicking the first vertex again or pressing
       Enter. Closing it highlights every pin caught inside and
       opens a popup that reuses save(), the same function the
       per-card and bulk buttons call, so a polygon selection is
       just another way of choosing which ids to include or exclude. */

    function clearRubberBand() {
        if (rubberBand) {
            map.removeLayer(rubberBand);
            rubberBand = null;
        }
    }

    function clearVertexMarkers() {
        vertexMarkers.forEach(function (m) { map.removeLayer(m); });
        vertexMarkers = [];
    }

    function updateRubberBand() {
        clearRubberBand();
        if (vertices.length > 1) {
            rubberBand = L.polyline(vertices, {
                color: GOLD,
                weight: 4,
                dashArray: "1 6",
                lineCap: "round",
                interactive: false
            }).addTo(map);
        }
    }

    /* Grows a little once the shape has enough points to close, so the
       click target that finishes the polygon reads as different from
       its own resting state. Kept small either way. This is a click
       target, not a landmark. */
    function refreshFirstVertexStyle() {
        if (!vertexMarkers.length) {
            return;
        }
        var closable = vertices.length >= 3;
        vertexMarkers[0].setStyle({
            radius: closable ? 6 : 4,
            weight: closable ? 3 : 2
        });
    }

    function updateHint(message) {
        if (!hintEl) {
            return;
        }
        hintEl.hidden = false;
        hintEl.textContent = message;
    }

    /* Brick and "Clear selection", staying that way through however
       many more shapes get drawn or dismissed without a new decision.
       It is a reminder that Exclude/Include actually changed something, until
       it's deliberately cleared by clicking the button itself. Only
       setDrawing() (arming fresh from idle, or exiting) resets this
       back to "Select area" / blue. */
    function markDecided() {
        decided = true;
        if (toggleButton) {
            toggleButton.classList.add("is-decided");
            var label = toggleButton.querySelector(".map-draw-toggle-label");
            if (label) {
                label.textContent = "Clear selection";
            }
            toggleButton.setAttribute("data-tip",
                "Undoes the include/exclude you just made and turns this off.");
        }
    }

    function addVertex(latlng) {
        vertices.push(latlng);

        /* Only the first vertex gets a node, since it doubles as the "click
           here to close" target (see refreshFirstVertexStyle). Every
           later vertex is just a bend in the line; a dot at each one
           clutters a multi-point shape without showing anything the
           line doesn't already. */
        if (vertices.length === 1) {
            var handle = L.circleMarker(latlng, {
                radius: 4,
                weight: 2,
                color: GOLD,
                fillColor: GOLD,
                fillOpacity: 1
            }).addTo(map);
            vertexMarkers.push(handle);
        }

        refreshFirstVertexStyle();
        updateRubberBand();

        updateHint(vertices.length < 3
            ? "Keep going -- need at least 3 points."
            : "Click the first point again, or press Enter, to finish.");
    }

    /* Even-odd ray casting against the polygon's screen-pixel points,
       so the test is exact regardless of how the map projection
       distorts raw lat/lng at this zoom level */
    function pointInPolygon(point, ring) {
        var inside = false;
        for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
            var xi = ring[i].x, yi = ring[i].y;
            var xj = ring[j].x, yj = ring[j].y;
            var crosses = ((yi > point.y) !== (yj > point.y))
                && (point.x < (xj - xi) * (point.y - yi) / (yj - yi) + xi);
            if (crosses) {
                inside = !inside;
            }
        }
        return inside;
    }

    /* The sel object carries both sides of the shape: insideIds/insideExcludedCount
       for what the shape caught, outsideIds/outsideIncludedCount for
       everything else currently on the map. Two genuinely different
       actions, not one toggle:
         Exclude selected: a targeted removal of just what's inside.
         Include selected: isolate to just this area. Keep what's
           inside, exclude everything outside it. This is what "filter
           by drawing an area" turned out to mean in practice, not
           "mark the inside set included" (which is a no-op almost
           everywhere, since a removed place has no pin to catch in the
           first place), but "narrow the whole map down to this shape". */
    function openSelectionPopup(sel) {
        var insideIds = sel.insideIds;
        var outsideIds = sel.outsideIds;
        var count = insideIds.length;
        var insideIncludedCount = count - sel.insideExcludedCount;

        console.log("[map] polygon popup opened:", count, "inside ("
            + insideIncludedCount + " included, " + sel.insideExcludedCount
            + " removed), " + outsideIds.length + " outside ("
            + sel.outsideIncludedCount + " included, "
            + (outsideIds.length - sel.outsideIncludedCount) + " removed)");

        var canExclude = insideIncludedCount > 0;
        var canIsolate = count > 0
            && (sel.outsideIncludedCount > 0 || sel.insideExcludedCount > 0);

        var body = document.createElement("div");
        body.className = "polygon-popup";

        var countLine = document.createElement("p");
        countLine.className = "polygon-popup-count";
        countLine.textContent = count
            ? count.toLocaleString("en-US") + " place" + (count === 1 ? "" : "s") + " in this area."
            : "No places in this area.";
        body.appendChild(countLine);

        /* Rather than ship a button that can only ever silently do
           nothing when clicked, as happened here, only offer the ones
           that can actually change something, with a line explaining
           why the other one isn't there */
        if (count && !canExclude) {
            var excludeNote = document.createElement("p");
            excludeNote.className = "polygon-popup-note";
            excludeNote.textContent = "All already removed -- nothing to take out.";
            body.appendChild(excludeNote);
        }
        if (count && !canIsolate) {
            var isolateNote = document.createElement("p");
            isolateNote.className = "polygon-popup-note";
            isolateNote.textContent = "Already the only places showing.";
            body.appendChild(isolateNote);
        }

        /* No Cancel button. The popup's own close (X) already covers
           that, and a second, redundant way to dismiss it just added
           clutter. Whatever's offered here (only ever a real decision,
           per canExclude/canIsolate above) sits right-aligned on its own. */
        if (canExclude || canIsolate) {
            var actions = document.createElement("div");
            actions.className = "polygon-popup-actions";
            body.appendChild(actions);

            if (canExclude) {
                var excludeButton = document.createElement("button");
                excludeButton.type = "button";
                excludeButton.className = "action is-danger-outline";
                excludeButton.textContent = "Exclude selected";
                excludeButton.setAttribute("data-tip", "Removes just the places inside the shape.");
                excludeButton.addEventListener("click", function () {
                    console.log("[map] Exclude selected clicked, ids:", insideIds);
                    save(insideIds, true);
                    markDecided();
                    map.closePopup();
                });
                actions.appendChild(excludeButton);
            }

            if (canIsolate) {
                var includeButton = document.createElement("button");
                includeButton.type = "button";
                includeButton.className = "action primary";
                includeButton.textContent = "Include selected";
                includeButton.setAttribute("data-tip",
                    "Keeps only the places inside the shape -- removes everything else in view.");
                includeButton.addEventListener("click", function () {
                    console.log("[map] Include selected (isolate) clicked -- "
                        + "including", insideIds.length, "inside,",
                        "excluding", outsideIds.length, "outside");
                    /* Captured before closePopup() below, which triggers
                       resetDraw() and clears shape out from under us */
                    var bounds = shape.getBounds();
                    /* Order matters only for how quickly each half's
                       optimistic UI update lands, not for correctness.
                       Both fire as their own save() call either way */
                    save(insideIds, false);
                    save(outsideIds, true);
                    markDecided();
                    map.closePopup();
                    /* Isolating to an area is exactly the moment the map
                       should stop showing wherever it happened to be
                       sitting before and frame the area you just kept */
                    map.fitBounds(bounds, { padding: [20, 20], maxZoom: 15 });
                });
                actions.appendChild(includeButton);
            }
        }

        L.popup({
            className: "polygon-popup-wrap",
            closeOnClick: false,
            /* No minWidth, letting the popup shrink to whatever the
               button row (or the count line, in the empty state)
               actually needs, rather than forcing extra width that
               just shows up as a gap next to left-aligned content */
            maxWidth: 340
        })
            .setLatLng(shape.getBounds().getCenter())
            .setContent(body)
            .openOn(map);
    }

    function closeShape() {
        if (vertices.length < 3) {
            return;
        }

        var ring = vertices.slice();

        clearRubberBand();
        clearVertexMarkers();

        shape = L.polygon(ring, {
            color: GOLD,
            weight: 4,
            dashArray: "1 6",
            lineCap: "round",
            fillColor: GOLD,
            fillOpacity: 0.12
        }).addTo(map);

        vertices = [];

        var ringPoints = ring.map(function (ll) { return map.latLngToLayerPoint(ll); });
        var selectedIds = [];
        var outsideIds = [];
        var selectedExcludedCount = 0;
        var outsideIncludedCount = 0;

        /* Every marker gets a style pass here, not just the ones caught,
           highlighted inside the shape and faded outside it, so the
           selection reads at a glance instead of by hunting for which
           pins grew slightly. The outside included count is what makes
           "Include selected" (isolate to this area) meaningful, since it's
           what there is to exclude. */
        Object.keys(markers).forEach(function (id) {
            var entry = markers[id];
            var p = map.latLngToLayerPoint(entry.marker.getLatLng());
            if (pointInPolygon(p, ringPoints)) {
                selectedIds.push(parseInt(id, 10));
                if (entry.excluded) {
                    selectedExcludedCount += 1;
                }
                entry.marker.setStyle(styleFor(entry.excluded, true));
            } else {
                outsideIds.push(parseInt(id, 10));
                if (!entry.excluded) {
                    outsideIncludedCount += 1;
                }
                entry.marker.setStyle(dimStyle(entry.excluded));
            }
        });

        activeSelection = selectedIds;
        dimmedOutside = outsideIds;

        console.log("[map] closeShape(): " + Object.keys(markers).length
            + " total markers on the page, " + selectedIds.length
            + " caught inside the shape (" + selectedExcludedCount
            + " of those already removed), " + outsideIds.length
            + " outside (" + outsideIncludedCount + " of those still included).");

        /* The "click the first point to finish" hint no longer applies
           once there's nothing left to finish; the popup's own count
           line takes over as the status message */
        if (hintEl) {
            hintEl.hidden = true;
        }

        openSelectionPopup({
            insideIds: selectedIds,
            insideExcludedCount: selectedExcludedCount,
            outsideIds: outsideIds,
            outsideIncludedCount: outsideIncludedCount
        });
    }

    /* Undoes everything a shape left behind (its rubber band, its
       vertex handles, the finished polygon, and any highlight on the
       markers it caught), so the map is clean whether this runs after
       a decision, a cancel, or the tool being switched off mid-draw */
    function resetDraw() {
        clearRubberBand();
        clearVertexMarkers();
        vertices = [];
        isPressed = false;
        isDraggingPath = false;

        if (shape) {
            map.removeLayer(shape);
            shape = null;
        }

        if (activeSelection) {
            activeSelection.forEach(function (id) {
                var entry = markers[id];
                if (entry) {
                    entry.marker.setStyle(styleFor(entry.excluded, false));
                }
            });
            activeSelection = null;
        }

        if (dimmedOutside) {
            dimmedOutside.forEach(function (id) {
                var entry = markers[id];
                if (entry) {
                    entry.marker.setStyle(styleFor(entry.excluded, false));
                }
            });
            dimmedOutside = null;
        }

        if (drawing) {
            updateHint("Click or drag on the map to start a shape.");
        }
    }

    function setDrawing(on) {
        if (drawing === on) {
            return;
        }

        drawing = on;
        host.classList.toggle("is-drawing", on);
        map.dragging[on ? "disable" : "enable"]();
        map.doubleClickZoom[on ? "disable" : "enable"]();
        map.getContainer().style.touchAction = on ? "none" : "";

        /* Toggling either direction starts a clean slate for the
           brick/"decided" state. Arming fresh has nothing decided
           yet, and exiting shouldn't leave brick lingering on the idle
           "Select area" button */
        decided = false;

        if (toggleButton) {
            toggleButton.classList.toggle("is-active", on);
            toggleButton.classList.remove("is-decided");
            toggleButton.setAttribute("aria-pressed", on ? "true" : "false");

            /* The label stays "Select area" through the whole armed-but-
               undecided phase (drawing, or reviewing a closed shape's
               popup), since you're still in the middle of selecting an
               area, not yet at a point where clicking this would clear
               anything. Only markDecided() flips it to "Clear
               selection"; only getting here resets it back. */
            var label = toggleButton.querySelector(".map-draw-toggle-label");
            if (label) {
                label.textContent = "Select area";
            }
            toggleButton.setAttribute("data-tip",
                "Draw a shape on the map to include or exclude everything inside it.");
        }

        map.closePopup();
        resetDraw();

        if (!on && hintEl) {
            hintEl.hidden = true;
        }
    }

    function setupPolygonSelect() {
        /* A closed, six-point loop rather than a real lasso glyph,
           simpler to keep crisp at 15px, and reads clearly as "draw a
           shape" either way */
        var LASSO_ICON =
            '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">'
            + '<path d="M12 3 21 9 18 20 6 20 3 9Z"/></svg>';

        var DrawControl = L.Control.extend({
            options: { position: "topright" },
            onAdd: function () {
                var container = L.DomUtil.create("div", "map-draw-control");

                toggleButton = L.DomUtil.create(
                    "button", "action map-draw-toggle", container
                );
                toggleButton.type = "button";
                toggleButton.setAttribute("aria-pressed", "false");
                toggleButton.setAttribute("data-tip",
                    "Draw a shape on the map to include or exclude "
                    + "everything inside it.");
                toggleButton.innerHTML = LASSO_ICON
                    + '<span class="map-draw-toggle-label">Select area</span>';

                hintEl = L.DomUtil.create("p", "map-draw-hint", container);
                hintEl.hidden = true;
                hintEl.setAttribute("aria-live", "polite");

                /* Otherwise a click on the button itself would also
                   register as a map mousedown and drop a stray vertex */
                L.DomEvent.disableClickPropagation(container);
                L.DomEvent.on(toggleButton, "click", function () {
                    if (decided) {
                        /* "Clear selection" here means undo what
                           Exclude/Include just did to the database, not
                           just reset the drawing UI. See
                           restoreFiltered() above for why that has to be
                           a real server round trip rather than a client-
                           side patch */
                        console.log("[map] Clear selection clicked after a"
                            + " decision -- restoring via restoreFiltered()");
                        restoreFiltered(toggleButton);
                        return;
                    }
                    setDrawing(!drawing);
                });

                return container;
            }
        });

        new DrawControl().addTo(map);

        map.on("mousedown", function (e) {
            /* Pause while a shape is closed and waiting on a decision,
               so a stray click doesn't start a second one underneath
               the open popup */
            if (!drawing || activeSelection) {
                return;
            }
            isPressed = true;
            isDraggingPath = false;
            pressStart = e.containerPoint;
            pressLatLng = e.latlng;
            lastSample = e.containerPoint;
        });

        map.on("mousemove", function (e) {
            if (!drawing || !isPressed) {
                return;
            }

            var moved = e.containerPoint.distanceTo(pressStart);

            if (!isDraggingPath && moved > DRAG_THRESHOLD) {
                isDraggingPath = true;
                addVertex(pressLatLng);
                lastSample = pressStart;
            }

            if (isDraggingPath
                    && e.containerPoint.distanceTo(lastSample) > SAMPLE_MIN_DIST) {
                addVertex(e.latlng);
                lastSample = e.containerPoint;
            }
        });

        map.on("mouseup", function (e) {
            if (!drawing || !isPressed) {
                return;
            }
            isPressed = false;

            /* A drag traces its own points as it moves; releasing
               finishes the shape once there's enough of them */
            if (isDraggingPath) {
                isDraggingPath = false;
                if (vertices.length >= 3) {
                    closeShape();
                }
                return;
            }

            /* A plain click: close the shape if it landed back on the
               first vertex, otherwise it's just the next point */
            if (vertices.length >= 3 && e.containerPoint.distanceTo(
                    map.latLngToContainerPoint(vertices[0])) <= CLOSE_RADIUS) {
                closeShape();
                return;
            }

            addVertex(e.latlng);
        });

        map.on("popupclose", function (e) {
            if (e.popup && e.popup.options.className === "polygon-popup-wrap") {
                resetDraw();
            }
        });
    }

    document.addEventListener("keydown", function (event) {
        if (!drawing) {
            return;
        }

        if (event.key === "Escape") {
            map.closePopup();
            resetDraw();
        } else if (event.key === "Enter" && vertices.length >= 3) {
            closeShape();
        }
    });


    view.addEventListener("click", function (event) {
        /* The per-card trash icon is a real form now (see map.html /
           no_pin.html and applyState() above), so a click on it is a
           normal form submit, caught by the document-level listener
           in the "Confirm modal" section of this file, not here */

        var pinButton = event.target.closest("[data-focus-pin]");
        if (pinButton) {
            var owner = pinButton.closest(".place-card");
            focusPin(parseInt(owner.getAttribute("data-place-id"), 10));
            return;
        }

        /* The "Undo selection" / "Exclude all shown" buttons below the
           map that used to live here are gone. Select area's own
           toggle button covers the same "undo what I just did" ground
           (see restoreFiltered() and its "Clear selection" caller
           above), and a broad "exclude everything currently showing"
           action with no confirm step was too easy to hit by accident */
    });
}());


/* ========================================================================
     Empty results notice
   ======================================================================== */

/* Trips whenever the filters, a search term, or an Update box came back
   with nothing. See the data-results-empty flag [data-mapview] lands
   on in map.html. The map above stays up with no pins on it rather than
   getting replaced with a page of text (see the map-init section
   further up); this modal is what actually tells you why. Markup and
   styling for the shell (.notice-overlay / .notice-modal) live in
   map.html and components.css. This is just open/close/dismiss
   wiring, the same shape as the confirm modal's further down minus its
   Cancel/danger half, since there's nothing to decide here, just
   something to read and close. */

(function () {
    "use strict";

    var view = document.querySelector("[data-mapview]");
    var overlay = document.getElementById("empty-results-notice");

    if (!view || !overlay || view.dataset.resultsEmpty !== "1") {
        return;
    }

    var dismissButton = overlay.querySelector("[data-notice-dismiss]");

    function closeModal() {
        overlay.hidden = true;
    }

    overlay.hidden = false;
    dismissButton.focus();

    dismissButton.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (event) {
        if (event.target === overlay) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !overlay.hidden) {
            closeModal();
        }
    });
}());


/* ========================================================================
     Listing pin map
   ======================================================================== */

/* The detail page's little map: one place, one pin, no filters. Only
   rendered when the place has a trusted location (the template makes
   that call), so this never draws a guessed pin. Styled to match the
   map view's in-collection pins. */

(function () {
    "use strict";

    var host = document.getElementById("listing-map");

    if (!host || typeof L === "undefined") {
        return;
    }

    var lat = parseFloat(host.getAttribute("data-lat"));
    var lng = parseFloat(host.getAttribute("data-lng"));

    if (isNaN(lat) || isNaN(lng)) {
        return;
    }

    /* scrollWheelZoom starts off so scrolling the page past the map
       never hijacks into a zoom, and setupWheelZoom() below is what turns
       it selectively back on, matching the collection map's behavior.
       wheelPxPerZoomLevel matches the collection map's own slower value
       too, so a Ctrl/Cmd-scroll or trackpad pinch feels the same on
       both maps. */
    var map = L.map(host, {
        scrollWheelZoom: false,
        wheelPxPerZoomLevel: 120
    }).setView([lat, lng], 15);

    /* Drops Leaflet's "Leaflet | (flag)" prefix, same as the collection
       map. See the comment there for why this needs setPrefix() rather
       than a map option */
    map.attributionControl.setPrefix(false);

    addBaseTiles(map);

    L.circleMarker([lat, lng], {
        radius: 9,
        weight: 2,
        color: "#1D3557",
        fillColor: "#1D3557",
        fillOpacity: 0.65
    }).addTo(map);

    setupWheelZoom(map);
}());


/* ========================================================================
     Tooltips
   ======================================================================== */

/* One bubble, portaled onto <body> and positioned by JS. A CSS ::after
   bubble cannot measure the space left before a container edge, so it
   overflows at some trigger positions and not others. This measures and
   clamps, keeping a 10px margin on all four sides, and flips above the
   trigger rather than running off the bottom.

   Delegated on document, so controls the app rebuilds are covered with
   no per-element wiring. */

(function () {
    "use strict";

    var MARGIN = 10;   // Required clear space from every container edge
    var GAP = 8;       // Space between the trigger and the bubble

    var bubble = null;
    var current = null;


    function ensureBubble() {
        if (bubble) {
            return bubble;
        }

        bubble = document.createElement("div");
        bubble.className = "tip";
        bubble.setAttribute("role", "tooltip");
        bubble.hidden = true;
        document.body.appendChild(bubble);

        return bubble;
    }


    /**
     * Places the bubble beside its trigger, clamped inside the nearest
     * meaningful box so it never bleeds past a card or the viewport
     */
    function position(target) {
        var tip = ensureBubble();
        var r = target.getBoundingClientRect();

        /* Clamp to the card or panel the trigger sits in, intersected with
           the viewport, rather than to whatever narrow strip contains it.
           The options menu's panel comes first: it floats over the page,
           so a bubble from inside it has to stay inside it on all four
           sides, not just left and right. */
        var box = target.closest(".options-panel, .card, .picker-bucket, .wrap");
        var rect = box ? box.getBoundingClientRect() : null;
        var inPanel = Boolean(box && box.classList.contains("options-panel"));

        var minLeft = Math.max(MARGIN, rect ? rect.left + MARGIN : MARGIN);
        var maxRight = Math.min(window.innerWidth - MARGIN,
                                rect ? rect.right - MARGIN : window.innerWidth - MARGIN);
        var minTop = Math.max(MARGIN, inPanel ? rect.top + MARGIN : MARGIN);
        var maxBottom = Math.min(window.innerHeight - MARGIN,
                                 inPanel ? rect.bottom - MARGIN : window.innerHeight - MARGIN);

        /* A bubble wider than the room it has is narrowed to fit rather
           than left to spill past the edge. Reset first so a narrow
           container last time does not cap a roomier one now. */
        tip.style.maxWidth = "";
        if (tip.offsetWidth > maxRight - minLeft) {
            tip.style.maxWidth = (maxRight - minLeft) + "px";
        }

        var tw = tip.offsetWidth;
        var th = tip.offsetHeight;

        // Prefer below, flip above when it would run off the bottom
        var top = r.bottom + GAP;
        if (top + th > maxBottom) {
            top = r.top - GAP - th;
        }

        /* Still too tall either way (a long tip near the middle of a
           short panel): keep it inside the bottom edge */
        top = Math.min(top, maxBottom - th);

        var left = r.left + r.width / 2 - tw / 2;
        left = Math.max(minLeft, Math.min(left, maxRight - tw));

        tip.style.top = Math.max(minTop, top) + "px";
        tip.style.left = left + "px";
    }


    function show(target) {
        /* The Disable tooltips toggle (see its own section further down)
           sets this on <html>. Checked here, once, rather than each
           trigger unwiring itself, so flipping the switch takes effect
           on the very next hover with nothing else to coordinate. */
        if (document.documentElement.classList.contains("tooltips-disabled")) {
            return;
        }

        /* A touch device has no real hover, so this is what a tap that
           lingers even a moment used to fire the touch handler below and
           pop a bubble nobody asked for. On a phone, that's most taps.
           matchMedia rather than a width check: a touch tablet in
           landscape can be wider than any phone breakpoint and still
           has no hover, and this is about the input, not the layout. */
        if (window.matchMedia && window.matchMedia("(hover: none)").matches) {
            return;
        }

        var text = target.getAttribute("data-tip");

        if (!text) {
            return;
        }

        /* A summary's bubble hangs directly below it, which is exactly
           where its own panel opens. Once the panel is open it explains
           itself far better than the bubble did, so the tip is for the
           closed state only. */
        var owner = target.closest("details");

        if (target.tagName === "SUMMARY" && owner && owner.open) {
            return;
        }

        var tip = ensureBubble();
        tip.textContent = text;
        tip.hidden = false;

        // Measure with the real text in place, then position
        tip.style.left = "-9999px";
        tip.style.top = "0";
        position(target);

        current = target;
    }


    function hide() {
        if (bubble) {
            bubble.hidden = true;
        }
        current = null;
    }


    document.addEventListener("mouseover", function (event) {
        var target = event.target.closest("[data-tip]");
        if (target && target !== current) {
            show(target);
        }
    });

    document.addEventListener("mouseout", function (event) {
        var target = event.target.closest("[data-tip]");
        if (target && target === current) {
            hide();
        }
    });

    // Keyboard users get the same bubble
    document.addEventListener("focusin", function (event) {
        var target = event.target.closest("[data-tip]");
        if (target) {
            show(target);
        }
    });

    document.addEventListener("focusout", hide);

    /* Opening a panel pulls the bubble that is already up. toggle does
       not bubble, hence the capture phase. */
    document.addEventListener("toggle", function (event) {
        if (event.target.tagName === "DETAILS" && event.target.open) {
            hide();
        }
    }, true);

    /* No touch long-press handler here on purpose. There used to be one
       (show the bubble on a hold, without triggering the control), but
       on a phone even a normal tap lingers long enough to fire it.
       Every tap on every button popped a tooltip, which is exactly the
       "blasted with tooltips" a touch device should never do. The
       hover: none check in show() above is what actually turns tooltips
       off on touch; removing this handler just stops it doing the work
       of triggering a bubble that show() would immediately refuse
       anyway. */

    // A stranded bubble reads as a bug, so drop it whenever things move
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") { hide(); }
    });
}());


/* ========================================================================
     An info-icon inside a <summary> doesn't toggle it
   ======================================================================== */

/* Include and Exclude's .info-icon (see app.css) sits inside their own
   <summary>, which is already a click target. Clicking anywhere in a
   summary, including its descendants, is what opens or closes the
   <details> by default. Without this, tapping the icon to read its
   tooltip would also fire that open/close, the two purposes fighting
   over the same click. preventDefault() on the click, before the
   browser gets to its own default handling, is what stops the toggle;
   the icon still gets its hover/focus tooltip exactly as before, since
   nothing here touches mouseover or focusin. */

(function () {
    "use strict";

    document.addEventListener("click", function (event) {
        var icon = event.target.closest(".info-icon");

        if (icon && icon.closest("summary")) {
            event.preventDefault();
        }
    });
}());


/* ========================================================================
     The Include and Exclude dropdowns
   ======================================================================== */

/* Filters the options as you type, so finding one of 82 lists does not
   mean scrolling past all of them. Also closes the panel on an outside
   click, which a bare <details> does not do on its own, and closes the
   other one when you open one, since two open panels overlap.

   Written for a list of dropdowns rather than one: Include and Exclude
   are the same control twice, and Exclude simply has no search box. */

(function () {
    "use strict";

    var dropdowns = Array.prototype.slice.call(
        document.querySelectorAll("[data-filter-dropdown]")
    );

    if (!dropdowns.length) {
        return;
    }

    dropdowns.forEach(function (dropdown) {
        setupDropdown(dropdown);

        // Opening one closes the other, so their panels never overlap
        dropdown.addEventListener("toggle", function () {
            if (!dropdown.open) {
                return;
            }
            dropdowns.forEach(function (other) {
                if (other !== dropdown) {
                    other.open = false;
                }
            });
        });
    });

    document.addEventListener("click", function (event) {
        dropdowns.forEach(function (dropdown) {
            if (dropdown.open && !dropdown.contains(event.target)) {
                dropdown.open = false;
            }
        });
    });

    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape") {
            return;
        }
        dropdowns.forEach(function (dropdown) {
            dropdown.open = false;
        });
    });

    /**
     * Hides whatever a search has emptied out, so typing "exercise"
     * drops "What it is" along with the rows under it rather than
     * leaving a label sitting over empty space, and on the All tab,
     * drops the whole Lists section (heading, dotted rule and all)
     * rather than leaving a stray divider above nothing.
     *
     * Covers two levels: a tag subgroup, whose rows run until the next
     * [data-group]; and a whole [data-filter-pane], which is emptied
     * the moment every .dropdown-row inside it is hidden. Hiding the
     * pane itself (not just its [data-section-title]) is what pulls
     * the sibling divider rule with it. See the [data-filter-pane]
     * sibling-combinator rule in app.css.
     *
     * A pane with no rows at all has nothing for the search to empty, so
     * it is left alone either way. A pane that MIXES rows with other
     * kinds of controls (Preferences, where Location's rows sit
     * alongside the Cost slider and Experience's toggles) is also left
     * alone at the whole-pane level: collapsing the entire pane because a
     * search happened to empty out Location would wrongly take Cost and
     * Experience down with it. Location's own [data-group] heading still
     * collapses correctly on its own, from the loop above.
     *
     * Args:
     *     dropdown (Element): The <details> the search box lives in
     */
    function hideEmptyHeadings(dropdown) {
        Array.prototype.forEach.call(
            dropdown.querySelectorAll("[data-group]"),
            function (heading) {
                var node = heading.nextElementSibling;
                var any = false;

                while (node && !node.hasAttribute("data-group")) {
                    if (node.classList.contains("dropdown-row")
                            && !node.classList.contains("is-hidden")) {
                        any = true;
                        break;
                    }
                    node = node.nextElementSibling;
                }

                heading.classList.toggle("is-hidden", !any);
            }
        );

        Array.prototype.forEach.call(
            dropdown.querySelectorAll("[data-filter-pane]"),
            function (pane) {
                var rows = pane.querySelectorAll(".dropdown-row");

                if (!rows.length
                        || pane.querySelector(".toggle-switch, .price-filter")) {
                    return;
                }

                var any = Array.prototype.some.call(rows, function (row) {
                    return !row.classList.contains("is-hidden");
                });

                pane.classList.toggle("is-hidden", !any);
            }
        );
    }

    /**
     * Wires one dropdown's type-to-filter box, when it has one.
     *
     * Args:
     *     dropdown (Element): The <details> holding the panel
     */
    function setupDropdown(dropdown) {
    var search = dropdown.querySelector("[data-dropdown-search]");

    if (search) {
        search.addEventListener("input", function () {
            var needle = search.value.trim().toLowerCase();
            var rows = dropdown.querySelectorAll(".dropdown-row");

            Array.prototype.forEach.call(rows, function (row) {
                var label = (row.getAttribute("data-label") || "").toLowerCase();

                /* A ticked row always stays visible, so a search can never
                   hide something you have already chosen */
                var checked = row.querySelector("input").checked;
                row.classList.toggle(
                    "is-hidden", Boolean(needle) && !checked
                        && label.indexOf(needle) === -1
                );
            });

            hideEmptyHeadings(dropdown);
        });

        // Typing should not be swallowed by the summary's toggle handling
        search.addEventListener("keydown", function (event) {
            if (event.key === " ") {
                event.stopPropagation();
            }
        });
    }
    }
}());


/* ========================================================================
     The options menu
   ======================================================================== */

/* Every search and filter option sits behind the sliders button beside
   Go: the three search switches, Use my location, and one filter
   dropdown that works on whichever side the Include/Exclude switch is
   set to. Both dropdowns stay in the form,
   only one shows, so a tick made on the hidden side still submits and
   keeps its chip.

   Closes on an outside click or Escape, which a bare <details> does not
   do on its own. The gold dot on the button tracks the search switches
   as they flick, since those are the one applied setting with no chip
   in the well to show for it. */

(function () {
    "use strict";

    var menu = document.querySelector("[data-options-menu]");

    if (!menu) {
        return;
    }

    var sideButtons = menu.querySelectorAll("[data-filter-side]");
    var dropdowns = menu.querySelectorAll("[data-filter-dropdown][data-side]");

    /**
     * Shows the dropdown for one side and hides the other.
     *
     * Args:
     *     side (str): "in" for Include or "out" for Exclude
     */
    function showSide(side) {
        Array.prototype.forEach.call(sideButtons, function (button) {
            var active = button.getAttribute("data-filter-side") === side;

            button.classList.toggle("is-active", active);
            button.setAttribute("aria-pressed", active ? "true" : "false");
        });

        Array.prototype.forEach.call(dropdowns, function (dropdown) {
            var shown = dropdown.getAttribute("data-side") === side;

            dropdown.hidden = !shown;

            /* Switching sides is asking for that side's options, so it
               opens; the side you left closes rather than sitting open
               out of sight */
            dropdown.open = shown;
        });
    }

    Array.prototype.forEach.call(sideButtons, function (button) {
        button.addEventListener("click", function (event) {
            /* The dropdown section closes an open dropdown on any click
               outside it, and this click is outside the one it is about
               to open, so it stops here */
            event.stopPropagation();
            showSide(button.getAttribute("data-filter-side"));
        });
    });

    document.addEventListener("click", function (event) {
        if (menu.open && !menu.contains(event.target)) {
            menu.open = false;
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && menu.open) {
            menu.open = false;
            menu.querySelector("summary").focus();
        }
    });

    /* The panel's own close button (see .options-close in map.html). A
       <details> has no declarative way to close itself, so this is the
       one place that sets .open = false directly rather than relying on
       the outside-click/Escape handlers above. Same focus return as
       Escape, since this is just another way of asking for the same
       thing. */
    var closeButton = menu.querySelector("[data-options-close]");

    if (closeButton) {
        closeButton.addEventListener("click", function () {
            menu.open = false;
            menu.querySelector("summary").focus();
        });
    }

    /* Keeps the dot honest while the box is empty, when flicking a
       switch saves it for the next search rather than reloading */
    var summary = menu.querySelector("summary");
    var modes = menu.querySelectorAll("[data-search-mode]");

    /**
     * Reports whether any of the three search switches is on.
     *
     * Returns:
     *     bool: True when Match case, whole word, or regex is ticked
     */
    function anyModeOn() {
        return Array.prototype.some.call(modes, function (mode) {
            return mode.checked;
        });
    }

    /**
     * Adds or removes the dot on the options button to match the switches.
     */
    function updateDot() {
        var dot = summary.querySelector(".options-dot");

        if (anyModeOn() && !dot) {
            dot = document.createElement("span");
            dot.className = "options-dot";
            dot.setAttribute("aria-hidden", "true");
            summary.appendChild(dot);
        } else if (!anyModeOn() && dot) {
            dot.parentNode.removeChild(dot);
        }
    }

    Array.prototype.forEach.call(modes, function (box) {
        box.addEventListener("change", updateDot);
    });

    /* Advanced: off by default, and the three switches only show under
       it. Turning it on holds for the rest of this visit, so a filter
       tick's reload doesn't fold it away, and every fresh visit starts
       off again. It also comes up on by itself (see map.html) whenever a
       switch is already on. sessionStorage, not localStorage: the first
       version remembered "on" in localStorage, where it never expired,
       so one tap left it on for every later visit, the same trap Use
       my location fell into. */
    var advanced = menu.querySelector("[data-advanced-toggle]");
    var advancedModes = menu.querySelector("[data-advanced-modes]");
    var ADVANCED_KEY = "treks:advanced-search";

    /* Clears the never-expiring copy the first version left behind, so
       any browser holding one starts off again */
    try {
        window.localStorage.removeItem(ADVANCED_KEY);
    } catch (_) {
        /* Nothing to clear when storage is blocked */
    }

    if (advanced && advancedModes) {
        try {
            if (window.sessionStorage.getItem(ADVANCED_KEY) === "on") {
                advanced.checked = true;
                advancedModes.hidden = false;
            }
        } catch (_) {
            /* Storage blocked reads as the default, which is off */
        }

        advanced.addEventListener("change", function () {
            advancedModes.hidden = !advanced.checked;

            try {
                if (advanced.checked) {
                    window.sessionStorage.setItem(ADVANCED_KEY, "on");
                } else {
                    window.sessionStorage.removeItem(ADVANCED_KEY);
                }
            } catch (_) {
                /* Not remembering is a smaller problem than not working */
            }

            if (advanced.checked || !anyModeOn()) {
                return;
            }

            /* Off means a plain keyword search again, so the switches go
               off with it rather than staying applied out of sight. With
               something in the box that is a new search, run like Go. */
            Array.prototype.forEach.call(modes, function (mode) {
                mode.checked = false;
            });
            updateDot();

            var text = document.querySelector(".search-input");
            if (text && text.value.trim()) {
                menu.dispatchEvent(new CustomEvent("search:rerun", {bubbles: true}));
            }
        });
    }
}());


/* ========================================================================
     The basemap
   ======================================================================== */

/* Esri's World Topo Map rather than standard OpenStreetMap or the old
   Light Gray Canvas. OSM's default palette (green parks, yellow roads,
   blue water) was the loudest thing on the page and fought the navy
   pins for attention, so this app switched to a near-silent gray canvas
   with no colour of its own. That erased water and parks entirely, which
   is its own kind of loss on a map of city neighbourhoods. Topo Map is
   the middle ground: earth-toned land, green parks, blue water, but no
   yellow highways or building fills, so it stays calmer than plain OSM
   while giving the geography back its colour.

   One layer, not two. Topo Map ships its labels baked into the same
   tiles as the land colour, unlike the old Light Gray Canvas, which
   shipped the canvas and the place names as separate products.

   CARTO Positron is the other well-known light basemap with muted green
   parks and blue water, and was tried here first, but it now stamps
   every tile "API KEY REQUIRED" unless you register. Esri's is free,
   needs no key, and asks only for the attribution below. */

function addBaseTiles(map) {
    /* The URL is written out rather than built from a shared prefix
       constant: the two maps that call this are inside IIFEs that run
       earlier in this file than a top-level var assignment does, so the
       prefix would still be undefined by the time they asked for tiles.
       A function declaration hoists whole; a var's value does not.

       Esri orders its tile path z/y/x, not the z/x/y almost everything
       else uses. Swapping them silently serves the wrong part of the world. */
    return L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/"
        + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        {
            maxZoom: 16,
            attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, "
                + "FAO, NOAA, USGS, &copy; OpenStreetMap contributors, "
                + "and the GIS User Community"
        }
    ).addTo(map);
}


/* ========================================================================
     Zooming a map without the +/- buttons
   ======================================================================== */

/* The +/- buttons and pinch (on touch, unlocked from the start; see
   Leaflet's own default touchZoom) were never the whole story on
   mobile. Desktop had no matching "just works" gesture: scrollWheelZoom
   starts disabled on both maps in this file, on purpose, so scrolling
   the page past a map never hijacks into a zoom, and the old fix (a
   click on the map permanently re-enabled it) needed a click no touch
   gesture ever needed, which is the asymmetry that prompted this.

   This is Google Maps' own answer to the same problem: hold Ctrl (or
   Cmd works too, functionally, though the hint below only mentions
   Ctrl to match Google's own copy) and scroll to zoom; a plain scroll
   still scrolls the page, exactly as before. The one piece that makes
   this free on a trackpad (no key actually held down for it) is
   that every browser delivers a genuine pinch gesture as a wheel event
   with ctrlKey already set to true, with no real keydown involved, so
   checking event.ctrlKey on the wheel event itself catches a literal
   held Ctrl key AND a pinch in one read, no separate gesture-tracking
   needed.

   scrollWheelZoom stays permanently disabled; this function's own wheel
   listener switches Leaflet's built-in handler on for exactly the
   events it should act on and off for the rest, so Leaflet's own
   zoom-around-cursor math still does the actual zooming. This file
   only ever decides whether that math gets to run for a given event. */

/**
 * Wires a map to zoom on Ctrl/Cmd + scroll (and a trackpad pinch),
 * showing a brief hint over the map on a plain scroll instead.
 *
 * Args:
 *     map (L.Map): A map constructed with scrollWheelZoom: false. This
 *         is what turns it selectively back on.
 */
function setupWheelZoom(map) {
    var container = map.getContainer();
    var hint = null;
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

    /* Not passive: a plain scroll needs to keep scrolling the page (the
       default browser action), but a Ctrl/Cmd-held one needs that same
       default action stopped before it reaches the map, or the page
       would scroll AND the map would zoom on every tick */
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


/* ========================================================================
     The search-box switches
   ======================================================================== */

/* Match case, whole word, and regex re-run the search the moment they
   are flicked, rather than waiting for Go. They only mean anything with
   something in the box, so an empty box leaves them alone. They live in
   the options menu now (see map.html), which comes back open after the
   reload (?open=opts), so flicking a second one is right where you
   left it. */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");

    if (!form) {
        return;
    }

    Array.prototype.forEach.call(
        form.querySelectorAll("[data-search-mode]"),
        function (box) {
            box.addEventListener("change", function () {
                var text = form.querySelector(".search-input");

                /* Handed to the "Applying a filter" section below, which
                   runs it exactly like Go (Near me dropped, same
                   cleaned-up URL) but reopens the options menu */
                if (text && text.value.trim()) {
                    form.dispatchEvent(new CustomEvent("search:rerun", {bubbles: true}));
                }
            });
        }
    );
}());


/* ========================================================================
     The sort toggle
   ======================================================================== */

/* The Sort switch enables/disables the By and Order selects beneath it
   (hidden AND disabled while off, so an unchanged-but-hidden select
   can't still ride along in the form, the same reasoning Advanced's
   three switches never needed since an unchecked checkbox already
   drops out of FormData on its own). Every change here, the switch
   itself or either select, re-runs the moment it happens, the same as
   the search-mode switches above, except there's no "only means
   something with text in the box" guard: Sort always means something,
   and dropping Near me for it would be wrong too, since distance still
   wins over whatever order is picked, same as it already wins over the
   plain A-to-Z default. See the "Applying a filter" section below for
   where options:rerun lands. */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");
    var enable = form && form.querySelector("[data-sort-enable]");
    var fields = form && form.querySelector("[data-sort-fields]");
    var bySelect = form && form.querySelector("[data-sort-by]");
    var dirSelect = form && form.querySelector("[data-sort-dir]");

    if (!enable || !fields || !bySelect || !dirSelect) {
        return;
    }

    /* Order's own sensible default for whichever By is picked:
       Alphabetical reads best ascending, Count and Date added both
       read best biggest/newest first. Applied every time By changes,
       not just the first time Sort is switched on, so picking a
       different By always starts at its own natural order instead of
       carrying over whatever Order was set for the last one. */
    var DEFAULT_DIR = {count: "desc", name: "asc", date: "desc"};

    function rerun() {
        form.dispatchEvent(new CustomEvent("options:rerun", {bubbles: true}));
    }

    enable.addEventListener("change", function () {
        fields.hidden = !enable.checked;
        bySelect.disabled = !enable.checked;
        dirSelect.disabled = !enable.checked;

        /* Switching Sort back on always starts at Count/Desc, the same
           default the panel itself opens on, rather than remembering
           whatever was picked the last time it was on this session. */
        if (enable.checked) {
            bySelect.value = "count";
            dirSelect.value = "desc";
        }

        rerun();
    });

    bySelect.addEventListener("change", function () {
        dirSelect.value = DEFAULT_DIR[bySelect.value] || "desc";
        rerun();
    });

    dirSelect.addEventListener("change", rerun);
}());


/* ========================================================================
     The Sort + Near me notice
   ======================================================================== */

/* .sort-near-notice (see map.html) only makes sense while Sort and Near
   me are both on. Its starting state is rendered server-side from
   sort_by/near_value, but flipping either switch off goes through its
   own short debounce before the reload that would re-render it lands
   (see clearNearMe() above and the Sort switch's own handler above),
   so left alone the notice would sit there, stale, for a beat after
   the switch under it has already turned off. Hiding it here the
   moment either switch's checked state goes false closes that gap;
   nothing re-shows it early, since turning a switch back on still
   needs the reload to confirm Near me actually landed a fix. */

(function () {
    "use strict";

    var sortEnable = document.querySelector("[data-sort-enable]");
    var nearToggle = document.querySelector("[data-near-me-toggle]");
    var notice = document.querySelector("[data-sort-near-notice]");

    if (!sortEnable || !nearToggle || !notice) {
        return;
    }

    function hideIfEitherIsOff() {
        if (!sortEnable.checked || !nearToggle.checked) {
            notice.hidden = true;
        }
    }

    sortEnable.addEventListener("change", hideIfEitherIsOff);
    nearToggle.addEventListener("change", hideIfEitherIsOff);
}());


/* ========================================================================
     Applying a filter
   ======================================================================== */

/* Ticking a filter applies it. That is the whole point of this section,
   and it is a fix rather than a feature: before the filter dropdowns
   existed, the exclusions were plain links that navigated the moment you
   clicked one, and the active-filter chips were links that navigated to
   drop one. Turning both into checkboxes behind an Apply button meant a
   tick did nothing at all until you found and pressed Apply, while the
   chip still appeared in the well the instant you ticked, which reads as
   "this is on". Ticking and having nothing happen is the bug.

   Ticks are debounced rather than submitted one at a time, so ticking
   three tags in a row is one navigation carrying all three rather than
   three page loads racing each other. The dropdown you were working in
   reopens (?open=in / ?open=out) scrolled back to where you left it, so
   applying does not cost you your place in a long list.

   The Apply buttons stay: after a debounced tick they are a no-op, which
   is the right kind of no-op, since pressing the button that says Apply when
   everything is already applied should do nothing surprising.

   Both paths build the target URL from the form's own state and navigate
   to it, rather than performing a native form submit. Composing the query
   string ourselves and handing the browser a plain URL keeps one clear
   seam between "the fields say X" and "the address bar says X", with no
   implicit form-submission machinery in between; FormData also reads
   every field directly rather than mutating the DOM (disabling empty
   fields) beforehand and hoping the browser picks up the result.

   Implicit submission (Enter in the search box or in a dropdown's
   type-to-filter box) still lands here: invoking a form's default submit
   button is specified as clicking it, so Enter fires the same click
   handler on the top "Go". */

(function () {
    "use strict";

    var form = document.querySelector("[data-search-form]");

    if (!form) {
        return;
    }

    /* Long enough to gather a quick run of ticks into one navigation,
       short enough that a single tick still feels like it took effect
       immediately */
    var TICK_DELAY = 400;

    var SCROLL_KEY = "treks:dropdown-scroll";
    var pending = null;

    /**
     * Reads the form's current state into a query string.
     *
     * FormData already does the right thing for us: a disabled field is
     * left out, and an unchecked checkbox or radio was never in there in
     * the first place. All that is left to decide is dropping a field
     * that is present but blank (an empty search box, an untouched price
     * bound). When nothing survives, the result is empty and apply()
     * lands on a bare "/".
     *
     * A control mirrored on both sides (Include free has a copy in each
     * dropdown's Cost block) would otherwise land in the URL twice, so
     * a name and value pair already added is skipped. The server reads
     * every one of these as a set, so a repeat never meant anything.
     *
     * Returns:
     *     URLSearchParams: The cleaned-up query string to navigate to
     */
    function paramsFromForm() {
        var params = new URLSearchParams();

        /* FormData's entries() is an iterator, not an array-like. It
           has no .length, so Array.prototype.forEach.call() on it (the
           pattern used everywhere else in this file for NodeLists)
           silently iterates zero times instead of throwing. A plain
           for...of is what actually walks it. */
        for (var entry of new FormData(form).entries()) {
            var value = entry[1];

            if (typeof value === "string" && value !== ""
                    && params.getAll(entry[0]).indexOf(value) === -1) {
                params.append(entry[0], value);
            }
        }

        return params;
    }

    /**
     * Navigates to the form's current state.
     *
     * Args:
     *     reopen (str): "in" or "out" to reopen the options menu with
     *         that dropdown open on the next page, "opts" to reopen the
     *         menu alone, or null to leave everything closed
     */
    function apply(reopen) {
        var params = paramsFromForm();

        /* Nothing left applied means a bare "/", which on its own reads
           as a cold open and starts Use my location. The one-landing
           flag (see CLEARED_KEY in the Near me section) says this one
           is a deliberate clear instead. */
        if (!params.toString()) {
            try {
                window.sessionStorage.setItem("treks:cleared-filters", "1");
            } catch (_) {
                /* Without storage, the landing starts Use my location */
            }
        }

        if (reopen) {
            params.set("open", reopen);
            stashScroll(reopen);
        }

        var qs = params.toString();

        window.location.href =
            (form.getAttribute("action") || window.location.pathname)
            + (qs ? "?" + qs : "");
    }

    /**
     * Remembers how far down the open dropdown is scrolled, so the panel
     * comes back where you left it rather than at the top.
     *
     * Args:
     *     side (str): "in" or "out", the dropdown being reopened
     */
    function stashScroll(side) {
        var open = form.querySelector(".filter-dropdown[open] .dropdown-scroll");

        try {
            window.sessionStorage.setItem(
                SCROLL_KEY, JSON.stringify({side: side, top: open ? open.scrollTop : 0})
            );
        } catch (_) {
            /* Private mode and a full quota both throw here. Losing the
               scroll position is a smaller problem than not applying. */
        }
    }

    /**
     * Puts a reopened dropdown back where it was scrolled to
     */
    function restoreScroll() {
        var saved;

        try {
            saved = JSON.parse(window.sessionStorage.getItem(SCROLL_KEY) || "null");
            window.sessionStorage.removeItem(SCROLL_KEY);
        } catch (_) {
            return;
        }

        if (!saved || !saved.top) {
            return;
        }

        var open = form.querySelector(".filter-dropdown[open] .dropdown-scroll");

        if (open) {
            open.scrollTop = saved.top;
        }
    }

    /**
     * Drops the Near me filter, same effect as a second tap on the Near
     * me button itself (see clearNearMe() in that section), duplicated
     * here rather than shared across the two closures, since each
     * behavior in this file owns its own scope and neither reaches into
     * the other's variables.
     *
     * Searching by text and Near me are two different ways of finding a
     * place (one asks "what matches this sentence", the other "what's
     * near wherever the device is standing right now"), and leaving
     * Near me on top of a text search silently ANDs the two together.
     * That combination can narrow a real, on-topic match down to
     * something confusing or empty with no clue why (e.g., searching a
     * saved place by name with Near me still on from the cold-open
     * default can return one card that looks unrelated to what the
     * user typed). A search is its own answer to "where do I want
     * to look"; Near me's device-location narrowing shouldn't silently
     * ride along on top of it.
     */
    function dropNearMeForSearch() {
        var field = form.querySelector('input[name="near"]');

        if (field) {
            field.parentNode.removeChild(field);
        }

        /* Unchecked, not remembered: a search setting Near me aside is
           not you turning Use my location off on this device */
        var nearMeToggle = document.querySelector("[data-near-me-toggle]");
        if (nearMeToggle) {
            nearMeToggle.checked = false;
        }
    }

    // Apply and Go: whatever is ticked, applied now, dropdowns closed
    Array.prototype.forEach.call(
        form.querySelectorAll('button[type="submit"]'),
        function (button) {
            button.addEventListener("click", function (event) {
                event.preventDefault();
                window.clearTimeout(pending);

                /* Only the search button actually runs a search (Enter
                   in the search box submits the form via this same
                   button (see the file header comment) and the
                   match-case/whole-word/regex switches click it too).
                   The Include/Exclude dropdowns' own Apply buttons are
                   a different submit button entirely and shouldn't drop
                   Near me just because old search text happens to still
                   be sitting in the box. */
                if (button.classList.contains("search-button")) {
                    var searchBox = form.querySelector(".search-input");

                    if (searchBox && searchBox.value.trim()) {
                        dropNearMeForSearch();
                    }
                }

                apply(null);
            });
        }
    );

    /* Ticking a filter. Only named checkboxes inside the two dropdowns
       count: the panel's own "Only show active options" switch has no
       name and filters the panel rather than the map, the price slider
       writes to hidden fields continuously as you drag (far too chatty
       to navigate on), and the search box has Go and the Enter key. */
    form.addEventListener("change", function (event) {
        var box = event.target;

        if (box.type !== "checkbox" || !box.name) {
            return;
        }

        var dropdown = box.closest("[data-filter-dropdown]");

        if (!dropdown) {
            return;
        }

        var side = dropdown.querySelector('[data-chip-count="out"]') ? "out" : "in";

        window.clearTimeout(pending);
        pending = window.setTimeout(function () {
            apply(side);
        }, TICK_DELAY);
    });

    /* A search switch flicked in the options menu (see "The search-box
       switches"). Runs like Go, but reopens the menu it came from. */
    form.addEventListener("search:rerun", function () {
        window.clearTimeout(pending);
        dropNearMeForSearch();
        apply("opts");
    });

    /* Sort flicked in the options menu (see "The sort toggle"). Same
       as above, minus dropping Near me: distance still wins over
       whichever sort order is picked, same as it already wins over
       the default A-to-Z order. */
    form.addEventListener("options:rerun", function () {
        window.clearTimeout(pending);
        apply("opts");
    });

    /* Shared by several very different triggers: Near me (flicked from
       inside the options menu's Filters section), the map's own Search
       this area control, and removing a chip from the well. The first
       is inside the panel; the other two are not. Rather than special-
       casing each dispatch site, this just asks the menu itself: still
       open right now means reopen it after the reload, same as a tick
       in a dropdown already does, so toggling Near me does not jolt the
       panel shut out from under you. Not open (the well's own case,
       the comment this replaced called out) means nothing to reopen. */
    form.addEventListener("filters:apply", function () {
        var menu = document.querySelector("[data-options-menu]");
        var reopen = menu && menu.open ? "opts" : null;

        window.clearTimeout(pending);
        pending = window.setTimeout(function () {
            apply(reopen);
        }, TICK_DELAY);
    });

    /**
     * Strips ?open= from the address bar once this one reload has used
     * it, so "come back to the panel you were just working in" only
     * survives the ONE reload right after a tick, not every hard
     * refresh, or listing removal, from then on.
     *
     * Nothing else ever clears ?open=, so left alone it sits in the URL
     * indefinitely: a hard refresh hours later still reopens whichever
     * panel you last ticked something in, and removing a listing lands
     * you right back on it too, since that form's own "next" field was
     * baked in from this exact (still ?open=out-carrying) URL when the
     * server rendered the page. Both looked like random bugs; both were
     * this one param never expiring.
     */
    function cleanReopenParam() {
        var url = new URL(window.location.href);

        if (!url.searchParams.has("open")) {
            return;
        }

        url.searchParams.delete("open");
        window.history.replaceState(null, "", url);

        /* Every "Remove this place for good" form on the page baked in
           the pre-cleanup URL, ?open= included, as its own hidden next
           field when the server rendered this page. Update them to
           match, or a removal minutes from now would still redirect back
           to the stale, Exclude-reopening version */
        var cleanNext = url.pathname + url.search;
        Array.prototype.forEach.call(
            document.querySelectorAll('input[name="next"]'),
            function (input) { input.value = cleanNext; }
        );
    }

    /* Waits for load rather than restoring straight away: scrollTop
       silently clamps to 0 on an element whose content has not been laid
       out yet, and the reopened panel has not been at this point */
    if (document.readyState === "complete") {
        restoreScroll();
        cleanReopenParam();
    } else {
        window.addEventListener("load", restoreScroll);
        window.addEventListener("load", cleanReopenParam);
    }
}());


/* ========================================================================
     Highlighting the matched words
   ======================================================================== */

/* mark.js walks the preview text on each card and wraps the search terms
   it finds, which CSS then underlines. Done here rather than server-side
   because marking up text on the way out means escaping it on the way
   out too, and one bad escape turns a note into markup.

   The terms are exactly what was searched for: each keyword, matched
   partially ("tech" underlines the tech in techno), or the whole box as
   one pattern when Aa, ab, or .* is on. */

(function () {
    "use strict";

    /* mark.js is a deferred script in the head, and a deferred script
       runs after this file does but before DOMContentLoaded, so this is
       the first moment Mark is guaranteed to exist */
    document.addEventListener("DOMContentLoaded", function () {
        var root = document.querySelector("[data-search-terms]");

        if (!root || typeof Mark === "undefined") {
            return;
        }

        var terms = (root.getAttribute("data-search-terms") || "")
            .split("|")
            .filter(Boolean);

        if (!terms.length) {
            return;
        }

        var options = {
            separateWordSearch: false,
            acrossElements: true,
            caseSensitive: root.getAttribute("data-mark-case") === "1",

            /* "exactly" is mark.js's word-boundary mode, the same thing
               the ab switch asked the search for */
            accuracy: root.getAttribute("data-mark-word") === "1"
                ? "exactly"
                : "partially"
        };

        var useRegex = root.getAttribute("data-mark-regex") === "1";

        Array.prototype.forEach.call(
            root.querySelectorAll("[data-mark]"),
            function (node) {
                var marker = new Mark(node);

                if (!useRegex) {
                    marker.mark(terms, options);
                    return;
                }

                /* A pattern the server already ran successfully, so it
                   compiles; the try is for the difference between
                   Python's dialect and JavaScript's */
                try {
                    marker.markRegExp(
                        new RegExp(terms[0], options.caseSensitive ? "g" : "gi"),
                        {acrossElements: true}
                    );
                } catch (_) {
                    /* A pattern JavaScript will not take just goes
                       unhighlighted; the results themselves are right */
                }
            }
        );
    });
}());


/* ========================================================================
     Live filter chips
   ======================================================================== */

/* The chip row beside the two dropdowns is built from whatever is
   ticked, not from what was last applied, so a chip appears the instant
   you tick a box and its x unticks the box it came from. On load the
   form already carries the applied state as checked attributes, so the
   same pass renders the applied filters with no special case.

   Every control that earns a chip declares its own label in the markup
   (data-chip-label / data-chip-kind / data-chip-side), which keeps the
   wording and the colour where the control is rather than mirrored in a
   lookup here. Kind colours the chip (list, tag, source, other); side
   ("in" or "out", "in" when absent) only ever changes its tick-vs-barred
   -circle icon, so an excluded list still reads the same brick as an
   included one. Price is the one exception: it is a slider, so its chip
   is derived from the hidden bounds it writes into. */

(function () {
    "use strict";

    var row = document.querySelector("[data-filter-chips]");
    var form = document.querySelector("[data-search-form]");

    if (!row || !form) {
        return;
    }

    /* kind -> the chip class that colours it: brick for a list, violet
       for a tag, gold for a source, navy for everything else. Colour is
       the same on both sides of a filter (an excluded list still
       reads brick), and the chip-mark icon just below is what tells an
       include from an exclude. */
    var CHIP_CLASS = {
        list: "chip-kind-list",
        tag: "chip-kind-tag",
        source: "chip-kind-source",
        other: "chip-kind-other"
    };

    /* The row reads in this order however the markup happens to be laid
       out, so a chip stays where your eye last found it rather than
       moving because a different pane produced it. Include's checkboxes
       sit before Exclude's in the DOM, so a stable sort by kind alone
       still clusters, say, every list chip together with the included
       one first and the excluded one after. */
    var CHIP_ORDER = ["list", "tag", "source", "other"];

    /* Near me is the one chip that jumps the kind order and always
       leads the row, the same way it leads each filter panel's Active
       area */
    var LEADING_FIELD = "near";

    var minInput = form.querySelector("[data-price-min-input]");
    var maxInput = form.querySelector("[data-price-max-input]");
    var counts = Array.prototype.slice.call(
        form.querySelectorAll("[data-chip-count]")
    );

    /**
     * Reads every control that should show as a chip right now.
     *
     * Returns:
     *     Array: {label, kind, clear} objects, in markup order
     */
    function collect() {
        var picked = [];

        /* name|value|side of every checkbox already given a chip. Include
           free has a ticked copy in each dropdown's Cost block, and both
           mean the one filter, so the second copy earns no chip of its
           own. An excluded list stays separate from an included one,
           since side is part of the key. */
        var seen = {};

        Array.prototype.forEach.call(
            form.querySelectorAll("[data-chip-label]"),
            function (input) {
                /* A hidden input is only in the DOM when its filter is
                   on, so it always counts; a checkbox has to be ticked */
                if (input.type === "checkbox" && !input.checked) {
                    return;
                }

                var key = input.name + "|" + input.value + "|"
                    + (input.getAttribute("data-chip-side") || "in");

                if (input.type === "checkbox" && input.name) {
                    if (seen[key]) {
                        return;
                    }
                    seen[key] = true;
                }

                picked.push({
                    label: input.getAttribute("data-chip-label"),
                    kind: input.getAttribute("data-chip-kind") || "list",
                    leads: input.name === LEADING_FIELD,
                    /* Which side of the filter this is on. Only the
                       Exclude pane's rows set this to "out"; anything
                       without one (every Include control) is "in". */
                    side: input.getAttribute("data-chip-side") || "in",
                    /* Sort still earns its chip (see the Sort toggle in
                       map.html) so it reads as "on" the same way any
                       other applied toggle does, but it reorders rather
                       than narrows, so it's left out of the Include/
                       Exclude badge counts below -- those report how
                       many filters are applied, and Sort isn't one. */
                    countExempt: input.hasAttribute("data-chip-no-count"),
                    clear: function () {
                        if (input.type === "checkbox") {
                            /* Every copy of this one filter, so the
                               second Include free doesn't keep it on */
                            Array.prototype.forEach.call(
                                form.querySelectorAll('input[type="checkbox"]'),
                                function (box) {
                                    var boxKey = box.name + "|" + box.value + "|"
                                        + (box.getAttribute("data-chip-side") || "in");

                                    if (box === input || (input.name && boxKey === key)) {
                                        box.checked = false;
                                    }
                                }
                            );
                        } else {
                            input.parentNode.removeChild(input);

                            /* A field with no chip of its own (view,
                               riding along on viewport's; see the
                               "Search this area" section) goes with
                               whichever field it named as its
                               companion, so clearing "this area" here
                               doesn't leave a stale camera behind for
                               some later reload to pick back up */
                            var companion = form.querySelector(
                                '[data-chip-companion="' + input.name + '"]'
                            );
                            if (companion) {
                                companion.parentNode.removeChild(companion);
                            }
                        }
                    }
                });
            }
        );

        var price = priceLabel();

        if (price) {
            picked.push({label: price, kind: "other", side: "in", clear: clearPrice});
        }

        // A stable sort by kind, Near me first: within a kind the
        // markup order stands
        return picked.sort(function (a, b) {
            if (Boolean(a.leads) !== Boolean(b.leads)) {
                return a.leads ? -1 : 1;
            }
            return CHIP_ORDER.indexOf(a.kind) - CHIP_ORDER.indexOf(b.kind);
        });
    }

    /**
     * Returns the price chip's text, or "" when no bound is set
     */
    function priceLabel() {
        if (!minInput || !maxInput) {
            return "";
        }

        var low = parseInt(minInput.value, 10);
        var high = parseInt(maxInput.value, 10);

        if (!low && !high) {
            return "";
        }

        return "$".repeat(low || 1) + "\u2013" + "$".repeat(high || 4);
    }

    /**
     * Drops the price bounds and tells the slider to reset its handles
     */
    function clearPrice() {
        minInput.value = "";
        maxInput.value = "";
        form.dispatchEvent(new CustomEvent("price:reset", {bubbles: true}));
    }

    /**
     * Rebuilds the chip row and the two dropdown counts
     */
    function render() {
        var picked = collect();

        row.textContent = "";
        row.hidden = !picked.length;

        picked.forEach(function (item) {
            var chip = document.createElement("button");

            chip.type = "button";
            chip.className = "chip "
                + (CHIP_CLASS[item.kind] || "chip-kind-other")
                + (item.side === "out" ? " chip-side-out" : " chip-side-in");

            /* A leading mark saying which side of the filter this is:
               a tick for something being kept in, a barred circle for
               something being dropped. Drawn in CSS off the chip-side-*
               class rather than as text, so it never lands in a
               copy-paste of the chip and never reads aloud as a stray
               character. */
            var mark = document.createElement("span");

            mark.className = "chip-mark";
            mark.setAttribute("aria-hidden", "true");
            chip.appendChild(mark);
            chip.appendChild(
                document.createTextNode(item.label + " \u00d7")
            );
            chip.setAttribute(
                "aria-label", "Stop filtering by " + item.label
            );
            chip.addEventListener("click", function () {
                item.clear();
                render();

                /* These chips were plain links before the filter
                   dropdowns existed, so clicking one dropped that filter
                   then and there. Unticking a box behind the scenes and
                   waiting for Apply is the same do-nothing trap ticking
                   one was, so say so and let the apply section (which
                   owns the debounce) navigate. */
                form.dispatchEvent(
                    new CustomEvent("filters:apply", {bubbles: true})
                );
            });
            row.appendChild(chip);
        });

        /* One tap to drop every filter at once, sitting at the well's
           right edge. A plain link to the same bare "/" as the
           dropdowns' own Clear all, marked data-clear-all so the landing
           reads as a deliberate clear rather than a cold open (see
           CLEARED_KEY in the Near me section). Rebuilt along with the
           chips since this render pass empties the row first. */
        var clearUrl = row.getAttribute("data-clear-url");

        if (picked.length && clearUrl) {
            var clearAll = document.createElement("a");

            clearAll.className = "chip-well-clear";
            clearAll.setAttribute("data-clear-all", "");
            clearAll.href = clearUrl;
            clearAll.setAttribute("data-tip", "Clear all filters");
            clearAll.setAttribute("aria-label", "Clear all filters");
            /* The x is copied from main/_clear_icon.html (rendered once
               into #clear-icon-template), so it stays the same icon as
               the search field's clear button with only one copy to edit */
            var clearIcon = document.getElementById("clear-icon-template");

            if (clearIcon) {
                clearAll.appendChild(clearIcon.content.cloneNode(true));
            } else {
                clearAll.textContent = "×";
            }
            row.appendChild(clearAll);
        }

        /* "in" counts everything the Include side produced, "out" the
           exclusions, so each summary reports only its own pane. Sort
           (countExempt) is skipped either way, since it reorders
           rather than narrows. */
        counts.forEach(function (badge) {
            var wanted = badge.getAttribute("data-chip-count");
            var total = picked.filter(function (item) {
                return !item.countExempt
                    && (item.side === "out") === (wanted === "out");
            }).length;

            badge.textContent = total.toLocaleString("en-US");
            badge.hidden = !total;
        });
    }

    form.addEventListener("change", render);
    form.addEventListener("price:change", render);
    render();
}());


/* ========================================================================
     Searchable select
   ======================================================================== */

/* Every plain <select> on the page with more than a handful of options
   (picking one list out of dozens, one tag group out of several) gets a
   type-to-filter panel instead of the browser's own long, unsearchable
   native list. The <select> itself is never removed. It just goes
   hidden and rides along inside its form exactly as before, so no route
   that reads one of these fields needed to change. Reuses the same
   dropdown-panel/dropdown-search/dropdown-row look the Include filter
   above already established, so this reads as the same kind of control
   rather than a new one. */

(function () {
    "use strict";

    /* Below this many real choices, scrolling a native <select> open is
       still faster than typing to search one. Yes/No/Unknown never
       needs this. */
    var MIN_OPTIONS_TO_ENHANCE = 4;

    function enhance(select) {
        var options = Array.prototype.filter.call(
            select.options, function (opt) { return opt.value !== ""; }
        );

        if (options.length <= MIN_OPTIONS_TO_ENHANCE) {
            return;
        }

        var wrapper = document.createElement("div");
        wrapper.className = "combo-select";

        var trigger = document.createElement("button");
        trigger.type = "button";
        trigger.className = "search-input combo-trigger";

        var panel = document.createElement("div");
        panel.className = "dropdown-panel combo-panel";
        panel.hidden = true;

        var search = document.createElement("input");
        search.type = "search";
        search.className = "search-input dropdown-search";
        search.placeholder = "Search";
        search.setAttribute("autocomplete", "off");

        var scroll = document.createElement("div");
        scroll.className = "dropdown-scroll";

        var rows = options.map(function (opt) {
            var row = document.createElement("button");
            row.type = "button";
            row.className = "dropdown-row combo-row";
            row.textContent = opt.text;
            row.dataset.value = opt.value;
            return row;
        });

        rows.forEach(function (row) { scroll.appendChild(row); });
        panel.appendChild(search);
        panel.appendChild(scroll);

        function labelFor(value) {
            var match = options.filter(function (opt) { return opt.value === value; })[0];
            return match ? match.text : (options[0] ? options[0].text : "");
        }

        function markActive() {
            rows.forEach(function (row) {
                row.classList.toggle("is-active", row.dataset.value === select.value);
            });
        }

        function open() {
            panel.hidden = false;
            search.value = "";
            rows.forEach(function (row) { row.classList.remove("is-hidden"); });
            markActive();
            search.focus();
        }

        function close() {
            panel.hidden = true;
        }

        trigger.addEventListener("click", function () {
            if (panel.hidden) { open(); } else { close(); }
        });

        /* Hides non-matches with the is-hidden class rather than the
           hidden attribute: .dropdown-row's display:flex outranks the
           attribute's UA rule, which is why the attribute version
           filtered nothing. Same convention as every other dropdown
           search in this file. */
        search.addEventListener("input", function () {
            var needle = search.value.trim().toLowerCase();
            rows.forEach(function (row) {
                row.classList.toggle(
                    "is-hidden",
                    Boolean(needle)
                        && row.textContent.toLowerCase().indexOf(needle) === -1
                );
            });
        });

        /* Typing " " should type a space, not toggle anything, since there is
           no <details> here to swallow it, but Enter closing the panel
           without picking a row would be a surprise mid-search */
        search.addEventListener("keydown", function (event) {
            if (event.key === "Enter") { event.preventDefault(); }
        });

        rows.forEach(function (row) {
            row.addEventListener("click", function () {
                select.value = row.dataset.value;
                select.dispatchEvent(new Event("change", { bubbles: true }));
                trigger.textContent = row.textContent;
                markActive();
                close();
            });
        });

        document.addEventListener("click", function (event) {
            if (!panel.hidden && !wrapper.contains(event.target)) {
                close();
            }
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && !panel.hidden) {
                close();
                trigger.focus();
            }
        });

        /* A form reset (or another script setting .value directly) should
           still show up on the trigger the next time it is opened */
        select.addEventListener("change", function () {
            trigger.textContent = labelFor(select.value);
        });

        trigger.textContent = labelFor(select.value);
        select.hidden = true;
        select.insertAdjacentElement("afterend", wrapper);
        wrapper.appendChild(trigger);
        wrapper.appendChild(panel);
        wrapper.appendChild(select);
    }

    Array.prototype.forEach.call(document.querySelectorAll("select"), enhance);
}());


/* ========================================================================
     Tag filter
   ======================================================================== */

/* Narrows the tag picker inside a bulk card. Each card has its own box,
   so filtering one never disturbs another. */

(function () {
    "use strict";

    var boxes = document.querySelectorAll("[data-tag-filter]");

    if (!boxes.length) {
        return;
    }

    Array.prototype.forEach.call(boxes, function (box) {
        var panel = box.closest(".more-tags");

        box.addEventListener("input", function () {
            var needle = box.value.trim().toLowerCase();
            var chips = panel.querySelectorAll(".tag-chip");

            Array.prototype.forEach.call(chips, function (chip) {
                var checked = chip.querySelector("input").checked;
                var label = chip.textContent.trim().toLowerCase();

                /* A ticked tag stays put, so filtering can never hide a
                   choice you have already made */
                chip.classList.toggle(
                    "is-hidden",
                    Boolean(needle) && !checked && label.indexOf(needle) === -1
                );
            });

            // A shelf whose tags are all filtered out is just a stray heading
            Array.prototype.forEach.call(
                panel.querySelectorAll(".shelf-title"),
                function (title) {
                    var row = title.nextElementSibling;
                    if (!row) {
                        return;
                    }
                    var left = row.querySelectorAll(".tag-chip:not(.is-hidden)");
                    title.classList.toggle("is-hidden", left.length === 0);
                }
            );
        });
    });
}());


/* ========================================================================
     Manage menu
   ======================================================================== */

/* A bare <details> stays open when you click elsewhere, which reads as
   broken for a menu. The panel is also `position: fixed` (see app.css)
   because its ancestor .topnav scrolls horizontally and clips anything
   positioned relative to it, so this positions the panel itself from the
   summary's own bounding box, the same way the tooltips do. */

(function () {
    "use strict";

    var menu = document.querySelector("[data-nav-manage]");
    var panel = menu ? menu.querySelector(".manage-panel") : null;

    if (!menu || !panel) {
        return;
    }

    var margin = 16;

    function positionPanel() {
        var summary = menu.querySelector("summary");
        var rect = summary.getBoundingClientRect();
        var panelRect = panel.getBoundingClientRect();

        var left = rect.right - panelRect.width;
        left = Math.max(margin, Math.min(left, window.innerWidth - panelRect.width - margin));

        panel.style.left = left + "px";
        panel.style.top = (rect.bottom + 6) + "px";
    }

    menu.addEventListener("toggle", function () {
        if (menu.open) {
            positionPanel();
        } else {
            closeSubmenu();
        }
    });

    window.addEventListener("resize", function () {
        if (menu.open) {
            positionPanel();
            if (openTrigger) {
                positionSubmenu(openTrigger);
            }
        }
    });

    window.addEventListener("scroll", function () {
        if (menu.open) {
            menu.open = false;
        }
    }, true);

    document.addEventListener("click", function (event) {
        if (menu.open && !menu.contains(event.target)) {
            menu.open = false;
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && menu.open) {
            /* One Escape backs out of an open submenu, a second closes
               the whole menu, same as it always has, rather than both
               collapsing in one keypress. With no back affordance inside
               the flyout any more, this is the keyboard way back. */
            if (openTrigger) {
                closeSubmenu();
            } else {
                menu.open = false;
            }
        }
    });

    /* ========================================================================
         Submenus (Listings / Metadata / Chat)
       ======================================================================== */

    /* Each trigger opens its own .manage-submenu, a second fixed-
       position flyout, and .manage-panel stays put and visible underneath
       it. positionSubmenu tries beside the panel first (right, then
       left), and only falls back to covering the panel directly when
       neither side has room, which in practice is every phone-width
       viewport: .manage-panel already claims nearly the full width
       there (min(320px, 100vw - 32px)), so there is no room to either
       side of it at all. */

    var triggers = menu.querySelectorAll("[data-manage-submenu-trigger]");
    var openTrigger = null;

    /* Decided once, up front, so openSubmenu below can read it. A
       touch "device" can still match :hover in some browsers on the
       first tap, which pointer: fine rules out, matching how the
       tooltip engine (further down this file) tells touch and mouse
       apart */
    var canHover = window.matchMedia
        && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

    function submenuFor(trigger) {
        var id = trigger.getAttribute("aria-controls");
        return id ? document.getElementById(id) : null;
    }

    function positionSubmenu(trigger) {
        var submenu = submenuFor(trigger);
        if (!submenu) {
            return;
        }

        var triggerRect = trigger.getBoundingClientRect();
        var panelRect = panel.getBoundingClientRect();
        var submenuRect = submenu.getBoundingClientRect();
        var gap = 6;

        var left, top, isOver;
        if (panelRect.right + gap + submenuRect.width <= window.innerWidth - margin) {
            // Room to the right, the natural cascading direction
            left = panelRect.right + gap;
            isOver = false;
        } else if (panelRect.left - gap - submenuRect.width >= margin) {
            /* No room on the right (menu opened near the right edge), so
               cascade left instead */
            left = panelRect.left - gap - submenuRect.width;
            isOver = false;
        } else {
            /* Neither side has room (narrow viewport, where .manage-panel
               already claims nearly the full width), so cover the panel
               in place rather than spilling off-screen */
            left = panelRect.left;
            isOver = true;
        }

        /* Beside the panel, line the submenu's first row up with the
           row that opened it, the usual cascading-menu feel. Aligning
           the flyout's outer edge with the trigger instead left its
           first row sitting one border-plus-padding lower than the
           trigger's, so the offset of that first row is taken off.
           Clamped so a submenu near the bottom of the screen doesn't
           run off it. Covering the panel, match its top exactly so the
           overlay lines up edge to edge. */
        var firstRow = submenu.querySelector("a, button");
        var rowInset = firstRow
            ? firstRow.getBoundingClientRect().top - submenuRect.top
            : 0;
        top = isOver
            ? panelRect.top
            : Math.min(triggerRect.top - rowInset,
                       window.innerHeight - submenuRect.height - margin);

        submenu.style.left = left + "px";
        submenu.style.top = Math.max(margin, top) + "px";
    }

    /* A pending close, set by the hover leave-delay below, has to be
       cancelled by any deliberate close (outside click, Escape, opening
       another group) too, or a leftover timer could hide a submenu a
       moment after something else already opened a different one */
    var closeTimer = null;

    function cancelPendingClose() {
        if (closeTimer) {
            clearTimeout(closeTimer);
            closeTimer = null;
        }
    }

    function closeSubmenu() {
        cancelPendingClose();

        if (!openTrigger) {
            return;
        }

        var submenu = submenuFor(openTrigger);
        if (submenu) {
            submenu.hidden = true;
        }
        openTrigger.setAttribute("aria-expanded", "false");
        openTrigger = null;
    }

    /* Always opens (switching from whatever else was open, if anything),
       which is what hovering onto a trigger should do. openSubmenu below wraps
       this with the toggle a click needs instead. */
    function reallyOpenSubmenu(trigger) {
        cancelPendingClose();

        if (trigger === openTrigger) {
            return;
        }

        closeSubmenu();

        var submenu = submenuFor(trigger);
        if (!submenu) {
            return;
        }

        submenu.hidden = false;
        trigger.setAttribute("aria-expanded", "true");
        openTrigger = trigger;
        positionSubmenu(trigger);
    }

    function openSubmenu(trigger) {
        /* Toggle-closing a second tap on the same trigger only makes
           sense where a click is the sole way in (touch). On a device
           that can hover, the trigger is already open by the time a
           click could land on it, and closing what hover just opened
           reads as the menu fighting the person who opened it. */
        if (!canHover && trigger === openTrigger) {
            closeSubmenu();
            return;
        }

        reallyOpenSubmenu(trigger);
    }

    Array.prototype.forEach.call(triggers, function (trigger) {
        trigger.addEventListener("click", function () {
            openSubmenu(trigger);
        });
    });

    /* ========================================================================
         Hover, for anything with a real pointer (canHover, above)
       ======================================================================== */

    /* The 200ms close delay is what makes moving the cursor from a
       trigger into its (non-adjacent, cascaded) submenu work: without
       it, the gap between them is dead space that closes the menu the
       instant the cursor crosses it. Hovering the submenu itself, or
       any other trigger, cancels the pending close. Only leaving
       both with nothing re-entered in time actually closes it. */

    if (canHover) {
        var CLOSE_DELAY = 200;

        Array.prototype.forEach.call(triggers, function (trigger) {
            trigger.addEventListener("mouseenter", function () {
                reallyOpenSubmenu(trigger);
            });
            trigger.addEventListener("mouseleave", function () {
                closeTimer = setTimeout(closeSubmenu, CLOSE_DELAY);
            });
        });

        Array.prototype.forEach.call(
            menu.querySelectorAll("[data-manage-submenu]"),
            function (submenu) {
                submenu.addEventListener("mouseenter", cancelPendingClose);
                submenu.addEventListener("mouseleave", function () {
                    closeTimer = setTimeout(closeSubmenu, CLOSE_DELAY);
                });
            }
        );
    }
}());


/* ========================================================================
     Suggested tag bulk select
   ======================================================================== */

/* Each list card has its own pair, scoped to that card's suggestions, so
   using one never disturbs another card on the page */

(function () {
    "use strict";

    var buttons = document.querySelectorAll("[data-suggest-all]");

    if (!buttons.length) {
        return;
    }

    Array.prototype.forEach.call(buttons, function (button) {
        button.addEventListener("click", function (event) {
            event.preventDefault();

            var card = button.closest(".bulk-row");
            var row = card ? card.querySelector("[data-suggested-row]") : null;

            if (!row) {
                return;
            }

            var wanted = button.getAttribute("data-suggest-all") === "1";
            var boxes = row.querySelectorAll('input[type="checkbox"]');

            Array.prototype.forEach.call(boxes, function (box) {
                box.checked = wanted;
            });
        });
    });
}());


/* ========================================================================
     Confirm all suggestions
   ======================================================================== */

/* Applies every suggestion on a place in one request, then reconciles the
   chips with what actually landed, including any tag pulled in by an
   implication */

(function () {
    "use strict";

    /* See the restroom-search section (top of file) for why this has
       to be read again in every closure that needs it. Missing it
       here specifically is what made Confirm all throw "APP_PREFIX is
       not defined" instead of saving anything. */
    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";

    var tagger = document.querySelector("[data-tagger]");
    var button = document.querySelector("[data-confirm-all]");

    if (!tagger || !button) {
        return;
    }

    button.addEventListener("click", function (event) {
        event.preventDefault();

        var chips = tagger.querySelectorAll(".tag-chip.is-suggested");
        var slugs = Array.prototype.map.call(chips, function (chip) {
            return chip.getAttribute("data-slug");
        });

        if (!slugs.length) {
            return;
        }

        button.disabled = true;

        fetch(APP_PREFIX + "/api/tags/apply/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                place_id: tagger.getAttribute("data-place-id"),
                slugs: slugs
            }),
            /* See the single tag-toggle fetch for why this matters: a
               batch of suggestions confirmed right before navigating away
               deserves the same protection against being cut off mid-save */
            keepalive: true
        })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error("save failed");
                }
                return response.json();
            })
            .then(function (data) {
                /* Reconcile against what the server actually applied, since
                   a child tag can pull its parent in too */
                data.applied.forEach(function (slug) {
                    var matches = tagger.querySelectorAll(
                        '[data-slug="' + slug + '"]'
                    );
                    Array.prototype.forEach.call(matches, function (chip) {
                        chip.classList.add("is-on");
                        chip.classList.remove("is-suggested");
                        chip.setAttribute("aria-pressed", "true");
                    });
                });

                var bar = document.querySelector(".progress-bar span");
                if (bar && data.progress) {
                    bar.style.width = data.progress.percent + "%";
                }

                // The shelf has nothing left to confirm
                var shelf = button.closest(".shelf-head");
                if (shelf) {
                    shelf.querySelector(".shelf-tools").hidden = true;
                }
            })
            .catch(function () {
                button.disabled = false;
                button.title = "That did not save. Check the app is still running.";
            });
    });
}());


/* ========================================================================
     Confirm modal
   ======================================================================== */

/* Stands in for window.confirm() on any form marked data-confirm-remove,
   so the one truly destructive action in the app asks in the app's own
   voice rather than a plain, unstyled browser dialog. Delegated on
   document so any form marked this way is covered without wiring each
   one up by hand, including the map's and No Pin's per-card trash
   icon, which is a real form now (see map.html / no_pin.html) rather
   than a JS-driven fetch, the same reason a plain form.submit()/reload
   is what actually persists a remove: it goes through the exact same
   POST + redirect every other "Remove" button in the app already uses,
   with nothing client-side left to fall out of sync with the database. */

(function () {
    "use strict";

    var overlay = document.getElementById("confirm-overlay");

    if (!overlay) {
        return;
    }

    var messageEl = overlay.querySelector(".confirm-modal-message");
    var okButton = overlay.querySelector("[data-confirm-ok]");
    var cancelButton = overlay.querySelector("[data-confirm-cancel]");
    var pendingForm = null;

    function openModal(form) {
        pendingForm = form;
        messageEl.textContent = form.getAttribute("data-confirm-remove");
        okButton.textContent = form.getAttribute("data-confirm-ok-label") || "Continue";
        overlay.hidden = false;
        okButton.focus();
    }

    function closeModal() {
        overlay.hidden = true;
        pendingForm = null;
    }

    document.addEventListener("submit", function (event) {
        var form = event.target;
        var message = form.getAttribute && form.getAttribute("data-confirm-remove");

        if (message) {
            event.preventDefault();
            openModal(form);
        }
    });

    okButton.addEventListener("click", function () {
        /* form.submit() bypasses the submit event entirely (a real DOM
           quirk, not a bug), so this cannot loop back into the listener
           above and reopen the modal on its own confirmation */
        var form = pendingForm;
        closeModal();

        if (form) {
            form.submit();
        }
    });

    cancelButton.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (event) {
        if (event.target === overlay) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !overlay.hidden) {
            closeModal();
        }
    });
}());


/* ========================================================================
     Daily review
   ======================================================================== */

/* Once a calendar day, across every device (see services/daily_review.py;
   the check lives in the database, not localStorage), a modal
   checklist of everything still waiting: Quick Add, tags, review,
   closures, and no pin. data-show-daily-review on the shell (base.html)
   is the only thing checked here. It is already the cheap,
   every-request "has today shown yet" flag, so this section's entire
   job past that check is one fetch, populate the list, and wire the
   usual notice-modal open/close.

   Deliberately does NOT run on every page load: should_show_today() on
   the server is cheap, but building the full checklist is still one
   fetch's worth of work, not something worth paying for on every
   request, so it only runs the one time a day this fetch actually
   fires. */

(function () {
    "use strict";

    var overlay = document.getElementById("daily-review-overlay");

    if (!overlay || overlay.dataset.showDailyReview !== "1") {
        return;
    }

    var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || "";
    var list = overlay.querySelector("[data-daily-review-list]");
    var emptyMessage = overlay.querySelector("[data-daily-review-empty]");
    var dismissButton = overlay.querySelector("[data-daily-review-dismiss]");

    function closeModal() {
        overlay.hidden = true;
    }

    /**
     * Renders one task as a list item: a count, a label, and the
     * description, all inside one link to that bucket's own screen.
     * Built with the DOM rather than innerHTML since every value here
     * (unlike a place name or note elsewhere in the app) comes straight
     * from the server's own hardcoded strings, but there is no reason
     * to be the one place in this file that reaches for the riskier
     * tool anyway.
     *
     * Args:
     *     task (object): {label, count, url, description}
     *
     * Returns:
     *     Element: The <li> to append
     */
    function taskItem(task) {
        var item = document.createElement("li");
        var link = document.createElement("a");
        /* task.url already carries the app's own path prefix, since it came
           from Flask's url_for() server-side, which resolves it the same
           way every other href in this app does. Only the bare literal
           fetch path below needs APP_PREFIX prepended by hand. */
        link.href = task.url;

        var count = document.createElement("span");
        count.className = "daily-review-count";
        count.textContent = task.count.toLocaleString("en-US");

        var text = document.createElement("span");
        var label = document.createElement("strong");
        label.textContent = task.label;
        text.appendChild(label);
        text.appendChild(document.createTextNode(" — " + task.description));

        link.appendChild(count);
        link.appendChild(text);
        item.appendChild(link);

        return item;
    }

    fetch(APP_PREFIX + "/api/daily-review/", { credentials: "same-origin" })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
            var tasks = (data && data.tasks) || [];

            if (tasks.length) {
                tasks.forEach(function (task) { list.appendChild(taskItem(task)); });
            } else {
                /* Still worth a quiet "all clear" rather than staying
                   silent. The modal already announced itself by
                   opening, so saying nothing here would read as broken
                   rather than as good news */
                emptyMessage.hidden = false;
            }

            overlay.hidden = false;
            dismissButton.focus();
        })
        .catch(function () {
            /* A failed fetch just means the modal does not show today,
               no worse off than not having this feature at all, and
               today stays eligible to try again on the next page load
               (mark_shown_today() only runs server-side once this fetch
               actually reaches it) */
        });

    dismissButton.addEventListener("click", closeModal);

    overlay.addEventListener("click", function (event) {
        if (event.target === overlay) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !overlay.hidden) {
            closeModal();
        }
    });
}());


/* ========================================================================
     Note fields that grow to fit
   ======================================================================== */

/* A Quick Add note is prose, and often a couple of paragraphs. A fixed
   three-row box shows the first two lines and hides the rest behind a
   scrollbar, which is exactly the thing that made a saved note hard to
   read back on the Waiting card. So each of these grows to its own
   content on load and as you type, up to a ceiling that keeps one long
   note from pushing the rest of the card off the screen. Past that it
   scrolls, and the CSS resize handle is still there to drag it taller.

   Scoped to [data-autogrow] rather than every textarea: the note editor
   on a place screen and the list description both size themselves fine
   as they are, and silently changing them is not this fix's business. */

(function () {
    "use strict";

    var fields = document.querySelectorAll("textarea[data-autogrow]");

    if (!fields.length) {
        return;
    }

    /* The ceiling exists so one very long note cannot push the tag
       shelves and the Add button off the bottom of the card. 320 clears
       a two-paragraph note at phone width, where the same text wraps to
       roughly twice the lines it takes on a desktop; past that it
       scrolls, and the CSS resize handle drags it taller. */
    var MAX_HEIGHT = 320;

    function fit(field) {
        /* Collapse first, or scrollHeight only ever reports the height
           the box already has and the field can grow but never shrink */
        field.style.height = "auto";

        /* scrollHeight covers content plus padding but not the border,
           and these fields are border-box, where the height property
           has to cover the border too. Without this the box lands two
           pixels short and shows a scrollbar over a note that fits. */
        var styles = window.getComputedStyle(field);
        var borders = parseFloat(styles.borderTopWidth) +
                      parseFloat(styles.borderBottomWidth);

        field.style.height =
            Math.min(field.scrollHeight + borders, MAX_HEIGHT) + "px";
    }

    Array.prototype.forEach.call(fields, function (field) {
        fit(field);
        field.addEventListener("input", function () {
            fit(field);
        });
    });
}());


/* ========================================================================
     List picker, on Quick Add
   ======================================================================== */

/* The list field used to be a free-text input paired with a native
   <datalist>. iOS Safari does not show datalist suggestions at all, so
   on a phone the field read as a plain text box with no way to see or
   pick an existing list, and the popup other browsers DID render was
   small, unstyled, and easy to mistap.

   This reuses the house "filter-dropdown" control (see .filter-dropdown
   in app.css and "The Include and Exclude dropdowns" above) as a
   MULTI-select: every existing list is a checkbox row, and typing
   filters them for free, from the generic [data-dropdown-search] wiring
   above (it matches on any .dropdown-row's data-label, which is exactly
   what _list_picker.html renders). What's added here is just the part
   that wiring can't do on its own: offering to add a name nobody has
   used yet, and keeping the closed control's own label in sync with
   what's checked. See _list_picker.html for the markup this wires, and
   quick_add.py for how list_hint/list_name are read back server-side
   (unchanged -- still request.form.getlist(), same as the repeated text
   inputs this replaced). */

(function () {
    "use strict";

    var pickers = document.querySelectorAll("[data-list-picker]");

    if (!pickers.length) {
        return;
    }

    /**
     * Reflects what's checked onto the closed control's own label, so
     * "2 lists" (or the one list you picked) shows without opening the
     * panel, the same way the Filters button elsewhere reports its
     * count.
     *
     * Args:
     *     picker (Element): The <details data-list-picker>
     */
    function updateSummary(picker) {
        var summary = picker.querySelector("summary");
        var placeholder = summary.getAttribute("data-placeholder") || "";
        var checked = picker.querySelectorAll(".dropdown-row input:checked");

        if (!checked.length) {
            summary.textContent = placeholder;
        } else if (checked.length === 1) {
            summary.textContent =
                checked[0].closest(".dropdown-row").getAttribute("data-label");
        } else {
            summary.textContent = checked.length + " lists";
        }
    }

    Array.prototype.forEach.call(pickers, function (picker) {
        var search = picker.querySelector("[data-list-picker-search]");
        var addButton = picker.querySelector("[data-list-picker-add]");
        var addName = picker.querySelector("[data-list-picker-add-name]");
        var rows = picker.querySelector("[data-list-picker-rows]");
        var empty = picker.querySelector("[data-list-picker-empty]");
        var fieldName = picker.getAttribute("data-field-name");

        updateSummary(picker);

        /**
         * True once some row already carries this exact name, case
         * insensitively, whether it came from the real list of lists or
         * from an earlier add made during this same visit.
         *
         * Args:
         *     name (str): The name to check for, already trimmed
         *
         * Returns:
         *     bool: Whether a row with that name already exists
         */
        function alreadyExists(name) {
            var needle = name.toLowerCase();
            return Array.prototype.some.call(
                picker.querySelectorAll(".dropdown-row"),
                function (row) {
                    return (row.getAttribute("data-label") || "")
                        .toLowerCase() === needle;
                }
            );
        }

        /**
         * Shows or hides the "+ Add list" row to match whatever's typed
         */
        function refreshAddRow() {
            var typed = search.value.trim();
            var offer = Boolean(typed) && !alreadyExists(typed);

            addButton.hidden = !offer;
            if (offer) {
                addName.textContent = typed;
            }
        }

        /**
         * Turns whatever's typed into a new, already-checked row, the
         * same shape as the ones rendered from the real list of lists
         */
        function commitAdd() {
            var typed = search.value.trim();
            if (!typed || alreadyExists(typed)) {
                return;
            }

            var row = document.createElement("label");
            row.className = "dropdown-row";
            row.setAttribute("data-label", typed);

            var box = document.createElement("input");
            box.type = "checkbox";
            box.name = fieldName;
            box.value = typed;
            box.checked = true;

            var text = document.createElement("span");
            text.textContent = typed;

            row.appendChild(box);
            row.appendChild(text);
            rows.insertBefore(row, rows.firstChild);

            if (empty) {
                empty.hidden = true;
            }

            updateSummary(picker);

            search.value = "";
            /* Re-runs the generic [data-dropdown-search] filtering above
               (an empty search un-hides every row) and this picker's own
               refreshAddRow, both wired to the same "input" event */
            search.dispatchEvent(new Event("input", { bubbles: true }));
            search.focus();
        }

        search.addEventListener("input", refreshAddRow);

        /* Without this, Enter here falls through to the <form> this
           control sits inside and submits the whole page mid-type. With
           a new name on offer, Enter adds it instead, the same as
           tapping the row -- otherwise it's swallowed, same as the
           generic wiring above already does for Space. */
        search.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                event.preventDefault();
                commitAdd();
            }
        });

        addButton.addEventListener("click", commitAdd);

        picker.addEventListener("change", function (event) {
            if (event.target.matches('input[type="checkbox"]')) {
                updateSummary(picker);
            }
        });

        /* A freshly opened panel is ready to type into immediately, the
           same way .combo-select's own panel focuses its search */
        picker.addEventListener("toggle", function () {
            if (picker.open) {
                search.focus();
            }
        });
    });
}());


/* ========================================================================
     Land on the card you just pasted, on Quick Add
   ======================================================================== */

/* The paste form's own POST redirects with ?added=<id> rather than a
   #save-<id> fragment. A fragment looked simpler (pure HTML, no JS,
   scrolls itself) but iOS Safari and iOS Chrome (both WebKit) treat
   a redirect whose target differs from the CURRENT page's URL by only
   its fragment as an in-page anchor jump, not a real navigation, and
   skip re-fetching the document entirely. Since the paste form posts
   from the very page it redirects back to, that meant the phone kept
   showing whatever the page looked like BEFORE the paste, namely "Nothing
   waiting" forever, no matter how many links you pasted, while desktop
   (no such quirk) saw every one of them. A query string does not fall
   into that same-document special case, so every browser reloads for
   real; this just does the scrolling a fragment would have done for
   free. */

document.addEventListener("DOMContentLoaded", function () {
    var url = new URL(window.location.href);
    var addedId = url.searchParams.get("added");
    if (!addedId) {
        return;
    }

    var card = document.getElementById("save-" + addedId);
    if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "start" });
        card.classList.add("is-just-added");
    }

    /* One-reload-only, the same reasoning as ?open= above: left in the
       URL, a later hard refresh would keep re-scrolling to (and
       re-highlighting) a card you've long since moved past */
    url.searchParams.delete("added");
    window.history.replaceState(null, "", url);
});
