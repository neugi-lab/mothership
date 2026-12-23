"use strict";
/* MotherShip theme: Hull Signal default, measured from the
   slim logo palette (orange #f97002, silver #d7d8d9).
   Persisted per user in this browser, shared by workspace,
   editor and app. Colour tokens only, layout never changes. */
(function () {
  /* Proof pages inside the app panel: the panel already
     carries title, logo and rail, so the page's own
     header/nav/footer would be double chrome. Standalone
     pages keep everything. */
  try {
    if (window.self !== window.top)
      document.documentElement.classList.add("in-frame");
  } catch (e) {
    document.documentElement.classList.add("in-frame");
  }
  var THEMES = ["hull", "graphite", "daylight", "beacon", "monogram"];
  var KEY = "ms-theme";
  function valid(name) { return THEMES.indexOf(name) !== -1; }
  function stored() {
    try {
      var value = localStorage.getItem(KEY);
      return valid(value) ? value : "hull";
    } catch (e) { return "hull"; }
  }
  function apply(name) {
    var theme = valid(name) ? name : "hull";
    document.documentElement.setAttribute("data-theme", theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute("content",
        theme === "daylight" ? "#f4f1ea" :
        theme === "beacon" ? "#000000" :
        theme === "graphite" ? "#101214" :
        theme === "monogram" ? "#050505" : "#141311");
    }
    swapLogo(theme);
    return theme;
  }
  function swapLogo(theme) {
    /* Monogram themes carry their own contrast logo: white
       monogram on Black Monogram, black monogram on Daylight
       Manifest, slim logo everywhere else. */
    var src = theme === "monogram"
      ? "assets/mothership-white-monogram-header-96.png"
      : theme === "daylight"
      ? "assets/mothership-black-monogram-header-96.png"
      : "assets/mothership-header-64.png";
    var srcset = theme === "monogram" || theme === "daylight"
      ? src + " 781w"
      : "assets/mothership-header-64.png 521w, " +
        "assets/mothership-header-96.png 781w";
    document.querySelectorAll("img.header-logo").forEach(function (img) {
      if (img.getAttribute("src") !== src) img.setAttribute("src", src);
      if (img.getAttribute("srcset") !== srcset)
        img.setAttribute("srcset", srcset);
    });
    /* Poster is the themed static logo too, so the first
       frame / blocked-autoplay state never shows the slim
       silver logo on Daylight or Monogram. */
    /* Poster is filtered like the video (Daylight invert +
       multiply): a black-monogram poster inverts to white
       and multiplies away on the light panel, so Daylight
       poster is the WHITE monogram (inverts to black,
       visible). Monogram poster stays white (grayscale +
       screen on near-black). */
    var poster = theme === "daylight" || theme === "monogram"
      ? "assets/mothership-white-monogram-header-96.png"
      : src;
    document.querySelectorAll("video.header-logo-video")
      .forEach(function (video) {
        if (video.getAttribute("poster") !== poster)
          video.setAttribute("poster", poster);
      });
  }
  /* Logo motion tri-state (20 Dec 2026 logo audit): the
     header logo is mandatory branding, but reduced-motion
     OS settings (Windows animation effects off) made it
     static with no in-app way back. Default "auto" keeps
     honouring the OS; explicit user "on" is informed
     consent to animate the logo only, "off" forces the
     static logo everywhere. One owner here beside theme;
     app-shell.css carries the matching display rules and
     the playback IIFE below reads the same attribute. */
  var LOGO_MOTION_KEY = "ms-logo-motion";
  function logoMotionStored() {
    try {
      var value = localStorage.getItem(LOGO_MOTION_KEY);
      return value === "on" || value === "off"
        ? value : "auto";
    } catch (e) { return "auto"; }
  }
  function applyLogoMotion(value) {
    var mode = value === "on" || value === "off"
      ? value : "auto";
    document.documentElement.setAttribute(
      "data-logo-motion", mode);
    return mode;
  }
  function setLogoMotion(value) {
    var mode = applyLogoMotion(value);
    try { localStorage.setItem(LOGO_MOTION_KEY, mode); }
    catch (e) {}
    document.dispatchEvent(
      new CustomEvent("ms-logo-motion", {detail: mode}));
    return mode;
  }
  function set(name) {
    var theme = apply(name);
    try { localStorage.setItem(KEY, theme); } catch (e) {}
    return theme;
  }
  applyLogoMotion(logoMotionStored());
  apply(stored());
  document.addEventListener("DOMContentLoaded", function () {
    applyLogoMotion(logoMotionStored());
    apply(stored());
    var motionPicker =
      document.querySelector("#logo-motion-picker");
    if (motionPicker) {
      motionPicker.value = logoMotionStored();
      motionPicker.addEventListener("change", function () {
        setLogoMotion(motionPicker.value);
      });
    }
    /* Theme picker parity (reaudit D-2): any surface with a
       #theme-picker select gets the same five themes the
       workspace dropdown offers, persisted via MSTheme.set. */
    var picker = document.querySelector("#theme-picker");
    var pageName = (location.pathname.split("/").pop() || "")
      .toLowerCase();
    if (!picker && pageName !== "app.html") {
      /* One picker, one place (20 Dec 2026 shell lane): the
         header actions slot on proof pages, the right end of
         the slim top bar on workspace/editor. Never inside
         .brand (it overlapped the logo in editor) and never
         in a nav. app.html keeps its Settings picker, so no
         second picker is injected there. Workspace settings
         dropdown remains, synced from MSTheme (shared owner). */
      var host = null;
      [".ms-header-actions", "header.top", "header"]
        .forEach(function (sel) {
          if (!host) host = document.querySelector(sel);
        });
      if (host) {
        var wrap = document.createElement("label");
        wrap.className = "theme-quick";
        wrap.setAttribute("data-tip", "Theme");
        wrap.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">'
          + '<circle cx="12" cy="12" r="8"/><path d="M12 4v16"/>'
          + '<path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"'
          + ' stroke="none"/></svg>';
        picker = document.createElement("select");
        picker.id = "theme-picker";
        picker.setAttribute("aria-label", "Theme");
        [["hull", "Hull Signal"], ["graphite", "Graphite Deck"],
         ["daylight", "Daylight Manifest"],
         ["beacon", "Beacon Contrast"],
         ["monogram", "Black Monogram"]].forEach(function (pair) {
          var opt = document.createElement("option");
          opt.value = pair[0]; opt.textContent = pair[1];
          picker.appendChild(opt);
        });
        wrap.appendChild(picker);
        host.appendChild(wrap);
      }
    }
    if (picker) {
      picker.value = stored();
      picker.addEventListener("change", function () {
        set(picker.value);
      });
    }
    /* About (one implementation, proof headers only): the
       proof-carrying tagline lives here, never beside the
       logo, same as the app header. */
    var proofHead = document.querySelector(".ms-proof-header");
    var actions = proofHead
      && proofHead.querySelector(".ms-header-actions");
    if (actions && !actions.querySelector(".ms-about-open")) {
      var aboutBtn = document.createElement("button");
      aboutBtn.type = "button";
      aboutBtn.className = "ms-about-open";
      aboutBtn.setAttribute("aria-haspopup", "dialog");
      aboutBtn.setAttribute("aria-expanded", "false");
      aboutBtn.setAttribute("aria-controls", "ms-about-popover");
      window.MSSetLabel(aboutBtn, "About", "About");
      aboutBtn.innerHTML = '<svg viewBox="0 0 24 24"'
        + ' aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
        + '<path d="M12 11v5M12 8h.01"/></svg>';
      var pop = document.createElement("div");
      pop.className = "ms-about-popover";
      pop.id = "ms-about-popover";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-modal", "false");
      pop.setAttribute("aria-label", "About MotherShip");
      pop.hidden = true;
      pop.innerHTML = "<h2>NeuGI MotherShip</h2>"
        + '<p class="ms-about-tagline">A proof-carrying'
        + " mothership powered by SubQ Savant + Snap"
        + " reflex.</p>"
        + "<p>Labels on this page say what is recorded,"
        + " demo, or live. Nothing here is sent anywhere"
        + " unless a control says so and asks first.</p>";
      actions.insertBefore(aboutBtn, actions.firstChild);
      proofHead.appendChild(pop);
      aboutBtn.addEventListener("click", function () {
        var open = pop.hidden;
        pop.hidden = !open;
        aboutBtn.setAttribute("aria-expanded", String(open));
        if (open) {
          var close = pop.querySelector(".ms-about-close");
          if (close) close.focus({ preventScroll: true });
        }
      });
      var closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "ms-about-close";
      window.MSSetLabel(closeBtn, "Close about", "Close");
      closeBtn.innerHTML = '<svg viewBox="0 0 24 24"'
        + ' aria-hidden="true">'
        + '<path d="M6 6l12 12M18 6L6 18"/></svg>';
      pop.insertBefore(closeBtn, pop.firstChild);
      closeBtn.addEventListener("click", function () {
        pop.hidden = true;
        aboutBtn.setAttribute("aria-expanded", "false");
        aboutBtn.focus({ preventScroll: true });
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !pop.hidden) {
          pop.hidden = true;
          aboutBtn.setAttribute("aria-expanded", "false");
          aboutBtn.focus({ preventScroll: true });
        }
      });
    }
  });
  window.MSTheme = { themes: THEMES.slice(), get: stored, set: set, apply: apply,
    logoMotion: logoMotionStored, setLogoMotion: setLogoMotion };
})();


/* Shared shell helpers (20 Dec 2026 shell lane). One owner for
   dynamic labels, locked controls and embedded detection, so
   aria-label and data-tip never drift apart and a locked
   control explains itself on hover/focus instead of hiding
   behind a native title on a disabled button (disabled
   buttons emit no mouse events in Chrome). */
