"use strict";

/* Telemetry page: per-leg altitude, battery and speed charts with alert
   markers and links to the matching video moment. Deep link: ?leg=B. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("telemetry-page")) return;

  const CHARTS = [
    { key: "altitude", label: "Altitude", unit: "m", color: "#6366f1", thresholds: [30, 120] },
    { key: "battery", label: "Battery", unit: "%", color: "#34d399", thresholds: [20] },
    { key: "speed", label: "Speed", unit: "m/s", color: "#6366f1", thresholds: [] },
  ];
  const ALERT_CHART = { battery_low: "battery", altitude_out_of_band: "altitude" };

  const state = {
    legs: [],
    leg: null,
    telemetryByLeg: new Map(),
    alertsByLeg: new Map(),
    charts: {},
  };

  const canvasFor = (key) => $(`telemetry-${key}-chart`);
  const markersFor = (key) => $(`telemetry-${key}-markers`);
  const plotFor = (key) => {
    const canvas = canvasFor(key);
    return canvas ? canvas.closest(".chart-plot") : null;
  };

  function currentLeg() {
    return state.legs.find((leg) => leg.leg === state.leg) || null;
  }

  function samplesFor(legId, metric) {
    return (state.telemetryByLeg.get(legId) || []).filter(
      (row) =>
        Number.isFinite(Number(row.video_offset)) &&
        Number.isFinite(Number(row[metric]))
    );
  }

  /* ---------- Legs ---------- */

  function renderLegChips() {
    const tabs = $("telemetry-legs");
    tabs.textContent = "";
    state.legs.forEach((leg) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "leg-tab";
      button.setAttribute("aria-pressed", String(leg.leg === state.leg));
      button.title = `${DSA.humanize(leg.zone)} · ${leg.clock_start || ""}`;
      button.innerHTML =
        `<span class="leg-id mono">${DSA.esc(leg.leg)}</span>` +
        `<span class="leg-name">${DSA.esc(leg.kind)} · ${DSA.esc(DSA.humanize(leg.zone))}</span>`;
      button.addEventListener("click", () => {
        selectLeg(leg.leg);
        DSA.updateParams({ leg: leg.leg });
        DSA.focusPressed(tabs);
      });
      tabs.appendChild(button);
    });
  }

  function selectLeg(legId) {
    const leg = state.legs.find((item) => item.leg === legId);
    if (!leg) return;
    state.leg = legId;
    renderLegChips();
    loadLeg(legId);
  }

  async function loadLegs() {
    try {
      const data = await DSA.apiGet(DSA.API.legs);
      state.legs = Array.isArray(data) ? data : [];
      if (!state.legs.length) {
        $("telemetry-legs").textContent = "";
        $("telemetry-status").textContent = "No patrol legs available.";
        return;
      }
      const params = DSA.readParams();
      const initialId = DSA.resolveLeg(params.get("leg"), state.legs);
      let initial = state.legs.find((leg) => leg.leg === initialId) || state.legs[0];
      if (params.get("zone") && !params.get("leg")) {
        const byZone = state.legs.find((leg) => leg.zone === params.get("zone"));
        if (byZone) initial = byZone;
      }
      selectLeg(initial.leg);
    } catch (error) {
      showStatusError(error.message, loadLegs);
    }
  }

  async function loadLeg(legId) {
    if (state.leg !== legId) return;
    $("telemetry-status").setAttribute("aria-busy", "true");
    $("telemetry-status").textContent = "Loading telemetry…";

    try {
      if (!state.telemetryByLeg.has(legId)) {
        const rows = await DSA.apiGet(
          `${DSA.API.telemetry}?leg=${encodeURIComponent(legId)}`
        );
        state.telemetryByLeg.set(legId, Array.isArray(rows) ? rows : []);
      }
      if (state.leg !== legId) return;
      $("telemetry-status").setAttribute("aria-busy", "false");
      $("telemetry-status").textContent = "";
      renderCharts();
    } catch (error) {
      if (state.leg !== legId) return;
      $("telemetry-status").setAttribute("aria-busy", "false");
      destroyCharts();
      CHARTS.forEach((config) => clearPlot(config.key));
      $("telemetry-summary").textContent = "—";
      $("telemetry-note").hidden = false;
      $("telemetry-note").textContent = "Telemetry unavailable.";
      showStatusError(error.message, () => loadLeg(legId));
      return;
    }

    loadAlerts(legId);
  }

  async function loadAlerts(legId) {
    if (state.alertsByLeg.has(legId)) {
      if (state.leg === legId) renderMarkers();
      return;
    }
    try {
      const rows = await DSA.apiGet(
        `${DSA.API.alerts}?leg=${encodeURIComponent(legId)}`
      );
      state.alertsByLeg.set(legId, Array.isArray(rows) ? rows : []);
      if (state.leg === legId) renderMarkers();
    } catch (error) {
      if (state.leg === legId) {
        $("telemetry-status").textContent =
          `Alert markers unavailable — ${error.message}`;
      }
    }
  }

  function showStatusError(message, retry) {
    const status = $("telemetry-status");
    status.textContent = message;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn-link";
    button.textContent = "Retry";
    button.addEventListener("click", retry);
    status.append(" ", button);
  }

  /* ---------- Charts ---------- */

  const thresholdPlugin = {
    id: "thresholdLines",
    beforeDatasetsDraw(chart, args, options) {
      const values = (options && options.values) || [];
      if (!chart.scales.y || !chart.chartArea) return;
      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = "rgba(140, 160, 191, 0.4)";
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 4]);
      values.forEach((value) => {
        const y = chart.scales.y.getPixelForValue(value);
        if (y < chart.chartArea.top || y > chart.chartArea.bottom) return;
        ctx.beginPath();
        ctx.moveTo(chart.chartArea.left, y);
        ctx.lineTo(chart.chartArea.right, y);
        ctx.stroke();
      });
      ctx.restore();
    },
  };

  function makeChart(canvas, samples, config, leg) {
    const values = samples.map((row) => Number(row[config.key]));
    const maxValue = Math.max(...values);
    const duration = Number(leg.duration_sec) || samples[samples.length - 1].video_offset;

    let yOptions;
    if (config.key === "battery") {
      yOptions = { min: 0, max: 100 };
    } else if (config.key === "speed") {
      yOptions = { min: 0, suggestedMax: Math.max(Math.ceil(maxValue * 1.25), 1) };
    } else {
      yOptions = { min: 0, suggestedMax: Math.max(Math.ceil(maxValue * 1.25), 20) };
    }

    const dataset = {
      data: samples.map((row) => ({
        x: Number(row.video_offset),
        y: Number(row[config.key]),
      })),
      borderColor: config.color,
      backgroundColor: "transparent",
      borderWidth: 1.5,
      pointRadius: 0,
      tension: 0.2,
      segment:
        config.key === "battery"
          ? {
              borderColor: (context) =>
                context.p0.parsed.y < 20 || context.p1.parsed.y < 20
                  ? "#f43f5e"
                  : "#34d399",
            }
          : undefined,
    };

    return new window.Chart(canvas, {
      type: "line",
      data: { datasets: [dataset] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        events: ["click"],
        parsing: false,
        normalized: true,
        onClick(event, elements, chart) {
          const value = chart.scales.x.getValueForPixel(event.x);
          if (!Number.isFinite(value)) return;
          window.location.assign(DSA.videoLink(leg.leg, value));
        },
        onResize() {
          renderMarkers();
        },
        plugins: {
          legend: { display: false },
          tooltip: { enabled: false },
          thresholdLines: { values: config.thresholds },
        },
        scales: {
          x: {
            type: "linear",
            min: 0,
            max: duration,
            ticks: {
              color: "#8b9bb4",
              font: { size: 10, family: "JetBrains Mono" },
              maxTicksLimit: 6,
              callback: (value) => DSA.shortOffset(value),
            },
            grid: { color: "rgba(36, 48, 68, 0.65)" },
            border: { color: "#243044" },
          },
          y: {
            ...yOptions,
            ticks: {
              color: "#8b9bb4",
              font: { size: 10, family: "JetBrains Mono" },
              callback: (value) => `${value} ${config.unit}`,
            },
            grid: { color: "rgba(36, 48, 68, 0.65)" },
            border: { color: "#243044" },
          },
        },
      },
      plugins: [thresholdPlugin],
    });
  }

  function destroyCharts() {
    Object.keys(state.charts).forEach((key) => {
      if (state.charts[key]) state.charts[key].destroy();
      state.charts[key] = null;
    });
  }

  function clearPlot(key) {
    const plot = plotFor(key);
    if (!plot) return;
    plot
      .querySelectorAll(".sample-table-wrap, .state-empty")
      .forEach((node) => node.remove());
    const canvas = canvasFor(key);
    if (canvas) canvas.hidden = false;
    const layer = markersFor(key);
    if (layer) layer.textContent = "";
  }

  function showMetricEmpty(key, label) {
    const plot = plotFor(key);
    const canvas = canvasFor(key);
    if (!plot || !canvas) return;
    canvas.hidden = true;
    const message = document.createElement("p");
    message.className = "state state-empty";
    message.textContent = `No ${label.toLowerCase()} samples for this leg.`;
    plot.appendChild(message);
  }

  function showTable(key, config, samples) {
    const plot = plotFor(key);
    const canvas = canvasFor(key);
    if (!plot || !canvas) return;
    canvas.hidden = true;

    const wrap = document.createElement("div");
    wrap.className = "sample-table-wrap";

    const note = document.createElement("p");
    note.className = "sample-table-note";
    note.textContent = "Chart unavailable — showing samples.";

    const table = document.createElement("table");
    table.className = "sample-table";
    const headRow = document.createElement("tr");
    ["Time", `${config.label} (${config.unit})`].forEach((text) => {
      const th = document.createElement("th");
      th.textContent = text;
      headRow.appendChild(th);
    });
    const thead = document.createElement("thead");
    thead.appendChild(headRow);
    const tbody = document.createElement("tbody");
    samples.forEach((row) => {
      const tr = document.createElement("tr");
      const time = document.createElement("td");
      time.textContent = DSA.shortOffset(row.video_offset);
      const value = document.createElement("td");
      value.textContent = String(Math.round(Number(row[key]) * 10) / 10);
      tr.append(time, value);
      tbody.appendChild(tr);
    });
    table.append(thead, tbody);
    wrap.append(note, table);
    plot.appendChild(wrap);
  }

  function renderCharts() {
    destroyCharts();
    const leg = currentLeg();
    if (!leg) return;

    const rows = state.telemetryByLeg.get(leg.leg) || [];
    const note = $("telemetry-note");
    note.hidden = true;
    note.textContent = "";

    if (!rows.length) {
      CHARTS.forEach((config) => clearPlot(config.key));
      note.hidden = false;
      note.textContent =
        `No telemetry rows for leg ${leg.leg}. ` +
        "Rebuild the series offline with python -m scripts.gen_telemetry.";
      $("telemetry-summary").textContent = "—";
      return;
    }

    CHARTS.forEach((config) => {
      clearPlot(config.key);
      const samples = samplesFor(leg.leg, config.key);
      const canvas = canvasFor(config.key);
      if (!samples.length) {
        showMetricEmpty(config.key, config.label);
        return;
      }
      if (!window.Chart) {
        showTable(config.key, config, samples);
        return;
      }
      try {
        state.charts[config.key] = makeChart(canvas, samples, config, leg);
        canvas.setAttribute(
          "aria-label",
          `${config.label} over leg ${leg.leg} (${DSA.humanize(leg.zone)})`
        );
      } catch (error) {
        state.charts[config.key] = null;
        showTable(config.key, config, samples);
      }
    });

    renderSummary();
    renderMarkers();
  }

  function renderSummary() {
    const leg = currentLeg();
    if (!leg) {
      $("telemetry-summary").textContent = "—";
      return;
    }
    const rows = state.telemetryByLeg.get(leg.leg) || [];
    const duration = Number(leg.duration_sec) || 0;
    const rate = duration > 0 ? (rows.length / duration).toFixed(2) : "0.00";
    $("telemetry-summary").textContent =
      `Leg ${leg.leg} · ${DSA.humanize(leg.zone)} · ${rows.length} samples · ${rate} Hz`;
    $("telemetry-video-link").href = DSA.videoLink(leg.leg, 0) || "/video";
  }

  function renderMarkers() {
    CHARTS.forEach((config) => {
      const layer = markersFor(config.key);
      if (layer) layer.textContent = "";
    });

    const leg = currentLeg();
    if (!leg) return;
    const alerts = state.alertsByLeg.get(leg.leg) || [];

    alerts.forEach((alert) => {
      const metric = ALERT_CHART[alert.rule];
      if (!metric || !Number.isFinite(Number(alert.video_offset))) return;
      const chart = state.charts[metric];
      const layer = markersFor(metric);
      if (!chart || !layer || !chart.scales.x) return;

      const pixel = chart.scales.x.getPixelForValue(Number(alert.video_offset));
      if (!Number.isFinite(pixel)) return;

      const marker = document.createElement("button");
      marker.type = "button";
      marker.className = `chart-marker sev-${alert.severity || "low"}`;
      marker.style.left = `${pixel}px`;
      marker.title = `${DSA.ruleLabel(alert.rule)} · ${DSA.offsetLabel(alert.video_offset)}`;
      marker.setAttribute(
        "aria-label",
        `${DSA.severityLabel(alert.severity)} ${DSA.ruleLabel(alert.rule)} at ` +
          `${DSA.offsetLabel(alert.video_offset)}: open the footage`
      );
      marker.addEventListener("click", (event) => {
        event.stopPropagation();
        window.location.assign(DSA.videoLink(leg.leg, alert.video_offset));
      });
      layer.appendChild(marker);
    });
  }

  function init() {
    loadLegs();
  }

  init();
})();
