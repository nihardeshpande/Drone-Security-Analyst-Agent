"use strict";

/* Patrol footage: player, timeline, captions, replay, map and telemetry.
   Deep links: /video?leg=B&t=12.5 accepts A|B|C, legA.. and leg1.. aliases. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("player")) return;

  const state = {
    summary: null,
    legs: [],
    leg: null,
    alertsByLeg: new Map(),
    captions: new Map(),
    captionErrors: new Map(),
    captionLoading: new Set(),
    caption: { row: null, shownAt: 0 },
    captionPreview: 0,
    telemetryByLeg: new Map(),
    telemetryErrors: new Map(),
    charts: { altitude: null, battery: null },
    replay: { active: false, speed: 1, fired: new Set(), preparing: false },
    pendingAutoplay: false,
    pendingSeek: null,
  };

  const SEVERITY_RANK = { critical: 4, high: 3, medium: 2, low: 1 };

  function currentLeg() {
    return state.legs.find((leg) => leg.leg === state.leg) || null;
  }

  function updateLegSummary() {
    const leg = currentLeg();
    const perLeg = (state.summary && state.summary.per_leg) || {};
    $("leg-summary").textContent = leg && perLeg[leg.leg] ? perLeg[leg.leg] : "";
  }

  function parseOffset(value, leg) {
    if (value == null || value === "") return null;
    const seconds = Number(value);
    if (!Number.isFinite(seconds) || seconds < 0) return 0;
    const duration = Number(leg.duration_sec);
    return Number.isFinite(duration) && duration > 0 ? Math.min(seconds, duration) : seconds;
  }

  /* ---------- Player and legs ---------- */

  function renderLegTabs() {
    const tabs = $("leg-tabs");
    tabs.innerHTML = "";
    state.legs.forEach((leg) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "leg-tab";
      button.setAttribute("aria-pressed", String(leg.leg === state.leg));
      button.title = `${DSA.humanize(leg.zone)} · ${leg.clock_start || ""} · ${leg.video_file}`;
      button.innerHTML =
        `<span class="leg-id mono">${DSA.esc(leg.leg)}</span>` +
        `<span class="leg-name">${DSA.esc(leg.kind)} · ${DSA.esc(DSA.humanize(leg.zone))}</span>`;
      button.addEventListener("click", () => {
        if (state.replay.active) stopReplay("Replay stopped");
        const changed = state.leg !== leg.leg;
        selectLeg(leg.leg);
        if (changed) DSA.updateParams({ leg: leg.leg, t: 0 });
        DSA.focusPressed(tabs);
      });
      tabs.appendChild(button);
    });
  }

  function showPlayerStatus(message, retry) {
    const box = $("player-status");
    box.hidden = false;
    box.innerHTML =
      `<p>${DSA.esc(message)}</p>` +
      (retry ? '<button type="button" class="btn btn-ghost">Retry</button>' : "");
    const button = box.querySelector("button");
    if (button && retry) button.addEventListener("click", retry);
  }

  function hidePlayerStatus() {
    const box = $("player-status");
    box.hidden = true;
    box.innerHTML = "";
  }

  function loadLegVideo(leg, offset = null) {
    const player = $("player");
    hidePlayerStatus();
    state.pendingSeek = offset;
    player.removeAttribute("poster");
    player.src = leg.video_url;
    player.load();
  }

  function selectLeg(legId, offset = null) {
    const leg = state.legs.find((item) => item.leg === legId);
    if (!leg) return;
    const changed = state.leg !== legId;
    state.leg = legId;
    renderLegTabs();

    if (changed) {
      resetCaption();
      loadLegVideo(leg, offset);
      updateTimelineEnd(leg);
      loadTimelineForLeg(legId);
      loadCaptionsForLeg(legId);
      if (offset != null) loadCaptionPreview(legId, Number(offset));
      loadTelemetryForLeg(legId);
      renderMapChrome();
      renderMapTelemetry(0);
      renderChartsForLeg(legId);
      if (state.replay.active) updateReplayStatus();
    } else if (offset != null) {
      seekPlayer(offset);
    }
    updateLegSummary();
  }

  function seekTo(legId, offset) {
    if (legId == null || offset == null) return;
    const leg = state.legs.find((item) => item.leg === legId);
    if (!leg) return;

    if (state.replay.active && state.leg !== legId) stopReplay("Replay stopped");

    if (state.leg === legId) seekPlayer(offset);
    else selectLeg(legId, Number(offset));
    DSA.updateParams({ leg: legId, t: Math.max(0, Number(offset) || 0).toFixed(1) });

    const panel = $("video-panel");
    if (panel && panel.scrollIntoView) {
      panel.scrollIntoView({
        behavior: DSA.prefersReducedMotion() ? "auto" : "smooth",
        block: "nearest",
      });
    }
  }

  function seekPlayer(offset) {
    const player = $("player");
    const target = Math.max(0, Number(offset) || 0);
    if (player.readyState >= 1) {
      const duration = Number(player.duration);
      player.currentTime = Number.isFinite(duration) && duration > 0 ? Math.min(target, duration) : target;
      onTimeUpdate(true);
    } else {
      state.pendingSeek = target;
    }
    DSA.updateParams({ t: target.toFixed(1) });
  }

  function onLoadedMetadata() {
    const player = $("player");
    if (state.pendingSeek != null) {
      const target = Number(state.pendingSeek) || 0;
      state.pendingSeek = null;
      const duration = Number(player.duration);
      player.currentTime = Number.isFinite(duration) && duration > 0 ? Math.min(target, duration) : target;
    }
    if (state.pendingAutoplay && state.replay.active) applyReplayPlayback();
    onTimeUpdate(true);
  }

  function onTimeUpdate(immediate) {
    const player = $("player");
    const leg = currentLeg();
    if (!leg || !(Number(leg.duration_sec) > 0)) return;

    const seconds = Number.isFinite(player.currentTime) ? player.currentTime : 0;
    const ratio = Math.min(1, Math.max(0, seconds / Number(leg.duration_sec)));
    $("timeline-progress").style.width = `${ratio * 100}%`;
    $("timeline-playhead").style.left = `${ratio * 100}%`;
    $("timeline-now").textContent = DSA.offsetLabel(seconds);
    updateCaption(seconds, immediate === true);
    renderMapTelemetry(seconds);
    updateTelemetryCursor(seconds);
    fireDueAlerts(seconds);
  }

  function updateTimelineEnd(leg) {
    $("timeline-end").textContent = DSA.offsetLabel(leg.duration_sec);
    $("timeline-now").textContent = "00:00.0";
    $("timeline-progress").style.width = "0%";
    $("timeline-playhead").style.left = "0%";
  }

  async function loadLegs() {
    try {
      const data = await DSA.apiGet(DSA.API.legs);
      state.legs = Array.isArray(data) ? data : [];

      if (!state.legs.length) {
        $("leg-tabs").innerHTML = "";
        $("replay-start").disabled = true;
        showPlayerStatus("No patrol legs available.", loadLegs);
        return;
      }

      $("replay-start").disabled = false;
      renderLegTabs();
      const params = DSA.readParams();
      const initialId = DSA.resolveLeg(params.get("leg"), state.legs);
      const initial = state.legs.find((leg) => leg.leg === initialId) || state.legs[0];
      selectLeg(initial.leg, parseOffset(params.get("t"), initial));
    } catch (error) {
      showPlayerStatus(error.message, loadLegs);
    }
  }

  async function loadSummary() {
    try {
      state.summary = (await DSA.apiGet(DSA.API.summary)) || {};
      updateLegSummary();
    } catch (error) {
      state.summary = null;
    }
  }

  /* ---------- Timeline ---------- */

  async function loadTimelineForLeg(legId) {
    const cached = state.alertsByLeg.get(legId);
    if (cached) {
      if (state.leg === legId) {
        renderTimeline(cached);
        renderMapChrome();
      }
      return;
    }
    try {
      const data = await DSA.apiGet(`${DSA.API.alerts}?leg=${encodeURIComponent(legId)}`);
      const rows = Array.isArray(data) ? data : [];
      state.alertsByLeg.set(legId, rows);
      if (state.leg === legId) {
        renderTimeline(rows);
        renderMapChrome();
      }
    } catch (error) {
      if (state.leg === legId) showTimelineError(error.message, () => loadTimelineForLeg(legId));
    }
  }

  function renderTimeline(alerts) {
    const markers = $("timeline-markers");
    const note = $("timeline-note");
    const leg = currentLeg();
    markers.innerHTML = "";

    const rows = (alerts || []).filter((alert) => Number.isFinite(Number(alert.video_offset)));
    if (!rows.length) {
      note.hidden = false;
      note.textContent = "No alerts on this leg.";
      return;
    }
    if (!leg || !(Number(leg.duration_sec) > 0)) {
      note.hidden = false;
      note.textContent = "Timeline unavailable for this leg.";
      return;
    }

    note.hidden = true;
    note.textContent = "";
    const duration = Number(leg.duration_sec);

    rows.forEach((alert) => {
      const ratio = Math.min(1, Math.max(0, Number(alert.video_offset) / duration));
      const marker = document.createElement("button");
      marker.type = "button";
      marker.className = `marker sev-${alert.severity}`;
      marker.style.left = `${ratio * 100}%`;
      marker.title = `${DSA.severityLabel(alert.severity)} · ${DSA.offsetLabel(alert.video_offset)} · ${alert.message}`;
      marker.setAttribute(
        "aria-label",
        `${DSA.severityLabel(alert.severity)} alert at ${DSA.offsetLabel(alert.video_offset)}: ${alert.message}`
      );
      marker.addEventListener("click", () => seekTo(alert.leg ?? state.leg, alert.video_offset));
      markers.appendChild(marker);
    });
  }

  function showTimelineError(message, retry) {
    const note = $("timeline-note");
    note.hidden = false;
    note.innerHTML = `<span>${DSA.esc(message)}</span> <button type="button" class="btn-link">Retry</button>`;
    const button = note.querySelector("button");
    if (button) button.addEventListener("click", retry);
  }

  /* ---------- Captions ---------- */

  async function loadCaptionsForLeg(legId) {
    if (state.captions.has(legId) || state.captionLoading.has(legId)) {
      const rows = state.captions.get(legId) || [];
      if (state.leg === legId && rows.length && rows[0].thumb_url) {
        $("player").poster = rows[0].thumb_url;
      }
      if (state.leg === legId) updateCaption($("player").currentTime || 0, true);
      return;
    }

    state.captionLoading.add(legId);
    state.captionErrors.delete(legId);
    if (state.leg === legId) {
      showCaptionPlaceholder("Captions load with the video.");
    }

    try {
      const data = await DSA.apiGet(`${DSA.API.frames}?leg=${encodeURIComponent(legId)}`);
      const rows = (Array.isArray(data) ? data : [])
        .slice()
        .sort((left, right) => Number(left.video_offset) - Number(right.video_offset));
      state.captions.set(legId, rows);
      if (state.leg === legId) {
        if (rows.length && rows[0].thumb_url) $("player").poster = rows[0].thumb_url;
        updateCaption($("player").currentTime || 0, true);
      }
    } catch (error) {
      if (state.leg === legId) {
        state.captionErrors.set(legId, error.message);
        showCaptionError(legId, error.message, () => loadCaptionsForLeg(legId));
      }
    } finally {
      state.captionLoading.delete(legId);
    }
  }

  function captionHoldMs() {
    const panel = $("caption-panel");
    const base = Number(panel && panel.dataset.minDisplayMs) || 1000;
    const rate = Math.max(1, Number($("player").playbackRate) || 1);
    return base / rate;
  }

  function renderObjects(objects) {
    const box = $("caption-objects");
    if (!box) return;
    box.textContent = "";
    (Array.isArray(objects) ? objects : []).forEach((object) => {
      const chip = document.createElement("li");
      chip.className = "object-chip";
      chip.textContent = object && object.text ? object.text : "";
      box.appendChild(chip);
    });
  }

  function resetCaption() {
    state.caption = { row: null, shownAt: 0 };
    renderObjects([]);
  }

  function showCaptionPlaceholder(message) {
    $("caption-text").textContent = message;
    $("caption-clock").textContent = "--:--:--";
    $("caption-zone").textContent = "—";
    resetCaption();
  }

  function renderCaptionRow(row) {
    state.caption = { row, shownAt: Date.now() };
    $("caption-text").textContent = row.caption || "No caption for this frame.";
    $("caption-clock").textContent = DSA.clock(row.ts);
    $("caption-zone").textContent = DSA.humanize(row.zone) || "unknown zone";
    renderObjects(row.objects || []);
  }

  async function loadCaptionPreview(legId, offset) {
    const token = ++state.captionPreview;
    try {
      const row = await DSA.apiGet(
        `${DSA.API.framesAt}?leg=${encodeURIComponent(legId)}&t=${encodeURIComponent(offset)}`
      );
      if (
        token !== state.captionPreview ||
        state.leg !== legId ||
        state.captions.has(legId)
      ) {
        return;
      }
      renderCaptionRow(row);
    } catch (error) {
      /* The in-memory caption path still applies once the frames load. */
    }
  }

  function updateCaption(seconds, immediate) {
    if (state.captionErrors.has(state.leg)) return;

    const rows = state.captions.get(state.leg);
    const time = Math.max(0, Number(seconds) || 0);

    if (rows === undefined) {
      showCaptionPlaceholder("Captions load with the video.");
      return;
    }
    if (!rows.length) {
      showCaptionPlaceholder("No captions for this leg.");
      return;
    }

    const found = DSA.captionAt(rows, time);
    if (!found) {
      showCaptionPlaceholder("No caption for this moment.");
      return;
    }

    const displayed = state.caption.row;
    if (displayed && displayed.caption === found.caption) return;

    const now = Date.now();
    if (!immediate && displayed && now - state.caption.shownAt < captionHoldMs()) {
      return;
    }

    renderCaptionRow(found);
  }

  function showCaptionError(legId, message, retry) {
    if (state.leg !== legId) return;
    const text = $("caption-text");
    text.innerHTML = `<span>${DSA.esc(message)}</span> <button type="button" class="btn-link">Retry</button>`;
    const button = text.querySelector("button");
    if (button) button.addEventListener("click", retry);
    $("caption-clock").textContent = "--:--:--";
    $("caption-zone").textContent = "—";
    resetCaption();
  }

  /* ---------- Patrol map ---------- */

  function severityRank(severity) {
    return SEVERITY_RANK[severity] || 0;
  }

  function highestSeverity(rows) {
    return rows.reduce(
      (best, row) => (severityRank(row.severity) > severityRank(best) ? row.severity : best),
      ""
    );
  }

  function mapZones() {
    return Array.from(document.querySelectorAll("#site-map .zone[data-zone]"));
  }

  function alertsForLeg(legId) {
    return (state.alertsByLeg.get(legId) || []).filter((alert) =>
      Number.isFinite(Number(alert.video_offset))
    );
  }

  function renderMapChrome() {
    const leg = currentLeg();
    const alerts = alertsForLeg(state.leg);
    const byZone = new Map();
    alerts.forEach((alert) => {
      const entry = byZone.get(alert.zone) || { count: 0, severity: "" };
      entry.count += 1;
      if (severityRank(alert.severity) > severityRank(entry.severity)) {
        entry.severity = alert.severity;
      }
      byZone.set(alert.zone, entry);
    });

    mapZones().forEach((group) => {
      const zone = group.dataset.zone;
      group.classList.remove(
        "is-active", "is-alert-critical", "is-alert-high", "is-alert-medium", "is-alert-low"
      );
      if (leg && leg.zone === zone) group.classList.add("is-active");
      const info = byZone.get(zone);
      if (info) group.classList.add(`is-alert-${info.severity}`);
      const title = group.querySelector("title");
      if (title) {
        title.textContent = info
          ? `${DSA.humanize(zone)} · ${info.count} ${DSA.plural(info.count, "alert")} · highest ${info.severity}`
          : `${DSA.humanize(zone)} · no alerts`;
      }
    });

    const readout = $("map-readout");
    const telemetry = state.telemetryByLeg.get(state.leg);
    if (!leg) {
      readout.textContent = "No patrol leg selected.";
    } else if (telemetry !== undefined && !telemetry.length) {
      readout.textContent = "No telemetry for this leg.";
    } else if (!alerts.length) {
      readout.textContent = `Leg ${leg.leg} · ${DSA.humanize(leg.zone)} · No alerts on this leg.`;
    } else {
      readout.textContent =
        `Leg ${leg.leg} · ${DSA.humanize(leg.zone)} · ${alerts.length} ${DSA.plural(alerts.length, "alert")} ` +
        `· highest ${highestSeverity(alerts)}`;
    }
  }

  function renderMapTelemetry(seconds) {
    const leg = currentLeg();
    const path = $("telemetry-path");
    const drone = $("drone-marker");
    const camera = $("camera-marker");
    const rows = (state.telemetryByLeg.get(state.leg) || []).filter(
      (row) => Number.isFinite(Number(row.x)) && Number.isFinite(Number(row.y))
    );

    if (!leg || !rows.length) {
      path.setAttribute("points", "");
      drone.setAttribute("hidden", "");
      camera.setAttribute("hidden", "");
      return;
    }

    if (leg.kind === "drone") {
      camera.setAttribute("hidden", "");
      drone.removeAttribute("hidden");
      path.setAttribute(
        "points",
        rows.map((row) => `${Number(row.x) * 100},${Number(row.y) * 100}`).join(" ")
      );
      const samples = rows.filter((row) => Number.isFinite(Number(row.video_offset)));
      let sample = samples[0] || rows[0];
      samples.forEach((row) => {
        if (Number(row.video_offset) <= seconds + 0.05) sample = row;
      });
      drone.setAttribute(
        "transform",
        `translate(${Number(sample.x) * 100} ${Number(sample.y) * 100})`
      );
    } else {
      drone.setAttribute("hidden", "");
      path.setAttribute("points", "");
      camera.removeAttribute("hidden");
      const sample = rows[0];
      camera.setAttribute(
        "transform",
        `translate(${Number(sample.x) * 100} ${Number(sample.y) * 100})`
      );
    }
  }

  function showMapError(message, retry) {
    const status = $("map-status");
    status.hidden = false;
    status.innerHTML = `<span>${DSA.esc(message)}</span> <button type="button" class="btn-link">Retry</button>`;
    const button = status.querySelector("button");
    if (button) button.addEventListener("click", retry);
  }

  function showTelemetryError(message, retry) {
    const status = $("telemetry-status");
    status.innerHTML = `<span>${DSA.esc(message)}</span> <button type="button" class="btn-link">Retry</button>`;
    const button = status.querySelector("button");
    if (button) button.addEventListener("click", retry);
  }

  async function loadTelemetryForLeg(legId) {
    const render = () => {
      const seconds = Number($("player").currentTime) || 0;
      renderMapChrome();
      renderMapTelemetry(seconds);
      renderChartsForLeg(legId);
      updateTelemetryCursor(seconds);
    };

    if (state.telemetryByLeg.has(legId)) {
      if (state.leg === legId) {
        $("map-status").hidden = true;
        render();
      }
      return;
    }

    state.telemetryErrors.delete(legId);
    if (state.leg === legId) {
      $("map-status").hidden = false;
      $("map-status").textContent = "Loading telemetry…";
      $("telemetry-status").textContent = "Loading telemetry…";
    }

    try {
      const data = await DSA.apiGet(`${DSA.API.telemetry}?leg=${encodeURIComponent(legId)}`);
      state.telemetryByLeg.set(legId, Array.isArray(data) ? data : []);
      if (state.leg === legId) {
        $("map-status").hidden = true;
        $("map-status").textContent = "";
        render();
      }
    } catch (error) {
      state.telemetryErrors.set(legId, error.message);
      if (state.leg === legId) {
        showMapError(error.message, () => loadTelemetryForLeg(legId));
        showTelemetryError(error.message, () => loadTelemetryForLeg(legId));
        $("telemetry-note").hidden = false;
        $("telemetry-note").textContent = "Telemetry unavailable.";
        setChartBoxes(false);
      }
    }
  }

  /* ---------- Telemetry charts ---------- */

  const playbackCursorPlugin = {
    id: "playbackCursor",
    afterDatasetsDraw(chart, args, options) {
      const value = options && options.x;
      if (value == null || !chart.scales.x || !chart.chartArea) return;
      const x = chart.scales.x.getPixelForValue(value);
      if (x < chart.chartArea.left || x > chart.chartArea.right) return;
      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = "#38BDF8";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(x, chart.chartArea.top);
      ctx.lineTo(x, chart.chartArea.bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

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

  function setChartBoxes(visible) {
    document.querySelectorAll(".chart-box").forEach((box) => {
      box.hidden = !visible;
    });
  }

  function destroyCharts() {
    ["altitude", "battery"].forEach((key) => {
      if (state.charts[key]) state.charts[key].destroy();
      state.charts[key] = null;
    });
  }

  function makeChart(canvas, data, color, unit, thresholds, segmentColor, yOptions) {
    return new window.Chart(canvas, {
      type: "line",
      data: {
        datasets: [
          {
            data,
            borderColor: color,
            backgroundColor: "transparent",
            borderWidth: 1.5,
            pointRadius: 0,
            tension: 0.2,
            segment: segmentColor ? { borderColor: segmentColor } : undefined,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        events: [],
        parsing: false,
        normalized: true,
        plugins: {
          legend: { display: false },
          tooltip: { enabled: false },
          playbackCursor: { x: 0 },
          thresholdLines: { values: thresholds },
        },
        scales: {
          x: {
            type: "linear",
            min: 0,
            ticks: {
              color: "#8CA0BF",
              font: { size: 10, family: "JetBrains Mono" },
              maxTicksLimit: 6,
              callback: (value) => DSA.shortOffset(value),
            },
            grid: { color: "rgba(36, 48, 74, 0.65)" },
            border: { color: "#24304A" },
          },
          y: {
            ...yOptions,
            ticks: {
              color: "#8CA0BF",
              font: { size: 10, family: "JetBrains Mono" },
              callback: (value) => `${value} ${unit}`,
            },
            grid: { color: "rgba(36, 48, 74, 0.65)" },
            border: { color: "#24304A" },
          },
        },
      },
      plugins: [playbackCursorPlugin, thresholdPlugin],
    });
  }

  function renderChartsForLeg(legId) {
    if (state.leg !== legId) return;
    destroyCharts();

    const leg = currentLeg();
    const note = $("telemetry-note");
    const status = $("telemetry-status");
    const readout = $("telemetry-readout");
    note.hidden = true;
    note.textContent = "";
    status.textContent = "";

    if (!leg) {
      setChartBoxes(false);
      note.hidden = false;
      note.textContent = "No patrol leg selected.";
      readout.textContent = "—";
      return;
    }
    if (leg.kind !== "drone") {
      setChartBoxes(false);
      note.hidden = false;
      note.textContent = "No flight telemetry for CCTV legs.";
      readout.textContent = "—";
      return;
    }

    const rows = state.telemetryByLeg.get(legId);
    if (rows === undefined) {
      setChartBoxes(false);
      if (!state.telemetryErrors.has(legId)) status.textContent = "Loading telemetry…";
      readout.textContent = "—";
      return;
    }

    const samples = rows.filter(
      (row) =>
        Number.isFinite(Number(row.video_offset)) &&
        Number.isFinite(Number(row.altitude)) &&
        Number.isFinite(Number(row.battery))
    );

    if (!samples.length) {
      setChartBoxes(false);
      note.hidden = false;
      note.textContent = "No telemetry for this leg.";
      readout.textContent = "—";
      return;
    }

    if (!window.Chart) {
      setChartBoxes(false);
      note.hidden = false;
      note.textContent = "Charts unavailable — Chart.js did not load.";
      updateTelemetryReadout(samples, Number($("player").currentTime) || 0);
      return;
    }

    setChartBoxes(true);
    state.charts.altitude = makeChart(
      $("altitude-chart"),
      samples.map((row) => ({ x: Number(row.video_offset), y: Number(row.altitude) })),
      "#38BDF8",
      "m",
      [30, 120],
      null,
      { min: 0, suggestedMax: 140 }
    );
    state.charts.battery = makeChart(
      $("battery-chart"),
      samples.map((row) => ({ x: Number(row.video_offset), y: Number(row.battery) })),
      "#34D399",
      "%",
      [20],
      (context) =>
        context.p0.parsed.y < 20 || context.p1.parsed.y < 20 ? "#F43F5E" : "#34D399",
      { min: 0, max: 100 }
    );
    $("altitude-chart").setAttribute(
      "aria-label", `Altitude over playback time for leg ${leg.leg}`
    );
    $("battery-chart").setAttribute(
      "aria-label", `Battery over playback time for leg ${leg.leg}`
    );
    updateTelemetryCursor(Number($("player").currentTime) || 0);
  }

  function updateTelemetryReadout(rows, seconds) {
    const samples = (rows || []).filter(
      (row) =>
        Number.isFinite(Number(row.video_offset)) &&
        Number.isFinite(Number(row.altitude)) &&
        Number.isFinite(Number(row.battery))
    );
    if (!samples.length) {
      $("telemetry-readout").textContent = "—";
      return;
    }
    let sample = samples[0];
    samples.forEach((row) => {
      if (Number(row.video_offset) <= seconds + 0.05) sample = row;
    });
    $("telemetry-readout").textContent =
      `Altitude ${Math.round(Number(sample.altitude))} m · Battery ${Math.round(Number(sample.battery))}%`;
  }

  function updateTelemetryCursor(seconds) {
    const leg = currentLeg();
    if (!leg || leg.kind !== "drone") return;
    const rows = state.telemetryByLeg.get(leg.leg) || [];
    updateTelemetryReadout(rows, seconds);
    ["altitude", "battery"].forEach((key) => {
      const chart = state.charts[key];
      if (!chart) return;
      chart.options.plugins.playbackCursor.x = seconds;
      chart.update("none");
    });
  }

  /* ---------- Patrol replay ---------- */

  function renderReplayControls() {
    document.querySelectorAll("#replay-speed .chip").forEach((chip) => {
      chip.setAttribute(
        "aria-pressed", String(Number(chip.dataset.speed) === state.replay.speed)
      );
    });
    $("replay-start").textContent = state.replay.active ? "Stop replay" : "Replay patrol";
  }

  function updateReplayStatus(text) {
    if (text !== undefined) {
      $("replay-status").textContent = text;
      return;
    }
    if (state.replay.active) {
      $("replay-status").textContent =
        `Replay running · ${state.replay.speed}× · leg ${state.leg}`;
    }
  }

  function setReplaySpeed(value) {
    state.replay.speed = Number(value) || 1;
    if (state.replay.active) $("player").playbackRate = state.replay.speed;
    renderReplayControls();
    DSA.focusPressed($("replay-speed"));
    if (state.replay.active) updateReplayStatus();
  }

  async function ensureAlertsForAllLegs() {
    const perLeg = await Promise.all(
      state.legs.map(async (leg) => {
        if (state.alertsByLeg.has(leg.leg)) return state.alertsByLeg.get(leg.leg);
        const data = await DSA.apiGet(`${DSA.API.alerts}?leg=${encodeURIComponent(leg.leg)}`);
        const rows = Array.isArray(data) ? data : [];
        state.alertsByLeg.set(leg.leg, rows);
        if (state.leg === leg.leg) renderMapChrome();
        return rows;
      })
    );
    return perLeg.flat();
  }

  async function startReplay() {
    if (state.replay.preparing) return;
    if (state.replay.active) {
      stopReplay("Replay stopped");
      return;
    }
    if (!state.legs.length) {
      $("replay-status").textContent = "Replay needs patrol footage and alerts.";
      return;
    }

    $("replay-status").textContent = "Preparing replay…";
    state.replay.preparing = true;
    let alerts;
    try {
      alerts = await ensureAlertsForAllLegs();
    } catch (error) {
      $("replay-status").textContent = error.message;
      return;
    } finally {
      state.replay.preparing = false;
    }
    if (!alerts.some((alert) => Number.isFinite(Number(alert.video_offset)))) {
      $("replay-status").textContent = "Replay needs patrol footage and alerts.";
      return;
    }

    const first = state.legs[0];
    state.replay.active = true;
    state.replay.fired = new Set();
    state.pendingAutoplay = true;
    renderReplayControls();
    selectLeg(first.leg, 0);
    updateReplayStatus();
    if (state.leg === first.leg && $("player").readyState >= 1) applyReplayPlayback();
  }

  function applyReplayPlayback() {
    const player = $("player");
    state.pendingAutoplay = false;
    player.playbackRate = state.replay.speed;
    const started = player.play();
    if (started && typeof started.catch === "function") {
      started.catch(() => {
        if (state.replay.active) stopReplay("Replay stopped — playback was blocked.");
      });
    }
  }

  function stopReplay(message) {
    const wasActive = state.replay.active;
    state.replay.active = false;
    state.replay.fired = new Set();
    state.pendingAutoplay = false;
    $("player").playbackRate = 1;
    if (wasActive) {
      $("player").pause();
      $("replay-status").textContent = message || "Replay stopped";
      renderReplayControls();
    }
    return wasActive;
  }

  function onVideoEnded() {
    if (!state.replay.active) return;
    const index = state.legs.findIndex((leg) => leg.leg === state.leg);
    const next = state.legs[index + 1];
    if (!next) {
      stopReplay("Replay complete.");
      return;
    }
    state.pendingAutoplay = true;
    selectLeg(next.leg, 0);
    updateReplayStatus();
  }

  function fireDueAlerts(seconds) {
    if (!state.replay.active) return;
    const alerts = alertsForLeg(state.leg)
      .slice()
      .sort(
        (left, right) =>
          Number(left.video_offset) - Number(right.video_offset) ||
          String(left.id).localeCompare(String(right.id))
      );
    alerts.forEach((alert) => {
      const key = String(alert.id);
      if (state.replay.fired.has(key)) return;
      if (Number(alert.video_offset) > seconds + 0.05) return;
      state.replay.fired.add(key);
      showToast(alert);
      pulseZone(alert.zone);
    });
  }

  function showToast(alert) {
    const region = $("toast-region");
    const severity = alert.severity || "low";
    const toast = document.createElement("article");
    toast.className = `toast sev-${severity}`;

    const top = document.createElement("div");
    top.className = "toast-top";

    const badge = document.createElement("span");
    badge.className = `badge sev-${severity}`;
    badge.textContent = DSA.severityLabel(alert.severity);

    const rule = document.createElement("span");
    rule.className = "toast-rule";
    rule.textContent = DSA.ruleLabel(alert.rule);

    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "toast-dismiss";
    dismiss.setAttribute("aria-label", "Dismiss alert toast");
    dismiss.textContent = "×";
    dismiss.addEventListener("click", () => toast.remove());

    top.append(badge, rule, dismiss);

    const message = document.createElement("p");
    message.className = "toast-message";
    message.textContent = alert.message || "Alert";

    const meta = document.createElement("p");
    meta.className = "toast-meta mono";
    meta.textContent = `${DSA.clock(alert.ts)} · ${DSA.humanize(alert.zone) || "unknown zone"}`;

    toast.append(top, message, meta);
    region.append(toast);
    while (region.children.length > 3) region.firstElementChild.remove();
    setTimeout(() => toast.remove(), 4000);
  }

  function pulseZone(zone) {
    if (!zone) return;
    const group = mapZones().find((item) => item.dataset.zone === zone);
    if (!group) return;
    group.classList.remove("is-pulse");
    void group.getBoundingClientRect();
    group.classList.add("is-pulse");
    setTimeout(() => group.classList.remove("is-pulse"), 1000);
  }

  /* ---------- Init ---------- */

  function init() {
    const player = $("player");
    player.addEventListener("timeupdate", () => onTimeUpdate(false));
    player.addEventListener("loadedmetadata", onLoadedMetadata);
    player.addEventListener("ended", onVideoEnded);
    player.addEventListener("error", () => {
      const leg = currentLeg();
      if (state.replay.active) stopReplay("Replay stopped — video unavailable.");
      if (leg) showPlayerStatus(`Video unavailable — ${leg.video_file}`, () => loadLegVideo(leg));
    });

    $("replay-start").addEventListener("click", startReplay);
    document.querySelectorAll("#replay-speed .chip").forEach((chip) => {
      chip.addEventListener("click", () => setReplaySpeed(chip.dataset.speed));
    });

    $("timeline").addEventListener("click", (event) => {
      if (event.target.closest(".marker")) return;
      const leg = currentLeg();
      if (!leg || !(Number(leg.duration_sec) > 0)) return;
      const rect = event.currentTarget.getBoundingClientRect();
      const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
      seekPlayer(ratio * Number(leg.duration_sec));
    });

    renderReplayControls();
    loadSummary();
    loadLegs();
  }

  init();
})();
