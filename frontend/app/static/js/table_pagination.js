/*
 * Client-side pagination for the Race Results / Qualifying Results
 * tables on the results detail page (see _macros.html's
 * sim_results_table/sim_qualifying_table, which render every row and
 * mark the <table> with data-paginate) — a 10-driver field fits one
 * page today, but 2027's up-to-22-driver roster won't. The full table
 * is always rendered server-side (nothing is ever left out of the DOM,
 * and the page works with no JS at all); this just hides rows outside
 * the current page and adds Prev/Next controls, same progressive-
 * enhancement shape as countdown_widgets.js.
 */
(function () {
  var DEFAULT_PAGE_SIZE = 15;

  function paginateTable(table) {
    var tbody = table.querySelector("tbody");
    if (!tbody) return;
    var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr"));
    var pageSize = parseInt(table.dataset.pageSize, 10) || DEFAULT_PAGE_SIZE;
    if (rows.length <= pageSize) return;

    var totalPages = Math.ceil(rows.length / pageSize);
    var currentPage = 0;

    var nav = document.createElement("div");
    nav.className = "table-pagination";

    var prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "table-pagination__btn";
    prevBtn.setAttribute("aria-label", "Previous page");
    prevBtn.textContent = "‹";

    var label = document.createElement("span");
    label.className = "table-pagination__label";

    var nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "table-pagination__btn";
    nextBtn.setAttribute("aria-label", "Next page");
    nextBtn.textContent = "›";

    function render() {
      var start = currentPage * pageSize;
      var end = Math.min(start + pageSize, rows.length);
      rows.forEach(function (row, i) {
        row.hidden = i < start || i >= end;
      });
      label.textContent =
        "Page " + (currentPage + 1) + " of " + totalPages +
        " · " + (start + 1) + "-" + end +
        " · " + rows.length + " drivers";
      prevBtn.disabled = currentPage === 0;
      nextBtn.disabled = currentPage === totalPages - 1;
    }

    prevBtn.addEventListener("click", function () {
      if (currentPage > 0) {
        currentPage--;
        render();
      }
    });
    nextBtn.addEventListener("click", function () {
      if (currentPage < totalPages - 1) {
        currentPage++;
        render();
      }
    });

    nav.appendChild(prevBtn);
    nav.appendChild(label);
    nav.appendChild(nextBtn);
    table.closest(".race-row-results__scroll").insertAdjacentElement("afterend", nav);
    render();
  }

  function initTablePagination() {
    document.querySelectorAll("table[data-paginate]").forEach(function (table) {
      if (table.dataset.paginated) return;
      table.dataset.paginated = "true";
      paginateTable(table);
    });
  }

  document.addEventListener("DOMContentLoaded", initTablePagination);
  document.body.addEventListener("htmx:afterSwap", initTablePagination);
})();
