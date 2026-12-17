/*
 * Season Stats — drives the category tabs, Season/All-time scope
 * toggle, and client-side pagination for the results-page box (see
 * _macros.html's season_stats_widget). Every scope+category panel is
 * rendered server-side up front (nothing is ever left out of the DOM),
 * so the box is fully readable with no JS at all; this just shows one
 * panel at a time and paginates its rows, same progressive-enhancement
 * shape as table_pagination.js and car_numbers.js.
 */
(function () {
  var PAGE_SIZE = 8;

  function initSeasonStats(widget) {
    var tabs = Array.prototype.slice.call(widget.querySelectorAll(".season-stats__tab"));
    var scopeBtns = Array.prototype.slice.call(widget.querySelectorAll(".season-stats__scope-btn"));
    var panels = Array.prototype.slice.call(widget.querySelectorAll(".season-stats__panel"));
    var pagerLabel = widget.querySelector(".season-stats__pager-label");
    var prevBtn = widget.querySelector('.season-stats__pager-btn[data-dir="prev"]');
    var nextBtn = widget.querySelector('.season-stats__pager-btn[data-dir="next"]');

    if (!tabs.length) return;

    var activeCategory = tabs[0].dataset.category;
    var activeScope = "season";
    var currentPage = 0;

    function activePanel() {
      return panels.filter(function (panel) {
        return panel.dataset.category === activeCategory && panel.dataset.scope === activeScope;
      })[0];
    }

    function render() {
      panels.forEach(function (panel) {
        panel.hidden = true;
      });
      var panel = activePanel();
      if (!panel) return;
      panel.hidden = false;

      var rows = Array.prototype.slice.call(panel.querySelectorAll(".season-stats__row"));
      var totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
      if (currentPage >= totalPages) currentPage = totalPages - 1;
      if (currentPage < 0) currentPage = 0;

      var start = currentPage * PAGE_SIZE;
      var end = start + PAGE_SIZE;
      rows.forEach(function (row, i) {
        row.hidden = i < start || i >= end;
      });

      if (pagerLabel) pagerLabel.textContent = (currentPage + 1) + " / " + totalPages;
      if (prevBtn) prevBtn.disabled = currentPage === 0;
      if (nextBtn) nextBtn.disabled = currentPage === totalPages - 1;
    }

    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        if (tab.dataset.category === activeCategory) return;
        tabs.forEach(function (t) {
          t.classList.remove("season-stats__tab--active");
        });
        tab.classList.add("season-stats__tab--active");
        activeCategory = tab.dataset.category;
        currentPage = 0;
        render();
      });
    });

    scopeBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (btn.dataset.scope === activeScope) return;
        scopeBtns.forEach(function (b) {
          b.classList.remove("season-stats__scope-btn--active");
        });
        btn.classList.add("season-stats__scope-btn--active");
        activeScope = btn.dataset.scope;
        currentPage = 0;
        render();
      });
    });

    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        currentPage--;
        render();
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        currentPage++;
        render();
      });
    }

    render();
  }

  /*
   * Hover/focus popover listing which races fed a row's count — each
   * [data-stat-trigger] points (via data-races-target) at a sibling
   * <script type="application/json"> holding that row's races array
   * (see compute_season_award_tallies), so nothing needs refetching.
   * One shared panel is built once and refilled/repositioned per
   * trigger, same approach as status_popover.js (no site-wide tooltip
   * component exists to share directly — that one's content shape,
   * title/detail/stats, doesn't fit a per-race list).
   */
  function initRacesPopovers() {
    var triggers = document.querySelectorAll("[data-stat-trigger]");
    if (!triggers.length) return;

    var panel = document.createElement("div");
    panel.className = "status-popover";
    panel.setAttribute("role", "tooltip");
    panel.hidden = true;
    document.body.appendChild(panel);
    var activeTrigger = null;
    var hideTimer = null;

    function racesFor(trigger) {
      var dataEl = document.getElementById(trigger.dataset.racesTarget);
      if (!dataEl) return [];
      try {
        return JSON.parse(dataEl.textContent);
      } catch (e) {
        return [];
      }
    }

    function fill(trigger) {
      var races = racesFor(trigger);
      panel.innerHTML = races
        .map(function (race) {
          return (
            '<div class="season-stats-popover__item">' +
            '<div class="season-stats-popover__track">' +
            race.track_name +
            '</div><div class="season-stats-popover__meta">' +
            race.date +
            " · " +
            race.detail +
            "</div></div>"
          );
        })
        .join("");
    }

    function position(trigger) {
      var rect = trigger.getBoundingClientRect();
      panel.style.visibility = "hidden";
      panel.hidden = false;
      var panelRect = panel.getBoundingClientRect();

      var top = rect.top - panelRect.height - 8;
      if (top < 8) top = rect.bottom + 8;

      var left = rect.right - panelRect.width;
      left = Math.max(8, Math.min(left, window.innerWidth - panelRect.width - 8));

      panel.style.top = top + "px";
      panel.style.left = left + "px";
      panel.style.visibility = "visible";
    }

    function cancelHide() {
      if (hideTimer) {
        clearTimeout(hideTimer);
        hideTimer = null;
      }
    }

    function show(trigger) {
      cancelHide();
      activeTrigger = trigger;
      fill(trigger);
      position(trigger);
    }

    function hide() {
      activeTrigger = null;
      panel.hidden = true;
    }

    // Leaving the trigger hides on a short delay instead of immediately,
    // so there's time to move the mouse into the panel itself (e.g. to
    // scroll or select text) — entering either the trigger or the panel
    // cancels that pending hide.
    function scheduleHide() {
      cancelHide();
      hideTimer = setTimeout(hide, 200);
    }

    triggers.forEach(function (trigger) {
      trigger.addEventListener("mouseenter", function () {
        show(trigger);
      });
      trigger.addEventListener("mouseleave", scheduleHide);
      trigger.addEventListener("focus", function () {
        show(trigger);
      });
      trigger.addEventListener("blur", scheduleHide);
    });

    panel.addEventListener("mouseenter", cancelHide);
    panel.addEventListener("mouseleave", scheduleHide);

    window.addEventListener(
      "scroll",
      function () {
        if (activeTrigger) position(activeTrigger);
      },
      true
    );
    window.addEventListener("resize", function () {
      if (activeTrigger) position(activeTrigger);
    });
  }

  function initAll() {
    document.querySelectorAll(".season-stats").forEach(initSeasonStats);
    initRacesPopovers();
  }

  document.addEventListener("DOMContentLoaded", initAll);
})();
