/* CloudOps SLA Platform - Interactive UI Helpers (Vanilla JS, Zero External Dependencies) */

(function () {
  "use strict";

  // 1. Show/Hide Password Toggles on all password inputs
  document.querySelectorAll("[data-toggle-pw]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var targetId = btn.getAttribute("data-toggle-pw");
      var input = document.getElementById(targetId);
      if (!input) return;
      var hidden = input.type === "password";
      input.type = hidden ? "text" : "password";
      btn.textContent = hidden ? "Hide" : "Show";
      btn.setAttribute("aria-pressed", String(hidden));
    });
  });

  // 2. Client-side Quick Table Filter (Incidents & Audit Log)
  document.querySelectorAll("[data-table-search]").forEach(function (input) {
    var selector = input.getAttribute("data-table-search");
    var table = document.querySelector(selector);
    if (!table) return;
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      table.querySelectorAll("tbody tr").forEach(function (row) {
        var text = row.textContent.toLowerCase();
        row.style.display = !q || text.indexOf(q) !== -1 ? "" : "none";
      });
    });
  });
})();
