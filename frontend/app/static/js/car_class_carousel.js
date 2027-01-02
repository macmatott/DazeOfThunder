/*
 * Car Classes section's per-class carousel (see team_event_detail.html) —
 * several specific car models can belong to one broad class (GT3 alone
 * has a dozen), so each class card cycles through its own models one at
 * a time via the prev/next arrows rather than growing the card to fit
 * every model at once. Every model is already rendered server-side
 * (.car-class-card__model, one per car), laid out side by side in a
 * track — the window clips to one car's width and the track's
 * transform slides between them, so prev/next animate as a directional
 * slide instead of a hard cut.
 */
(function () {
  function initCarousel(card) {
    var win = card.querySelector(".car-class-card__models-window");
    var track = card.querySelector(".car-class-card__models-track");
    var models = Array.prototype.slice.call(card.querySelectorAll(".car-class-card__model"));
    if (models.length < 2) return;

    var prevBtn = card.querySelector(".car-class-card__arrow--prev");
    var nextBtn = card.querySelector(".car-class-card__arrow--next");
    var counter = card.querySelector(".car-class-card__counter-current");
    var index = 0;

    function layout() {
      var w = win.clientWidth;
      models.forEach(function (model) {
        model.style.width = w + "px";
      });
      track.style.transition = "none";
      track.style.transform = "translateX(-" + w * index + "px)";
      // Force the transition-less jump above to apply before re-enabling
      // the transition, or the browser can coalesce it with the next
      // show() and animate the resize itself.
      track.offsetHeight;
      track.style.transition = "";
    }

    function show(newIndex) {
      index = (newIndex + models.length) % models.length;
      var w = win.clientWidth;
      track.style.transform = "translateX(-" + w * index + "px)";
      if (counter) counter.textContent = String(index + 1);
    }

    layout();
    window.addEventListener("resize", layout);

    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        show(index - 1);
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        show(index + 1);
      });
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-car-class-carousel]").forEach(initCarousel);
  });
})();
