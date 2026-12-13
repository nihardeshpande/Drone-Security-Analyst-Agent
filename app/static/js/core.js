"use strict";

/* Shared dashboard helpers: API client, formatting, escapes, states and URL
   state. Page scripts only own their page state. No framework, no build step. */

(function () {
  const API = Object.freeze({
    summary: "/api/summary",
    summaryZones: "/api/summary/zones",
    kpis: "/api/kpis",
    legs: "/api/legs",
    alerts: "/api/alerts",
    events: "/api/events",
    frames: "/api/frames/search",
    framesAt: "/api/frames/at",
    detections: "/api/detections",
    entities: "/api/entities",
    telemetry: "/api/telemetry",
    scenarios: "/api/scenarios",
    reports: "/api/reports",
    reportsMarkdown: "/api/reports/markdown",
    qa: "/api/qa",
    assistant: "/api/assistant",
  });

  const SEVERITIES = ["critical", "high", "medium", "low"];

  const SUGGESTIONS = [
    "What objects were in the video?",
    "What should we do for an after-hours person?",
    "How many critical alerts were at the main gate?",
    "Generate a report for the main gate",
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

  function shortOffset(value) {
    const seconds = Math.max(0, Number(value) || 0);
    const minutes = Math.floor(seconds / 60);
    return `${String(minutes).padStart(2, "0")}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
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

  function showEmptyAction(container, message, href, label, itemTag = "p") {
    container.innerHTML =
      `<${itemTag} class="state state-empty"><span>${esc(message)}</span>` +
      `<a class="btn btn-ghost" href="${esc(href)}">${esc(label)}</a></${itemTag}>`;
    container.setAttribute("aria-busy", "false");
  }

  function focusPressed(container) {
    const pressed = container.querySelector('[aria-pressed="true"]');
    if (pressed) pressed.focus({ preventScroll: true });
  }

  function readParams() {
    return new URLSearchParams(window.location.search);
  }

  function updateParams(values) {
    try {
      const params = new URLSearchParams(window.location.search);
      Object.entries(values).forEach(([key, value]) => {
        if (value === "" || value == null) params.delete(key);
        else params.set(key, String(value));
      });
      const query = params.toString();
      history.replaceState(
        null,
        "",
        window.location.pathname + (query ? `?${query}` : "") + window.location.hash
      );
    } catch (error) {
      /* file:// and restricted histories keep working without the URL update. */
    }
  }

  function resolveLeg(value, legs) {
    const ids = (legs || []).map((leg) => leg.leg);
    if (!ids.length) return null;
    const raw = String(value || "").trim().toLowerCase();
    if (!raw) return ids[0];

    let letter = "";
    if (/^[abc]$/.test(raw)) letter = raw;
    else if (/^leg[abc]$/.test(raw)) letter = raw.slice(3);
    else if (/^leg[123]$/.test(raw)) letter = "abc"[Number(raw.slice(3)) - 1];

    if (letter) {
      const match = ids.find((id) => String(id).toLowerCase() === letter);
      if (match) return match;
    }
    return ids[0];
  }

  function videoLink(leg, offset) {
    if (leg == null || offset == null) return null;
    const seconds = Math.max(0, Number(offset) || 0);
    return `/video?leg=${encodeURIComponent(leg)}&t=${seconds.toFixed(1)}`;
  }

  function captionAt(rows, t) {
    let found = null;
    const time = Number(t);
    for (const row of rows || []) {
      if (Number(row.video_offset) <= time + 1e-6) found = row;
      else break;
    }
    return found;
  }

  /* ---------- Shared shell components ---------- */

  const SEVERITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3, normal: 4, clear: 5 };

  function severityRank(severity) {
    return SEVERITY_ORDER[String(severity || "normal")] ?? 9;
  }

  function severityBadge(severity, label) {
    const usable = String(severity || "normal");
    return (
      `<span class="severity-pill sev-${esc(usable)}">` +
      '<span class="sev-dot" aria-hidden="true"></span>' +
      `${esc(label || severityLabel(usable))}</span>`
    );
  }

  function clockAt(clockStart, offset) {
    const parts = String(clockStart || "").split(":").map((part) => Number(part));
    if (parts.length < 2 || parts.some((part) => !Number.isFinite(part))) return "--:--:--";
    const base = parts[0] * 3600 + parts[1] * 60 + (parts[2] || 0);
    const total = Math.max(0, base + Math.max(0, Number(offset) || 0));
    return (
      `${String(Math.floor(total / 3600) % 24).padStart(2, "0")}:` +
      `${String(Math.floor((total % 3600) / 60)).padStart(2, "0")}:` +
      `${String(Math.floor(total % 60)).padStart(2, "0")}`
    );
  }

  function filterChip(label, pressed, count) {
    const countHtml =
      count == null ? "" : `<span class="chip-count">${esc(count)}</span>`;
    return (
      `<button type="button" class="chip" aria-pressed="${pressed ? "true" : "false"}">` +
      `${esc(label)}${countHtml}</button>`
    );
  }

  /* Shared evidence card: thumbnail, severity, rule, zone, first→last seen,
     recommended action and an Open-in-video link. Selection is optional. */
  function evidenceCard(alert, options = {}) {
    const severity = String(alert.severity || "low");
    const severityClass = `sev-${esc(severity)}`;
    const href = options.simulated ? null : videoLink(alert.leg, alert.video_offset);
    const checkbox = options.selectable
      ? `<label class="card-select"><input type="checkbox" value="${esc(alert.id)}"` +
        `${options.checked ? " checked" : ""} aria-label="Select alert ${esc(alert.id)}"></label>`
      : "";
    const thumb = options.simulated
      ? '<span class="sim-thumb" aria-hidden="true">SIM</span>'
      : '<span class="media-frame" data-frame-id="' +
        `${esc(alert.evidence_frame_id ?? "")}">` +
        `<img class="evidence-thumb" src="${esc(alert.evidence_url || "")}" alt="" loading="lazy">` +
        '<span class="bbox-layer"></span></span>';
    const sourceAttrs = options.sourceId
      ? ` data-source-id="${esc(options.sourceId)}"`
      : "";
    const kindLabel = options.kindLabel
      ? `<span class="evidence-kind">${esc(options.kindLabel)}</span>`
      : "";
    const first = alert.first_ts || alert.ts;
    const last = alert.last_ts || alert.ts;
    const range =
      first && last && String(first) !== String(last)
        ? `${clock(first)} → ${clock(last)}`
        : clock(alert.ts);
    const episode =
      alert.duration_sec != null || alert.frame_count != null
        ? ` · ${Number(alert.duration_sec || 0).toFixed(1)} s · ` +
          `${Number(alert.frame_count || 0)} ${plural(Number(alert.frame_count || 0), "frame")}`
        : "";
    const label =
      `${severityLabel(severity)} alert: ${alert.message} at ` +
      `${humanize(alert.zone) || "unknown zone"}, ${clock(alert.ts)}.` +
      (href ? " Open the footage." : "");
    const open = href
      ? `<a class="btn evidence-open" href="${esc(href)}" aria-label="${esc(label)}">Open in video</a>`
      : "";
    return (
      `<article class="evidence-card ${severityClass}" data-alert-id="${esc(alert.id)}"${sourceAttrs}>` +
      kindLabel +
      checkbox +
      thumb +
      '<div class="evidence-body">' +
      `<div class="evidence-top">${severityBadge(severity)}` +
      (options.simulated ? '<span class="badge badge-simulated">Simulated</span>' : "") +
      `<span class="card-rule">${esc(ruleLabel(alert.rule))}</span></div>` +
      `<p class="evidence-message">${esc(alert.message)}</p>` +
      `<div class="evidence-meta"><span>${esc(humanize(alert.zone) || "unknown zone")}</span>` +
      `<span class="mono">${esc(range)}${esc(episode)}</span></div>` +
      `<p class="evidence-action"><strong>Recommended:</strong> ` +
      `${esc(alert.action || "No recommended action recorded.")}</p>` +
      open +
      "</div></article>"
    );
  }

  function toast(message, severity) {
    const region = document.getElementById("toast-region");
    if (!region) return;
    const tone = String(severity || "low");
    const item = document.createElement("article");
    item.className = `toast sev-${tone}`;
    const top = document.createElement("div");
    top.className = "toast-top";
    const dot = document.createElement("span");
    dot.className = `sev-dot sev-${tone}`;
    const text = document.createElement("span");
    text.className = "toast-rule";
    text.textContent = message;
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "toast-dismiss";
    dismiss.setAttribute("aria-label", "Dismiss notification");
    dismiss.textContent = "×";
    dismiss.addEventListener("click", () => item.remove());
    top.append(dot, text, dismiss);
    item.append(top);
    region.append(item);
    while (region.children.length > 3) region.firstElementChild.remove();
    setTimeout(() => item.remove(), 3600);
  }

  function navigate(path, values) {
    const params = new URLSearchParams();
    Object.entries(values || {}).forEach(([key, value]) => {
      if (value === "" || value == null) return;
      params.set(key, String(value));
    });
    const query = params.toString();
    window.location.assign(path + (query ? `?${query}` : ""));
  }

  function sourceMode(params) {
    return (params || readParams()).get("source") === "simulated"
      ? "simulated"
      : "real";
  }

  /* ---------- Evidence bounding boxes ---------- */

  const BOX_CACHE = new Map();

  function detectionColor(detection) {
    const label = String(detection.label || "").toLowerCase();
    if (["truck", "pickup", "lorry", "trailer"].some((word) => label.includes(word))) {
      return "#facc15";
    }
    if (
      detection.kind === "person" ||
      ["person", "worker", "guard", "pedestrian"].some((word) => label.includes(word))
    ) {
      return "#f43f5e";
    }
    if (detection.kind === "vehicle") return "#fb923c";
    return "#34d399";
  }

  function detectionBox(detection) {
    const values = Array.isArray(detection.bbox) ? detection.bbox.map(Number) : null;
    if (!values || values.length !== 4 || values.some((value) => !Number.isFinite(value))) {
      return "";
    }
    let [x, y, w, h] = values;
    if ((x + w > 1.02 || y + h > 1.02) && w > x && h > y) {
      w -= x;
      h -= y;
    }
    x = Math.max(0, Math.min(1, x));
    y = Math.max(0, Math.min(1, y));
    w = Math.max(0, Math.min(1 - x, w));
    h = Math.max(0, Math.min(1 - y, h));
    if (w < 0.01 || h < 0.01) return "";
    const name = [detection.color, detection.label || detection.kind]
      .filter(Boolean)
      .join(" ");
    const confidence =
      detection.conf == null ? "" : ` (${Math.round(Number(detection.conf) * 100)}%)`;
    return (
      `<span class="bbox" style="left:${(x * 100).toFixed(2)}%;top:${(y * 100).toFixed(2)}%;` +
      `width:${(w * 100).toFixed(2)}%;height:${(h * 100).toFixed(2)}%;` +
      `--box-color:${detectionColor(detection)}" title="${esc(name + confidence)}"></span>`
    );
  }

  /* Fetch boxes once per frame, then paint every [data-frame-id] image in root. */
  function loadBoxes(root) {
    const scope = root || document;
    const nodes = Array.from(scope.querySelectorAll("[data-frame-id]"));
    if (!nodes.length) return Promise.resolve();
    const byNode = nodes
      .map((node) => ({ node, frameId: Number(node.dataset.frameId) }))
      .filter((entry) => Number.isInteger(entry.frameId) && entry.frameId > 0);
    if (!byNode.length) return Promise.resolve();

    const missing = Array.from(
      new Set(
        byNode
          .map((entry) => entry.frameId)
          .filter((frameId) => !BOX_CACHE.has(String(frameId)))
      )
    );

    function paint() {
      byNode.forEach(({ node, frameId }) => {
        const layer = node.querySelector(".bbox-layer");
        if (!layer) return;
        const detections = BOX_CACHE.get(String(frameId)) || [];
        layer.innerHTML = detections.map(detectionBox).join("");
      });
    }

    if (!missing.length) {
      paint();
      return Promise.resolve();
    }
    return apiGet(`${API.detections}?frame_ids=${missing.join(",")}`)
      .then((data) => {
        missing.forEach((frameId) => {
          BOX_CACHE.set(String(frameId), (data && data[String(frameId)]) || []);
        });
        paint();
      })
      .catch(() => {
        /* Boxes are an enhancement; the image still renders without them. */
      });
  }

  window.DSA = {
    API,
    SEVERITIES,
    SEVERITY_ORDER,
    SUGGESTIONS,
    SEARCH_CHIPS,
    COLOR_HEX,
    RULE_LABELS,
    esc,
    clock,
    clockFromMs,
    clockAt,
    offsetLabel,
    shortOffset,
    humanize,
    titleCase,
    severityLabel,
    severityRank,
    severityBadge,
    ruleLabel,
    entityTitle,
    plural,
    colorHex,
    prefersReducedMotion,
    apiGet,
    apiPost,
    skeletonRows,
    skeletonCards,
    showError,
    showEmpty,
    showEmptyAction,
    focusPressed,
    readParams,
    updateParams,
    resolveLeg,
    videoLink,
    captionAt,
    filterChip,
    evidenceCard,
    toast,
    navigate,
    sourceMode,
    detectionColor,
    detectionBox,
    loadBoxes,
  };
})();
