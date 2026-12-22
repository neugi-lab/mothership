/* Proof live refresh (one owner for Memory + Inspector).
   When served by the connected local app, fetch GET
   /api/proof with the session token and replace/augment the
   bundled seed/recorded data with this machine's real data.
   No token, file://, or fetch failure: the labelled
   seed/recorded data stays, never faked as live. */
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
      empty.textContent = "No live approval or task evidence " +
        "on this machine yet. The recorded run below stays " +
        "labelled recorded.";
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
      var meta = document.createElement("p");
      meta.className = "hint";
      meta.textContent = "kind " + (item.kind || "unknown") +
        (item.outcome_state
          ? " · outcome " + item.outcome_state : "") +
        (item.call_hash
          ? " · call hash " +
            String(item.call_hash).slice(0, 16) + "…"
          : "");
      card.appendChild(meta);
      if (item.test_evidence) {
        var ev = document.createElement("p");
        ev.className = "proof";
        ev.textContent = "Evidence: " +
          (typeof item.test_evidence === "string"
            ? item.test_evidence
            : JSON.stringify(item.test_evidence));
        card.appendChild(ev);
      }
      host.appendChild(card);
    });
  }
  function refresh() {
    var tok = token();
    if (!tok || location.protocol.indexOf("http") !== 0) {
      setStatus("Seed/recorded data shown. Connect in the " +
        "App first, then refresh from this machine.");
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
        setStatus("Live from this machine · refreshed " +
          (data.generated_at || "just now") +
          ". Recorded sections stay labelled recorded.");
        return true;
      })
      .catch(function () {
        setStatus("Live refresh failed; seed/recorded data " +
          "below is unchanged and still labelled as such.");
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
