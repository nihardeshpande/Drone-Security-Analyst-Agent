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
    entities: "/api/entities",
    telemetry: "/api/telemetry",
    scenarios: "/api/scenarios",
    experiments: "/api/experiments",
    reports: "/api/reports",
    reportsMarkdown: "/api/reports/markdown",
    qa: "/api/qa",
    assistant: "/api/assistant",
  });

  const SEVERITIES = ["critical", "high", "medium", "low"];

  const SUGGESTIONS = [
    "What objects were in the video?",
    "Show all truck events",
    "What should we do for an after-hours person?",
    "How many critical alerts were at the main gate?",
    "What is the loitering procedure?",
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

  window.DSA = {
    API,
    SEVERITIES,
    SUGGESTIONS,
    SEARCH_CHIPS,
    COLOR_HEX,
    RULE_LABELS,
    esc,
    clock,
    clockFromMs,
    offsetLabel,
    shortOffset,
    humanize,
    titleCase,
    severityLabel,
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
    focusPressed,
    readParams,
    updateParams,
    resolveLeg,
    videoLink,
    captionAt,
  };
})();