(function () {
  if (window.top !== window.self) {
    document.documentElement.classList.add("ms-embedded");
  }
  window.MSSetLabel = function (el, label, tip) {
    if (!el) return;
    el.setAttribute("aria-label", label);
    el.setAttribute("data-tip", tip || label);
  };
  window.MSSetDisabled = function (el, off, lockedTip) {
    if (!el) return;
    if (off) {
      if (el.dataset.msTip === undefined) {
        el.dataset.msTip = el.getAttribute("data-tip") || "";
      }
      el.disabled = false;
      el.setAttribute("aria-disabled", "true");
      if (lockedTip) el.setAttribute("data-tip", lockedTip);
      if (/INPUT|TEXTAREA/.test(el.tagName)) el.readOnly = true;
    } else {
      el.removeAttribute("aria-disabled");
      el.disabled = false;
      if (el.dataset.msTip !== undefined) {
        if (el.dataset.msTip) {
          el.setAttribute("data-tip", el.dataset.msTip);
        } else {
          el.removeAttribute("data-tip");
        }
        delete el.dataset.msTip;
      }
      if (/INPUT|TEXTAREA/.test(el.tagName)) el.readOnly = false;
    }
  };
  /* aria-disabled controls never execute: capture phase runs
     before any page handler, for click and Enter alike. */
  function lockedTarget(e) {
    var el = e.target && e.target.closest
      ? e.target.closest('[aria-disabled="true"]') : null;
    if (!el) return null;
    if (/BUTTON|A|INPUT|SELECT|TEXTAREA/.test(el.tagName)
        || /button|switch|tab|menuitem/.test(
          el.getAttribute("role") || "")) return el;
    return null;
  }
  document.addEventListener("click", function (e) {
    if (lockedTarget(e)) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  document.addEventListener("keydown", function (e) {
    if ((e.key === "Enter" || e.key === " ")
        && lockedTarget(e)) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  /* Bridge for controls other lanes still lock with
     disabled + title (browser drawer, channel cards):
     convert to aria-disabled + data-tip, and unlock cleanly
     when they set disabled=false again. Scoped on purpose:
     form-wide conversion would break focus traps that test
     el.disabled. */
  var BRIDGE = ".browser-drawer button, .browser-drawer input,"
    + " [data-channel]";
  function syncLocked(el) {
    if (!el || !el.matches || !el.matches(BRIDGE)) return;
    var why = el.getAttribute("title");
    if (el.disabled && why) {
      var cur = el.getAttribute("data-tip") || "";
      if (/to unlock/.test(cur)) el.dataset.msTip = "";
      window.MSSetDisabled(el, true, why);
      el.removeAttribute("title");
      el.dataset.msLocked = "1";
    } else if (!el.disabled && el.dataset.msLocked) {
      delete el.dataset.msLocked;
      window.MSSetDisabled(el, false);
      el.removeAttribute("title");
    }
  }
  document.addEventListener("DOMContentLoaded", function () {
    if (window.top !== window.self) {
      document.body.classList.add("ms-embedded");
    }
    document.querySelectorAll(BRIDGE).forEach(syncLocked);
    if (!window.MutationObserver) return;
    new MutationObserver(function (records) {
      records.forEach(function (rec) {
        if (rec.type === "attributes") syncLocked(rec.target);
        rec.addedNodes && rec.addedNodes.forEach(function (n) {
          if (n.querySelectorAll) {
            n.querySelectorAll(BRIDGE).forEach(syncLocked);
          }
          syncLocked(n);
        });
      });
    }).observe(document.body, {
      subtree: true, childList: true, attributes: true,
      attributeFilter: ["disabled", "title"]
    });
  });
})();

/* Premium shell chrome for app.html (18 Des 2026): sliding browser
   drawer from the header icon, session-state mirror, empty /
   loading / error states, real browser controls wired by
   app.html to /api/browser. Lives here, not inline, because the
   app.html inline script is CSP hash-pinned and the page carries
   exactly two script tags. Guarded: pages without the header
   button (workspace, editor) run none of it. No network, no
   storage, nothing sent anywhere. */
document.addEventListener("DOMContentLoaded", function () {
  var openBtn = document.querySelector("#drawer-open");
  if (!openBtn) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };

  var host = document.createElement("div");
  host.innerHTML =
    '<div class="drawer-scrim" id="drawer-scrim" hidden></div>'
    + '<aside class="browser-drawer" id="browser-drawer" role="dialog"'
    + ' aria-modal="false" aria-labelledby="drawer-title"'
    + ' aria-hidden="true" inert>'
    + '<div class="drawer-resize" id="drawer-resize" role="separator"'
    + ' aria-orientation="vertical" tabindex="0"'
    + ' aria-label="Resize browser panel"'
    + ' data-tip="Drag to resize the browser panel"></div>'
    + '<div class="drawer-head"><div>'
    + '<p class="drawer-kicker">MotherShip surface</p>'
    + '<h2 id="drawer-title">Browser</h2>'
    + '<span id="drawer-dock-status" class="drawer-dock-status" hidden></span></div>'
    + '<span class="drawer-live" id="drawer-live" hidden>'
    + '<span class="drawer-live-dot"></span>Live</span>'
    + '<button type="button" class="hdr-icon-btn" id="drawer-manual"'
    + ' aria-pressed="false" aria-label="Manual controls"'
    + ' data-tip="Manual: Start, Go, Click, Type controls">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M4 8h10M18 8h2M4 16h4M12 16h8"/>'
    + '<circle cx="16" cy="8" r="2"/><circle cx="10" cy="16" r="2"/></svg></button>'
    + '<button type="button" class="hdr-icon-btn" id="drawer-minimize"'
    + ' aria-label="Minimize browser to dock"'
    + ' data-tip="Minimize: dock, chat stays visible">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M5 19h14"/></svg></button>'
    + '<button type="button" class="hdr-icon-btn" id="drawer-expand"'
    + ' aria-expanded="false" aria-label="Expand browser workspace"'
    + ' data-tip="Expand: wide browser workspace for input">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/></svg></button>'
    + '<button type="button" class="hdr-icon-btn" id="drawer-close"'
    + ' aria-label="Close browser drawer" data-tip="Close">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M6 6l12 12M18 6L6 18"/></svg></button></div>'
    + '<div class="drawer-body">'
    + '<div class="drawer-agentbar">'
    + '<p class="demo-badge" id="drawer-mode-badge"'
    + ' data-tip="Experimental, OFF. Agent drives'
    + ' from chat; external actions ask approval first.">'
    + 'Experimental \u00b7 OFF</p>'
    + '<p class="hint drawer-note-line" id="drawer-browser-note">'
    + 'External actions ask approval.</p>'
    + '<button type="button" class="drawer-enable-btn"'
    + ' id="drawer-enable"'
    + ' data-tip="Enable browser control (experimental)">Enable</button>'
    + '<button type="button" class="drawer-pause-btn" id="drawer-pause"'
    + ' data-tip="Pause agent / take over">Pause</button></div>'
    + '<div class="drawer-controls drawer-manual">'
    + '<button type="button" id="drawer-start">Start browser</button>'
    /* Drawer controls are born locked (aria-disabled, inputs
       readonly); mothership-app.js renderBrowser is the one
       lock owner and rewrites aria-label + data-tip with the
       unlock reason while locked. The tips below are the
       unlocked purpose, restored verbatim on unlock, so they
       must not carry locked wording. Unlocking clears both
       disabled and readOnly there. */
    + '<button type="button" id="drawer-takeover" aria-disabled="true" data-tip="Take over: you drive, the agent pauses">Take over</button>'
    + '<button type="button" id="drawer-close-browser" aria-disabled="true" data-tip="Close the drawer browser session">Close</button>'
    + '</div>'
    /* Tab strip: shell only. mothership-app.js renders the
       tabs from backend state (browserState.tabs, the one
       registry) and wires switch/close/new; hidden until
       the browser is running with at least one tab. */
    + '<div class="drawer-tabs" id="drawer-tabs" hidden>'
    + '<div class="drawer-tab-strip" id="drawer-tab-strip"'
    + ' role="tablist" aria-label="Browser tabs"></div>'
    + '<button type="button" class="drawer-tab-new"'
    + ' id="drawer-tab-new" aria-disabled="true"'
    + ' aria-label="New tab" data-tip="New tab">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M12 5v14M5 12h14"/></svg></button>'
    + '</div>'
    + '<label class="drawer-url"><span class="drawer-url-label">'
    + 'Address</span><span class="drawer-url-row">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
    + '<path d="M3 12h18M12 3c2.5 2.6 3.9 5.7 3.9 9S14.5 18.4 12 21'
    + 'c-2.5-2.6-3.9-5.7-3.9-9S9.5 5.6 12 3z"/></svg>'
    + '<input type="text" id="drawer-address" autocomplete="off"'
    + ' placeholder="https://example.org (take over to drive)" readonly aria-disabled="true"'
    + ' aria-label="Browser address"'
    + ' data-tip="You are driving: type a URL, Enter or Go navigates"'
    + ' aria-describedby="drawer-browser-note"></span></label>'
    + '<div class="drawer-controls drawer-nav-row drawer-manual">'
    + '<button type="button" class="icon-btn" id="drawer-back" aria-disabled="true"'
    + ' aria-label="Back" data-tip="Back"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button>'
    + '<button type="button" class="icon-btn" id="drawer-forward" aria-disabled="true"'
    + ' aria-label="Forward" data-tip="Forward"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg></button>'
    + '<button type="button" class="icon-btn" id="drawer-reload" aria-disabled="true"'
    + ' aria-label="Reload" data-tip="Reload page"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5"/></svg></button>'
    + '<button type="button" class="icon-btn" id="drawer-ask"'
    + ' aria-label="Ask about this page"'
    + ' data-tip="Ask about this page in chat"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/>'
    + '<path d="M9.5 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-.9.7-.9 1.7"/>'
    + '<path d="M12 17h.01"/></svg></button>'
    + '<button type="button" class="primary" id="drawer-go" aria-disabled="true" data-tip="Go: navigate to the address, you are driving">Go</button>'
    + '<button type="button" id="drawer-shot" aria-disabled="true" data-tip="Screenshot the current page">Screenshot</button>'
    + '</div>'
    + '<div class="drawer-approval" id="drawer-approval" hidden></div>'
    + '<figure class="drawer-view" id="drawer-view" hidden>'
    + '<img id="drawer-img" alt="Screenshot of the page in the drawer browser">'
    + '<figcaption id="drawer-caption"></figcaption></figure>'
    + '<div class="drawer-empty" id="drawer-empty" aria-hidden="true">'
    + '<span class="drawer-empty-rule"></span><p>No page open</p>'
    + '<small>Ask in chat; watch the agent here.</small></div>'
    + '<div class="drawer-actionbar drawer-manual">'
    + '<h3 class="drawer-section">Click and type</h3>'
    + '<label class="drawer-url">Selector or visible text'
    + '<span class="drawer-url-row"><input type="text" id="drawer-selector"'
    + ' autocomplete="off" placeholder="#submit or Send" readonly aria-disabled="true"'
    + ' aria-label="Selector or visible text"'
    + ' data-tip="Selector or visible text to click or type into"></span></label>'
    + '<div class="drawer-controls">'
    + '<button type="button" id="drawer-click" aria-disabled="true" data-tip="Click the selector or visible text">Click</button></div>'
    + '<label class="drawer-url">Text to type'
    + '<span class="drawer-url-row"><input type="text" id="drawer-type-text"'
    + ' autocomplete="off" placeholder="Type into the focused field" readonly aria-disabled="true"'
    + ' aria-label="Text to type into the page"'
    + ' data-tip="Text to type into the focused field"></span></label>'
    + '<div class="drawer-controls">'
    + '<button type="button" id="drawer-type" aria-disabled="true" data-tip="Type into the focused field">Type</button>'
    + '<label class="drawer-check"><input type="checkbox" id="drawer-submit">'
    + ' then Enter</label></div></div>'
    + '<p class="hint" id="drawer-status" role="status"></p>'
    + '<h3 class="drawer-section drawer-manual">Session</h3>'
    + '<p class="drawer-session drawer-manual" id="drawer-session" role="status">'
    + 'Preview: not connected.</p>'
    + '<p class="hint drawer-manual">Session is persistent when this panel closes.</p>'
    + '</div>'
    + '<div class="drawer-float-resize" id="drawer-float-resize"'
    + ' role="separator" aria-label="Resize floating browser"'
    + ' data-tip="Drag to resize"></div></aside>';
  while (host.firstChild) document.body.appendChild(host.firstChild);

  var drawer = $("#browser-drawer"), scrim = $("#drawer-scrim"),
      closeBtn = $("#drawer-close"), lastFocus = null;
  /* Browser panel slides the chat area aside on desktop
     (push, no scrim, chat stays usable) and overlays on
     small screens. Width is drag-resizable and persisted;
     the session itself lives server-side and survives the
     panel closing. Left floating rail is the bridge; this
     panel is a workspace, not a menu. */
  /* Two modes, one drawer (Rangga, 23 Dec 2026): control
     mode 360-520px (default 440) is the launcher/status
     surface; workspace mode 720-960px is for actually
     browsing and typing, page viewport dominant. Address
     focus, a page opening, or Expand enters workspace;
     Collapse returns to the remembered control width.
     Narrow viewports go full-screen sheet via CSS. */
  var browserWorkspace = false;
  function clampDrawerW(w) {
    return browserWorkspace
      ? Math.max(560, Math.min(960, w))
      : Math.max(360, Math.min(520, w));
  }
  function setDrawerW(w, save) {
    var px = clampDrawerW(Math.round(w));
    document.documentElement.style.setProperty(
      "--drawer-w", px + "px");
    if (save) {
      try {
        localStorage.setItem(browserWorkspace
          ? "ms-browser-w" : "ms-drawer-w", String(px));
      } catch (e) {}
    }
    return px;
  }
  function savedWidth(key, fallback) {
    try {
      var v = parseInt(localStorage.getItem(key), 10);
      if (v) return v;
    } catch (e) {}
    return fallback;
  }
  setDrawerW(savedWidth("ms-drawer-w", 440), false);
  var expandBtn = $("#drawer-expand");
  function setBrowserWorkspace(on) {
    browserWorkspace = !!on;
    document.body.classList.toggle(
      "browser-workspace", browserWorkspace);
    drawer.classList.toggle("workspace", browserWorkspace);
    if (expandBtn) {
      expandBtn.setAttribute(
        "aria-expanded", String(browserWorkspace));
      expandBtn.setAttribute("aria-label", browserWorkspace
        ? "Collapse browser workspace"
        : "Expand browser workspace");
      expandBtn.setAttribute("data-tip", browserWorkspace
        ? "Collapse: back to control drawer"
        : "Expand: wide browser workspace for input");
    }
    setDrawerW(browserWorkspace
      ? savedWidth("ms-browser-w", 720)
      : savedWidth("ms-drawer-w", 440), false);
  }
  if (expandBtn) expandBtn.addEventListener("click", function () {
    setBrowserWorkspace(!browserWorkspace);
  });
  /* Floating window (Rangga, 23 Dec 2026): workspace mode is
     an in-place floating popup like Muse's, never a new
     page/tab/route and never a modal over chat. Drag by the
     header, resize by the corner, minimize to a dock bar,
     position+size remembered. Chat streaming stays visible
     and typeable beside it. Narrow/mobile: full-screen
     sheet via CSS, minimize still docks. */
  var floatBox = null, minimized = false, floatUser = false;
  var dockBox = null;
  try {
    dockBox = JSON.parse(localStorage.getItem(
      "ms-browser-dock-v1") || "null");
  } catch (e) {}
  try {
    floatBox = JSON.parse(
      localStorage.getItem("ms-browser-float-v2") || "null");
    floatUser = !!(floatBox && floatBox.user);
  } catch (e) {}
  function dockStatus() {
    var el = $("#drawer-dock-status");
    if (!el) return;
    var badge = $("#drawer-mode-badge");
    var addr = $("#drawer-address");
    var view = $("#drawer-view");
    var text = "No page open";
    if (view && !view.hidden && addr && addr.value) {
      try {
        text = new URL(addr.value).hostname || addr.value;
      } catch (e) { text = addr.value; }
    } else if (badge && badge.textContent.trim()) {
      /* Dock status is a short state, never a truncated
         sentence: full badge text stays in the tooltip. */
      var full = badge.textContent.trim();
      text = /preview/i.test(full) ? "Preview"
        : /experimental/i.test(full)
          ? full.replace(/experimental\s*\u00b7\s*/i, "")
          : full.split(/[.:]/)[0];
      el.setAttribute("data-tip", full);
      el.setAttribute("aria-label", full);
      el.textContent = text;
      return;
    }
    el.textContent = text;
    el.setAttribute("data-tip", text);
  }
  function applyFloat() {
    if (minimized && browserWorkspace) {
      /* Collapse dock: compact, labelled, top-edge by
         default so it never covers composer/send/footer.
         Draggable; drop snaps to the nearest side edge.
         The remembered floating box is untouched, so
         restore returns to the exact previous size. */
      var dockW = Math.min(320, window.innerWidth - 24);
      var dx = dockBox && typeof dockBox.x === "number"
        ? dockBox.x : window.innerWidth - dockW - 76;
      var dy = dockBox && typeof dockBox.y === "number"
        ? dockBox.y : 64;
      dx = Math.max(8, Math.min(
        window.innerWidth - dockW - 72, dx));
      dy = Math.max(56, Math.min(
        window.innerHeight - 220, dy));
      dockBox = { x: dx, y: dy };
      drawer.style.left = dx + "px";
      drawer.style.top = dy + "px";
      drawer.style.right = "auto";
      drawer.style.width = dockW + "px";
      drawer.style.height = "52px";
      dockStatus();
      return;
    }
    if (!browserWorkspace || window.innerWidth <= 1279) {
      drawer.style.left = drawer.style.top = "";
      drawer.style.right = "";
      drawer.style.width = drawer.style.height = "";
      return;
    }
    /* Default floating keeps the streaming chat readable:
       720x720 max at 1440x900, docked right, footer strip
       (56px) always clear. User drag/resize up to 960 is
       remembered; minimize docks bottom-right above footer
       without overwriting the remembered box. */
    var defW = Math.max(560, Math.min(720,
      window.innerWidth - 680));
    var view = $("#drawer-view");
    var pageOpen = !!(view && !view.hidden);
    /* Default never covers the composer/send row and an
       empty viewport is not dominant: no page = compact
       460px card, page open = 640px max ending above the
       composer at 1440x900. A user drag/resize is
       remembered and wins over the default. */
    var defH = pageOpen
      ? Math.min(640, window.innerHeight - 260)
      : Math.min(460, window.innerHeight - 260);
    var w = Math.max(560, Math.min(960,
      floatUser && floatBox && floatBox.w
        ? floatBox.w : defW));
    var h = Math.max(360, Math.min(
      window.innerHeight - 120,
      floatUser && floatBox && floatBox.h
        ? floatBox.h : defH));
    var x = floatUser && floatBox
      && typeof floatBox.x === "number"
      ? floatBox.x : window.innerWidth - w - 76;
    var y = floatUser && floatBox
      && typeof floatBox.y === "number"
      ? floatBox.y : 64;
    x = Math.max(8, Math.min(window.innerWidth - 160, x));
    y = Math.max(56, Math.min(window.innerHeight - h - 56, y));
    floatBox = { x: x, y: y, w: w, h: h,
      user: floatUser };
    drawer.style.left = x + "px";
    drawer.style.top = y + "px";
    drawer.style.width = w + "px";
    drawer.style.height = h + "px";
    document.documentElement.style.setProperty(
      "--drawer-w", w + "px");
  }
  function saveFloat() {
    floatUser = true;
    if (floatBox) floatBox.user = true;
    try {
      localStorage.setItem(
        "ms-browser-float-v2", JSON.stringify(floatBox));
    } catch (e) {}
  }
  var baseSetWorkspace = setBrowserWorkspace;
  setBrowserWorkspace = function (on) {
    baseSetWorkspace(on);
    minimized = false;
    drawer.classList.remove("minimized");
    var live = $("#drawer-live");
    if (live) live.hidden = !on;
    applyFloat();
  };
  if (expandBtn) {
    expandBtn.removeEventListener("click", function () {});
  }
  var minBtn = $("#drawer-minimize");
  if (minBtn) minBtn.addEventListener("click", function () {
    if (!browserWorkspace) setBrowserWorkspace(true);
    minimized = !minimized;
    drawer.classList.toggle("minimized", minimized);
    minBtn.setAttribute("aria-label", minimized
      ? "Restore floating browser"
      : "Minimize browser to dock");
    minBtn.setAttribute("data-tip", minimized
      ? "Restore browser" : "Minimize: dock, chat stays visible");
    var dockEl = $("#drawer-dock-status");
    if (dockEl) dockEl.hidden = !minimized;
    var liveEl = $("#drawer-live");
    if (liveEl) liveEl.hidden = false;
    applyFloat();
  });
  var headEl = drawer.querySelector(".drawer-head");
  if (headEl) headEl.addEventListener("pointerdown",
    function (e) {
      if (!browserWorkspace || e.target.closest("button")
          || (!minimized && window.innerWidth <= 1279)) return;
      e.preventDefault();
      var sx = e.clientX, sy = e.clientY;
      var ox = minimized ? dockBox.x : floatBox.x;
      var oy = minimized ? dockBox.y : floatBox.y;
      function move(ev) {
        if (minimized) {
          dockBox.x = ox + ev.clientX - sx;
          dockBox.y = oy + ev.clientY - sy;
        } else {
          floatBox.x = ox + ev.clientX - sx;
          floatBox.y = oy + ev.clientY - sy;
        }
        applyFloat();
      }
      function up() {
        document.removeEventListener("pointermove", move);
        document.removeEventListener("pointerup", up);
        if (minimized) {
          var dockW = drawer.getBoundingClientRect().width;
          dockBox.x = dockBox.x + dockW / 2
            < window.innerWidth / 2
            ? 8 : window.innerWidth - dockW - 16;
          applyFloat();
          try {
            localStorage.setItem("ms-browser-dock-v1",
              JSON.stringify(dockBox));
          } catch (e2) {}
        } else saveFloat();
      }
      document.addEventListener("pointermove", move);
      document.addEventListener("pointerup", up);
    });
  var corner = $("#drawer-float-resize");
  if (corner) corner.addEventListener("pointerdown",
    function (e) {
      if (!browserWorkspace || window.innerWidth <= 1279)
        return;
      e.preventDefault(); e.stopPropagation();
      var sx = e.clientX, sy = e.clientY;
      var ow = floatBox.w, oh = floatBox.h;
      function move(ev) {
        floatBox.w = ow + ev.clientX - sx;
        floatBox.h = oh + ev.clientY - sy;
        applyFloat();
      }
      function up() {
        document.removeEventListener("pointermove", move);
        document.removeEventListener("pointerup", up);
        saveFloat();
      }
      document.addEventListener("pointermove", move);
      document.addEventListener("pointerup", up);
    });
  window.addEventListener("resize", applyFloat);
  /* Agent-first (Rangga, 23 Dec 2026): default surface is
     viewport + address/status + live indicator + essential
     human controls. Manual Start/Go/Click/Type/Screenshot/
     selector forms live in Manual/Advanced, shown only on
     explicit toggle or takeover. The agent drives through
     its built-in browser skill/tool from chat; external
     actions still ask approval. */
  var manualBtn = $("#drawer-manual");
  function setManual(on) {
    drawer.classList.toggle("manual", !!on);
    if (manualBtn) manualBtn.setAttribute(
      "aria-pressed", String(!!on));
  }
  if (manualBtn) manualBtn.addEventListener("click", function () {
    setManual(!drawer.classList.contains("manual"));
  });
  var pauseBtn = $("#drawer-pause");
  if (pauseBtn) pauseBtn.addEventListener("click", function () {
    var take = $("#drawer-takeover");
    if (take) take.click();
    setManual(true);
  });
  var badgeEl = $("#drawer-mode-badge");
  if (badgeEl && window.MutationObserver) {
    new MutationObserver(function () {
      var txt = badgeEl.textContent || "";
      if (/taken over|mengemudi|driving/i.test(txt)
          && !/agent/i.test(txt)) setManual(true);
    }).observe(badgeEl, { childList: true, characterData: true,
      subtree: true });
  }
  var addressEl = $("#drawer-address");
  if (addressEl) addressEl.addEventListener("focus", function () {
    if (!browserWorkspace) setBrowserWorkspace(true);
  });
  var viewEl = $("#drawer-view");
  if (viewEl && window.MutationObserver) {
    new MutationObserver(function () {
      if (!viewEl.hidden && !browserWorkspace
          && document.body.classList.contains("drawer-open")) {
        setBrowserWorkspace(true);
      }
    }).observe(viewEl, { attributes: true,
      attributeFilter: ["hidden"] });
    new MutationObserver(function () {
      applyFloat();
    }).observe(viewEl, { attributes: true,
      attributeFilter: ["hidden"] });
  }
  var grip = $("#drawer-resize");
  if (grip) {
    grip.addEventListener("pointerdown", function (e) {
      e.preventDefault();
      grip.setPointerCapture(e.pointerId);
      document.body.classList.add("drawer-resizing");
      function move(ev) {
        setDrawerW(window.innerWidth - ev.clientX, false);
      }
      function up(ev) {
        grip.removeEventListener("pointermove", move);
        grip.removeEventListener("pointerup", up);
        document.body.classList.remove("drawer-resizing");
        setDrawerW(window.innerWidth - ev.clientX, true);
      }
      grip.addEventListener("pointermove", move);
      grip.addEventListener("pointerup", up);
    });
    grip.addEventListener("keydown", function (e) {
      var cur = drawer.getBoundingClientRect().width;
      if (e.key === "ArrowLeft") {
        e.preventDefault(); setDrawerW(cur + 32, true);
      } else if (e.key === "ArrowRight") {
        e.preventDefault(); setDrawerW(cur - 32, true);
      }
    });
    grip.addEventListener("dblclick", function () {
      setDrawerW(browserWorkspace ? 720 : 440, true);
    });
  }
  function setDrawer(open) {
    document.body.classList.toggle("drawer-open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    if (open) drawer.removeAttribute("inert");
    else drawer.setAttribute("inert", "");
    scrim.hidden = !open;
    if (!open) setManual(false);
    openBtn.setAttribute("aria-expanded", String(open));
    if (open) {
      lastFocus = document.activeElement;
      /* Persistent session: reopening re-reads live state
         (page, history, screenshot) instead of a blank
         drawer. mothership-app.js owns the API. */
      document.dispatchEvent(
        new CustomEvent("ms-browser-open"));
      closeBtn.focus({ preventScroll: true });
    } else if (lastFocus && lastFocus.focus) {
      lastFocus.focus({ preventScroll: true });
    }
  }
  openBtn.addEventListener("click", function () {
    setDrawer(!document.body.classList.contains("drawer-open"));
  });
  closeBtn.addEventListener("click", function () { setDrawer(false); });
  scrim.addEventListener("click", function () { setDrawer(false); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape"
        && document.body.classList.contains("drawer-open")) {
      setDrawer(false);
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b"
        && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
      e.preventDefault();
      setDrawer(!document.body.classList.contains("drawer-open"));
    }
  });

  /* Mirror real session state into header pill + drawer. */
  var badge = $("#demo-badge"), statusLine = $("#status-line"),
      hdrState = $("#hdr-state"), drawerSession = $("#drawer-session");
  function mirrorState() {
    var connected = !!(statusLine
      && statusLine.classList.contains("connected"));
    if (hdrState) {
      hdrState.textContent = connected
        ? (document.body.dataset.msConnectedLabel || "Connected")
        : (document.body.dataset.msPreviewLabel || "Preview");
      hdrState.classList.toggle("on", connected);
    }
    if (drawerSession && badge && badge.textContent.trim()) {
      drawerSession.textContent = badge.textContent.trim();
    }
  }
  mirrorState();
  document.addEventListener("ms-language", function (e) {
    var t = e.detail && e.detail.chrome
      && e.detail.chrome.theme;
    if (!t) return;
    var kicker = $(".drawer-kicker", drawer);
    if (kicker) kicker.textContent = t.drawerKicker;
    var title = $("#drawer-title", drawer);
    if (title) title.textContent = t.drawerTitle;
    window.MSSetLabel(closeBtn,
      e.detail.chrome.browserClose, e.detail.chrome.close);
    mirrorState();
  });
  if (window.MutationObserver) {
    if (badge) new MutationObserver(mirrorState).observe(badge,
      { childList: true, characterData: true, subtree: true });
    if (statusLine) new MutationObserver(mirrorState).observe(statusLine,
      { attributes: true, attributeFilter: ["class"] });
  }

  /* Empty states: only while a container is truly empty. */
  [["#decision-list", "No approval cards yet",
    "Cards you request appear here, work once, and expire."],
   ["#event-stream", "No events recorded",
    "Real server events land here in order once connected."],
   ["#blackboard", "Nothing on the blackboard",
    "Shared memory entries with verbatim evidence appear here."],
   ["#wizard-granted", "No scopes granted",
    "Consent you record is listed here, never guessed."],
   ["#artifact-cards", "No artifacts yet",
    "Files the team produces will be listed here with proof."],
   ["#file-tree", "No files to show",
    "Workspace files appear here when the preview has data."]
  ].forEach(function (spec) {
    var hostEl = $(spec[0]);
    if (!hostEl) return;
    function render() {
      var existing = hostEl.querySelector(":scope > .state-empty");
      var hasReal = Array.prototype.some.call(hostEl.children,
        function (c) { return !c.classList.contains("state-empty"); });
      if (hasReal && existing) { existing.remove(); return; }
      if (!hasReal && !existing) {
        var li = document.createElement(
          hostEl.tagName === "UL" ? "li" : "div");
        li.className = "state-empty";
        li.innerHTML = '<span class="state-empty-rule"></span>'
          + "<p></p><small></small>";
        li.querySelector("p").textContent = spec[1];
        li.querySelector("small").textContent = spec[2];
        hostEl.appendChild(li);
      }
    }
    render();
    if (window.MutationObserver) {
      new MutationObserver(render).observe(hostEl, { childList: true });
    }
  });

  /* Loading + error states on status lines. */
  document.querySelectorAll(
    "#wizard-connect-state, #connect-state, #decision-result"
  ).forEach(function (el) {
    function classify() {
      var t = el.textContent.toLowerCase();
      el.classList.toggle("is-error",
        /fail|error|invalid|refused|denied|expired/.test(t));
      el.classList.toggle("is-ok",
        (/^connected\b/.test(t) || /approved|recorded|saved/.test(t))
        && !/not connected/.test(t)
        && !el.classList.contains("is-error"));
    }
    classify();
    if (window.MutationObserver) {
      new MutationObserver(classify).observe(el,
        { childList: true, characterData: true, subtree: true });
    }
  });
  [["#wizard-connect", "#wizard-connect-state"],
   ["#connect-local", "#connect-state"]].forEach(function (pair) {
    var btn = $(pair[0]), state = $(pair[1]);
    if (!btn) return;
    btn.addEventListener("click", function () {
      btn.setAttribute("aria-busy", "true");
      btn.disabled = true;
      var done = function () {
        btn.removeAttribute("aria-busy");
        btn.disabled = false;
      };
      var timer = setTimeout(done, 8000);
      if (state && window.MutationObserver) {
        var obs = new MutationObserver(function () {
          clearTimeout(timer); done(); obs.disconnect();
        });
        obs.observe(state,
          { childList: true, characterData: true, subtree: true });
      }
    });
  });
});

/* Background progress dock (18 Dec 2026): discuss tasks
   float in a dock that never covers the composer. The card
   node is MOVED, never rebuilt. Guarded to app.html.
   No network, no storage, nothing sent anywhere. */
document.addEventListener("DOMContentLoaded", function () {
  var actions = document.querySelector(".header-actions");
  if (!actions || !document.querySelector("#view-chat")) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var ICONS = {
    activity: '<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>',
    discuss: '<path d="M8 5h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-7l-4 4z"/>'
      + '<path d="M5 9H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h1"/>',
    approvals: '<path d="M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z"/>'
      + '<path d="M9 12l2 2 4-4"/>',
    fleet: '<path d="M12 3l4 8-4-2.4L8 11z"/><path d="M12 8.6V21"/>'
      + '<path d="M4.5 10l3 6-3-1.8L2 16z"/>'
      + '<path d="M19.5 10l3 6-3-1.8L17 16z"/>'
      + '<path d="M4.5 14.2V20M19.5 14.2V20"/>'
  };
  /* P0 rail (22 Dec 2026): floating Activity/Discuss/
     Approvals/Fleet panels and their four header icons are
     retired. Those cards live in the chat rail tabs
     (Activity/Approval) or their own view (Roles); approval
     has one surface. The progress dock below stays. */
  /* Background progress dock: #discuss-tasks moves out of the
     Discuss card into a floating dock, visible only while tasks
     exist, collapsible, dismissible until the content changes,
     and always parked clear of the composer. */
  var tasks = $("#discuss-tasks");
  if (!tasks) return;
  var dock = document.createElement("section");
  dock.className = "progress-dock";
  dock.id = "progress-dock";
  dock.setAttribute("aria-label", "Background progress");
  dock.hidden = true;
  dock.innerHTML = '<div class="dock-head">'
    + '<span class="dock-rule" aria-hidden="true"></span>'
    + '<span class="dock-label" role="status">Background</span>'
    + '<button type="button" class="dock-btn" id="dock-toggle"'
    + ' aria-expanded="true" aria-controls="discuss-tasks"'
    + ' aria-label="Collapse background progress"'
    + ' data-tip="Collapse background progress">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M6 15l6-6 6 6"/></svg></button>'
    + '<button type="button" class="dock-btn" id="dock-hide"'
    + ' aria-label="Hide background progress"'
    + ' data-tip="Hide background progress">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M6 6l12 12M18 6L6 18"/></svg></button></div>';
  dock.appendChild(tasks);
  document.body.appendChild(dock);
  var dockLabel = dock.querySelector(".dock-label"),
      dockToggle = $("#dock-toggle", dock),
      dismissedSig = "", collapsed = false;
  function dockSig() {
    return tasks.children.length + ":" + tasks.textContent.length;
  }
  function placeDock() {
    var composer = $("#composer"), fallback =
      window.innerWidth <= 759 ? 84 : 18, bottom = fallback;
    if (composer && composer.offsetParent !== null) {
      var top = composer.getBoundingClientRect().top;
      if (top > 0 && top < window.innerHeight) {
        bottom = Math.max(fallback, window.innerHeight - top + 12);
      }
    }
    bottom = Math.min(bottom, Math.max(fallback, window.innerHeight - 180));
    dock.style.setProperty("--dock-bottom", bottom + "px");
  }
  function syncDock() {
    var n = tasks.children.length, sig = dockSig();
    var show = n > 0 && sig !== dismissedSig;
    dock.hidden = !show;
    if (!show) return;
    dockLabel.textContent = "Background · " + n
      + (n === 1 ? " task" : " tasks");
    dock.classList.toggle("collapsed", collapsed);
    dockToggle.setAttribute("aria-expanded", String(!collapsed));
    window.MSSetLabel(dockToggle, collapsed
      ? "Expand background progress"
      : "Collapse background progress");
    placeDock();
  }
  dockToggle.addEventListener("click", function () {
    collapsed = !collapsed; syncDock();
  });
  $("#dock-hide", dock).addEventListener("click", function () {
    dismissedSig = dockSig(); syncDock();
  });
  syncDock();
  if (window.MutationObserver) {
    new MutationObserver(syncDock)
      .observe(tasks, { childList: true, subtree: true, characterData: true });
  }
  var ticking = false;
  function queuePlace() {
    if (ticking || dock.hidden) return;
    ticking = true;
    requestAnimationFrame(function () { ticking = false; placeDock(); });
  }
  window.addEventListener("scroll", queuePlace, { passive: true });
  window.addEventListener("resize", queuePlace);
  document.addEventListener("click", queuePlace);
});

/* Floating sidepanel bridge (20 Dec 2026, Rangga): proof
   surfaces used to feel like jumping to another app. Every
   surface now carries the same minimal retractable panel
   beside it: Work (the app shell) and Proof in one place.
   app.html has the full sidebar; editor.html has its own IDE
   rail; inside the app proof frame the shell panel is already
   there, so those three get no injected rail. */
document.addEventListener("DOMContentLoaded", function () {
  if (window.top !== window.self) return;
  if (document.querySelector("nav.thumb")) return;
  var page = (location.pathname.split("/").pop() || "").toLowerCase();
  if (page === "editor.html" || page === "app.html") return;
  var ICONS = {
    collapse: '<rect x="3" y="4" width="18" height="16" rx="2"/>'
      + '<path d="M9 4v16M16 10l-3 2 3 2"/>',
    chat: '<path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/>',
    overview: '<circle cx="12" cy="12" r="9"/>'
      + '<path d="M3 12h18M12 3c2.5 2.6 3.9 5.7 3.9 9'
      + 'S14.5 18.4 12 21c-2.5-2.6-3.9-5.7-3.9-9S9.5 5.6 12 3z"/>',
    feed: '<rect x="4" y="3" width="13" height="18" rx="2"/>'
      + '<path d="M17 8h2a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2"/>'
      + '<path d="M7.5 8h6M7.5 11.5h6"/>'
      + '<path d="m7.5 16 2 2 3.5-3.5"/>',
    workspace: '<rect x="3" y="4" width="18" height="16" rx="2"/>'
      + '<path d="M3 9h18M9 9v11"/>',
    inspector: '<circle cx="11" cy="11" r="7"/>'
      + '<path d="M21 21l-4.3-4.3M11 8v3l2 2"/>',
    memory: '<path d="M6 3h12v18l-6-4-6 4z"/>',
    meter: '<path d="M4 19a9 9 0 1 1 16 0"/>'
      + '<path d="M12 15l4-6"/><circle cx="12" cy="15" r="1"/>',
    leaps: '<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>'
  };
  function item(href, label, icon) {
    var current = page === href ? ' aria-current="page"' : "";
    return '<a href="' + href + '"' + current
      + ' aria-label="' + label + '" data-tip="' + label + '">'
      + '<svg viewBox="0 0 24 24" aria-hidden="true">'
      + ICONS[icon] + '</svg>'
      + '<span class="ms-rail-label">' + label + '</span></a>';
  }
  var rail = document.createElement("nav");
  rail.className = "ms-rail";
  rail.setAttribute("aria-label", "MotherShip sections");
  rail.innerHTML =
    '<button type="button" class="ms-rail-toggle"'
    + ' aria-expanded="false" aria-label="Expand sidepanel"'
    + ' data-tip="Expand sidepanel"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true">' + ICONS.collapse + '</svg>'
    + '<span class="ms-rail-label">Collapse</span></button>'
    + '<p class="ms-rail-group">Work</p>'
    + item("app.html", "App chat", "chat")
    + '<p class="ms-rail-group">Proof</p>'
    + item("index.html", "Overview", "overview")
    + item("feed.html", "Feed", "feed")
    + item("workspace.html", "Past work", "workspace")
    + item("inspector.html", "Proof", "inspector")
    + item("memory.html", "Memory", "memory")
    + item("meter.html", "Usage", "meter")
    + item("v050.html", "Progress", "leaps");
  document.body.appendChild(rail);
  document.body.classList.add("ms-has-rail");
  var toggle = rail.querySelector(".ms-rail-toggle");
  function setOpen(open) {
    rail.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
    window.MSSetLabel(toggle,
      open ? "Collapse sidepanel" : "Expand sidepanel");
    toggle.querySelector(".ms-rail-label").textContent =
      open ? "Collapse" : "Expand";
    try {
      localStorage.setItem("ms-rail", open ? "open" : "closed");
    } catch (e) {}
  }
  var saved = null;
  try { saved = localStorage.getItem("ms-rail"); } catch (e) {}
  setOpen(saved === "open");
  toggle.addEventListener("click", function () {
    setOpen(!rail.classList.contains("open"));
  });
});

/* THE tooltip layer (20 Dec 2026 shell lane): the only
   tooltip implementation in MotherShip. Editor/workspace
   local layers and the CSS pseudo-element tooltip
   are deleted; every surface uses this fixed layer, never
   clipped by rail overflow. Side-aware (rail right, header
   below, drawer left, else above), delayed on hover, warm
   when moving between controls, instant on keyboard focus,
   Esc/scroll/resize dismisses. The workspace Tooltips
   setting (body.ms-no-tooltips) really turns it off.
   aria-describedby is preserved, never clobbered. Touch
   taps never flash a tooltip. */
document.addEventListener("DOMContentLoaded", function () {
  var tip = document.createElement("div");
  tip.className = "ms-tooltip";
  tip.id = "ms-tooltip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  document.body.appendChild(tip);
  document.body.classList.add("ms-tip-layer");
  var current = null, pending = null, timer = null;
  var prevDescribedBy = null, warmUntil = 0;
  var lastTouchAt = 0;
  function enabled() {
    return !document.body.classList.contains("ms-no-tooltips");
  }
  function place(el) {
    var r = el.getBoundingClientRect();
    tip.hidden = false;
    var tw = tip.offsetWidth, th = tip.offsetHeight;
    var inRail = el.closest("nav.thumb, .ms-rail");
    var inDrawer = el.closest(".browser-drawer, .float-panel");
    var inHeader = el.closest("header");
    var x, y;
    if (inRail && window.innerWidth > 759) {
      x = r.right + 10; y = r.top + r.height / 2 - th / 2;
    } else if (inDrawer) {
      x = r.left - tw - 10; y = r.top + r.height / 2 - th / 2;
      if (x < 8) { x = r.left; y = r.bottom + 8; }
    } else if (inHeader || r.top < th + 16) {
      x = r.left + r.width / 2 - tw / 2; y = r.bottom + 8;
    } else {
      x = r.left + r.width / 2 - tw / 2; y = r.top - th - 8;
    }
    x = Math.max(8, Math.min(x, window.innerWidth - tw - 8));
    y = Math.max(8, Math.min(y, window.innerHeight - th - 8));
    tip.style.left = x + "px";
    tip.style.top = y + "px";
  }
  function restoreDescribedBy() {
    if (!current) return;
    if (prevDescribedBy) {
      current.setAttribute("aria-describedby", prevDescribedBy);
    } else {
      current.removeAttribute("aria-describedby");
    }
    prevDescribedBy = null;
  }
  function show(el) {
    if (!enabled()) return;
    if (window.innerWidth <= 759
        && document.body.classList.contains("toast-open")) {
      return;
    }
    var text = el.getAttribute("data-tip");
    if (!text) return;
    if (el.closest(".theme-dd.open")) return;
    if (current && current !== el) restoreDescribedBy();
    current = el;
    pending = null;
    tip.textContent = text;
    var existing = el.getAttribute("aria-describedby");
    prevDescribedBy = existing && existing !== "ms-tooltip"
      ? existing : null;
    el.setAttribute("aria-describedby",
      prevDescribedBy ? prevDescribedBy + " ms-tooltip"
        : "ms-tooltip");
    place(el);
    requestAnimationFrame(function () {
      if (current === el) tip.classList.add("on");
    });
  }
  function hide() {
    clearTimeout(timer);
    pending = null;
    if (current) warmUntil = Date.now() + 800;
    restoreDescribedBy();
    current = null;
    tip.classList.remove("on");
    tip.hidden = true;
  }
  window.MSTooltip = { hide: hide };
  function queue(el, instant) {
    if (!el || el === current || el === pending) return;
    if (!enabled()) return;
    clearTimeout(timer);
    pending = el;
    var delay = instant || Date.now() < warmUntil ? 0 : 350;
    timer = setTimeout(function () { show(el); }, delay);
  }
  document.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "touch") {
      lastTouchAt = Date.now();
      hide();
    }
  }, true);
  document.addEventListener("mouseover", function (e) {
    if (Date.now() - lastTouchAt < 700) return;
    if (window.matchMedia
        && window.matchMedia("(hover: none)").matches) return;
    queue(e.target.closest && e.target.closest("[data-tip]"));
  });
  document.addEventListener("mouseout", function (e) {
    var el = e.target.closest && e.target.closest("[data-tip]");
    if (!el) return;
    /* Moving between children of the same control is not
       leaving it: no flicker. */
    if (e.relatedTarget && el.contains(e.relatedTarget)) return;
    if (el === current || el === pending) hide();
  });
  document.addEventListener("focusin", function (e) {
    if (Date.now() - lastTouchAt < 500) return;
    if (window.matchMedia
        && window.matchMedia("(hover: none)").matches
        && window.innerWidth <= 759) return;
    var el = e.target.closest && e.target.closest("[data-tip]");
    if (el) queue(el, true);
  });
  document.addEventListener("focusout", function (e) {
    var el = e.target.closest && e.target.closest("[data-tip]");
    if (el && e.relatedTarget && el.contains(e.relatedTarget)) {
      return;
    }
    hide();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") hide();
  });
  window.addEventListener("scroll", hide, true);
  window.addEventListener("resize", hide);
});

