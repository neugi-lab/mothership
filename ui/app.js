"use strict";
/* NeuGI MotherShip demo UI. Vanilla JS, no framework, no network.
   Data: window.MOTHERSHIP_DATA from data.js (recorded live run). */
(function () {
  var data = window.MOTHERSHIP_DATA;
  function failClosed(msg) {
    var box = document.getElementById("data-error");
    if (box) { box.hidden = false; box.textContent = msg; }
    var label = document.getElementById("data-label");
    if (label) label.textContent = msg;
  }
  function isObj(v) { return v && typeof v === "object" &&
    !Array.isArray(v); }
  function rowsOk(rows, fields) {
    return rows.every(function (row) {
      return isObj(row) && fields.every(function (f) {
        return row[f] != null; });
    });
  }
  // Deep shape check (v0.6.3): a null entry/role/step row used
  // to crash mid-render, leaving a half-drawn page with stale
  // numbers instead of the fail-closed label.
  // v0.6.4 lane B: types are checked, not just presence —
  // consensus:"false" (truthy string) rendered an "Approved"
  // badge, negative/string token counts rendered as numbers,
  // and a null source_context line crashed mid-render.
  function isStr(v) { return typeof v === "string" && v.length > 0; }
  function isCount(v) {
    return typeof v === "number" && isFinite(v) && v >= 0;
  }
  function entryOk(e) {
    return isObj(e) &&
      (typeof e.id === "string" || typeof e.id === "number") &&
      isStr(e.key) && isStr(e.claim) && isStr(e.role) &&
      isStr(e.kind) && isStr(e.tier) &&
      isStr(e.citation_status) && isStr(e.position) &&
      (e.region == null || isStr(e.region)) &&
      (e.image == null || isStr(e.image)) &&
      // v0.6.7 lane B: an image without a region crashed
      // renderDetail (region.split on null) mid-render.
      (e.image == null || isStr(e.region)) &&
      (e.region_row == null || isCount(e.region_row)) &&
      (e.source_context == null ||
        (Array.isArray(e.source_context) &&
         e.source_context.every(function (line) {
           return isObj(line) && isCount(line.line) &&
             typeof line.text === "string" &&
             (line.highlight == null ||
              typeof line.highlight === "boolean");
         })));
  }
  function consensusOk(c) {
    return isObj(c) && isCount(c.approved) && isCount(c.total) &&
      c.approved <= c.total && isCount(c.blackboard_accepted) &&
      isCount(c.blackboard_rejected) &&
      isCount(c.blackboard_region_entries);
  }
  if (!data || !Array.isArray(data.entries) ||
      !Array.isArray(data.roles) || !Array.isArray(data.steps) ||
      !Array.isArray(data.executor_diff) || !isObj(data.consensus) ||
      !data.entries.every(entryOk) ||
      !rowsOk(data.roles, ["id", "name"]) ||
      !data.roles.every(function (r) {
        return isStr(r.id) && isStr(r.name) &&
          isStr(r.status) && isStr(r.detail) &&
          (r.tokens == null || isCount(r.tokens));
      }) ||
      !data.steps.every(function (s) {
        return isObj(s) && isCount(s.order) && isStr(s.key) &&
          isStr(s.action) && isStr(s.tier) &&
          typeof s.consensus === "boolean" &&
          typeof s.applied === "boolean" &&
          (s.reviewer_verdict == null ||
           typeof s.reviewer_verdict === "string");
      }) ||
      !data.executor_diff.every(function (d) {
        // before/after render via String(): an object value
        // would show "[object Object]" as if it were data.
        var scalar = function (v) {
          return v == null || typeof v === "string" ||
            typeof v === "number" || typeof v === "boolean";
        };
        return isObj(d) && isStr(d.key) && "after" in d &&
          scalar(d.before) && scalar(d.after);
      }) ||
      // Duplicate ids make selection/aria-pressed ambiguous.
      new Set(data.entries.map(function (e) {
        return String(e && e.id); })).size !== data.entries.length ||
      !consensusOk(data.consensus) ||
      !isCount(data.total_tokens) || !isStr(data.label)) {
    failClosed("Recorded run data is missing or malformed, so no " +
      "numbers are shown. Nothing here is guessed. Rebuild the " +
      "data with build_ui_data.py from the run artifacts.");
    return;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }
  function fmt(n) { return Number(n).toLocaleString("en-US"); }

  /* ---- view switching (buttons first, no commands) ---- */
  var navButtons = document.querySelectorAll("[data-view]");
  function showView(name) {
    if (["overview", "blackboard", "consensus", "executor"]
        .indexOf(name) === -1) return;
    navButtons.forEach(function (b) {
      var on = b.getAttribute("data-view") === name;
      b.setAttribute("aria-pressed", on ? "true" : "false");
      if (on) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    ["overview", "blackboard", "consensus", "executor"].forEach(
      function (view) {
        document.getElementById("view-" + view).hidden = view !== name;
      });
    // Focus once (v0.6.7 lane B: this used to run inside the
    // forEach above, focusing the same heading four times).
    var heading = document.querySelector("#view-" + name + " h2");
    if (heading) {
      heading.setAttribute("tabindex", "-1");
      heading.focus({preventScroll: true});
    }
  }
  navButtons.forEach(function (b) {
    b.addEventListener("click", function () {
      showView(b.getAttribute("data-view"));
    });
  });

  /* ---- overview ---- */
  var summary = document.getElementById("summary-cards");
  [
    [fmt(data.total_tokens), "tokens across planner, reviewer and critic"],
    [data.consensus.approved + "/" + data.consensus.total,
     "steps reached consensus"],
    [data.consensus.blackboard_accepted + " accepted / " +
     data.consensus.blackboard_rejected + " rejected",
     "proof-carrying blackboard entries"],
    [String(data.consensus.blackboard_region_entries),
     "blackboard entries citing an image region"],
  ].forEach(function (pair) {
    var card = el("div", "card");
    card.appendChild(el("span", "big", pair[0]));
    card.appendChild(el("span", "cap", pair[1]));
    summary.appendChild(card);
  });

  var roleCards = document.getElementById("role-cards");
  data.roles.forEach(function (role) {
    var card = el("button", "card");
    card.type = "button";
    card.setAttribute("aria-label",
      "Show blackboard entries from " + role.name);
    card.appendChild(el("span", "big", role.name));
    card.appendChild(el("span", "status",
      role.status.replace(/\s*\u2014\s*/g, ", ")));
    card.appendChild(el("p", "cap", role.detail));
    if (role.tokens) {
      card.appendChild(el("p", "cap",
        fmt(role.tokens) + " prompt tokens, one request"));
    }
    card.addEventListener("click", function () {
      setRoleFilter(role.id === "executor" ? "all" : role.id);
      showView(role.id === "executor" ? "executor" : "blackboard");
    });
    roleCards.appendChild(card);
  });
  document.getElementById("data-label").textContent =
    data.label.replace(/\s*\u2014\s*/g, ", ");

  /* ---- blackboard ---- */
  var list = document.getElementById("entry-list");
  var detail = document.getElementById("entry-detail");
  var search = document.getElementById("entry-search");
  var roleFilter = "all";
  var selectedId = null;

  function entryMatches(entry) {
    if (roleFilter !== "all" && entry.role !== roleFilter) return false;
    var q = search.value.trim().toLowerCase();
    if (!q) return true;
    return (entry.key + " " + entry.claim + " " +
            (entry.region || "")).toLowerCase().indexOf(q) !== -1;
  }

  function renderList() {
    list.textContent = "";
    var visible = data.entries.filter(entryMatches);
    if (!visible.length) {
      list.appendChild(el("li", "hint",
        "No entries match. Clear the search or pick another role."));
      return;
    }
    visible.forEach(function (entry) {
      var item = el("li");
      var button = el("button");
      button.type = "button";
      button.setAttribute("aria-pressed",
        entry.id === selectedId ? "true" : "false");
      button.appendChild(el("span", "key", entry.key));
      button.appendChild(el("span", "meta",
        entry.role + " · tier " + entry.tier + " · " +
        (entry.region ? "region " + entry.region : entry.position)));
      button.addEventListener("click", function () {
        selectedId = entry.id;
        renderList();
        renderDetail(entry);
      });
      item.appendChild(button);
      list.appendChild(item);
    });
  }

  function renderDetail(entry) {
    detail.textContent = "";
    detail.appendChild(el("h3", null, entry.key));
    detail.appendChild(el("p", "hint",
      entry.role + " · " + entry.kind + " · tier " + entry.tier +
      " · citation " + entry.citation_status + " at " + entry.position +
      (entry.region ? " · region " + entry.region : "")));
    detail.appendChild(el("p", null, "Verbatim evidence quote:"));
    detail.appendChild(el("div", "claim", entry.claim));
    if (entry.source_context && entry.source_context.length) {
      detail.appendChild(el("p", null,
        "Exact source line in context (highlighted):"));
      var lines = el("div", "source-lines");
      entry.source_context.forEach(function (line) {
        var row = el("div", line.highlight ? "hl" : null);
        row.appendChild(el("span", "ln", "L" + line.line));
        row.appendChild(document.createTextNode(line.text));
        lines.appendChild(row);
      });
      detail.appendChild(lines);
    }
    if (typeof entry.image === "string" &&
        /^images\/IMG-\d+\.png$/.test(entry.image) &&
        entry.region_row != null) {
      detail.appendChild(el("p", null,
        "Source image with the cited region highlighted:"));
      var proof = el("div", "image-proof");
      var img = document.createElement("img");
      img.src = entry.image;
      img.alt = "Evidence image " + entry.region.split(":")[0] +
        ", cited region " + entry.region + " highlighted";
      img.loading = "lazy";
      proof.appendChild(img);
      /* Render geometry: pad 28, row height 64, width 2048.
         Region Rn starts at y = 28 + 64*n. Image height depends on
         row count; estimate from natural size once loaded. */
      var box = el("div", "region-box");
      box.setAttribute("aria-hidden", "true");
      proof.appendChild(box);
      img.addEventListener("load", function () {
        var scaleY = 100 / img.naturalHeight;
        box.style.top = ((28 + 64 * entry.region_row) * scaleY) + "%";
        box.style.height = (64 * scaleY) + "%";
      });
      detail.appendChild(proof);
      detail.appendChild(el("p", "hint",
        "Verification binds the quote to the sense transcript of this " +
        "region, not to pixels. Sense accuracy is measured separately."));
    }
  }

  function setRoleFilter(role) {
    roleFilter = role;
    document.querySelectorAll("[data-role-filter]").forEach(
      function (b) {
        b.setAttribute("aria-pressed",
          b.getAttribute("data-role-filter") === role ? "true" : "false");
      });
    renderList();
  }
  document.querySelectorAll("[data-role-filter]").forEach(function (b) {
    b.addEventListener("click", function () {
      setRoleFilter(b.getAttribute("data-role-filter"));
    });
  });
  search.addEventListener("input", renderList);
  renderList();
  if (data.entries.length) {
    selectedId = data.entries[0].id;
    renderList();
    renderDetail(data.entries[0]);
  }

  /* ---- consensus ---- */
  var consensusSummary = document.getElementById("consensus-summary");
  [
    [data.consensus.approved + "/" + data.consensus.total,
     "consensus-approved steps"],
    [String(data.consensus.blackboard_accepted),
     "blackboard entries accepted"],
    [String(data.consensus.blackboard_rejected),
     "blackboard entries rejected"],
  ].forEach(function (pair) {
    var card = el("div", "card");
    card.appendChild(el("span", "big", pair[0]));
    card.appendChild(el("span", "cap", pair[1]));
    consensusSummary.appendChild(card);
  });
  var consensusBody = document.querySelector("#consensus-table tbody");
  data.steps.forEach(function (step) {
    var row = document.createElement("tr");
    [String(step.order), step.key, step.action, step.tier,
     step.reviewer_verdict || "—"].forEach(function (text) {
      row.appendChild(el("td", null, text));
    });
    var cons = el("td", "badge " + (step.consensus ? "yes" : "no"),
      step.consensus ? "Approved" : "Not approved");
    row.appendChild(cons);
    row.appendChild(el("td", "badge " + (step.applied ? "yes" : "no"),
      step.applied ? "Applied" : "Quarantined"));
    consensusBody.appendChild(row);
  });

  /* ---- executor diff ---- */
  var diffBody = document.querySelector("#diff-table tbody");
  data.executor_diff.forEach(function (item) {
    var row = document.createElement("tr");
    row.appendChild(el("td", null, item.key));
    row.appendChild(el("td", null,
      item.before == null ? "(not set)" : String(item.before)));
    row.appendChild(el("td", null, String(item.after)));
    diffBody.appendChild(row);
  });
})();
