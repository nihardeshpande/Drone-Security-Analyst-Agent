"use strict";

/* Drone Security Analyst — mission-control dashboard.
   Reads the feature-8 JSON API; renders the seven core panels. No framework,
   no build step, no storage. All API-derived text is escaped. */

const API = Object.freeze({
  summary: "/api/summary",
  kpis: "/api/kpis",
  legs: "/api/legs",
  alerts: "/api/alerts",
  events: "/api/events",
  frames: "/api/frames/search",
  entities: "/api/entities",
  qa: "/api/qa",
});

const SEVERITIES = ["critical", "high", "medium", "low"];

const SUGGESTIONS = [
  "What objects were in the video?",
  "Show all truck events",
];

const SEARCH_CHIPS = [
  ["", "All objects"],
  ["person", "Person"],
  ["car", "Car"],
  ["car:black", "Black car"],
  ["car:white", "White car"],
  ["car:red", "Red car"],
  ["truck", "Truck"],
];

const COLOR_HEX = {
  black: "#1F2937",
  white: "#E6EDF7",
  grey: "#8CA0BF",
  gray: "#8CA0BF",
  red: "#F43F5E",
  blue: "#38BDF8",
  green: "#34D399",
  silver: "#CBD5E1",
  yellow: "#FACC15",
  orange: "#FB923C",
  brown: "#92400E",
};

const RULE_LABELS = {
  after_hours_person: "After-hours person",
  brief_person: "Brief person",
  after_hours_vehicle: "After-hours vehicle",
  multi_vehicle_burst: "Multi-vehicle burst",
  battery_low: "Low battery",
  altitude_out_of_band: "Altitude out of band",
  loitering: "Loitering",
};

const state = {
  summary: null,
  kpis: null,
  legs: [],
  leg: null,
  alerts: [],
  alertSeverity: "",
  alertsByLeg: new Map(),
  captions: new Map(),
  captionErrors: new Map(),
  captionLoading: new Set(),
  events: [],
  entities: [],
  searchDomain: null,
  search: { leg: "", chip: "", from: 0, to: 0, span: 0 },
  searchTimer: null,
  searchController: null,
  chat: [],
  chatBusy: false,
  pendingSeek: null,
};

const $ = (id) => document.getElementById(id);

/* ---------- Formatting ---------- */

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ESCAPES[character]);
}

function clock(ts) {
  if (!ts) return "--:--:--";
  const ms = Date.parse(ts);
  return Number.isFinite(ms) ? new Date(ms).toISOString().slice(11, 19) : "--:--:--";
}

function clockFromMs(ms) {
  return Number.isFinite(ms) ? new Date(ms).toISOString().slice(11, 19) : "--:--:--";
}