/* Animated WebM logo playback: ONE owner for every
   surface (20 Dec 2026 consistency fix). This used to live
   in mothership-app.js, so only app.html animated while
   editor/workspace/proof pages stayed static. theme.js is
   loaded by every surface, so playback lives here beside
   swapLogo; app-shell.css owns sizing/blend/fallback.
   Static sibling shows on reduced motion (system or the
   workspace setting), forced colours, load/codec error
   and blocked autoplay; playback pauses hidden/offscreen
   instead of burning cycles in a hidden proof frame. */
(function () {
  function init() {
    var videos = document.querySelectorAll(
      "video.header-logo-video");
    if (!videos.length) return;
    var reduced = window.matchMedia
      ? window.matchMedia("(prefers-reduced-motion: reduce)")
      : { matches: false };
    var forced = window.matchMedia
      ? window.matchMedia("(forced-colors: active)")
      : { matches: false };
    videos.forEach(function (video) {
      var visible = true;
      var retryArmed = false;
      function wantsMotion() {
        /* Forced colours win over explicit "on" (lane B
           probe): app-shell.css shows the monogram static,
           so playback must pause too, not burn cycles
           behind a display:none video. */
        if (forced.matches) return false;
        var mode = document.documentElement.getAttribute(
          "data-logo-motion");
        if (mode === "on") return true;
        if (mode === "off") return false;
        return !reduced.matches && !(document.body
          && document.body.classList
            .contains("ms-reduced-motion"));
      }
      function fail() {
        video.dataset.logoFailed = "1";
        video.classList.add("logo-static-only");
        video.pause();
      }
      function blocked(err) {
        /* pause() interrupting a pending play() rejects with
           AbortError; that is our own sync, not an autoplay
           block, and must not flash the static fallback. */
        if (err && err.name === "AbortError") return;
        if (video.dataset.logoFailed || !wantsMotion()) return;
        video.classList.add("logo-static-only");
        if (retryArmed) return;
        retryArmed = true;
        var retry = function () {
          retryArmed = false;
          video.classList.remove("logo-static-only");
          sync();
        };
        document.addEventListener("pointerdown", retry,
          { once: true });
        document.addEventListener("keydown", retry,
          { once: true });
      }
      function sync() {
        if (video.dataset.logoFailed) { video.pause(); return; }
        if (!wantsMotion() || document.hidden || !visible) {
          video.pause();
          return;
        }
        if (!video.paused) return;
        var played;
        try { played = video.play(); }
        catch (e) { blocked(); return; }
        if (played && played.catch) played.catch(blocked);
      }
      if (video.canPlayType
          && !video.canPlayType('video/webm; codecs="vp9"')
          && !video.canPlayType("video/webm")) {
        fail();
        return;
      }
      /* Error before init (20 Dec 2026 logo audit, probe-
         proven): the <source> fetch starts at parse time,
         long before DOMContentLoaded installs the error
         listener, so a fast 404/corrupt WebM fired into
         the void and play() on NETWORK_NO_SOURCE never
         settles: logo froze on the poster forever and the
         static fallback never showed. Check the state that
         already happened before the first sync. */
      if (video.error || video.networkState === 3) {
        fail();
        return;
      }
      document.addEventListener("ms-logo-motion", sync);
      video.addEventListener("playing", function () {
        if (!video.dataset.logoFailed)
          video.classList.remove("logo-static-only");
      });
      video.addEventListener("error", fail, true);
      document.addEventListener("visibilitychange", sync);
      if (reduced.addEventListener)
        reduced.addEventListener("change", sync);
      if (forced.addEventListener)
        forced.addEventListener("change", sync);
      if (window.IntersectionObserver) {
        new IntersectionObserver(function (entries) {
          visible = entries[0].isIntersecting;
          sync();
        }, { threshold: 0.01 }).observe(video);
      }
      if (window.MutationObserver && document.body) {
        new MutationObserver(sync).observe(document.body,
          { attributes: true, attributeFilter: ["class"] });
      }
      sync();
    });
  }
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", init);
  else init();
})();

