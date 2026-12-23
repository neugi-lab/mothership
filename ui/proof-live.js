/* Proof live refresh (one owner for Memory + Inspector).
   When served by the connected local app, fetch GET
   /api/proof with the session token and replace/augment the
   bundled sample data with this machine's real data.
   No token, file://, or fetch failure: the labelled
   sample data stays, never faked as live. */
(function () {
  "use strict";
  var statusEls = document.querySelectorAll(
    "[data-proof-live-status]");
  var buttons = document.querySelectorAll(
    "[data-proof-refresh]");
  function setStatus(text) {
    statusEls.forEach(function (el) { el.textContent = text; });
  }
  function token() {
    try {
      return sessionStorage.getItem("neugi-token") || "";
    } catch (e) { return ""; }
  }
  function renderInspector(data) {
    var host = document.getElementById("proof-live-items");
    if (!host) return;
    host.textContent = "";
    var items = (data.inspector && data.inspector.items) || [];
    if (!items.length) {
      var empty = document.createElement("p");
      empty.className = "hint";
      empty.textContent = "No live approvals or tasks on " +
        "this machine yet. The past run below stays " +
        "labelled as a past run.";
      host.appendChild(empty);
      return;
    }
    items.forEach(function (item) {
      var card = document.createElement("article");
      card.className = "unit";
      var head = document.createElement("h3");
      head.textContent = "[" + (item.status || "unknown") +
        "] " + (item.title || item.kind || "evidence");
      card.appendChild(head);
      if (item.detail) {
        var detail = document.createElement("p");
        detail.textContent = item.detail;
        card.appendChild(detail);
      }
      /* Human face first; kind/outcome/hash and raw
         evidence JSON live in Technical details. */
      if (item.test_evidence &&
          typeof item.test_evidence === "string") {
        var ev = document.createElement("p");
        ev.className = "proof";
        ev.textContent = "Evidence: " + item.test_evidence;
        card.appendChild(ev);
      }
      var tech = document.createElement("details");
      var techSum = document.createElement("summary");
      techSum.textContent = "Technical details";
      tech.appendChild(techSum);
      var meta = document.createElement("p");
      meta.className = "hint";
      meta.textContent = "kind " + (item.kind || "unknown") +
        (item.outcome_state
          ? " · outcome " + item.outcome_state : "") +
        (item.call_hash
          ? " · call hash " +
            String(item.call_hash).slice(0, 16) + "…"
          : "") +
        (item.test_evidence &&
         typeof item.test_evidence !== "string"
          ? " · evidence " +
            JSON.stringify(item.test_evidence) : "");
      tech.appendChild(meta);
      card.appendChild(tech);
      host.appendChild(card);
    });
  }
  function refresh() {
    var tok = token();
    if (!tok || location.protocol.indexOf("http") !== 0) {
      setStatus("Sample data shown. Connect in the App " +
        "first, then refresh from this machine.");
      return Promise.resolve(false);
    }
    buttons.forEach(function (b) { b.disabled = true; });
    setStatus("Refreshing from this machine…");
    return fetch("/api/proof",
      {headers: {"X-Neugi-Token": tok},
       signal: AbortSignal.timeout(15000)})
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (data) {
        renderInspector(data);
        document.dispatchEvent(new CustomEvent(
          "neugi-proof-live", {detail: data}));
        var pill = document.querySelector(".ms-status");
        if (pill) pill.textContent = "Live";
        setStatus("Live from this machine, refreshed just " +
          "now. Past sections stay labelled as past.");
        return true;
      })
      .catch(function () {
        setStatus("Live refresh failed; the sample data " +
          "below is unchanged and still labelled.");
        return false;
      })
      .then(function (ok) {
        buttons.forEach(function (b) { b.disabled = false; });
        return ok;
      });
  }
  buttons.forEach(function (b) {
    b.addEventListener("click", refresh);
  });
  window.NeugiProofLive = {refresh: refresh};
  refresh();
})();
