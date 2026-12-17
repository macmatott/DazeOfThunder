/*
 * "Change Round" picker for the landing page's Drivers'/Constructors'
 * Championship boxes (see ft_landing.html's _championship_widget macro)
 * — every completed round's table is already rendered server-side, one
 * hidden .championship-widget__snapshot per round, so switching rounds
 * here is just a show/hide, no network round trip. Each
 * .championship-widget instance (one per table) tracks its own open/
 * playing state independently — picking a round in Drivers doesn't
 * touch Constructors.
 */
(function () {
  var PLAY_INTERVAL_MS = 1500;

  function initWidget(widget) {
    var toggle = widget.querySelector(".championship-widget__toggle");
    var toggleLabel = toggle.querySelector(".championship-widget__toggle-label");
    var timeline = widget.querySelector(".championship-widget__timeline");
    var nodes = Array.prototype.slice.call(widget.querySelectorAll(".championship-widget__node"));
    var snapshots = Array.prototype.slice.call(widget.querySelectorAll(".championship-widget__snapshot"));
    var playBtn = widget.querySelector(".championship-widget__play");
    var playIcon = playBtn.querySelector(".championship-widget__play-icon");
    var pauseIcon = playBtn.querySelector(".championship-widget__pause-icon");
    var latestBtn = widget.querySelector(".championship-widget__latest");
    var latestRound = widget.dataset.latestRound;
    var playTimer = null;

    function activeIndex() {
      for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].classList.contains("championship-widget__node--active")) return i;
      }
      return -1;
    }

    function showRound(round) {
      round = String(round);
      nodes.forEach(function (node) {
        node.classList.toggle("championship-widget__node--active", node.dataset.round === round);
      });
      snapshots.forEach(function (snap) {
        snap.hidden = snap.dataset.round !== round;
      });
      // Lets anything else attached to this widget (see
      // championship_points_chart.js) react to the round change without
      // this file needing to know it exists.
      widget.dispatchEvent(new CustomEvent("championshiproundchange", { detail: { round: round }, bubbles: false }));
    }

    function stopPlay() {
      if (!playTimer) return;
      clearInterval(playTimer);
      playTimer = null;
      playBtn.classList.remove("championship-widget__play--active");
      playBtn.setAttribute("aria-pressed", "false");
      playIcon.hidden = false;
      pauseIcon.hidden = true;
    }

    function startPlay() {
      var index = activeIndex();
      // Restart from round 1 if already sitting on the latest round —
      // nothing left to play forward to otherwise.
      if (index === -1 || index === nodes.length - 1) {
        index = 0;
        showRound(nodes[0].dataset.round);
      }
      playBtn.classList.add("championship-widget__play--active");
      playBtn.setAttribute("aria-pressed", "true");
      playIcon.hidden = true;
      pauseIcon.hidden = false;
      playTimer = setInterval(function () {
        index++;
        if (index >= nodes.length) {
          stopPlay();
          return;
        }
        showRound(nodes[index].dataset.round);
        nodes[index].scrollIntoView({ inline: "nearest", block: "nearest" });
      }, PLAY_INTERVAL_MS);
    }

    toggle.addEventListener("click", function () {
      var isOpen = !timeline.hidden;
      timeline.hidden = isOpen;
      toggle.setAttribute("aria-expanded", String(!isOpen));
      toggle.classList.toggle("championship-widget__toggle--open", !isOpen);
      toggleLabel.textContent = isOpen ? "Change Round" : "Close Rounds";
      if (isOpen) stopPlay();
    });

    nodes.forEach(function (node) {
      node.addEventListener("click", function () {
        stopPlay();
        showRound(node.dataset.round);
      });
    });

    if (latestBtn) {
      latestBtn.addEventListener("click", function () {
        stopPlay();
        showRound(latestRound);
      });
    }

    if (playBtn) {
      playBtn.addEventListener("click", function () {
        if (playTimer) {
          stopPlay();
        } else {
          startPlay();
        }
      });
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".championship-widget").forEach(initWidget);
  });
})();