/* Logo never breaks (20 Dec 2026, Rangga screenshot: broken
   glyph + alt text, no animated WebM). Fallback chain for
   every header logo img: theme asset -> root logo webp ->
   styled wordmark. A broken-image glyph is never shown. */
document.addEventListener("error", function (e) {
  var img = e.target;
  if (!img || img.tagName !== "IMG"
      || !img.classList.contains("header-logo")) return;
  if (!img.dataset.logoFallback) {
    img.dataset.logoFallback = "1";
    img.removeAttribute("srcset");
    img.src = "neugi-mothership-logo.webp";
    return;
  }
  var mark = document.createElement("span");
  mark.className = "header-wordmark header-logo-static";
  mark.textContent = "MotherShip";
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", "MotherShip");
  img.replaceWith(mark);
}, true);

/* Command palette (innovation, 20 Dec 2026): Ctrl/Cmd+K
   jumps anywhere in the shell, keyboard only, no mouse
   hunting through rails. App surface only; actions reuse
   the same buttons the human would click. Proof surfaces
   are first-class items: on desktop #nav-more is hidden
   (the sidebar shows the Proof cluster inline), so the
   old "Proof surfaces" item clicked a hidden button and
   did nothing. Each surface now opens in the Proof view
   through its rail link, same as clicking the rail.
   Labels follow the one dictionary in mothership-app.js
   via ms-language. APG combobox: aria-expanded/controls/
   activedescendant on the input, listbox/option with
   aria-selected, Esc closes and returns focus. */
