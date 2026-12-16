/*
 * One-shot confetti burst for a completed round's results page (see
 * ft_result_detail.html, which marks the hero with data-confetti only
 * when race_summary exists — a round still awaiting results gets the
 * plain preview header instead and never has this marker). Canvas-
 * based rather than DOM particles since a few hundred of these redraw
 * every frame; same progressive-enhancement shape as
 * countdown_widgets.js/table_pagination.js, and a no-op if the marker
 * element or canvas support isn't there.
 */
(function () {
  var COLORS = ["#e8dc3b", "#2272f1", "#c1c7d6", "#d1874a", "#5fb87a"];
  var PARTICLE_COUNT = 160;
  var DURATION_MS = 5000;

  function launchConfetti() {
    var canvas = document.createElement("canvas");
    canvas.className = "confetti-canvas";
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    document.body.appendChild(canvas);

    function resize() {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    }
    resize();
    window.addEventListener("resize", resize);

    var particles = [];
    for (var i = 0; i < PARTICLE_COUNT; i++) {
      particles.push({
        x: Math.random() * canvas.width,
        y: -20 - Math.random() * canvas.height * 0.6,
        size: 6 + Math.random() * 6,
        color: COLORS[Math.floor(Math.random() * COLORS.length)],
        speedY: 2 + Math.random() * 3,
        drift: (Math.random() - 0.5) * 1.5,
        rotation: Math.random() * 360,
        rotationSpeed: (Math.random() - 0.5) * 12,
        tiltAngle: Math.random() * Math.PI * 2,
        tiltSpeed: 0.04 + Math.random() * 0.06,
      });
    }

    var start = null;

    function frame(timestamp) {
      if (start === null) start = timestamp;
      var elapsed = timestamp - start;
      var fadeIn = Math.min(elapsed / 300, 1);
      var fadeOut = elapsed > DURATION_MS - 500 ? Math.max((DURATION_MS - elapsed) / 500, 0) : 1;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.globalAlpha = fadeIn * fadeOut;

      particles.forEach(function (p) {
        p.y += p.speedY;
        p.tiltAngle += p.tiltSpeed;
        p.x += p.drift + Math.sin(p.tiltAngle) * 1.2;
        p.rotation += p.rotationSpeed;

        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate((p.rotation * Math.PI) / 180);
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2);
        ctx.restore();
      });

      if (elapsed < DURATION_MS) {
        requestAnimationFrame(frame);
      } else {
        window.removeEventListener("resize", resize);
        canvas.remove();
      }
    }

    requestAnimationFrame(frame);
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (!document.querySelector("[data-confetti]")) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!document.createElement("canvas").getContext) return;
    launchConfetti();
  });
})();
