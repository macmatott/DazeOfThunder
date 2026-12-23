/*
 * Stats page (stats.html) charts: Participation's Unique Participation
 * (line) + Participation Rank (horizontal bar), Results and
 * Achievements' Podium Count (horizontal bar), and Racing Quality's
 * Incidents / Driver + P1-P2 Gap (both line). All read their data from
 * a sibling <script type="application/json"> tag, same idiom
 * championship_points_chart.js uses. Static page, single render on
 * DOMContentLoaded — nothing here ever htmx-swaps.
 */
(function () {
  var PURPLE = "#b088f9";
  var GOLD = "#e8dc3b";
  var PINK = "#ec6bb3";
  var TEXT_BRIGHT = "#eef0f5";
  var RULE = "#2e3242";

  function hexToRgba(hex, alpha) {
    var r = parseInt(hex.slice(1, 3), 16);
    var g = parseInt(hex.slice(3, 5), 16);
    var b = parseInt(hex.slice(5, 7), 16);
    return "rgba(" + r + ", " + g + ", " + b + ", " + alpha + ")";
  }

  function readJson(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent);
    } catch (err) {
      console.error("participation_charts: couldn't parse " + id, err);
      return null;
    }
  }

  function baseAxis() {
    return {
      ticks: { color: TEXT_BRIGHT },
      grid: { color: RULE },
    };
  }

  // Same fixed-size-plus-MutationObserver fix championship_points_chart.js
  // uses — without it Chart.js's own responsive sizing can leave a
  // canvas's width/height HTML attributes stuck at the bare 300x150
  // default, which the CSS box then stretches into a distorted chart.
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

  // Shared shape for every "one value per race, in league-history order"
  // line chart on this page (Unique Participation, Incidents / Driver,
  // P1-P2 Gap) — data is {labels, values}, already in chronological
  // order by the backend.
  function renderLineChart(canvasId, dataId, axisTitle, color) {
    var canvas = document.getElementById(canvasId);
    if (!canvas) return;
    var data = readJson(dataId);
    if (!data || !data.labels.length) return;

    createChart(canvas, {
      type: "line",
      data: {
        labels: data.labels,
        datasets: [
          {
            label: axisTitle,
            data: data.values,
            borderColor: color,
            backgroundColor: hexToRgba(color, 0.15),
            fill: true,
            tension: 0.25,
            pointRadius: 3,
            borderWidth: 2,
          },
        ],
      },
      options: {
        interaction: { mode: "nearest", intersect: false },
        scales: {
          x: baseAxis(),
          y: Object.assign(baseAxis(), {
            beginAtZero: true,
            title: { display: true, text: axisTitle, color: TEXT_BRIGHT, font: { weight: "600" } },
          }),
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  // Shared shape for every "one horizontal bar per driver" chart on this
  // page (Participation Rank, Podium Count) — rows are a list of
  // {display_name, <valueKey>} dicts, already sorted descending by the
  // backend, so the first entry reads as the top bar.
  function renderDriverBarChart(canvasId, dataId, valueKey, axisTitle, color) {
    var canvas = document.getElementById(canvasId);
    if (!canvas) return;
    var rows = readJson(dataId);
    if (!rows || !rows.length) return;

    createChart(canvas, {
      type: "bar",
      data: {
        labels: rows.map(function (r) {
          return r.display_name;
        }),
        datasets: [
          {
            label: axisTitle,
            data: rows.map(function (r) {
              return r[valueKey];
            }),
            backgroundColor: color,
            borderRadius: 3,
          },
        ],
      },
      options: {
        indexAxis: "y",
        scales: {
          x: Object.assign(baseAxis(), {
            beginAtZero: true,
            ticks: Object.assign(baseAxis().ticks, { precision: 0 }),
            title: { display: true, text: axisTitle, color: TEXT_BRIGHT, font: { weight: "600" } },
          }),
          y: baseAxis(),
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (typeof Chart === "undefined") return;
    renderLineChart("unique-participation-chart", "unique-participation-chart-data", "Unique Drivers", PURPLE);
    renderDriverBarChart("participation-rank-chart", "participation-rank-chart-data", "races", "Races Attended", PURPLE);
    renderDriverBarChart("podium-count-chart", "podium-count-chart-data", "podiums", "Podiums", GOLD);
    renderLineChart("incidents-per-driver-chart", "incidents-per-driver-chart-data", "Incidents / Driver", PINK);
    renderLineChart("p1-p2-gap-chart", "p1-p2-gap-chart-data", "Gap (seconds)", PINK);
  });
})();
