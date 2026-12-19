"use strict";
/* MotherShip theme: Hull Signal default, measured from the
   slim logo palette (orange #f97002, silver #d7d8d9).
   Persisted per user in this browser, shared by workspace,
   editor and app. Colour tokens only, layout never changes. */
(function () {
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
  }
  function set(name) {
    var theme = apply(name);
    try { localStorage.setItem(KEY, theme); } catch (e) {}
    return theme;
  }
  apply(stored());
  document.addEventListener("DOMContentLoaded", function () {
    apply(stored());
    /* Theme picker parity (reaudit D-2): any surface with a
       #theme-picker select gets the same five themes the
       workspace dropdown offers, persisted via MSTheme.set. */
    var picker = document.querySelector("#theme-picker");
    if (!picker && !document.querySelector("#theme-dd")) {
      /* Reaudit v0.9.6 item 11: picker parity on every surface,
         not only workspace/app Settings. Inject the same compact
         select into the surfaces nav (or header) so theme choice
         is reachable everywhere, persisted via MSTheme.set. */
      var host = null;
      [".brand", "header.top", "nav.site-nav", "nav.surfaces",
       "header"].forEach(function (sel) {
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
  });
  window.MSTheme = { themes: THEMES.slice(), get: stored, set: set, apply: apply };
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
    + ' aria-labelledby="drawer-title" aria-hidden="true" inert>'
    + '<div class="drawer-resize" id="drawer-resize" role="separator"'
    + ' aria-orientation="vertical" tabindex="0"'
    + ' aria-label="Resize browser panel"'
    + ' data-tip="Drag to resize the browser panel"></div>'
    + '<div class="drawer-head"><div>'
    + '<p class="drawer-kicker">MotherShip surface</p>'
    + '<h2 id="drawer-title">Browser</h2></div>'
    + '<button type="button" class="hdr-icon-btn" id="drawer-close"'
    + ' aria-label="Close browser drawer" title="Close">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M6 6l12 12M18 6L6 18"/></svg></button></div>'
    + '<div class="drawer-body">'
    + '<p class="demo-badge" id="drawer-mode-badge">Experimental, born OFF</p>'
    + '<p class="hint" id="drawer-browser-note">Browser control is'
    + ' experimental and OFF by default. Connect the local app and turn'
    + ' it on in Settings: this drawer then drives a real local'
    + ' Chromium over loopback CDP, beside the chat, never instead'
    + ' of it. External actions ask your approval first.</p>'
    + '<div class="drawer-controls">'
    + '<button type="button" class="primary" id="drawer-enable">'
    + 'Enable browser control (experimental)</button></div>'
    + '<div class="drawer-controls">'
    + '<button type="button" id="drawer-start">Start browser</button>'
    + '<button type="button" id="drawer-takeover" disabled>Take over</button>'
    + '<button type="button" id="drawer-close-browser" disabled>Close</button>'
    + '</div>'
    + '<label class="drawer-url">Address<span class="drawer-url-row">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
    + '<path d="M3 12h18M12 3c2.5 2.6 3.9 5.7 3.9 9S14.5 18.4 12 21'
    + 'c-2.5-2.6-3.9-5.7-3.9-9S9.5 5.6 12 3z"/></svg>'
    + '<input type="text" id="drawer-address" autocomplete="off"'
    + ' placeholder="https://example.org (take over to drive)" disabled'
    + ' aria-describedby="drawer-browser-note"></span></label>'
    + '<div class="drawer-controls drawer-nav-row">'
    + '<button type="button" class="icon-btn" id="drawer-back" disabled'
    + ' aria-label="Back" data-tip="Back"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button>'
    + '<button type="button" class="icon-btn" id="drawer-forward" disabled'
    + ' aria-label="Forward" data-tip="Forward"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg></button>'
    + '<button type="button" class="icon-btn" id="drawer-reload" disabled'
    + ' aria-label="Reload" data-tip="Reload page"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5"/></svg></button>'
    + '<button type="button" class="icon-btn" id="drawer-ask"'
    + ' aria-label="Ask about this page"'
    + ' data-tip="Ask about this page in chat"><svg viewBox="0 0 24 24"'
    + ' aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/>'
    + '<path d="M9.5 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-.9.7-.9 1.7"/>'
    + '<path d="M12 17h.01"/></svg></button>'
    + '<button type="button" class="primary" id="drawer-go" disabled>Go</button>'
    + '<button type="button" id="drawer-shot" disabled>Screenshot</button>'
    + '</div>'
    + '<div class="drawer-approval" id="drawer-approval" hidden></div>'
    + '<figure class="drawer-view" id="drawer-view" hidden>'
    + '<img id="drawer-img" alt="Screenshot of the page in the drawer browser">'
    + '<figcaption id="drawer-caption"></figcaption></figure>'
    + '<div class="drawer-empty" id="drawer-empty" aria-hidden="true">'
    + '<span class="drawer-empty-rule"></span><p>No page open</p>'
    + '<small>Start the browser, take over, and open a page here.</small></div>'
    + '<h3 class="drawer-section">Click and type</h3>'
    + '<label class="drawer-url">Selector or visible text'
    + '<span class="drawer-url-row"><input type="text" id="drawer-selector"'
    + ' autocomplete="off" placeholder="#submit or Send" disabled></span></label>'
    + '<div class="drawer-controls">'
    + '<button type="button" id="drawer-click" disabled>Click</button></div>'
    + '<label class="drawer-url">Text to type'
    + '<span class="drawer-url-row"><input type="text" id="drawer-type-text"'
    + ' autocomplete="off" placeholder="Type into the focused field" disabled></span></label>'
    + '<div class="drawer-controls">'
    + '<button type="button" id="drawer-type" disabled>Type</button>'
    + '<label class="drawer-check"><input type="checkbox" id="drawer-submit">'
    + ' then Enter</label></div>'
    + '<p class="hint" id="drawer-status" role="status"></p>'
    + '<h3 class="drawer-section">Session</h3>'
    + '<p class="drawer-session" id="drawer-session" role="status">'
    + 'Preview: not connected.</p>'
    + '<p class="hint">Session is persistent: closing this panel'
    + ' keeps the browser, its page and history alive; reopen'
    + ' to pick up exactly where you left off. Only Close'
    + ' browser ends the session.</p>'
    + '</div></aside>';
  while (host.firstChild) document.body.appendChild(host.firstChild);

  var drawer = $("#browser-drawer"), scrim = $("#drawer-scrim"),
      closeBtn = $("#drawer-close"), lastFocus = null;
  /* Browser panel slides the chat area aside on desktop
     (push, no scrim, chat stays usable) and overlays on
     small screens. Width is drag-resizable and persisted;
     the session itself lives server-side and survives the
     panel closing. Left floating rail is the bridge; this
     panel is a workspace, not a menu. */
  function clampDrawerW(w) {
    return Math.max(340, Math.min(w,
      Math.min(880, Math.round(window.innerWidth * 0.8))));
  }
  function setDrawerW(w, save) {
    var px = clampDrawerW(Math.round(w));
    document.documentElement.style.setProperty(
      "--drawer-w", px + "px");
    if (save) {
      try { localStorage.setItem("ms-drawer-w", String(px)); }
      catch (e) {}
    }
    return px;
  }
  try {
    var savedW = parseInt(localStorage.getItem("ms-drawer-w"), 10);
    if (savedW) setDrawerW(savedW, false);
  } catch (e) {}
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
      setDrawerW(560, true);
    });
  }
  function setDrawer(open) {
    document.body.classList.toggle("drawer-open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    if (open) drawer.removeAttribute("inert");
    else drawer.setAttribute("inert", "");
    scrim.hidden = !open;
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
      hdrState.textContent = connected ? "Connected" : "Preview";
      hdrState.classList.toggle("on", connected);
    }
    if (drawerSession && badge && badge.textContent.trim()) {
      drawerSession.textContent = badge.textContent.trim();
    }
  }
  mirrorState();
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

/* Floating panels (18 Dec 2026, owner: keep the display
   uncluttered, float what should float). Approvals, Discuss
   options and Activity leave the page flow and become sliding
   panels from header icons, same family as the browser drawer;
   background progress becomes a dock that never covers the
   composer. Cards are MOVED, never rebuilt: every id, handler
   and observer from the inline script keeps working untouched.
   Lives here for the same CSP/size reasons as the drawer block
   above. Guarded to app.html (needs #view-chat + header actions).
   No network, no storage, nothing sent anywhere. */
document.addEventListener("DOMContentLoaded", function () {
  var actions = document.querySelector(".header-actions");
  if (!actions || !document.querySelector("#view-chat")) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var ICONS = {
    activity: '<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>',
    discuss: '<path d="M9 6h12M9 12h12M9 18h12"/>'
      + '<path d="M4 6h.01M4 12h.01M4 18h.01"/>',
    approvals: '<path d="M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z"/>'
      + '<path d="M9 12l2 2 4-4"/>',
    fleet: '<path d="M3 15l3-6h12l3 6-4 3H7z"/>'
      + '<path d="M9 9V5h6v4M12 18v2"/>'
  };
  var PANELS = [
    { key: "activity", label: "Activity", kicker: "Live state, blackboard, events",
      cards: ['[data-panel="live-state"]', "#proactive-card",
              '[data-panel="blackboard"]', '[data-panel="events"]'] },
    { key: "discuss", label: "Discuss", kicker: "Options, tap or Gas",
      cards: ["#discuss-card"] },
    { key: "approvals", label: "Approvals", kicker: "Single-use, expiring cards",
      cards: ["#decision-card", "#decision-live", "#approval-rules-card",
              "#approval-history-card"] },
    { key: "fleet", label: "Fleet", kicker: "MotherShip captain, Drone one-shot, Wingman lane (design)",
      cards: ["#fleet-card"] }
  ];
  var scrim = document.createElement("div");
  scrim.className = "float-scrim";
  scrim.hidden = true;
  document.body.appendChild(scrim);
  var openKey = null, lastFocus = null, ui = {};

  PANELS.forEach(function (spec) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "hdr-icon-btn float-open";
    btn.id = "float-open-" + spec.key;
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", "float-" + spec.key);
    btn.setAttribute("aria-label", "Open " + spec.label.toLowerCase() + " panel");
    btn.title = spec.label;
    btn.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">'
      + ICONS[spec.key] + '</svg><span class="hdr-icon-label">'
      + spec.label + '</span><span class="float-badge" hidden></span>';
    var browserBtn = $("#drawer-open", actions);
    actions.insertBefore(btn, browserBtn || null);

    var panel = document.createElement("aside");
    panel.className = "float-panel float-panel-" + spec.key;
    panel.id = "float-" + spec.key;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-labelledby", "float-title-" + spec.key);
    panel.setAttribute("aria-hidden", "true");
    panel.setAttribute("inert", "");
    panel.innerHTML = '<div class="drawer-head"><div>'
      + '<p class="drawer-kicker"></p><h2></h2></div>'
      + '<button type="button" class="hdr-icon-btn float-close"'
      + ' aria-label="Close ' + spec.label.toLowerCase() + ' panel"'
      + ' title="Close"><svg viewBox="0 0 24 24" aria-hidden="true">'
      + '<path d="M6 6l12 12M18 6L6 18"/></svg></button></div>'
      + '<div class="float-body"></div>';
    panel.querySelector(".drawer-kicker").textContent = spec.kicker;
    var title = panel.querySelector("h2");
    title.id = "float-title-" + spec.key;
    title.textContent = spec.label;
    var body = panel.querySelector(".float-body");
    spec.cards.forEach(function (sel) {
      var card = $(sel);
      if (card) { card.classList.add("float-card"); body.appendChild(card); }
    });
    document.body.appendChild(panel);
    ui[spec.key] = { btn: btn, panel: panel,
                     badge: btn.querySelector(".float-badge") };
    btn.addEventListener("click", function () {
      setPanel(openKey === spec.key ? null : spec.key);
    });
    panel.querySelector(".float-close").addEventListener("click",
      function () { setPanel(null); });
  });

  function setPanel(key) {
    if (key && document.body.classList.contains("drawer-open")) {
      var dc = $("#drawer-close");
      if (dc) dc.click();
    }
    openKey = key;
    PANELS.forEach(function (spec) {
      var on = spec.key === key, el = ui[spec.key];
      el.panel.classList.toggle("open", on);
      el.panel.setAttribute("aria-hidden", String(!on));
      if (on) el.panel.removeAttribute("inert");
      else el.panel.setAttribute("inert", "");
      el.btn.setAttribute("aria-expanded", String(on));
    });
    scrim.hidden = !key;
    document.body.classList.toggle("float-open", !!key);
    if (key) {
      lastFocus = document.activeElement;
      ui[key].panel.querySelector(".float-close")
        .focus({ preventScroll: true });
    } else if (lastFocus && lastFocus.focus
               && document.contains(lastFocus)) {
      lastFocus.focus({ preventScroll: true });
    }
  }
  scrim.addEventListener("click", function () { setPanel(null); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && openKey) setPanel(null);
  });
  /* Browser drawer opening closes any float panel (one at a time). */
  if (window.MutationObserver) {
    new MutationObserver(function () {
      if (openKey && document.body.classList.contains("drawer-open")) {
        setPanel(null);
      }
    }).observe(document.body,
      { attributes: true, attributeFilter: ["class"] });
  }

  function setBadge(key, count) {
    var badge = ui[key].badge;
    badge.hidden = !count;
    badge.textContent = count > 9 ? "9+" : String(count || "");
    ui[key].btn.setAttribute("aria-label",
      "Open " + key + " panel" + (count ? ", " + count + " waiting" : ""));
  }

  /* Approvals: badge always; a NEW card slides the panel in,
     unless the user is mid-typing (then the badge waits). */
  var decisionList = $("#decision-list"), pendingSeen = 0;
  function pendingCount() {
    if (!decisionList) return 0;
    return Array.prototype.filter.call(decisionList.children,
      function (c) { return !c.classList.contains("state-empty"); }).length;
  }
  function syncApprovals(first) {
    var n = pendingCount();
    setBadge("approvals", n);
    var typing = /INPUT|TEXTAREA|SELECT/
      .test(document.activeElement && document.activeElement.tagName || "");
    if (!first && n > pendingSeen && openKey !== "approvals" && !typing) {
      setPanel("approvals");
    }
    pendingSeen = n;
  }
  syncApprovals(true);
  if (decisionList && window.MutationObserver) {
    new MutationObserver(function () { syncApprovals(false); })
      .observe(decisionList, { childList: true });
  }

  /* Discuss options: badge only, never steal the screen. */
  var discussOptions = $("#discuss-options");
  function syncDiscuss() {
    setBadge("discuss", discussOptions
      ? discussOptions.querySelectorAll("[data-discuss-gas]").length : 0);
  }
  syncDiscuss();
  if (discussOptions && window.MutationObserver) {
    new MutationObserver(syncDiscuss)
      .observe(discussOptions, { childList: true, subtree: true });
  }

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
    + ' aria-label="Collapse background progress">'
    + '<svg viewBox="0 0 24 24" aria-hidden="true">'
    + '<path d="M6 15l6-6 6 6"/></svg></button>'
    + '<button type="button" class="dock-btn" id="dock-hide"'
    + ' aria-label="Hide background progress">'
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
    dockToggle.setAttribute("aria-label", collapsed
      ? "Expand background progress" : "Collapse background progress");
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
    feed: '<path d="M4 6h16M4 12h16M4 18h10"/>',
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
    + item("workspace.html", "Recorded workspace", "workspace")
    + item("inspector.html", "Evidence inspector", "inspector")
    + item("memory.html", "Memory", "memory")
    + item("meter.html", "Meter", "meter")
    + item("v050.html", "Measured leaps", "leaps");
  document.body.appendChild(rail);
  document.body.classList.add("ms-has-rail");
  var toggle = rail.querySelector(".ms-rail-toggle");
  function setOpen(open) {
    rail.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label",
      open ? "Collapse sidepanel" : "Expand sidepanel");
    toggle.setAttribute("data-tip",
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

/* Global tooltip layer (20 Dec 2026, Rangga: left rail icons
   had no visible tooltip). The CSS pseudo-element tooltip
   was clipped by the rail's overflow, so tooltips now live
   in one fixed layer above everything: side-aware (rail ->
   right, header -> below, drawer -> left, else above),
   delayed on hover, instant on keyboard focus, Esc/scroll
   dismisses. Works for every [data-tip] on every surface. */
document.addEventListener("DOMContentLoaded", function () {
  var tip = document.createElement("div");
  tip.className = "ms-tooltip";
  tip.id = "ms-tooltip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  document.body.appendChild(tip);
  document.body.classList.add("ms-tip-layer");
  var current = null, timer = null;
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
  function show(el) {
    var text = el.getAttribute("data-tip");
    if (!text) return;
    current = el;
    tip.textContent = text;
    el.setAttribute("aria-describedby", "ms-tooltip");
    place(el);
    requestAnimationFrame(function () {
      tip.classList.add("on");
    });
  }
  function hide() {
    clearTimeout(timer);
    if (current) current.removeAttribute("aria-describedby");
    current = null;
    tip.classList.remove("on");
    tip.hidden = true;
  }
  document.addEventListener("mouseover", function (e) {
    var el = e.target.closest("[data-tip]");
    if (!el || el === current) return;
    clearTimeout(timer);
    timer = setTimeout(function () { show(el); }, 350);
  });
  document.addEventListener("mouseout", function (e) {
    var el = e.target.closest("[data-tip]");
    if (el && (el === current || timer)) hide();
  });
  document.addEventListener("focusin", function (e) {
    var el = e.target.closest("[data-tip]");
    if (el) show(el);
  });
  document.addEventListener("focusout", hide);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") hide();
  });
  window.addEventListener("scroll", hide, true);
  window.addEventListener("resize", hide);
});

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
  mark.className = "header-wordmark";
  mark.textContent = "MotherShip";
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", "MotherShip");
  img.replaceWith(mark);
}, true);

