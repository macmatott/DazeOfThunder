/*
 * League Rankings table (stats.html) — client-side sort for a table
 * marked data-sortable (see _macros.html's season_stats_widget comment
 * for why this app favors "render everything server-side, JS just
 * reorders/hides" over a fetch-driven table: the table works with no
 * JS at all, already sorted by Wins descending from the backend).
 * Every row's sortable values live in its own data-<key> attributes
 * (set from the raw numbers, not scraped from the formatted cell text,
 * so "P3.97"/"—"/"54.5%" formatting never has to be undone here).
 */
(function () {
  var NEUTRAL_ICON =
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M7 15l5 5 5-5M7 9l5-5 5 5"/></svg>';
  var DESC_ICON =
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true"><path d="M7 10l5 5 5-5z"/></svg>';
  var ASC_ICON =
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true"><path d="M7 14l5-5 5 5z"/></svg>';

  function initSortableTable(table) {
    var headers = Array.prototype.slice.call(table.querySelectorAll("th[data-sort-key]"));
    var tbody = table.querySelector("tbody");
    if (!headers.length || !tbody) return;

    function setIcon(th, active, dir) {
      var icon = th.querySelector(".league-rankings-table__sort-icon");
      if (!icon) return;
      icon.innerHTML = active ? (dir === "asc" ? ASC_ICON : DESC_ICON) : NEUTRAL_ICON;
    }

    headers.forEach(function (th) {
      setIcon(th, th.hasAttribute("data-sort-active"), th.dataset.sortDir);
    });

    function sortBy(th) {
      var key = th.dataset.sortKey;
      var type = th.dataset.sortType;
      var wasActive = th.hasAttribute("data-sort-active");
      // First click on a new column: numbers start high-to-low (the
      // "biggest first" reading that's useful for a stat column), text
      // starts A-to-Z. Clicking the already-active column just flips it.
      var dir = wasActive ? (th.dataset.sortDir === "desc" ? "asc" : "desc") : type === "string" ? "asc" : "desc";

      headers.forEach(function (h) {
        h.removeAttribute("data-sort-active");
        setIcon(h, false);
      });
      th.setAttribute("data-sort-active", "");
      th.dataset.sortDir = dir;
      setIcon(th, true, dir);

      var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr"));
      var mult = dir === "asc" ? 1 : -1;
      rows.sort(function (a, b) {
        var rawA = a.dataset[key];
        var rawB = b.dataset[key];
        if (type === "string") {
          return mult * rawA.localeCompare(rawB);
        }
        var aMissing = rawA === "";
        var bMissing = rawB === "";
        if (aMissing && bMissing) return 0;
        if (aMissing) return 1;
        if (bMissing) return -1;
        return mult * (parseFloat(rawA) - parseFloat(rawB));
      });
      rows.forEach(function (row) {
        tbody.appendChild(row);
      });
    }

    headers.forEach(function (th) {
      th.addEventListener("click", function () {
        sortBy(th);
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("table[data-sortable]").forEach(initSortableTable);
  });
})();
