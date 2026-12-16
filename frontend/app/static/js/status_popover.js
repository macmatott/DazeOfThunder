/*
 * Shared hover/focus/tap popover for [data-status-trigger] elements —
 * the Drivers' Championship After This Round table's Status column
 * (see _macros.html's championship_status_badge). One popover panel is
 * built once and refilled/repositioned per trigger rather than one
 * hidden panel per row, since a large driver field would otherwise mean
 * that many always-in-the-DOM panels for no benefit. Positioned with
 * position: fixed from each trigger's real getBoundingClientRect so it
 * always escapes the results table's own horizontal-scroll clipping
 * (see .race-row-results__scroll's overflow-x: auto) — no site-wide
 * tooltip component exists yet to reuse here.
 */
(function () {
  function buildPanel() {
    var panel = document.createElement("div");
    panel.className = "status-popover";
    panel.setAttribute("role", "tooltip");
    panel.hidden = true;
    document.body.appendChild(panel);
    return panel;
  }

  function fillPanel(panel, trigger) {
    var stats = [
      ["Best possible final score", trigger.dataset.statusBestPossible],
      ["Rounds remaining", trigger.dataset.statusRoundsRemaining],
      ["Drops applied", trigger.dataset.statusDrops],
    ];
    var statsHtml = stats
      .map(function (pair) {
        return (
          '<div class="status-popover__stat"><span>' +
          pair[0] +
          "</span><strong>" +
          pair[1] +
          "</strong></div>"
        );
      })
      .join("");
    panel.innerHTML =
      '<div class="status-popover__title">' +
      trigger.dataset.statusTitle +
      '</div><div class="status-popover__detail">' +
      trigger.dataset.statusDetail +
      '</div><div class="status-popover__stats">' +
      statsHtml +
      "</div>";
  }

  function positionPanel(panel, trigger) {
    var rect = trigger.getBoundingClientRect();
    panel.style.visibility = "hidden";
    panel.hidden = false;
    var panelRect = panel.getBoundingClientRect();

    var top = rect.top - panelRect.height - 8;
    if (top < 8) top = rect.bottom + 8;

    var left = rect.left + rect.width / 2 - panelRect.width / 2;
    left = Math.max(8, Math.min(left, window.innerWidth - panelRect.width - 8));

    panel.style.top = top + "px";
    panel.style.left = left + "px";
    panel.style.visibility = "visible";
  }

  document.addEventListener("DOMContentLoaded", function () {
    var triggers = document.querySelectorAll("[data-status-trigger]");
    if (!triggers.length) return;

    var panel = buildPanel();
    var activeTrigger = null;

    function show(trigger) {
      activeTrigger = trigger;
      fillPanel(panel, trigger);
      positionPanel(panel, trigger);
    }

    function hide() {
      activeTrigger = null;
      panel.hidden = true;
    }

    triggers.forEach(function (trigger) {
      trigger.addEventListener("mouseenter", function () {
        show(trigger);
      });
      trigger.addEventListener("mouseleave", hide);
      trigger.addEventListener("focus", function () {
        show(trigger);
      });
      trigger.addEventListener("blur", hide);
      trigger.addEventListener("click", function (event) {
        event.preventDefault();
        if (activeTrigger === trigger) {
          hide();
        } else {
          show(trigger);
        }
      });
    });

    window.addEventListener(
      "scroll",
      function () {
        if (activeTrigger) positionPanel(panel, activeTrigger);
      },
      true
    );
    window.addEventListener("resize", function () {
      if (activeTrigger) positionPanel(panel, activeTrigger);
    });
  });
})();