/* Command palette (innovation, 20 Dec 2026): Ctrl/Cmd+K
   jumps anywhere in the shell, keyboard only, no mouse
   hunting through rails. App surface only; actions reuse
   the same buttons the human would click. */
document.addEventListener("DOMContentLoaded", function () {
  if (!document.querySelector("nav.thumb")) return;
  var ITEMS = [
    ["Chat", "chat"], ["Files", "files"], ["Editor", "editor"],
    ["Terminal", "terminal"], ["Artifacts", "artifacts"],
    ["Roles", "roles"], ["Settings", "settings"],
    ["Proof surfaces", "proof"]
  ];
  var box = document.createElement("div");
  box.className = "ms-palette";
  box.hidden = true;
  box.innerHTML = '<div class="ms-palette-card" role="dialog"'
    + ' aria-label="Command palette">'
    + '<input type="text" id="ms-palette-input"'
    + ' placeholder="Jump to… (Esc closes)"'
    + ' aria-label="Jump to">'
    + '<ul class="ms-palette-list" role="listbox"></ul></div>';
  document.body.appendChild(box);
  var input = box.querySelector("input");
  var list = box.querySelector("ul");
  var actions = ITEMS.map(function (pair) {
    return { label: pair[0], run: function () {
      if (pair[1] === "proof") {
        var more = document.querySelector("#nav-more");
        if (more) more.click();
        return;
      }
      var btn = document.querySelector(
        '[data-view-link="' + pair[1] + '"]');
      if (btn) btn.click();
    } };
  });
  actions.push({ label: "Browser panel (Ctrl+B)", run: function () {
    var b = document.querySelector("#drawer-open");
    if (b) b.click();
  } });
  actions.push({ label: "Cycle theme", run: function () {
    if (!window.MSTheme) return;
    var themes = window.MSTheme.themes;
    var next = themes[(themes.indexOf(
      window.MSTheme.get()) + 1) % themes.length];
    window.MSTheme.set(next);
    var picker = document.querySelector("#theme-picker");
    if (picker) picker.value = next;
  } });
  actions.push({ label: "Collapse / expand sidepanel",
    run: function () {
      var t = document.querySelector("#sidebar-toggle");
      if (t) t.click();
    } });
  var shown = actions, sel = 0;
  function render() {
    list.innerHTML = "";
    shown.forEach(function (a, i) {
      var li = document.createElement("li");
      li.textContent = a.label;
      li.setAttribute("role", "option");
      li.className = i === sel ? "sel" : "";
      li.addEventListener("click", function () {
        close(); a.run();
      });
      list.appendChild(li);
    });
  }
  function open() {
    box.hidden = false;
    input.value = "";
    shown = actions; sel = 0;
    render();
    input.focus();
  }
  function close() { box.hidden = true; }
  input.addEventListener("input", function () {
    var q = input.value.toLowerCase();
    shown = actions.filter(function (a) {
      return a.label.toLowerCase().includes(q);
    });
    sel = 0; render();
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      sel = Math.min(sel + 1, shown.length - 1); render();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      sel = Math.max(sel - 1, 0); render();
    } else if (e.key === "Enter" && shown[sel]) {
      var a = shown[sel]; close(); a.run();
    } else if (e.key === "Escape") close();
  });
  box.addEventListener("click", function (e) {
    if (e.target === box) close();
  });
  document.addEventListener("keydown", function (e) {
    if ((e.metaKey || e.ctrlKey)
        && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (box.hidden) open(); else close();
    }
  });
});