document.addEventListener("DOMContentLoaded", function () {
  if (!document.querySelector("nav.thumb")) return;
  var VIEWS = ["chat", "files", "editor", "terminal",
    "artifacts", "roles", "settings"];
  var PROOF = ["index.html", "feed.html", "editor.html",
    "workspace.html", "inspector.html", "memory.html",
    "meter.html", "v050.html"];
  var labels = {
    nav: { chat: "Chat", files: "Files", editor: "Editor",
      terminal: "Terminal", artifacts: "Artifacts",
      roles: "Roles", settings: "Settings",
      proofSurfaces: "Proof surfaces" },
    proofLinks: { "index.html": "Overview",
      "feed.html": "Feed", "editor.html": "Editor",
      "workspace.html": "Past work",
      "inspector.html": "Proof",
      "memory.html": "Memory", "meter.html": "Usage",
      "v050.html": "Progress" },
    theme: { palette: "Command palette",
      palettePlaceholder: "Jump to a view, action, chat, setting, or memory…",
      paletteJump: "Jump to",
      browserPanel: "Browser",
      cycleTheme: "Cycle theme",
      sidepanel: "Collapse / expand sidepanel",
      proofSurfaces: "Proof surfaces",
      paletteRecent: "Recent", paletteActions: "Actions",
      paletteChat: "Chat", paletteSettings: "Settings",
      paletteMemory: "Memory",
      paletteEmpty: "No match. Try a view, action, or word from chat.",
      organismAction: "Organism status",
      approvalsAction: "Approvals waiting",
      checkpointAction: "Checkpoints",
      densityAction: "Toggle density",
      shortcutsAction: "Keyboard shortcuts",
      aboutAction: "About MotherShip",
      updateAction: "Check for updates",
      projectAction: "Add project" }
  };
  var box = document.createElement("div");
  box.className = "ms-palette";
  box.hidden = true;
  box.innerHTML = '<div class="ms-palette-card" role="dialog"'
    + ' aria-modal="true" aria-label="Command palette">'
    + '<input type="text" id="ms-palette-input"'
    + ' role="combobox" aria-expanded="false"'
    + ' aria-controls="ms-palette-list"'
    + ' aria-autocomplete="list"'
    + ' placeholder="Jump to… (Esc closes)"'
    + ' aria-label="Jump to">'
    + '<ul class="ms-palette-list" id="ms-palette-list"'
    + ' role="listbox" aria-label="Command palette"></ul></div>';
  document.body.appendChild(box);
  var card = box.querySelector(".ms-palette-card");
  var input = box.querySelector("input");
  var list = box.querySelector("ul");
  function openProof(href) {
    var link = document.querySelector(
      'a[data-proof="' + href + '"]');
    if (link) { link.click(); return; }
    var more = document.querySelector("#nav-more");
    if (more && more.offsetParent !== null) more.click();
  }
  function buildActions() {
    var actions = VIEWS.map(function (view) {
      return { id: "view-" + view,
        hint: { chat: "Alt+1", files: "Alt+2",
          artifacts: "Alt+3", roles: "Alt+4",
          settings: "Alt+5" }[view] || "",
        kind: labels.theme.paletteActions,
        label: labels.nav[view] || view,
        run: function () {
          var btn = document.querySelector(
            '[data-view-link="' + view + '"]');
          if (btn) btn.click();
        } };
    });
    actions.push({
      label: labels.theme.proofSurfaces
        || labels.nav.proofSurfaces,
      run: function () {
        var more = document.querySelector("#nav-more");
        if (more && more.offsetParent !== null
            && window.innerWidth <= 899) {
          more.click();
          var first = document.querySelector(
            "a[data-proof]");
          if (first) first.focus({ preventScroll: true });
          return;
        }
        openProof("index.html");
      } });
    PROOF.forEach(function (href) {
      actions.push({
        label: labels.proofLinks[href] || href,
        run: function () { openProof(href); } });
    });
    actions.push({ label: labels.theme.browserPanel,
      hint: "Ctrl+B",
      run: function () {
        var b = document.querySelector("#drawer-open");
        if (b) b.click();
      } });
    actions.push({ label: labels.theme.cycleTheme,
      run: function () {
        if (!window.MSTheme) return;
        var themes = window.MSTheme.themes;
        var next = themes[(themes.indexOf(
          window.MSTheme.get()) + 1) % themes.length];
        window.MSTheme.set(next);
        var picker = document.querySelector("#theme-picker");
        if (picker) picker.value = next;
      } });
    [["organismAction", "#organism-open"],
     ["approvalsAction", "#rail-tab-approval"],
     ["checkpointAction", "#checkpoint-open"]].forEach(
      function (pair) {
        actions.push({ id: pair[0],
          kind: labels.theme.paletteActions,
          label: labels.theme[pair[0]],
          run: function () {
            var b = document.querySelector(pair[1]);
            if (b) b.click();
          } });
      });
    actions.push({ id: "densityAction",
      kind: labels.theme.paletteActions,
      label: labels.theme.densityAction,
      run: function () {
        var sel = document.querySelector("#density-picker");
        if (!sel) return;
        sel.value = sel.value === "compact"
          ? "comfortable" : "compact";
        sel.dispatchEvent(new Event("change",
          { bubbles: true }));
      } });
    actions.push({ id: "shortcutsAction", hint: "?",
      kind: labels.theme.paletteActions,
      label: labels.theme.shortcutsAction,
      run: function () {
        document.dispatchEvent(new KeyboardEvent("keydown",
          { key: "?", bubbles: true }));
      } });
    [["aboutAction", "#about-open"],
     ["updateAction", "#about-update-check"],
     ["projectAction", "#project-add-open"]].forEach(
      function (pair) {
        if (!document.querySelector(pair[1])) return;
        actions.push({ id: pair[0],
          kind: labels.theme.paletteActions,
          label: labels.theme[pair[0]],
          run: function () {
            var b = document.querySelector(pair[1]);
            if (b) b.click();
          } });
      });
    actions.push({ label: labels.theme.sidepanel,
      run: function () {
        var t = document.querySelector("#sidebar-toggle");
        if (t) t.click();
      } });
    return actions;
  }
  var actions = buildActions();
  var shown = actions, sel = 0, opener = null;
  function fuzzy(q, text) {
    q = q.toLowerCase(); text = text.toLowerCase();
    if (!q) return 1;
    if (text.includes(q)) return 100 - q.length;
    var score = 0, ti = 0;
    for (var i = 0; i < q.length; i++) {
      var found = text.indexOf(q[i], ti);
      if (found < 0) return 0;
      score += found === ti ? 3 : 1; ti = found + 1;
    }
    return score;
  }
  function recentIds() {
    try { return JSON.parse(
      localStorage.getItem("ms-palette-recent") || "[]"); }
    catch (e) { return []; }
  }
  function searchItems(q) {
    if (!q) return [];
    var items = [];
    function push(kind, el, view) {
      var titleEl = el.querySelector(
        "h3,h4,strong,label,.setting-title");
      var text = ((titleEl && titleEl.textContent)
        || el.textContent || "").trim()
        .replace(/\s+/g, " ");
      if (text.length < 3) return;
      var score = fuzzy(q, text);
      if (!score) return;
      items.push({ label: text.slice(0, 64), kind: kind,
        score: score, run: function () {
          var btn = document.querySelector(
            '[data-view-link="' + view + '"]');
          if (btn) btn.click();
          if (el.scrollIntoView) el.scrollIntoView(
            { behavior: "smooth", block: "center" });
        } });
    }
    document.querySelectorAll("#chat-log .msg").forEach(
      function (el) { push(labels.theme.paletteChat, el, "chat"); });
    document.querySelectorAll("#setting-list .setting").forEach(
      function (el) {
        push(labels.theme.paletteSettings, el, "settings"); });
    var mem = document.querySelector("#memory-provenance");
    if (mem) Array.prototype.forEach.call(mem.children,
      function (el) {
        push(labels.theme.paletteMemory, el, "settings"); });
    return items.sort(function (a, b) {
      return b.score - a.score; }).slice(0, 8);
  }
  function computeShown() {
    var q = input.value.trim();
    var recent = recentIds();
    var scored = actions.map(function (a) {
      var copy = Object.assign({}, a);
      copy.score = fuzzy(q, a.label)
        + (a.id && recent.includes(a.id)
          ? 40 - recent.indexOf(a.id) : 0);
      copy.recent = !!(a.id && recent.includes(a.id));
      return copy;
    }).filter(function (a) { return a.score > 0; })
      .sort(function (a, b) { return b.score - a.score; });
    if (!q) scored = scored.slice(0, 10);
    shown = scored.concat(searchItems(q));
    sel = 0;
  }
  function runItem(a) {
    if (a.id) {
      var recent = recentIds().filter(function (id) {
        return id !== a.id; });
      recent.unshift(a.id);
      try { localStorage.setItem("ms-palette-recent",
        JSON.stringify(recent.slice(0, 6))); } catch (e) {}
    }
    try { localStorage.setItem("ms-palette-used", "true"); }
    catch (e) {}
    close(false); a.run();
  }
  function render() {
    list.innerHTML = "";
    if (!shown.length) {
      var empty = document.createElement("li");
      empty.className = "ms-palette-empty";
      empty.textContent = labels.theme.paletteEmpty;
      list.appendChild(empty);
    }
    var lastKind = "";
    shown.forEach(function (a, i) {
      var kind = a.kind || labels.theme.paletteActions;
      if (kind !== lastKind) {
        lastKind = kind;
        var head = document.createElement("li");
        head.className = "ms-palette-kind";
        head.setAttribute("aria-hidden", "true");
        head.textContent = !input.value.trim() && a.recent
          ? labels.theme.paletteRecent : kind;
        list.appendChild(head);
      }
      var li = document.createElement("li");
      var label = document.createElement("span");
      label.textContent = a.label;
      li.appendChild(label);
      if (a.hint) {
        var kbd = document.createElement("kbd");
        kbd.className = "ms-palette-hint";
        kbd.textContent = a.hint;
        li.appendChild(kbd);
      }
      li.id = "ms-palette-opt-" + i;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected",
        i === sel ? "true" : "false");
      li.className = i === sel ? "sel" : "";
      li.addEventListener("click", function () { runItem(a); });
      list.appendChild(li);
    });
    input.setAttribute("aria-expanded",
      box.hidden ? "false" : "true");
    if (shown[sel]) {
      input.setAttribute("aria-activedescendant",
        "ms-palette-opt-" + sel);
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  }
  function open() {
    opener = document.activeElement;
    box.hidden = false;
    input.value = "";
    computeShown();
    render();
    input.focus();
  }
  function close(restoreFocus) {
    box.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    if (restoreFocus && opener && opener.focus
        && document.contains(opener)) {
      opener.focus({ preventScroll: true });
    }
    opener = null;
  }
  input.addEventListener("input", function () {
    computeShown(); render();
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      sel = Math.min(sel + 1, shown.length - 1); render();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      sel = Math.max(sel - 1, 0); render();
    } else if (e.key === "Home") {
      e.preventDefault(); sel = 0; render();
    } else if (e.key === "End") {
      e.preventDefault();
      sel = Math.max(shown.length - 1, 0); render();
    } else if (e.key === "Enter" && shown[sel]) {
      runItem(shown[sel]);
    } else if (e.key === "Escape") {
      e.preventDefault(); close(true);
    } else if (e.key === "Tab") {
      /* Modal palette: the input is the only tab stop. */
      e.preventDefault(); input.focus();
    }
  });
  box.addEventListener("click", function (e) {
    if (e.target === box) close(true);
  });
  document.addEventListener("keydown", function (e) {
    if ((e.metaKey || e.ctrlKey)
        && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (box.hidden) open(); else close(true);
    }
  });
  document.addEventListener("ms-language", function (e) {
    var d = e.detail || {};
    if (d.nav) labels.nav = d.nav;
    if (d.proof && d.proof.links)
      labels.proofLinks = d.proof.links;
    if (d.chrome && d.chrome.theme)
      labels.theme = d.chrome.theme;
    card.setAttribute("aria-label", labels.theme.palette);
    list.setAttribute("aria-label", labels.theme.palette);
    input.setAttribute("placeholder",
      labels.theme.palettePlaceholder);
    input.setAttribute("aria-label", labels.theme.paletteJump);
    actions = buildActions();
    if (!box.hidden) {
      computeShown(); render();
    }
  });
});