function offsetLabel(value) {
  const seconds = Math.max(0, Number(value) || 0);
  const minutes = Math.floor(seconds / 60);
  const rest = seconds - minutes * 60;
  return `${String(minutes).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
}

function humanize(value) {
  return String(value ?? "").replace(/_/g, " ");
}

function titleCase(value) {
  const text = String(value ?? "");
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

function severityLabel(severity) {
  return severity ? titleCase(severity) : "Unknown";
}

function ruleLabel(rule) {
  if (RULE_LABELS[rule]) return RULE_LABELS[rule];
  return titleCase(humanize(rule)) || "Alert";
}

function entityTitle(entity) {
  return `${titleCase(entity.color || "unknown")} ${entity.type || "object"}`;
}

function plural(count, singular, pluralForm) {
  return Number(count) === 1 ? singular : (pluralForm || `${singular}s`);
}

function colorHex(color) {
  return COLOR_HEX[String(color || "").toLowerCase()] || "transparent";
}

function prefersReducedMotion() {
  return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

/* ---------- HTTP ---------- */

function errorDetail(data, status) {
  const detail = data && data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
  return `Request failed (${status})`;
}

async function apiGet(path, signal) {
  const response = await fetch(path, { headers: { Accept: "application/json" }, signal });
  const body = await response.text();
  let data = null;
  if (body) {
    try {
      data = JSON.parse(body);
    } catch (error) {
      throw new Error(`Bad response from ${path}`);
    }
  }
  if (!response.ok) throw new Error(errorDetail(data, response.status));
  return data;
}

async function apiPost(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.text();
  let data = null;
  if (body) {
    try {
      data = JSON.parse(body);
    } catch (error) {
      throw new Error(`Bad response from ${path}`);
    }
  }
  if (!response.ok) throw new Error(errorDetail(data, response.status));
  return data;
}

/* ---------- Panel states ---------- */

function skeletonRows(count) {
  return Array.from({ length: count }, () => '<div class="skeleton skeleton-row"></div>').join("");
}

function skeletonCards(count) {
  return Array.from({ length: count }, () => '<div class="skeleton skeleton-card"></div>').join("");
}

function showError(container, message, retry, itemTag = "div") {
  container.innerHTML =
    `<${itemTag} class="state state-error" role="alert">` +
    `<span>${esc(message)}</span>` +
    '<button type="button" class="btn btn-ghost">Retry</button>' +
    `</${itemTag}>`;
  const button = container.querySelector("button");
  if (button && retry) button.addEventListener("click", retry);
  container.setAttribute("aria-busy", "false");
}

function showEmpty(container, message, itemTag = "p") {
  container.innerHTML = `<${itemTag} class="state state-empty">${esc(message)}</${itemTag}>`;
  container.setAttribute("aria-busy", "false");
}

function focusPressed(container) {
  const pressed = container.querySelector('[aria-pressed="true"]');
  if (pressed) pressed.focus({ preventScroll: true });
}

/* ---------- Summary and KPIs ---------- */

async function loadSummary() {
  const text = $("summary-text");
  const status = $("summary-status");
  text.textContent = "Loading the patrol summary…";
  status.innerHTML = "";
  try {
    const data = await apiGet(API.summary);
    state.summary = data || {};
    text.textContent = state.summary.overall || "No summary available.";
    updateLegSummary();
  } catch (error) {
    text.textContent = "Summary unavailable.";
    showError(status, error.message, loadSummary);
  }
}

function kpiCards(kpis) {
  const bySeverity = kpis.alerts_by_severity || {};
  const byType = kpis.entities_by_type || {};
  const severityLine = SEVERITIES.map(
    (severity) =>
      `<span class="sev-${severity}"><span class="sev-dot" aria-hidden="true"></span>${esc(bySeverity[severity] ?? 0)} ${esc(severityLabel(severity))}</span>`
  ).join(" · ");

  return (
    '<article class="kpi-card">' +
    '<p class="kpi-label">Alerts</p>' +
    `<p class="kpi-value">${esc(kpis.alert_count ?? 0)}</p>` +
    `<p class="kpi-sub">${severityLine}</p>` +
    "</article>" +
    '<article class="kpi-card">' +
    '<p class="kpi-label">Detections</p>' +
    `<p class="kpi-value">${esc(kpis.detection_count ?? 0)}</p>` +
    `<p class="kpi-sub">across ${esc(kpis.frame_count ?? 0)} frames</p>` +
    "</article>" +
    '<article class="kpi-card">' +
    '<p class="kpi-label">Entities</p>' +
    `<p class="kpi-value">${esc(kpis.entity_count ?? 0)}</p>` +
    `<p class="kpi-sub">${esc(byType.person ?? 0)} person · ${esc(byType.vehicle ?? 0)} vehicle</p>` +
    "</article>" +
    '<article class="kpi-card">' +
    '<p class="kpi-label">Patrol legs</p>' +
    `<p class="kpi-value">${esc(kpis.leg_count ?? 0)}</p>` +
    `<p class="kpi-sub">${esc(kpis.frame_count ?? 0)} frames reviewed</p>` +
    "</article>"
  );
}

async function loadKpis() {
  const grid = $("kpi-grid");
  grid.innerHTML = skeletonCards(4);
  grid.setAttribute("aria-busy", "true");
  try {
    const data = await apiGet(API.kpis);
    state.kpis = data || {};
    grid.innerHTML = kpiCards(state.kpis);
    grid.setAttribute("aria-busy", "false");
  } catch (error) {
    showError(grid, error.message, loadKpis);
  }
  renderAlertFilters();
}

function renderAlertFilters() {
  const box = $("alert-filters");
  const counts = (state.kpis && state.kpis.alerts_by_severity) || {};
  const total = state.kpis ? state.kpis.alert_count : null;
  const items = [["", "All", total]].concat(
    SEVERITIES.map((severity) => [severity, severityLabel(severity), counts[severity]])
  );

  box.innerHTML = items
    .map(
      ([value, name, count]) =>
        `<button type="button" class="chip" data-severity="${esc(value)}" aria-pressed="${value === state.alertSeverity}">` +
        `${esc(name)}${count != null ? ` <span class="chip-count">${esc(count)}</span>` : ""}` +
        "</button>"
    )
    .join("");

  box.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      state.alertSeverity = button.dataset.severity || "";
      renderAlertFilters();
      focusPressed(box);
      loadAlerts();
    });
  });
}

/* ---------- Legs and player ---------- */

function currentLeg() {
  return state.legs.find((leg) => leg.leg === state.leg) || null;
}

function updateLegSummary() {
  const leg = currentLeg();
  const perLeg = (state.summary && state.summary.per_leg) || {};
  $("leg-summary").textContent = leg && perLeg[leg.leg] ? perLeg[leg.leg] : "";
}

function renderLegTabs() {
  const tabs = $("leg-tabs");
  tabs.innerHTML = "";
  state.legs.forEach((leg) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "leg-tab";
    button.setAttribute("aria-pressed", String(leg.leg === state.leg));
    button.title = `${humanize(leg.zone)} · ${leg.clock_start || ""} · ${leg.video_file}`;
    button.innerHTML =
      `<span class="leg-id mono">${esc(leg.leg)}</span>` +
      `<span class="leg-name">${esc(leg.kind)} · ${esc(humanize(leg.zone))}</span>`;
    button.addEventListener("click", () => {
      selectLeg(leg.leg);
      focusPressed(tabs);
    });
    tabs.appendChild(button);
  });
}

function showPlayerStatus(message, retry) {
  const box = $("player-status");
  box.hidden = false;
  box.innerHTML =
    `<p>${esc(message)}</p>` +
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
    loadLegVideo(leg, offset);
    updateTimelineEnd(leg);
    loadTimelineForLeg(legId);
    loadCaptionsForLeg(legId);
  } else if (offset != null) {
    seekPlayer(offset);
  }
  updateLegSummary();
}

function seekTo(legId, offset) {
  if (legId == null || offset == null) return;
  const leg = state.legs.find((item) => item.leg === legId);
  if (!leg) return;

  if (state.leg === legId) seekPlayer(offset);
  else selectLeg(legId, Number(offset));

  const panel = $("video-panel");
  if (panel && panel.scrollIntoView) {
    panel.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "nearest" });
  }
}

function seekPlayer(offset) {
  const player = $("player");
  const target = Math.max(0, Number(offset) || 0);
  if (player.readyState >= 1) {
    const duration = Number(player.duration);
    player.currentTime = Number.isFinite(duration) && duration > 0 ? Math.min(target, duration) : target;
    onTimeUpdate();
  } else {
    state.pendingSeek = target;
  }
}

function onLoadedMetadata() {
  const player = $("player");
  if (state.pendingSeek != null) {
    const target = Number(state.pendingSeek) || 0;
    state.pendingSeek = null;
    const duration = Number(player.duration);
    player.currentTime = Number.isFinite(duration) && duration > 0 ? Math.min(target, duration) : target;
  }
  onTimeUpdate();
}

function onTimeUpdate() {
  const player = $("player");
  const leg = currentLeg();
  if (!leg || !(Number(leg.duration_sec) > 0)) return;

  const seconds = Number.isFinite(player.currentTime) ? player.currentTime : 0;
  const ratio = Math.min(1, Math.max(0, seconds / Number(leg.duration_sec)));
  $("timeline-progress").style.width = `${ratio * 100}%`;
  $("timeline-playhead").style.left = `${ratio * 100}%`;
  $("timeline-now").textContent = offsetLabel(seconds);
  updateCaption(seconds);
}

function updateTimelineEnd(leg) {
  $("timeline-end").textContent = offsetLabel(leg.duration_sec);
  $("timeline-now").textContent = "00:00.0";
  $("timeline-progress").style.width = "0%";
  $("timeline-playhead").style.left = "0%";
}

async function loadLegs() {
  try {
    const data = await apiGet(API.legs);
    state.legs = Array.isArray(data) ? data : [];
    renderSearchLegs();

    if (!state.legs.length) {
      $("leg-tabs").innerHTML = "";
      showPlayerStatus("No patrol legs available.", loadLegs);
      return;
    }

    renderLegTabs();
    const initial = state.legs.find((leg) => leg.leg === state.leg) || state.legs[0];
    selectLeg(initial.leg);
  } catch (error) {
    showPlayerStatus(error.message, loadLegs);
  }
}

/* ---------- Timeline ---------- */

async function loadTimelineForLeg(legId) {
  const cached = state.alertsByLeg.get(legId);
  if (cached) {
    if (state.leg === legId) renderTimeline(cached);
    return;
  }
  try {
    const data = await apiGet(`${API.alerts}?leg=${encodeURIComponent(legId)}`);
    const rows = Array.isArray(data) ? data : [];
    state.alertsByLeg.set(legId, rows);
    if (state.leg === legId) renderTimeline(rows);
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
    marker.title = `${severityLabel(alert.severity)} · ${offsetLabel(alert.video_offset)} · ${alert.message}`;
    marker.setAttribute(
      "aria-label",
      `${severityLabel(alert.severity)} alert at ${offsetLabel(alert.video_offset)}: ${alert.message}`
    );
    marker.addEventListener("click", () => seekTo(alert.leg ?? state.leg, alert.video_offset));
    markers.appendChild(marker);
  });
}

function showTimelineError(message, retry) {
  const note = $("timeline-note");
  note.hidden = false;
  note.innerHTML = `<span>${esc(message)}</span> <button type="button" class="btn-link">Retry</button>`;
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
    if (state.leg === legId) updateCaption($("player").currentTime || 0);
    return;
  }

  state.captionLoading.add(legId);
  state.captionErrors.delete(legId);
  if (state.leg === legId) {
    $("caption-text").textContent = "Captions load with the video.";
    $("caption-clock").textContent = "--:--:--";
    $("caption-zone").textContent = "—";
  }

  try {
    const data = await apiGet(`${API.frames}?leg=${encodeURIComponent(legId)}`);
    const rows = (Array.isArray(data) ? data : [])
      .slice()
      .sort((left, right) => Number(left.video_offset) - Number(right.video_offset));
    state.captions.set(legId, rows);
    if (state.leg === legId) {
      if (rows.length && rows[0].thumb_url) $("player").poster = rows[0].thumb_url;
      updateCaption($("player").currentTime || 0);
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

function updateCaption(seconds) {
  if (state.captionErrors.has(state.leg)) return;

  const rows = state.captions.get(state.leg);
  const text = $("caption-text");
  const time = Math.max(0, Number(seconds) || 0);

  if (rows === undefined) {
    text.textContent = "Captions load with the video.";
    $("caption-clock").textContent = "--:--:--";
    $("caption-zone").textContent = "—";
    return;
  }
  if (!rows.length) {
    text.textContent = "No captions for this leg.";
    $("caption-clock").textContent = "--:--:--";
    $("caption-zone").textContent = "—";
    return;
  }

  let found = null;
  for (const row of rows) {
    if (Number(row.video_offset) <= time + 0.25) found = row;
    else break;
  }

  if (!found) {
    text.textContent = "No caption for this moment.";
    $("caption-clock").textContent = "--:--:--";
    $("caption-zone").textContent = "—";
    return;
  }

  text.textContent = found.caption || "No caption for this frame.";
  $("caption-clock").textContent = clock(found.ts);
  $("caption-zone").textContent = humanize(found.zone) || "unknown zone";
}

function showCaptionError(legId, message, retry) {
  if (state.leg !== legId) return;
  const text = $("caption-text");
  text.innerHTML = `<span>${esc(message)}</span> <button type="button" class="btn-link">Retry</button>`;
  const button = text.querySelector("button");
  if (button) button.addEventListener("click", retry);
  $("caption-clock").textContent = "--:--:--";
  $("caption-zone").textContent = "—";
}

/* ---------- Alert feed ---------- */

async function loadAlerts() {
  const list = $("alert-list");
  list.innerHTML = skeletonRows(3);
  list.setAttribute("aria-busy", "true");
  const severity = state.alertSeverity;

  try {
    const path = severity ? `${API.alerts}?severity=${encodeURIComponent(severity)}` : API.alerts;
    const data = await apiGet(path);
    state.alerts = Array.isArray(data) ? data : [];
    renderAlerts(state.alerts, severity);
  } catch (error) {
    showError(list, error.message, loadAlerts);
  }
}

function renderAlerts(rows, severity) {
  const list = $("alert-list");
  $("alert-count").textContent = `${rows.length} ${plural(rows.length, "alert")}`;

  if (!rows.length) {
    showEmpty(list, severity ? `No ${severity} alerts.` : "No alerts recorded.");
    return;
  }

  list.innerHTML = rows
    .map((alert) => {
      const severityClass = `sev-${esc(alert.severity)}`;
      const label = `${severityLabel(alert.severity)} alert: ${alert.message} at ${humanize(alert.zone)}, ${clock(alert.ts)}. Activate to open the footage.`;
      return (
        `<button type="button" class="alert-row ${severityClass}" data-alert-id="${esc(alert.id)}" aria-label="${esc(label)}">` +
        `<img class="alert-thumb" src="${esc(alert.evidence_url)}" alt="" loading="lazy">` +
        '<span class="alert-body">' +
        `<span class="alert-top"><span class="badge ${severityClass}">${esc(severityLabel(alert.severity))}</span>` +
        `<span class="alert-rule">${esc(ruleLabel(alert.rule))}</span></span>` +
        `<span class="alert-meta">${esc(humanize(alert.zone) || "unknown zone")} · <span class="mono">${esc(clock(alert.ts))}</span></span>` +
        `<span class="alert-message">${esc(alert.message)}</span>` +
        `<span class="alert-action"><span class="muted">Action:</span> ${esc(alert.action || "No recommended action recorded.")}</span>` +
        "</span></button>"
      );
    })
    .join("");

  list.setAttribute("aria-busy", "false");
  list.querySelectorAll(".alert-row").forEach((button) => {
    const alert = rows.find((item) => String(item.id) === button.dataset.alertId);
    button.addEventListener("click", () => {
      if (alert && alert.leg != null && alert.video_offset != null) {
        seekTo(alert.leg, alert.video_offset);
      }
    });
  });
}

/* ---------- Event log ---------- */

async function loadEvents() {
  const list = $("event-list");
  list.innerHTML = skeletonRows(3);
  list.setAttribute("aria-busy", "true");

  try {
    const data = await apiGet(API.events);
    const rows = Array.isArray(data) ? data : [];
    $("event-count").textContent = `${rows.length} ${plural(rows.length, "event")}`;

    if (!rows.length) {
      showEmpty(list, "No events recorded.", "li");
      return;
    }

    list.innerHTML = rows
      .map(
        (event) =>
          '<li class="event-row">' +
          `<div class="event-meta"><time class="mono" datetime="${esc(event.ts)}">${esc(clock(event.ts))}</time>` +
          `<span class="leg-tag">${esc(event.leg ?? "?")}</span>` +
          `<span>${esc(humanize(event.zone) || "unknown zone")}</span></div>` +
          `<p class="event-text">${esc(event.text)}</p></li>`
      )
      .join("");
    list.setAttribute("aria-busy", "false");
  } catch (error) {
    showError(list, error.message, loadEvents, "li");
  }
}

/* ---------- Frame search ---------- */

async function initSearch() {
  const results = $("search-results");
  results.innerHTML = skeletonCards(4);
  results.setAttribute("aria-busy", "true");
  $("search-count").textContent = "—";

  try {
    const data = await apiGet(API.frames);
    const rows = Array.isArray(data) ? data : [];
    const times = rows.map((row) => Date.parse(row.ts)).filter((value) => Number.isFinite(value));

    if (!rows.length || !times.length) {
      showEmpty(results, "No frames match these filters.");
      $("search-count").textContent = "0 frames";
      return;
    }

    const minMs = Math.min(...times);
    const maxMs = Math.max(...times);
    state.searchDomain = { minMs, maxMs };
    configureRange(minMs, maxMs);
    renderSearchLegs();
    renderSearchChips();
    renderSearchResults(rows);
  } catch (error) {
    showError(results, error.message, initSearch);
    $("search-count").textContent = "—";
  }
}

function configureRange(minMs, maxMs) {
  const span = Math.max(0, (maxMs - minMs) / 1000);
  const from = $("search-from");
  const to = $("search-to");

  [from, to].forEach((input) => {
    input.min = "0";
    input.max = String(span || 1);
    input.step = "0.5";
    input.disabled = span === 0;
  });
  from.value = "0";
  to.value = String(span);

  state.search.from = 0;
  state.search.to = span;
  state.search.span = span;
  updateRangeLabels();
}

function updateRangeLabels() {
  const domain = state.searchDomain;
  if (!domain) return;
  const from = Number($("search-from").value);
  const to = Number($("search-to").value);
  $("search-from-label").textContent = clockFromMs(domain.minMs + from * 1000);
  $("search-to-label").textContent = clockFromMs(domain.minMs + to * 1000);
}

function clampRange(changed) {
  const from = $("search-from");
  const to = $("search-to");
  let fromValue = Number(from.value);
  let toValue = Number(to.value);

  if (fromValue > toValue) {
    if (changed === "from") toValue = fromValue;
    else fromValue = toValue;
    from.value = String(fromValue);
    to.value = String(toValue);
  }

  state.search.from = fromValue;
  state.search.to = toValue;
  updateRangeLabels();
}

function buildSearchPath() {
  const params = new URLSearchParams();
  const domain = state.searchDomain;

  if (state.search.leg) params.set("leg", state.search.leg);
  if (domain) {
    const from = Number($("search-from").value);
    const to = Number($("search-to").value);
    const max = Number($("search-to").max);
    if (from > 0) params.set("from", new Date(domain.minMs + from * 1000).toISOString());
    if (to < max) params.set("to", new Date(domain.minMs + to * 1000).toISOString());
  }
  if (state.search.chip) params.set("objects", state.search.chip);

  const text = $("search-q").value.trim();
  if (text) params.set("q", text);

  const query = params.toString();
  return query ? `${API.frames}?${query}` : API.frames;
}

function scheduleSearch(delay) {
  if (state.searchTimer) clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => {
    state.searchTimer = null;
    runSearch();
  }, delay);
}

async function runSearch() {
  if (state.searchController) state.searchController.abort();
  const controller = new AbortController();
  state.searchController = controller;

  const results = $("search-results");
  results.innerHTML = skeletonCards(4);
  results.setAttribute("aria-busy", "true");

  try {
    const data = await apiGet(buildSearchPath(), controller.signal);
    if (controller.signal.aborted) return;
    renderSearchResults(Array.isArray(data) ? data : []);
  } catch (error) {
    if (error.name === "AbortError") return;
    showError(results, error.message, runSearch);
  } finally {
    if (state.searchController === controller) {
      state.searchController = null;
      results.setAttribute("aria-busy", "false");
    }
  }
}

function renderSearchResults(rows) {
  const results = $("search-results");
  $("search-count").textContent = `${rows.length} ${plural(rows.length, "frame")}`;

  if (!rows.length) {
    showEmpty(results, "No frames match these filters.");
    return;
  }

  results.innerHTML = rows
    .map(
      (row) =>
        `<button type="button" class="frame-card" data-leg="${esc(row.leg)}" data-offset="${esc(row.video_offset)}" ` +
        `aria-label="Frame at ${esc(clock(row.ts))} on leg ${esc(row.leg)}. ${esc(row.caption || "No caption.")}">` +
        `<img src="${esc(row.thumb_url)}" alt="" loading="lazy">` +
        `<span class="frame-top"><span class="mono">${esc(clock(row.ts))}</span>` +
        `<span class="leg-tag">${esc(row.leg)}</span></span>` +
        `<span class="frame-zone">${esc(humanize(row.zone) || "unknown zone")}</span>` +
        `<span class="frame-caption">${esc(row.caption || "No caption for this frame.")}</span></button>`
    )
    .join("");

  results.setAttribute("aria-busy", "false");
  results.querySelectorAll(".frame-card").forEach((card) => {
    card.addEventListener("click", () => seekTo(card.dataset.leg, Number(card.dataset.offset)));
  });
}

function renderSearchLegs() {
  const box = $("search-legs");
  const items = [["", "All", "All patrol legs"]].concat(
    state.legs.map((leg) => [leg.leg, leg.leg, humanize(leg.zone)])
  );

  box.innerHTML = items
    .map(
      ([value, label, title]) =>
        `<button type="button" class="chip" data-leg="${esc(value)}" title="${esc(title)}" ` +
        `aria-pressed="${value === state.search.leg}">${esc(label)}</button>`
    )
    .join("");

  box.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      state.search.leg = button.dataset.leg || "";
      renderSearchLegs();
      focusPressed(box);
      scheduleSearch(0);
    });
  });
}

function renderSearchChips() {
  const box = $("search-chips");
  box.innerHTML = SEARCH_CHIPS.map(
    ([value, label]) =>
      `<button type="button" class="chip" data-chip="${esc(value)}" aria-pressed="${value === state.search.chip}">${esc(label)}</button>`
  ).join("");

  box.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      const value = button.dataset.chip || "";
      state.search.chip = value === state.search.chip ? "" : value;
      renderSearchChips();
      focusPressed(box);
      scheduleSearch(0);
    });
  });
}

function clearSearch() {
  state.search.leg = "";
  state.search.chip = "";
  $("search-q").value = "";
  if (state.searchDomain) {
    $("search-from").value = "0";
    $("search-to").value = String(state.search.span || 0);
    updateRangeLabels();
  }
  renderSearchLegs();
  renderSearchChips();
  scheduleSearch(0);
}

/* ---------- Entities ---------- */

async function loadEntities() {
  const grid = $("entity-grid");
  grid.innerHTML = skeletonCards(3);
  grid.setAttribute("aria-busy", "true");

  try {
    const data = await apiGet(API.entities);
    const rows = Array.isArray(data) ? data : [];
    $("entity-count").textContent = `${rows.length} ${plural(rows.length, "entity", "entities")}`;

    if (!rows.length) {
      showEmpty(grid, "No entities tracked.");
      return;
    }

    grid.innerHTML = rows
      .map(
        (entity) =>
          '<article class="entity-card">' +
          `<img src="${esc(entity.thumb_url)}" alt="" loading="lazy">` +
          '<div class="entity-body">' +
          '<div class="entity-top"><span class="badge badge-' + esc(entity.type) + '">' + esc(titleCase(entity.type)) + "</span>" +
          `<span class="entity-color"><span class="color-dot" style="--dot:${colorHex(entity.color)}"></span>${esc(entity.color || "unknown")}</span></div>` +
          `<h3 class="entity-title">${esc(entityTitle(entity))}</h3>` +
          '<dl class="entity-meta">' +
          `<div><dt>First seen</dt><dd><time class="mono" datetime="${esc(entity.first_seen)}">${esc(clock(entity.first_seen))}</time></dd></div>` +
          `<div><dt>Last seen</dt><dd><time class="mono" datetime="${esc(entity.last_seen)}">${esc(clock(entity.last_seen))}</time></dd></div>` +
          `<div><dt>Visits</dt><dd class="mono">${esc(entity.visits)}</dd></div>` +
          `<div><dt>Zone</dt><dd>${esc(humanize(entity.zone) || "unknown")}</dd></div>` +
          "</dl></div></article>"
      )
      .join("");
    grid.setAttribute("aria-busy", "false");
  } catch (error) {
    showError(grid, error.message, loadEntities);
  }
}

/* ---------- Chat ---------- */

function renderChatSuggestions() {
  const box = $("chat-suggestions");
  box.innerHTML = SUGGESTIONS.map(
    (question) => `<button type="button" class="chip">${esc(question)}</button>`
  ).join("");
  box.querySelectorAll("button").forEach((button, index) => {
    button.addEventListener("click", () => sendQuestion(SUGGESTIONS[index]));
  });
}

function renderChat() {
  const log = $("chat-log");
  if (!state.chat.length) {
    log.innerHTML = '<p class="chat-empty">Ask a question to start.</p>';
    return;
  }

  log.innerHTML = state.chat
    .map((message, index) => {
      const retry = message.error
        ? `<button type="button" class="btn btn-ghost msg-retry" data-retry="${index}">Retry</button>`
        : "";
      const trace = message.trace ? `<span class="msg-trace mono">${esc(message.trace)}</span>` : "";
      return `<div class="msg msg-${esc(message.role)}${message.error ? " msg-error" : ""}">${esc(message.text)}${trace}${retry}</div>`;
    })
    .join("");

  log.querySelectorAll(".msg-retry").forEach((button) => {
    button.addEventListener("click", () => {
      const message = state.chat[Number(button.dataset.retry)];
      if (message && message.question) sendQuestion(message.question);
    });
  });
  log.scrollTop = log.scrollHeight;
}

async function sendQuestion(question) {
  const text = String(question || "").trim();
  if (!text || state.chatBusy) return;

  state.chatBusy = true;
  $("chat-send").disabled = true;
  $("chat-input").value = "";
  state.chat.push({ role: "user", text });
  renderChat();
  $("chat-status").textContent = "Thinking…";

  try {
    const data = await apiPost(API.qa, { question: text });
    state.chat.push({
      role: "assistant",
      text: (data && data.answer) || "No answer returned.",
      trace: data && Array.isArray(data.tool_trace) ? data.tool_trace.join(" · ") : "",
    });
  } catch (error) {
    state.chat.push({ role: "assistant", text: error.message, error: true, question: text });
  } finally {
    state.chatBusy = false;
    $("chat-send").disabled = false;
    $("chat-status").textContent = "";
    renderChat();
  }
}

/* ---------- Init ---------- */

function init() {
  const player = $("player");
  player.addEventListener("timeupdate", onTimeUpdate);
  player.addEventListener("loadedmetadata", onLoadedMetadata);
  player.addEventListener("error", () => {
    const leg = currentLeg();
    if (leg) showPlayerStatus(`Video unavailable — ${leg.video_file}`, () => loadLegVideo(leg));
  });

  $("timeline").addEventListener("click", (event) => {
    if (event.target.closest(".marker")) return;
    const leg = currentLeg();
    if (!leg || !(Number(leg.duration_sec) > 0)) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    seekPlayer(ratio * Number(leg.duration_sec));
  });

  $("search-form").addEventListener("submit", (event) => event.preventDefault());
  $("search-from").addEventListener("input", () => {
    clampRange("from");
    scheduleSearch(150);
  });
  $("search-to").addEventListener("input", () => {
    clampRange("to");
    scheduleSearch(150);
  });
  $("search-q").addEventListener("input", () => scheduleSearch(300));
  $("search-clear").addEventListener("click", clearSearch);

  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    sendQuestion($("chat-input").value);
  });

  renderAlertFilters();
  renderSearchLegs();
  renderSearchChips();
  renderChatSuggestions();
  renderChat();

  loadSummary();
  loadKpis();
  loadLegs();
  loadAlerts();
  loadEvents();
  loadEntities();
  initSearch();
}

init();
