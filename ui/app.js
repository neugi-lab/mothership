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
    failClosed("This saved example could not be read, so no " +
      "numbers are shown. Nothing here is guessed.");
    return;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }
  function fmt(n) { return Number(n).toLocaleString("en-US"); }

  /* Human face (lane E, 22 Dec 2026): the recorded data keeps
     its technical role names and details untouched; the surface
     shows what each helper did, in the same words as the Proof
     page. Technical names live in tooltips and closed detail
     blocks only. */
  var ROLE_FACE = {
    planner: "Planned it", reviewer: "Checked it",
    critic: "Questioned it", executor: "Did the work"
  };
  function roleFace(id, fallback) {
    return ROLE_FACE[id] || fallback || "Helper";
  }
  function statusFace(status) {
    return String(status)
      .replace(/\s*\u2014\s*/g, ", ")
      .replace(/^Complete\b/, "Done")
      .replace(/no defects found/i, "no problems found");
  }
  /* Short human detail per role, numbers parsed from the
     recorded detail so they can never drift from the data.
     Falls back to no detail line if the shape is unknown;
     the full recorded detail stays in the card tooltip. */
  function roleDetailFace(role) {
    var nums = (String(role.detail).match(/\d+/g) || [])
      .map(Number);
    if (role.id === "planner" && nums.length >= 2)
      return nums[0] + " of " + nums[1] +
        " steps matched the proof.";
    if (role.id === "reviewer" && nums.length >= 4)
      return nums[0] + " of " + nums[1] + " checks right; " +
        nums[2] + " of " + nums[3] + " quotes exact.";
    if (role.id === "critic" && nums.length >= 1)
      return "Found " + nums[0] +
        " problems in the agreed plan.";
    if (role.id === "executor" && nums.length >= 1)
      return "Wrote all " + nums[0] +
        " agreed steps to test files.";
    return null;
  }
  function techDetails(text) {
    var box = el("details", "tech-names");
    box.appendChild(el("summary", null, "Technical details"));
    box.appendChild(el("p", "hint", text));
    return box;
  }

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
    [fmt(data.total_tokens), "tokens used by the three helpers"],
    [data.consensus.approved + "/" + data.consensus.total,
     "steps the helpers agreed on"],
    [data.consensus.blackboard_accepted + " kept / " +
     data.consensus.blackboard_rejected + " turned away",
     "shared notes, each with proof"],
    [String(data.consensus.blackboard_region_entries),
     "notes that point to part of a picture"],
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
    card.setAttribute("aria-label", role.id === "executor"
      ? "Show the file changes"
      : "Show shared notes: " + roleFace(role.id, role.name));
    card.title = "Technical name: " + role.name + ". " +
      role.detail;
    card.appendChild(el("span", "big",
      roleFace(role.id, role.name)));
    card.appendChild(el("span", "status",
      statusFace(role.status)));
    var faceDetail = roleDetailFace(role);
    if (faceDetail)
      card.appendChild(el("p", "cap", faceDetail));
    if (role.tokens) {
      card.appendChild(el("p", "cap",
        fmt(role.tokens) + " tokens in one request"));
    }
    card.addEventListener("click", function () {
      setRoleFilter(role.id === "executor" ? "all" : role.id);
      showView(role.id === "executor" ? "executor" : "blackboard");
    });
    roleCards.appendChild(card);
  });
  /* Honest label, short on the face: this is a saved example
     with made-up test data, not live work. The full recorded
     label stays verbatim in the closed detail below it. */
  var dataLabel = document.getElementById("data-label");
  dataLabel.textContent = "Saved example: a recorded run with " +
    "made-up test data. Every note was checked against its " +
    "source before the helpers agreed. No account or key needed.";
  var aboutRun = el("details", "tech-names");
  aboutRun.appendChild(el("summary", null,
    "About this recorded run"));
  aboutRun.appendChild(el("p", "hint",
    data.label.replace(/\s*\u2014\s*/g, ", ")));
  dataLabel.after(aboutRun);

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
        "No notes match. Clear the search or pick another helper."));
      return;
    }
    var fold = null;
    visible.forEach(function (entry, idx) {
      if (idx === 10) {
        fold = el("li");
        var det = document.createElement("details");
        var sum = document.createElement("summary");
        sum.textContent = "Show all " + visible.length + " notes";
        det.appendChild(sum);
        var sub = el("ul", "entry-list");
        det.appendChild(sub);
        fold.appendChild(det);
        fold._sub = sub;
        list.appendChild(fold);
      }
      var item = el("li");
      var button = el("button");
      button.type = "button";
      button.setAttribute("aria-pressed",
        entry.id === selectedId ? "true" : "false");
      button.appendChild(el("span", "key",
        String(entry.key || "").replace(/_/g, " ")));
      button.appendChild(el("span", "meta",
        roleFace(entry.role, entry.role) + " · " +
        (entry.region ? "points to part of a picture"
                      : "from the source text")));
      button.addEventListener("click", function () {
        selectedId = entry.id;
        renderList();
        renderDetail(entry);
      });
      item.appendChild(button);
      (fold && idx >= 10 ? fold._sub : list).appendChild(item);
    });
  }

  function renderDetail(entry) {
    detail.textContent = "";
    detail.appendChild(el("h3", null,
      String(entry.key || "").replace(/_/g, " ")));
    detail.appendChild(el("p", "hint",
      roleFace(entry.role, entry.role) +
      (entry.citation_status === "exact"
        ? " · quote matches the source exactly" : "")));
    detail.appendChild(el("p", null,
      "The exact quote it rests on:"));
    detail.appendChild(el("div", "claim", entry.claim));
    if (entry.source_context && entry.source_context.length) {
      detail.appendChild(el("p", null,
        "Where it sits in the source (highlighted):"));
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
        "The picture, with the part it points to highlighted:"));
      var proof = el("div", "image-proof");
      var img = document.createElement("img");
      img.src = entry.image;
      img.alt = "Picture " + entry.region.split(":")[0] +
        " with the part this note points to highlighted";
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
        "The quote was checked against the written transcript of " +
        "that part of the picture, not against the pixels. How " +
        "accurate that transcript is gets measured separately."));
    }
    detail.appendChild(techDetails(
      entry.role + " · " + entry.kind + " · tier " + entry.tier +
      " · citation " + entry.citation_status + " at " +
      entry.position +
      (entry.region ? " · region " + entry.region : "")));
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
     "steps the helpers agreed on"],
    [String(data.consensus.blackboard_accepted),
     "shared notes kept"],
    [String(data.consensus.blackboard_rejected),
     "shared notes turned away"],
  ].forEach(function (pair) {
    var card = el("div", "card");
    card.appendChild(el("span", "big", pair[0]));
    card.appendChild(el("span", "cap", pair[1]));
    consensusSummary.appendChild(card);
  });
  var consensusBody = document.querySelector("#consensus-table tbody");
  var VERDICT_FACE = {
    confirm: "Confirmed", confirmed: "Confirmed",
    reject: "Said no", rejected: "Said no"
  };
  data.steps.forEach(function (step) {
    var row = document.createElement("tr");
    [String(step.order), step.key, step.action, step.tier,
     VERDICT_FACE[step.reviewer_verdict] ||
       step.reviewer_verdict || "—"].forEach(function (text) {
      row.appendChild(el("td", null, text));
    });
    var cons = el("td", "badge " + (step.consensus ? "yes" : "no"),
      step.consensus ? "Agreed" : "Not agreed");
    row.appendChild(cons);
    row.appendChild(el("td", "badge " + (step.applied ? "yes" : "no"),
      step.applied ? "Written to files" : "Held back"));
    consensusBody.appendChild(row);
  });

  /* ---- executor diff ---- */
  var diffBody = document.querySelector("#diff-table tbody");
  data.executor_diff.forEach(function (item) {
    var row = document.createElement("tr");
    row.appendChild(el("td", null, item.key));
    row.appendChild(el("td", null,
      item.before == null ? "(nothing yet)" : String(item.before)));
    row.appendChild(el("td", null, String(item.after)));
    diffBody.appendChild(row);
  });
})();