/* Embedded Escape bridge + mobile overlay trap.
   Inside the IDE/Proof iframe, Escape posts to the parent
   shell, which owns closing drawer/float/About (one owner
   in mothership-app.js). A frame-local modal (editor
   overlay, palette) still closes itself first. Drawer and
   float panels are non-modal on desktop (push, chat stays
   usable); only the small-screen overlay form traps Tab. */
document.addEventListener("keydown", function (e) {
  if (e.key === "Escape" && window.top !== window.self
      && !document.querySelector(".overlay.open")
      && !document.querySelector(
        ".ms-palette:not([hidden])")) {
    try {
      window.parent.postMessage({ type: "ms-escape" },
        location.origin);
    } catch (err) {}
  }
  if (e.key !== "Tab" || window.innerWidth > 759) return;
  var panel = document.body.classList.contains("drawer-open")
    ? document.querySelector("#browser-drawer")
    : document.querySelector(".float-panel.open");
  if (!panel) return;
  var focusables = Array.prototype.filter.call(
    panel.querySelectorAll(
      "button,input,select,textarea,a[href],[tabindex]"),
    function (el) {
      return !el.disabled && el.offsetParent !== null
        && el.getAttribute("tabindex") !== "-1";
    });
  if (!focusables.length) return;
  var first = focusables[0];
  var last = focusables[focusables.length - 1];
  if (e.shiftKey && document.activeElement === first) {
    e.preventDefault(); last.focus();
  } else if (!e.shiftKey
      && document.activeElement === last) {
    e.preventDefault(); first.focus();
  }
});

