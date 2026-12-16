/*
 * Client-side search + status filtering for the Car Numbers page
 * (ft_car_numbers.html) — all 1000 tiles are always rendered server-side
 * (the page works with no JS at all), this just hides tiles that don't
 * match the current search text and/or active status tab, same
 * progressive-enhancement shape as table_pagination.js.
 */
(function () {
  function initCarNumbers() {
    var grid = document.querySelector(".car-number-layout");
    if (!grid || grid.dataset.enhanced) return;
    grid.dataset.enhanced = "true";

    var search = document.getElementById("car-number-search");
    var tabs = document.querySelectorAll(".car-number-tabs__link");
    var tiles = document.querySelectorAll(".car-number-tile");
    var groups = document.querySelectorAll(".car-number-group");
    var activeStatus = "all";

    function applyFilters() {
      var query = (search && search.value || "").trim().toLowerCase();

      tiles.forEach(function (tile) {
        var matchesStatus = activeStatus === "all" || tile.dataset.status === activeStatus;
        var matchesQuery =
          !query ||
          tile.dataset.number.indexOf(query) !== -1 ||
          tile.dataset.driver.indexOf(query) !== -1;
        tile.hidden = !(matchesStatus && matchesQuery);
      });

      groups.forEach(function (group) {
        var anyVisible = Array.prototype.some.call(
          group.querySelectorAll(".car-number-tile"),
          function (tile) {
            return !tile.hidden;
          }
        );
        group.hidden = !anyVisible;
      });
    }

    if (search) {
      search.addEventListener("input", applyFilters);
    }

    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        tabs.forEach(function (t) {
          t.classList.remove("car-number-tabs__link--active");
        });
        tab.classList.add("car-number-tabs__link--active");
        activeStatus = tab.dataset.filterStatus;
        applyFilters();
      });
    });
  }

  document.addEventListener("DOMContentLoaded", initCarNumbers);
})();
