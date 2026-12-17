/*
 * "Points by Round" line chart at the bottom of the landing page's
 * Drivers' Championship box (see ft_landing.html's _championship_widget
 * macro). Each driver carries four parallel per-round series — points
 * (cumulative season total), start, finish, and incidents (all three
 * raw per-round values, not running totals) — and the Points/Start/
 * Finish/Incidents metric toggle (see initMetricFilter) picks which one
 * is plotted; Points is the default, reading as a running championship
 * race rather than a per-race bar chart. Reads its data from a sibling
 * <script type="application/json"> tag rather than a fetch, same idiom
 * the Standings page's own charts used. Static on this page (nothing
 * here ever htmx-swaps), so a single render on DOMContentLoaded is
 * enough — no re-render-on-swap handling needed.
 */
(function () {
  var PALETTE = [
    "#e8dc3b", // --color-accent
    "#2272f1", // --color-accent-blue
    "#5fb87a", // --color-positive
    "#d9634a", // --color-negative
    "#a855f7", // --color-fastest-lap
    "#e8985a",
    "#4ac4d9",
    "#c14ac1",
    "#8bd94a",
    "#d94aa0",
    "#4a7fd9",
  ];
  // --color-text — axis ticks/title use this (not the dimmer
  // --color-text-dim other muted chrome in this card uses) so they read
  // clearly against the chart's dark background rather than blending
  // into it.
  var TEXT_BRIGHT = "#eef0f5";
  var RULE = "#2e3242";

  function readJson(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent);
    } catch (err) {
      console.error("championship_points_chart: couldn't parse " + id, err);
      return null;
    }
  }

  function baseAxis() {
    return {
      ticks: { color: TEXT_BRIGHT },
      grid: { color: RULE },
    };
  }

  // Same fixed-size-plus-MutationObserver belt-and-suspenders fix the
  // (now-removed) Standings page charts needed — see git history for
  // the full story: Chart.js's own responsive sizing can leave a
  // canvas's width/height HTML attributes stuck at the bare 300x150
  // default well after construction, which the CSS box then stretches
  // into a distorted/"zoomed in" chart. Fixed size, set synchronously
  // before and enforced after construction, sidesteps it entirely.
  function cssSize(canvas) {
    var parent = canvas.parentElement;
    return parent ? { w: parent.clientWidth, h: parent.clientHeight } : null;
  }

  function sizeCanvas(canvas, size) {
    var dpr = window.devicePixelRatio || 1;
    canvas.style.width = size.w + "px";
    canvas.style.height = size.h + "px";
    canvas.width = Math.round(size.w * dpr);
    canvas.height = Math.round(size.h * dpr);
  }

  function enforceSize(canvas, size, chart) {
    var enforcing = false;
    var observer = new MutationObserver(function () {
      if (enforcing) return;
      var dpr = window.devicePixelRatio || 1;
      var wantW = Math.round(size.w * dpr);
      var wantH = Math.round(size.h * dpr);
      if (canvas.width === wantW && canvas.height === wantH && canvas.style.width === size.w + "px") {
        return;
      }
      enforcing = true;
      chart.resize(size.w, size.h);
      enforcing = false;
    });
    observer.observe(canvas, { attributes: true, attributeFilter: ["width", "height", "style"] });
    return observer;
  }

  function createChart(canvas, config) {
    var size = cssSize(canvas);
    if (!size) return null;
    config.options = config.options || {};
    config.options.responsive = false;
    config.options.devicePixelRatio = window.devicePixelRatio || 1;
    config.options.animation = false;
    sizeCanvas(canvas, size);
    var chart = new Chart(canvas, config);
    enforceSize(canvas, size, chart);

    var resizeDebounce;
    window.addEventListener("resize", function () {
      clearTimeout(resizeDebounce);
      resizeDebounce = setTimeout(function () {
        if (!canvas.isConnected) return;
        var newSize = cssSize(canvas);
        if (!newSize) return;
        sizeCanvas(canvas, newSize);
        chart.resize(newSize.w, newSize.h);
      }, 150);
    });
    return chart;
  }

  // Rounds after the one currently selected in the "Change Round"
  // picker are sliced off entirely (not just dimmed) — looking at round
  // 12's standings shouldn't also reveal what the cumulative total went
  // on to become by rounds 13+, same "frozen at the time" reasoning as
  // the standings table right above this chart. `metric` picks which of
  // each driver's per-round series (points/start/finish/incidents) to
  // plot — see METRIC_CONFIG below.
  function datasetsThroughIndex(series, uptoIndex, metric) {
    return series.map(function (s, i) {
      // Constructors' series carry their team's real livery color (see
      // CONSTRUCTOR_COLORS in app/services/draft.py) — used instead of
      // the generic cycling palette so each line reads as that actual
      // team. Drivers' series have no such color, so they keep the
      // palette.
      var color = s.color || PALETTE[i % PALETTE.length];
      return {
        label: s.display_name + (s.car_number ? " #" + s.car_number : ""),
        // Carried through just for the legend (see initLegend) — Chart.js
        // itself ignores unrecognized dataset properties, so this is
        // harmless for drivers' series, which don't have one.
        logoUrl: s.logo_url || null,
        data: s[metric].slice(0, uptoIndex + 1),
        borderColor: color,
        backgroundColor: color,
        tension: 0.25,
        pointRadius: 3,
        borderWidth: 2,
      };
    });
  }

  // Points is a running season total (bigger is further up the chart,
  // which also reads as "better"). Start/Finish are single-round grid
  // positions where *lower* is better, so their axis is reversed to put
  // P1 at the top instead of the bottom. Incidents is a plain per-round
  // count — more at the top, same as Points, just without the
  // "running total" framing.
  var METRIC_CONFIG = {
    points: { title: "Points by Round", axisTitle: "Total Points", reverse: false },
    start: { title: "Start Position by Round", axisTitle: "Start Position", reverse: true },
    finish: { title: "Finish Position by Round", axisTitle: "Finish Position", reverse: true },
    incidents: { title: "Incidents by Round", axisTitle: "Incidents", reverse: false },
  };

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function easeInOutQuad(t) {
    return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  }

  // Grows the line round-by-round rather than jumping straight to the
  // target state: each newly revealed round's point is seeded at the
  // previous round's height, then eased up/down to its real value over
  // STEP_MS, redrawing every animation frame via chart.update("none")
  // (which skips Chart.js's own animation system entirely — we're
  // driving the interpolation by hand instead, one round at a time, so
  // it reads as a pen tracing the line forward rather than the whole
  // chart just repositioning). `token` lets a newer round change abort
  // an in-flight one (e.g. clicking ahead mid-reveal, or Play ticking
  // again before the previous step finishes). Play ticks every 1500ms
  // (see championship_round_picker.js) — 1100ms leaves a short settle
  // pause between ticks while being slow enough to actually track by
  // eye, which a snappier duration wasn't.
  var STEP_MS = 1100;

  function animateReveal(chart, series, labels, fromIndex, toIndex, widgetState) {
    var myToken = ++widgetState.token;
    var current = fromIndex;
    var metric = widgetState.metric;

    function revealNext() {
      current += 1;
      var datasets = datasetsThroughIndex(series, current, metric);
      chart.data.labels = labels.slice(0, current + 1);
      chart.data.datasets = datasets;
      var start = null;

      function frame(now) {
        if (myToken !== widgetState.token) return;
        if (start === null) start = now;
        var t = Math.min(1, (now - start) / STEP_MS);
        var eased = easeInOutQuad(t);
        datasets.forEach(function (ds, i) {
          var from = current > 0 ? series[i][metric][current - 1] : series[i][metric][current];
          var to = series[i][metric][current];
          // Start/Finish/Incidents can be null for a round a driver
          // didn't race — nothing sensible to lerp toward/from, so just
          // snap straight to the target (which itself may be null,
          // leaving a gap in the line).
          ds.data[current] = from == null || to == null ? to : lerp(from, to, eased);
        });
        chart.update("none");
        if (t < 1) {
          requestAnimationFrame(frame);
        } else if (current < toIndex) {
          revealNext();
        }
      }
      requestAnimationFrame(frame);
    }
    revealNext();
  }

  var TOP_N = 10;

  // Custom HTML legend instead of Chart.js's own canvas-rendered one —
  // needed so it can stay on a single scrollable line (Chart.js's
  // built-in legend wraps onto several rows once it runs out of width,
  // which is what made 20+ drivers unreadable) and sit next to the
  // Top 10/All filter buttons. Returns null if the page's legend-bar
  // markup isn't present for some reason, so callers can no-op safely.
  function initLegend(canvas, chart, widgetState, seriesForFilter, labels) {
    var bar = document.getElementById(canvas.id + "-legend-bar");
    if (!bar) return null;
    var scrollEl = bar.querySelector(".chart-legend-scroll");
    var listEl = scrollEl.querySelector(".chart-legend-list");
    var leftBtn = bar.querySelector(".chart-legend-scroll-btn--left");
    var rightBtn = bar.querySelector(".chart-legend-scroll-btn--right");
    var filterBtns = Array.prototype.slice.call(bar.querySelectorAll(".chart-legend-filter-btn"));

    function renderItems() {
      listEl.innerHTML = "";
      chart.data.datasets.forEach(function (ds, i) {
        var meta = chart.getDatasetMeta(i);
        var li = document.createElement("li");
        li.className = "chart-legend-item" + (meta.hidden ? " chart-legend-item--hidden" : "");
        var marker;
        if (ds.logoUrl) {
          marker = document.createElement("img");
          marker.className = "chart-legend-item__logo";
          marker.src = ds.logoUrl;
          marker.alt = "";
        } else {
          marker = document.createElement("span");
          marker.className = "chart-legend-item__swatch";
          marker.style.background = ds.borderColor;
        }
        var label = document.createElement("span");
        label.textContent = ds.label;
        li.appendChild(marker);
        li.appendChild(label);
        li.addEventListener("click", function () {
          var nowHidden = !meta.hidden;
          meta.hidden = nowHidden;
          li.classList.toggle("chart-legend-item--hidden", nowHidden);
          chart.update();
        });
        listEl.appendChild(li);
      });
      updateScrollButtons();
    }

    // Shown whenever the legend has actually overflowed its box, in
    // either filter mode — Top 10 was assumed to always fit, but with
    // the metric buttons and All/Top 10 toggle now sharing the same
    // line, the legend's own share of the row can be narrow enough that
    // even 10 names don't all fit.
    function updateScrollButtons() {
      var canScroll = scrollEl.scrollWidth > scrollEl.clientWidth + 1;
      leftBtn.hidden = !canScroll;
      rightBtn.hidden = !canScroll;
    }

    leftBtn.addEventListener("click", function () {
      scrollEl.scrollBy({ left: -160, behavior: "smooth" });
    });
    rightBtn.addEventListener("click", function () {
      scrollEl.scrollBy({ left: 160, behavior: "smooth" });
    });
    window.addEventListener("resize", updateScrollButtons);

    filterBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var mode = btn.dataset.filter;
        if (mode === widgetState.filter) return;
        widgetState.filter = mode;
        widgetState.series = seriesForFilter(mode);
        // Invalidates any in-flight reveal animation still referencing
        // the previous series array (e.g. Play ticking mid-animation
        // when the filter is switched).
        widgetState.token += 1;
        filterBtns.forEach(function (b) {
          b.classList.toggle("chart-legend-filter-btn--active", b === btn);
        });
        chart.data.labels = labels.slice(0, widgetState.currentIndex + 1);
        chart.data.datasets = datasetsThroughIndex(widgetState.series, widgetState.currentIndex, widgetState.metric);
        chart.update();
        scrollEl.scrollLeft = 0;
        renderItems();
      });
    });

    renderItems();
  }

  // Points/Start/Finish/Incidents metric toggle — swaps which per-round
  // series the chart (and its y-axis title/direction) is plotting,
  // independent of the round picker and the Top 10/All driver filter.
  function initMetricFilter(canvas, chart, titleEl, widgetState, labels) {
    var bar = document.getElementById(canvas.id + "-legend-bar");
    if (!bar) return;
    var btns = Array.prototype.slice.call(bar.querySelectorAll(".chart-metric-btn"));

    function applyAxis(metric) {
      var cfg = METRIC_CONFIG[metric];
      chart.options.scales.y.title.text = cfg.axisTitle;
      chart.options.scales.y.reverse = cfg.reverse;
      if (titleEl) titleEl.textContent = cfg.title;
    }

    btns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var metric = btn.dataset.metric;
        if (metric === widgetState.metric) return;
        widgetState.metric = metric;
        // Invalidates any in-flight reveal animation still referencing
        // the previous metric (e.g. Play ticking mid-animation when the
        // metric is switched).
        widgetState.token += 1;
        btns.forEach(function (b) {
          b.classList.toggle("chart-metric-btn--active", b === btn);
        });
        applyAxis(metric);
        chart.data.labels = labels.slice(0, widgetState.currentIndex + 1);
        chart.data.datasets = datasetsThroughIndex(widgetState.series, widgetState.currentIndex, metric);
        chart.update();
      });
    });
  }

  function renderPointsChart(canvas) {
    var data = readJson(canvas.id + "-data");
    if (!data || !data.series.length) return;

    var labels = data.rounds.map(function (r) {
      return "R" + r;
    });
    var initialIndex = data.rounds.length - 1;

    function seriesForFilter(mode) {
      return mode === "all" ? data.series : data.series.slice(0, Math.min(TOP_N, data.series.length));
    }

    var widgetState = {
      token: 0,
      currentIndex: initialIndex,
      filter: "top10",
      metric: "points",
      series: seriesForFilter("top10"),
    };

    var chart = createChart(canvas, {
      type: "line",
      data: {
        labels: labels,
        datasets: datasetsThroughIndex(widgetState.series, initialIndex, widgetState.metric),
      },
      options: {
        interaction: { mode: "nearest", intersect: false },
        scales: {
          x: baseAxis(),
          y: Object.assign(baseAxis(), {
            reverse: false,
            title: { display: true, text: METRIC_CONFIG.points.axisTitle, color: TEXT_BRIGHT, font: { weight: "600" } },
          }),
        },
        plugins: {
          legend: { display: false },
        },
      },
    });
    if (!chart) return;

    initLegend(canvas, chart, widgetState, seriesForFilter, labels);
    initMetricFilter(canvas, chart, document.getElementById(canvas.id + "-title"), widgetState, labels);

    var widget = canvas.closest(".championship-widget");
    if (!widget) return;

    widget.addEventListener("championshiproundchange", function (e) {
      var index = data.rounds.indexOf(parseInt(e.detail.round, 10));
      if (index === -1) index = data.rounds.length - 1;
      if (index > widgetState.currentIndex) {
        animateReveal(chart, widgetState.series, labels, widgetState.currentIndex, index, widgetState);
      } else {
        // Jumping backward (e.g. clicking an earlier round, or Play
        // looping back to the start) — no natural "undraw" animation,
        // so just snap to the target state.
        widgetState.token += 1;
        chart.data.labels = labels.slice(0, index + 1);
        chart.data.datasets = datasetsThroughIndex(widgetState.series, index, widgetState.metric);
        chart.update("none");
      }
      widgetState.currentIndex = index;
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (typeof Chart === "undefined") return;
    document.querySelectorAll("canvas[id$='-points-chart']").forEach(renderPointsChart);
  });
})();
