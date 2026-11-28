// Progressive enhancement only: every page works without JavaScript.
// No framework, no third-party code (CSP: script-src 'self').
(function () {
  "use strict";

  // ---------------------------------------------------------------- tabs (WAI-ARIA tabs pattern)
  document.querySelectorAll('[role="tablist"]').forEach(function (list) {
    var tabs = Array.prototype.slice.call(list.querySelectorAll('[role="tab"]'));
    function select(tab, focus) {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
      try { localStorage.setItem("mcpgw.tab", tab.id); } catch (e) { /* storage may be blocked */ }
    }
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { select(t, false); });
      t.addEventListener("keydown", function (e) {
        var next = null;
        if (e.key === "ArrowRight") next = tabs[(i + 1) % tabs.length];
        if (e.key === "ArrowLeft") next = tabs[(i - 1 + tabs.length) % tabs.length];
        if (e.key === "Home") next = tabs[0];
        if (e.key === "End") next = tabs[tabs.length - 1];
        if (next) { e.preventDefault(); select(next, true); }
      });
    });
    var saved = null;
    try { saved = localStorage.getItem("mcpgw.tab"); } catch (e) { /* ignore */ }
    var savedTab = saved && document.getElementById(saved);
    if (savedTab && tabs.indexOf(savedTab) >= 0) select(savedTab, false);
  });

  // ---------------------------------------------------------------- copy buttons
  function copyText(text, button) {
    function done() {
      var label = button.textContent;
      button.textContent = "Copied";
      button.classList.add("copied");
      setTimeout(function () { button.textContent = label; button.classList.remove("copied"); }, 1400);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done);
    } else {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.className = "visually-hidden";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } finally { document.body.removeChild(ta); }
    }
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest(".btn-copy");
    if (!b) return;
    var text = b.getAttribute("data-copy");
    if (text === null && b.getAttribute("data-copy-from") === "prev") {
      var pre = b.previousElementSibling;
      text = pre ? pre.textContent : "";
    }
    copyText(text || "", b);
  });

  // ---------------------------------------------------------------- table filters
  document.querySelectorAll("input[data-filter]").forEach(function (input) {
    var scope = input.closest(".result") || document;
    var noMatches = document.querySelector("[data-no-matches]");
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      var any = false;
      scope.querySelectorAll("tr[data-search]").forEach(function (row) {
        var hit = !q || row.getAttribute("data-search").indexOf(q) >= 0;
        row.hidden = !hit;
        any = any || hit;
      });
      // On the landing page, hide API cards with no matching rows (and open the ones that match).
      document.querySelectorAll("[data-api]").forEach(function (card) {
        var rows = card.querySelectorAll("tr[data-search]:not([hidden])");
        card.hidden = rows.length === 0;
        if (q && rows.length) card.open = true;
      });
      if (noMatches && input.getAttribute("data-filter") === "endpoints") noMatches.hidden = any;
    });
  });
})();
