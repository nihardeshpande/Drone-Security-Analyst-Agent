"use strict";

/* Overview: one-sentence site summary, KPI cards, one card per patrol area
   with expandable alerts, latest alerts and a mini assistant. URL state:
   ?source=real|simulated, ?zone=, ?leg=. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("zone-grid")) return;

  const params = DSA.readParams();
  const state = {
    payload: null,
    kpis: null,
    alerts: [],
    scenarios: null,
    source: DSA.sourceMode(params),
    zone: params.get("zone") || "",
  };

  function severityCountsRow(counts) {
    return (
      '<p class="zone-counts">' +
      DSA.SEVERITIES.map((severity) => {
        const count = Number((counts || {})[severity] || 0);
        return (
          `<span class="zone-count sev-${severity}">` +
          '<span class="sev-dot" aria-hidden="true"></span>' +
          `${DSA.esc(count)} ${DSA.esc(DSA.severityLabel(severity))}</span>`
        );
      }).join("") +
      "</p>"
    );
  }

  function entityChips(entities) {
    if (!entities.length) return "";
    return (
      '<div class="chip-row zone-entities">' +
      entities.map((entity) => {
        const visits = Number(entity.visits || 0);
        return (
          '<span class="object-chip">' +
          `${DSA.esc(DSA.entityTitle(entity))} · ` +
          `${DSA.esc(visits)} ${DSA.esc(DSA.plural(visits, "visit"))}</span>`
        );
      }).join("") +
      "</div>"
    );
  }

  function alertRow(alert, simulated) {
    const severity = String(alert.severity || "low");
    const severityClass = `sev-${DSA.esc(severity)}`;
    const href = simulated ? null : DSA.videoLink(alert.leg, alert.video_offset);
    const label =
      `${DSA.severityLabel(severity)} alert, ${DSA.ruleLabel(alert.rule)} at ` +
      `${DSA.humanize(alert.zone) || "unknown zone"}, ${DSA.clock(alert.ts)}: ${alert.message}` +
      (href ? " Open the footage." : "");
    const open = href
      ? `<a class="alert-row is-compact ${severityClass}" href="${DSA.esc(href)}" aria-label="${DSA.esc(label)}">`
      : `<article class="alert-row is-compact ${severityClass}">`;
    const close = href ? "</a>" : "</article>";
    return (
      open +
      '<span class="alert-body">' +
      `<span class="alert-top">${DSA.severityBadge(severity)}` +
      (simulated ? '<span class="badge badge-simulated">Simulated</span>' : "") +
      `<span class="alert-rule">${DSA.esc(DSA.ruleLabel(alert.rule))}</span></span>` +
      `<span class="alert-meta"><span class="mono">${DSA.esc(DSA.clock(alert.ts))}</span> · ` +
      `${DSA.esc(DSA.humanize(alert.zone) || "unknown zone")}</span>` +
      `<span class="alert-message">${DSA.esc(alert.message)}</span>` +
      `<span class="alert-action"><span class="muted">Recommended:</span> ` +
      `${DSA.esc(alert.action || "No recommended action recorded.")}</span>` +
      "</span>" +
      close
    );
  }

  function zoneCard(card) {
    const status = card.status || "clear";
    const window = card.window
      ? `<span class="zone-window">${DSA.esc(card.window.start)} – ${DSA.esc(card.window.end)}</span>`
      : "";
    const alerts = Array.isArray(card.alerts) ? card.alerts : [];
    const list = alerts.length
      ? `<details class="zone-alerts-wrap"${state.zone === card.zone ? " open" : ""}>` +
        `<summary>${alerts.length} ${DSA.esc(DSA.plural(alerts.length, "alert"))}</summary>` +
        `<div class="zone-alerts">${alerts.map((alert) => alertRow(alert, false)).join("")}</div>` +
        "</details>"
      : "";
    return (
      `<article class="zone-card${card.unassigned ? " is-unassigned" : ""}` +
      `${state.zone === card.zone ? " is-focused" : ""}" data-zone="${DSA.esc(card.zone)}">` +
      '<div class="zone-head">' +
      `<h3 class="zone-name">${DSA.esc(card.label)}</h3>` +
      window +
      DSA.severityBadge(status) +
      "</div>" +
      `<p class="zone-summary">${DSA.esc(card.summary)}</p>` +
      severityCountsRow(card.counts || {}) +
      entityChips(Array.isArray(card.entities) ? card.entities : []) +
      list +
      "</article>"
    );
  }

  function simulatedGroups(rows) {
    const order = ((state.payload && state.payload.zones) || []).map((card) => card.zone);
    const groups = new Map();
    rows.forEach((row) => {
      const zone = row.zone || "unassigned";
      if (!groups.has(zone)) groups.set(zone, []);
      groups.get(zone).push(row);
    });
    const known = order.filter((zone) => groups.has(zone));
    const extra = Array.from(groups.keys())
      .filter((zone) => !order.includes(zone))
      .sort();
    return known.concat(extra).map((zone) => ({ zone, rows: groups.get(zone) }));
  }

  function zoneLabel(zone) {
    const cards = (state.payload && state.payload.zones) || [];
    const match = cards.find((card) => card.zone === zone);
    return match ? match.label : DSA.titleCase(DSA.humanize(zone));
  }

  function simulatedCard(zone, rows) {
    const counts = { critical: 0, high: 0, medium: 0, low: 0 };
    rows.forEach((row) => {
      if (counts[row.severity] != null) counts[row.severity] += 1;
    });
    const status = DSA.SEVERITIES.find((severity) => counts[severity]) || "clear";
    const total = rows.length;
    const summary =
      `${total} simulated ${DSA.plural(total, "alert")} ` +
      `(${counts.critical} critical, ${counts.high} high, ` +
      `${counts.medium} medium, ${counts.low} low).`;
    return (
      '<article class="zone-card is-simulated">' +
      '<div class="zone-head">' +
      `<h3 class="zone-name">${DSA.esc(zoneLabel(zone))}</h3>` +
      '<span class="badge badge-simulated">SIM</span>' +
      DSA.severityBadge(status) +
      "</div>" +
      `<p class="zone-summary">${DSA.esc(summary)}</p>` +
      severityCountsRow(counts) +
      `<div class="zone-alerts">${rows.map((row) => alertRow(row, true)).join("")}</div>` +
      "</article>"
    );
  }

  function renderZones() {
    const payload = state.payload || {};
    const cards = Array.isArray(payload.zones) ? payload.zones : [];
    const grid = $("zone-grid");
    $("summary-text").textContent = payload.summary || "No summary available.";
    $("summary-status").textContent = "";
    grid.innerHTML = cards.map(zoneCard).join("");
    grid.setAttribute("aria-busy", "false");
    const total = cards.reduce((sum, card) => sum + Number(card.alert_count || 0), 0);
    const areas = cards.filter((card) => !card.unassigned).length;
    $("zone-count").textContent =
      `${total} ${DSA.plural(total, "alert")} · ${areas} ` +
      `${DSA.plural(areas, "patrol area")}`;
    $("zone-status").textContent = "";
    if (!cards.length) {
      DSA.showEmptyAction(
        $("zone-status"),
        "No alerts recorded.",
        "/alerts",
        "Open the alert feed"
      );
    }
    if (state.zone) {
      const focused = grid.querySelector(`[data-zone="${state.zone}"]`);
      if (focused && focused.scrollIntoView) {
        focused.scrollIntoView({
          behavior: DSA.prefersReducedMotion() ? "auto" : "smooth",
          block: "nearest",
        });
      }
    }
  }

  function renderMode() {
    const simulated = state.source === "simulated";
    $("patrol-panel").hidden = simulated;
    $("simulated-section").hidden = !simulated;
    if (simulated) loadScenarios();
  }

  async function loadZones() {
    const grid = $("zone-grid");
    grid.innerHTML = DSA.skeletonCards(3);
    grid.setAttribute("aria-busy", "true");
    try {
      state.payload = await DSA.apiGet(DSA.API.summaryZones);
      renderZones();
      if (state.source === "simulated" && Array.isArray(state.scenarios)) {
        renderScenarios();
      }
    } catch (error) {
      $("summary-text").textContent = "Summary unavailable.";
      grid.innerHTML = "";
      grid.setAttribute("aria-busy", "false");
      DSA.showError($("summary-status"), "Summary unavailable.", loadZones);
      DSA.showError($("zone-status"), "Patrol areas unavailable.", loadZones);
    }
  }

  function renderScenarios() {
    const rows = state.scenarios || [];
    const grid = $("simulated-zone-grid");
    grid.setAttribute("aria-busy", "false");
    if (!rows.length) {
      DSA.showEmpty(grid, "No simulated scenarios available.");
      return;
    }
    grid.innerHTML = simulatedGroups(rows)
      .map((group) => simulatedCard(group.zone, group.rows))
      .join("");
  }

  async function loadScenarios() {
    const grid = $("simulated-zone-grid");
    if (Array.isArray(state.scenarios)) {
      renderScenarios();
      return;
    }
    grid.innerHTML = DSA.skeletonCards(3);
    grid.setAttribute("aria-busy", "true");
    try {
      const data = await DSA.apiGet(DSA.API.scenarios);
      state.scenarios = Array.isArray(data) ? data : [];
      renderScenarios();
    } catch (error) {
      DSA.showError(grid, error.message, loadScenarios);
    }
  }

  function kpiCards(kpis) {
    const bySeverity = kpis.alerts_by_severity || {};
    const byType = kpis.entities_by_type || {};
    const severityLine = DSA.SEVERITIES
      .map(
        (severity) =>
          `<span class="sev-${severity}"><span class="sev-dot" aria-hidden="true"></span>` +
          `${DSA.esc(bySeverity[severity] ?? 0)} ${DSA.esc(DSA.severityLabel(severity))}</span>`
      )
      .join("");
    return (
      '<article class="kpi-card">' +
      '<p class="kpi-label">Alerts</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.alert_count ?? 0)}</p>` +
      `<p class="kpi-sub">${severityLine}</p>` +
      "</article>" +
      '<article class="kpi-card">' +
      '<p class="kpi-label">Objects</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.detection_count ?? 0)}</p>` +
      `<p class="kpi-sub">detections across ${DSA.esc(kpis.frame_count ?? 0)} frames</p>` +
      "</article>" +
      '<article class="kpi-card">' +
      '<p class="kpi-label">Entities</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.entity_count ?? 0)}</p>` +
      `<p class="kpi-sub">${DSA.esc(byType.person ?? 0)} people · ${DSA.esc(byType.vehicle ?? 0)} vehicles</p>` +
      "</article>" +
      '<article class="kpi-card">' +
      '<p class="kpi-label">Patrols</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.leg_count ?? 0)}</p>` +
      `<p class="kpi-sub">${DSA.esc(kpis.event_count ?? 0)} events logged</p>` +
      "</article>"
    );
  }

  async function loadKpis() {
    const grid = $("kpi-grid");
    grid.innerHTML = DSA.skeletonCards(4);
    grid.setAttribute("aria-busy", "true");
    try {
      const data = await DSA.apiGet(DSA.API.kpis);
      state.kpis = data || {};
      grid.innerHTML = kpiCards(state.kpis);
      grid.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(grid, error.message, loadKpis);
    }
  }

  function sortAlerts(rows) {
    return rows
      .slice()
      .sort(
        (left, right) =>
          String(right.ts).localeCompare(String(left.ts)) ||
          Number(right.id) - Number(left.id)
      );
  }

  async function loadLatest() {
    const list = $("latest-alert-list");
    list.innerHTML = DSA.skeletonRows(3);
    list.setAttribute("aria-busy", "true");
    try {
      const data = await DSA.apiGet(DSA.API.alerts);
      state.alerts = Array.isArray(data) ? data : [];
      const latest = sortAlerts(state.alerts).slice(0, 5);
      $("latest-alert-count").textContent =
        latest.length === state.alerts.length
          ? `${state.alerts.length} ${DSA.plural(state.alerts.length, "alert")}`
          : `${latest.length} latest of ${state.alerts.length}`;
      if (!latest.length) {
        DSA.showEmptyAction(
          list,
          "No alerts recorded.",
          "/alerts",
          "Open the alert feed"
        );
        return;
      }
      list.innerHTML = latest.map((alert) => alertRow(alert, false)).join("");
      list.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(list, error.message, loadLatest);
    }
  }

  async function askMiniAssistant(question) {
    const text = String(question || "").trim();
    if (!text) return;
    $("mini-assistant-status").textContent = "Thinking…";
    $("mini-assistant-send").disabled = true;
    $("mini-assistant-answer").hidden = true;
    try {
      const data = await DSA.apiPost(DSA.API.assistant, { question: text });
      const answer = (data && data.answer) || "No answer returned.";
      const answerBox = $("mini-assistant-answer");
      answerBox.hidden = false;
      answerBox.innerHTML =
        `<p class="mini-answer-text">${DSA.esc(answer)}</p>` +
        `<a class="btn btn-ghost" href="/assistant?q=${encodeURIComponent(text)}">Open in assistant</a>`;
      $("mini-assistant-status").textContent = "";
    } catch (error) {
      $("mini-assistant-status").textContent = error.message;
    } finally {
      $("mini-assistant-send").disabled = false;
    }
  }

  $("mini-assistant-form").addEventListener("submit", (event) => {
    event.preventDefault();
    askMiniAssistant($("mini-assistant-input").value);
  });

  renderMode();
  loadKpis();
  loadLatest();
  loadZones();
})();