/* Frame language applier (Lane B i18n, 21 Dec 2026).
   The ONE dictionary owner is I18N.frame in
   mothership-app.js; this file only transports/applies it:
   parent shell sends it via ms-language detail +
   postMessage, standalone frame pages read localStorage.
   Exact-match on normalized static chrome text; recorded/
   sample content is absent from the dict and untouched.
   English restores the captured originals. No second dict. */
(function () {
  var dict = {};
  var origText = new WeakMap();
  var origAttr = new WeakMap();
  var ATTRS = ["aria-label", "title", "placeholder",
    "data-tip"];
  function norm(x) {
    return String(x).replace(/\s+/g, " ").trim();
  }
  function skipNode(node) {
    var el = node.parentElement;
    while (el) {
      var tag = el.tagName;
      if (tag === "SCRIPT" || tag === "STYLE"
          || tag === "CODE" || tag === "PRE"
          || tag === "TEXTAREA") return true;
      el = el.parentElement;
    }
    return false;
  }
  /* Idempotent apply (22 Dec 2026 flicker fix): the observer
     below re-applies on our own characterData writes, so a
     translated node must be recognised as already translated.
     The old code saw "Aplikasi" (not a dict key) plus a stored
     original and restored "App"; the observer then translated
     again, oscillating every flush (~60 ms) on every static
     node only this walker owns, visibly the rail App link.
     Records keep {orig, applied}: raw === applied is stable
     unless the dict changed under us; raw neither orig nor
     applied is new content and is evaluated fresh. */
  function translated(raw, key) {
    var lead = raw.match(/^\s*/)[0];
    var tail = raw.match(/\s*$/)[0];
    return lead + dict[key] + tail;
  }
  function applyText(node) {
    if (skipNode(node)) return;
    var raw = node.nodeValue;
    var key = norm(raw);
    if (!key) return;
    var rec = origText.get(node);
    if (rec && raw === rec.applied) {
      var origKey = norm(rec.orig);
      if (Object.prototype.hasOwnProperty.call(dict, origKey)) {
        var want = translated(rec.orig, origKey);
        if (want !== raw) {
          rec.applied = want;
          node.nodeValue = want;
        }
      } else {
        origText.delete(node);
        node.nodeValue = rec.orig;
      }
      return;
    }
    if (rec) origText.delete(node);
    if (Object.prototype.hasOwnProperty.call(dict, key)) {
      var applied = translated(raw, key);
      origText.set(node, {orig: raw, applied: applied});
      if (applied !== raw) node.nodeValue = applied;
    }
  }
  function applyAttrs(el) {
    ATTRS.forEach(function (a) {
      if (!el.hasAttribute || !el.hasAttribute(a)) return;
      var raw = el.getAttribute(a);
      var key = norm(raw);
      var store = origAttr.get(el) || {};
      var rec = store[a];
      if (rec && raw === rec.applied) {
        var origKey = norm(rec.orig);
        if (Object.prototype.hasOwnProperty.call(dict, origKey)) {
          if (dict[origKey] !== raw) {
            rec.applied = dict[origKey];
            el.setAttribute(a, rec.applied);
          }
        } else {
          delete store[a];
          el.setAttribute(a, rec.orig);
        }
        origAttr.set(el, store);
        return;
      }
      if (rec) delete store[a];
      if (Object.prototype.hasOwnProperty.call(dict, key)) {
        store[a] = {orig: raw, applied: dict[key]};
        if (dict[key] !== raw) el.setAttribute(a, dict[key]);
      }
      origAttr.set(el, store);
    });
  }
  var applying = false;
  function apply(root) {
    if (applying || !document.body) return;
    applying = true;
    try {
      var scope = root || document.body;
      if (scope.nodeType === 3) { applyText(scope); return; }
      if (scope.nodeType !== 1) return;
      applyAttrs(scope);
      var walker = document.createTreeWalker(scope,
        NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
      var n;
      while ((n = walker.nextNode())) {
        if (n.nodeType === 3) applyText(n);
        else applyAttrs(n);
      }
    } finally { applying = false; }
  }
  function setLanguage(lang, frame) {
    dict = frame || {};
    if (document.documentElement)
      document.documentElement.lang =
        lang === "Bahasa Indonesia" ? "id" : "en";
    apply(document.body);
  }
  document.addEventListener("ms-language", function (e) {
    var d = e.detail || {};
    if (d.frame) setLanguage(d.lang, d.frame);
  });
  window.addEventListener("message", function (e) {
    var d = e.data || {};
    if (d.type === "ms-frame-language")
      setLanguage(d.lang, d.frame);
  });
  window.addEventListener("storage", function (e) {
    if (e.key === "ms-frame" || e.key === "ms-language")
      boot();
  });
  function boot() {
    try {
      var lang = localStorage.getItem("ms-language");
      var frame = JSON.parse(
        localStorage.getItem("ms-frame") || "{}");
      if (lang && lang !== "English")
        setLanguage(lang, frame);
      else if (lang) setLanguage(lang, {});
    } catch (err) {}
  }
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", boot);
  else boot();
  /* Dynamic frame renders: translate added chrome that
     matches the dict; recorded content never matches. */
  var pending = [];
  var scheduled = false;
  function flush() {
    scheduled = false;
    var nodes = pending; pending = [];
    nodes.forEach(function (n) {
      if (n.isConnected) apply(n);
    });
  }
  function observe() {
    if (!document.body) return;
    new MutationObserver(function (muts) {
      if (applying) return;
      muts.forEach(function (m) {
        m.addedNodes.forEach(function (n) {
          pending.push(n);
        });
        if (m.type === "characterData") pending.push(m.target);
        if (m.type === "attributes") pending.push(m.target);
      });
      if (pending.length && !scheduled) {
        scheduled = true;
        setTimeout(flush, 60);
      }
    }).observe(document.body,
      {childList: true, subtree: true, characterData: true,
       attributes: true, attributeFilter: ATTRS});
  }
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", observe);
  else observe();
})();

/* Service worker registration: ONE owner (20 Dec 2026 logo
   audit). This was copy-pasted inline into 7 pages plus
   mothership-app.js, and editor.html never registered at
   all, so opening the editor first meant no offline shell
   (and no cached logo) until another surface was visited.
   theme.js loads on every surface; registration lives here
   and nowhere else. */
(function () {
  if ("serviceWorker" in navigator
      && location.protocol !== "file:") {
    var hadController = !!navigator.serviceWorker.controller;
    function showUpdateBanner(cacheName) {
      // Audit v0.10.21 #4: every surface (editor too)
      // learns a new shell activated; banner, never a
      // forced reload over a dirty editor buffer.  Guard
      // is per cache version, not once per tab lifetime.
      var key = "ms-sw-banner:" + (cacheName || "next");
      try {
        if (sessionStorage.getItem(key)) return;
        sessionStorage.setItem(key, "1");
      } catch (e) {}
      if (document.getElementById("ms-sw-banner")) return;
      var bar = document.createElement("div");
      bar.id = "ms-sw-banner";
      bar.setAttribute("role", "status");
      bar.style.cssText = "position:fixed;left:50%;"
        + "bottom:16px;transform:translateX(-50%);"
        + "z-index:9999;display:flex;gap:10px;"
        + "align-items:center;padding:8px 12px;"
        + "border-radius:999px;background:#101418;"
        + "color:#e8f5e9;border:1px solid #8df504;"
        + "font:13px system-ui,sans-serif;"
        + "box-shadow:0 8px 28px rgba(0,0,0,.45)";
      var id = (document.documentElement.lang || "")
        .toLowerCase().indexOf("id") === 0;
      var label = document.createElement("span");
      label.textContent = id
        ? "Versi baru tersedia" : "New version ready";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = id ? "Muat ulang" : "Reload";
      btn.style.cssText = "border:0;border-radius:999px;"
        + "padding:4px 12px;background:#8df504;"
        + "color:#101418;font:inherit;cursor:pointer";
      btn.addEventListener("click", function () {
        location.reload();
      });
      var close = document.createElement("button");
      close.type = "button";
      close.setAttribute("aria-label",
        id ? "Tutup" : "Dismiss");
      close.textContent = "\u00d7";
      close.style.cssText = "border:0;background:none;"
        + "color:inherit;font:inherit;cursor:pointer";
      close.addEventListener("click", function () {
        bar.remove();
      });
      bar.append(label, btn, close);
      document.body.appendChild(bar);
    }
    navigator.serviceWorker.addEventListener("message",
      function (event) {
        if (hadController && event.data
            && event.data.type === "ms-sw-activated") {
          showUpdateBanner(event.data.cache);
        }
      });
    navigator.serviceWorker.register("sw.js",
      {updateViaCache: "none"})
      .then(function (r) {
        r.update();
        // Long-lived tab during a one-liner upgrade must
        // notice the new worker without navigation.
        setInterval(function () { r.update(); }, 60000);
        document.addEventListener("visibilitychange",
          function () {
            if (!document.hidden) r.update();
          });
      })
      .catch(function () {});
  }
})();
