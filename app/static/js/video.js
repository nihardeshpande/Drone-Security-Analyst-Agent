"use strict";

/* Patrol footage: player, severity timeline, Now-seeing panel, alerts on the
   leg, entity strip and playback-synced telemetry. Deep links:
   /video?leg=B&t=12.5 accepts A|B|C, legA.. and leg1.. aliases. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("player")) return;

  const params = DSA.readParams();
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
    entities: null,
    charts: { altitude: null, battery: null },
    replay: { active: false, speed: 1, fired: new Set(), preparing: false },
    pendingAutoplay: false,
    pendingSeek: null,
    source: DSA.sourceMode(params),
  };

  function currentLeg() {
    return state.legs.find((leg) => leg.leg === state.leg) || null;
  }

  function updateLegSummary() {
    const leg = currentLeg();
    const perLeg = (state.summary && state.summary.per_leg) || {};
    let text = leg && perLeg[leg.leg] ? perLeg[leg.leg] : "";
    if (state.source === "simulated") {
      text = "Simulated scenarios have no footage. Showing the real patrol instead.";
    }
    $("leg-summary").textContent = text;
  }

  function parseOffset(value, leg) {
    if (value == null || value === "") return null;
    const seconds = Number(value);
    if (!Number.isFinite(seconds) || seconds < 0) return 0;
    const duration = Number(leg.duration_sec);
    return Number.isFinite(duration) && duration > 0
      ? Math.min(seconds, duration)
      : seconds;
  }

  function announceJump(offset) {
    const leg = currentLeg();
    if (!leg) return;
    DSA.toast(`Jumped to ${DSA.clockAt(leg.clock_start, offset)}`);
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
      renderChartsForLeg(legId);
      renderEntities(leg.zone);
      if (state.replay.active) updateReplayStatus();
    } else if (offset != null) {
      seekPlayer(offset, false);
    }
    updateLegSummary();
  }

  function seekTo(legId, offset) {
    if (legId == null || offset == null) return;
    const leg = state.legs.find((item) => item.leg === legId);
    if (!leg) return;

    if (state.replay.active && state.leg !== legId) stopReplay("Replay stopped");

    if (state.leg === legId) seekPlayer(offset, false);
    else selectLeg(legId, Number(offset));
    DSA.updateParams({ leg: legId, t: Math.max(0, Number(offset) || 0).toFixed(1) });

    const panel = $("video-panel");
    if (panel && panel.scrollIntoView) {
      panel.scrollIntoView({
        behavior: DSA.prefersReducedMotion() ? "auto" : "smooth",
        block: "nearest",
      });
    }
    announceJump(Number(offset) || 0);
  }

  function seekPlayer(offset, announce) {
    const player = $("player");
    const target = Math.max(0, Number(offset) || 0);
    if (player.readyState >= 1) {
      const duration = Number(player.duration);
      player.currentTime =
        Number.isFinite(duration) && duration > 0
          ? Math.min(target, duration)
          : target;
      onTimeUpdate(true);
    } else {
      state.pendingSeek = target;
    }
    DSA.updateParams({ t: target.toFixed(1) });
    if (announce) announceJump(target);
  }

  function onLoadedMetadata() {
    const player = $("player");
    if (state.pendingSeek != null) {
      const target = Number(state.pendingSeek) || 0;
      state.pendingSeek = null;
      const duration = Number(player.duration);
      player.currentTime =
        Number.isFinite(duration) && duration > 0
          ? Math.min(target, duration)
          : target;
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
    updateTelemetryCursor(seconds);
    fireDueAlerts(seconds);
  }

  function updateTimelineEnd(leg) {
    $("timeline-end").textContent = DSA.offsetLabel(leg.duration_sec);
    $("timeline-now").textContent = "00:00.0";
    $("timeline-progress").style.width = "0%";
    $("timeline-playhead").style.left = "0%";
  }

  function resolveInitialLeg() {
    const legId = DSA.resolveLeg(params.get("leg"), state.legs);
    const zone = params.get("zone");
    if (zone && !params.get("leg")) {
      const byZone = state.legs.find((leg) => leg.zone === zone);
      if (byZone) return byZone;
    }
    return state.legs.find((leg) => leg.leg === legId) || state.legs[0];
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
      const initial = resolveInitialLeg();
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

  /* ---------- Timeline and leg alerts ---------- */

  async function loadTimelineForLeg(legId) {
    const cached = state.alertsByLeg.get(legId);
    if (cached) {
      if (state.leg === legId) {
        renderTimeline(cached);
        renderLegAlerts(cached);
      }
      return;
    }
    try {
      const data = await DSA.apiGet(`${DSA.API.alerts}?leg=${encodeURIComponent(legId)}`);
      const rows = Array.isArray(data) ? data : [];
      state.alertsByLeg.set(legId, rows);
      if (state.leg === legId) {
        renderTimeline(rows);
        renderLegAlerts(rows);
      }
    } catch (error) {
      if (state.leg === legId) {
        showTimelineError(error.message, () => loadTimelineForLeg(legId));
        DSA.showError($("leg-alerts"), error.message, () => loadTimelineForLeg(legId));
      }
    }
  }

  function renderTimeline(alerts) {
    const markers = $("timeline-markers");
    const note = $("timeline-note");
    const leg = currentLeg();
    markers.innerHTML = "";

    const rows = (alerts || []).filter(
      (alert) => Number.isFinite(Number(alert.video_offset))
    );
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
      marker.title = `${DSA.severityLabel(alert.severity)} · ${DSA.offsetLabel(
        alert.video_offset
      )} · ${alert.message}`;
      marker.setAttribute(
        "aria-label",
        `${DSA.severityLabel(alert.severity)} alert at ${DSA.offsetLabel(
          alert.video_offset
        )}: ${alert.message}`
      );
      marker.addEventListener("click", () =>
        seekTo(alert.leg ?? state.leg, alert.video_offset)
      );
      markers.appendChild(marker);
    });
  }

  function renderLegAlerts(alerts) {
    const box = $("leg-alerts");
    const rows = (alerts || [])
      .filter((alert) => Number.isFinite(Number(alert.video_offset)))
      .slice()
      .sort((left, right) => Number(left.video_offset) - Number(right.video_offset));
    if (!rows.length) {
      box.innerHTML = '<p class="state state-empty">No alerts on this leg.</p>';
      box.setAttribute("aria-busy", "false");
      return;
    }
    box.innerHTML = rows
      .map((alert) => {
        const severity = String(alert.severity || "low");
        return (
          `<button type="button" class="leg-alert sev-${DSA.esc(severity)}" ` +
          `data-offset="${DSA.esc(alert.video_offset)}" ` +
          `aria-label="Seek to ${DSA.esc(DSA.ruleLabel(alert.rule))} at ${DSA.esc(
            DSA.offsetLabel(alert.video_offset)
          )}">` +
          `<span class="leg-alert-top">${DSA.severityBadge(severity)}` +
          `<span class="leg-alert-time">${DSA.esc(DSA.offsetLabel(alert.video_offset))}</span></span>` +
          `<span class="leg-alert-message">${DSA.esc(alert.message)}</span></button>`
        );
      })
      .join("");
    box.querySelectorAll(".leg-alert").forEach((button) => {
      button.addEventListener("click", () =>
        seekTo(state.leg, Number(button.dataset.offset))
      );
    });
    box.setAttribute("aria-busy", "false");
  }

  function showTimelineError(message, retry) {
    const note = $("timeline-note");
    note.hidden = false;
    note.innerHTML = `<span>${DSA.esc(message)}</span> ` +
      '<button type="button" class="btn-link">Retry</button>';
    const button = note.querySelector("button");
    if (button) button.addEventListener("click", retry);
  }

  /* ---------- Captions / Now seeing ---------- */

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
      const data = await DSA.apiGet(
        `${DSA.API.frames}?leg=${encodeURIComponent(legId)}`
      );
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
    const panel = $("now-panel");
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
    $("now-caption").textContent = message;
    $("now-clock").textContent = "--:--:--";
    $("now-zone").textContent = "—";
    $("now-altitude").textContent = "—";
    resetCaption();
  }

  function renderCaptionRow(row) {
    state.caption = { row, shownAt: Date.now() };
    $("now-caption").textContent = row.caption || "No caption for this frame.";
    $("now-clock").textContent = DSA.clock(row.ts);
    const leg = currentLeg();
    $("now-zone").textContent =
      DSA.humanize(row.zone || (leg && leg.zone)) || "unknown zone";
    renderObjects(row.objects || []);
  }

  async function loadCaptionPreview(legId, offset) {
    const token = ++state.captionPreview;
    try {
      const row = await DSA.apiGet(
        `${DSA.API.framesAt}?leg=${encodeURIComponent(legId)}&t=${encodeURIComponent(
          offset
        )}`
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
    const text = $("now-caption");
    text.innerHTML =
      `<span>${DSA.esc(message)}</span> ` +
      '<button type="button" class="btn-link">Retry</button>';
    const button = text.querySelector("button");
    if (button) button.addEventListener("click", retry);
    $("now-clock").textContent = "--:--:--";
    $("now-zone").textContent = "—";
    resetCaption();
  }

  /* ---------- Entities on this leg ---------- */

  async function loadEntities() {
    try {
      state.entities = (await DSA.apiGet(DSA.API.entities)) || [];
    } catch (error) {
      state.entities = [];
      DSA.showError($("entity-strip"), error.message, loadEntities);
      return;
    }
    const leg = currentLeg();
    if (leg) renderEntities(leg.zone);
  }

  function renderEntities(zone) {
    const box = $("entity-strip");
    box.setAttribute("aria-busy", "false");
    if (state.entities === null) {
      box.innerHTML = DSA.skeletonCards(3);
      box.setAttribute("aria-busy", "true");
      return;
    }
    const rows = state.entities.filter((entity) => entity.zone === zone);
    $("entity-strip-count").textContent =
      `${rows.length} ${DSA.plural(rows.length, "entity", "entities")}`;
    if (!rows.length) {
      DSA.showEmpty(box, "No entities tracked in this zone.");
      return;
    }
    box.innerHTML = rows
      .map(
        (entity) =>
          `<a class="entity-strip-card" href="/entities?zone=${encodeURIComponent(zone)}">` +
          `<img src="${DSA.esc(entity.thumb_url)}" alt="" loading="lazy">` +
          '<span class="entity-strip-meta">' +
          `<span class="badge badge-${DSA.esc(entity.type)}">${DSA.esc(
            DSA.titleCase(entity.type)
          )}</span>` +
          `<span class="entity-strip-visits mono">${DSA.esc(entity.visits)} ` +
          `${DSA.esc(DSA.plural(Number(entity.visits), "visit"))}</span></span>` +
          `<span class="entity-strip-title">${DSA.esc(DSA.entityTitle(entity))}</span>` +
          `<span class="entity-color"><span class="color-dot" style="--dot:${
            DSA.colorHex(entity.color)
          }"></span>${DSA.esc(entity.color || "unknown")}</span></a>`
      )
      .join("");
  }

  /* ---------- Telemetry ---------- */

  function showTelemetryError(message, retry) {
    const status = $("telemetry-status");
    status.innerHTML =
      `<span>${DSA.esc(message)}</span> ` +
      '<button type="button" class="btn-link">Retry</button>';
    const button = status.querySelector("button");
    if (button) button.addEventListener("click", retry);
  }

  async function loadTelemetryForLeg(legId) {
    const render = () => {
      const seconds = Number($("player").currentTime) || 0;
      renderChartsForLeg(legId);
      updateTelemetryCursor(seconds);
    };

    if (state.telemetryByLeg.has(legId)) {
      if (state.leg === legId) render();
      return;
    }

    state.telemetryErrors.delete(legId);
    if (state.leg === legId) {
      $("telemetry-status").textContent = "Loading telemetry…";
    }

    try {
      const data = await DSA.apiGet(
        `${DSA.API.telemetry}?leg=${encodeURIComponent(legId)}`
      );
      state.telemetryByLeg.set(legId, Array.isArray(data) ? data : []);
      if (state.leg === legId) render();
    } catch (error) {
      state.telemetryErrors.set(legId, error.message);
      if (state.leg === legId) {
        showTelemetryError(error.message, () => loadTelemetryForLeg(legId));
        $("telemetry-note").hidden = false;
        $("telemetry-note").textContent = "Telemetry unavailable.";
        setChartBoxes(false);
      }
    }
  }

  const playbackCursorPlugin = {
    id: "playbackCursor",
    afterDatasetsDraw(chart, args, options) {
      const value = options && options.x;
      if (value == null || !chart.scales.x || !chart.chartArea) return;
      const x = chart.scales.x.getPixelForValue(value);
      if (x < chart.chartArea.left || x > chart.chartArea.right) return;
      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = "#6366f1";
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
      ctx.strokeStyle = "rgba(139, 155, 180, 0.4)";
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

  function makeChart(canvas, data, color, unit, thresholds, segmentColor, yOptions, xMax) {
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
            max: xMax,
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
              callback: (value) => `${value} ${unit}`,
            },
            grid: { color: "rgba(36, 48, 68, 0.65)" },
            border: { color: "#243044" },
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
    note.hidden = true;
    note.textContent = "";
    status.textContent = "";

    if (!leg) {
      setChartBoxes(false);
      note.hidden = false;
      note.textContent = "No patrol leg selected.";
      $("telemetry-readout").textContent = "—";
      return;
    }

    const rows = state.telemetryByLeg.get(legId);
    if (rows === undefined) {
      setChartBoxes(false);
      if (!state.telemetryErrors.has(legId)) status.textContent = "Loading telemetry…";
      $("telemetry-readout").textContent = "—";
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
      note.textContent = "No telemetry samples for this leg.";
      $("telemetry-readout").textContent = "—";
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
    const duration =
      Number(leg.duration_sec) || samples[samples.length - 1].video_offset;
    const maxAltitude = Math.max(...samples.map((row) => Number(row.altitude)));
    state.charts.altitude = makeChart(
      $("altitude-chart"),
      samples.map((row) => ({ x: Number(row.video_offset), y: Number(row.altitude) })),
      "#6366f1",
      "m",
      [30, 120],
      null,
      { min: 0, suggestedMax: Math.max(Math.ceil(maxAltitude * 1.25), 20) },
      duration
    );
    state.charts.battery = makeChart(
      $("battery-chart"),
      samples.map((row) => ({ x: Number(row.video_offset), y: Number(row.battery) })),
      "#34d399",
      "%",
      [20],
      (context) =>
        context.p0.parsed.y < 20 || context.p1.parsed.y < 20
          ? "#f43f5e"
          : "#34d399",
      { min: 0, max: 100 },
      duration
    );
    $("altitude-chart").setAttribute(
      "aria-label",
      `Altitude over playback time for leg ${leg.leg}`
    );
    $("battery-chart").setAttribute(
      "aria-label",
      `Battery over playback time for leg ${leg.leg}`
    );
    updateTelemetryCursor(Number($("player").currentTime) || 0);
  }

  function sampleAt(rows, seconds) {
    let sample = rows[0] || null;
    rows.forEach((row) => {
      if (Number(row.video_offset) <= seconds + 0.05) sample = row;
    });
    return sample;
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
      $("now-altitude").textContent = "—";
      return;
    }
    const sample = sampleAt(samples, seconds);
    $("telemetry-readout").textContent =
      `Altitude ${Math.round(Number(sample.altitude))} m · ` +
      `Battery ${Math.round(Number(sample.battery))}%`;
    if (Number.isFinite(Number(sample.altitude))) {
      $("now-altitude").textContent = `${Math.round(Number(sample.altitude))} m`;
    }
  }

  function updateTelemetryCursor(seconds) {
    const leg = currentLeg();
    if (!leg) return;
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
        "aria-pressed",
        String(Number(chip.dataset.speed) === state.replay.speed)
      );
    });
    $("replay-start").textContent = state.replay.active
      ? "Stop replay"
      : "Replay patrol";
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
        const data = await DSA.apiGet(
          `${DSA.API.alerts}?leg=${encodeURIComponent(leg.leg)}`
        );
        const rows = Array.isArray(data) ? data : [];
        state.alertsByLeg.set(leg.leg, rows);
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
    const alerts = (state.alertsByLeg.get(state.leg) || [])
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
      DSA.toast(`${DSA.ruleLabel(alert.rule)} — ${alert.message}`, alert.severity);
    });
  }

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
      seekPlayer(ratio * Number(leg.duration_sec), true);
    });

    renderReplayControls();
    loadSummary();
    loadEntities();
    loadLegs();
  }

  init();
})();
