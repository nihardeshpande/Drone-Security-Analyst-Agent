"use strict";

/* Overview: site summary, four KPI cards and one card per patrol area.
   URL state: ?source=real|simulated. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("zone-grid")) return;

  const params = DSA.readParams();
  const state = {
    payload: null,
    scenarios: null,
    source: params.get("source") === "simulated" ? "simulated" : "real",
  };

  function severityCountsRow(counts) {
    return (
      '<p class="zone-counts">' +
      DSA.SEVERITIES.map((severity) => {
        const count = Number(counts[severity] || 0);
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
      entities
        .map((entity) => {
          const visits = Number(entity.visits || 0);
          return (
            '<span class="object-chip">' +
            `${DSA.esc(DSA.entityTitle(entity))} · ` +
            `${DSA.esc(visits)} ${DSA.esc(DSA.plural(visits, "visit"))}` +
            "</span>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function alertRow(alert) {
    const severityClass = `sev-${DSA.esc(alert.severity)}`;
    const href = DSA.videoLink(alert.leg, alert.video_offset);
    const zoneName = DSA.humanize(alert.zone) || "unknown zone";
    const label =
      `${DSA.severityLabel(alert.severity)} alert, ${DSA.ruleLabel(alert.rule)} at ` +
      `${zoneName}, ${DSA.clock(alert.ts)}: ${alert.message}` +
      (href ? " Open the footage." : "");
    const open = href
      ? `<a class="alert-row is-compact zone-alert ${severityClass}" href="${DSA.esc(href)}" aria-label="${DSA.esc(label)}">`
      : `<article class="alert-row is-compact zone-alert ${severityClass}">`;
    const close = href ? "</a>" : "</article>";
    return (
      open +
      '<span class="alert-body">' +
      `<span class="alert-top"><span class="badge ${severityClass}">${DSA.esc(DSA.severityLabel(alert.severity))}</span>` +
      `<span class="alert-rule">${DSA.esc(DSA.ruleLabel(alert.rule))}</span></span>` +
      `<span class="alert-meta"><span class="mono">${DSA.esc(DSA.clock(alert.ts))}</span> · ${DSA.esc(zoneName)}</span>` +
      `<span class="alert-message">${DSA.esc(alert.message)}</span>` +
      `<span class="alert-action"><span class="muted">Action:</span> ${DSA.esc(alert.action || "No recommended action recorded.")}</span>` +
      "</span>" +
      close
    );
  }

  function zoneCard(card) {
    const status = card.status || "clear";
    const window = card.window
      ? `<span class="zone-window mono">${DSA.esc(card.window.start)} – ${DSA.esc(card.window.end)}</span>`
      : "";
    const alerts =
      Array.isArray(card.alerts) && card.alerts.length
        ? `<div class="zone-alerts">${card.alerts.map(alertRow).join("")}</div>`
        : "";
    return (
      `<article class="zone-card${card.unassigned ? " is-unassigned" : ""}">` +
      '<div class="zone-head">' +
      `<h3 class="zone-name">${DSA.esc(card.label)}</h3>` +
      window +
      `<span class="badge sev-${DSA.esc(status)}">${DSA.esc(DSA.severityLabel(status))}</span>` +
      "</div>" +
      `<p class="zone-summary">${DSA.esc(card.summary)}</p>` +
      severityCountsRow(card.counts || {}) +
      entityChips(Array.isArray(card.entities) ? card.entities : []) +
      alerts +
      "</article>"
    );
  }

  function zoneLabel(zone) {
    const cards = (state.payload && state.payload.zones) || [];
    const match = cards.find((card) => card.zone === zone);
    return match ? match.label : DSA.titleCase(DSA.humanize(zone));
  }

  function simulatedRow(alert) {
    const severityClass = `sev-${DSA.esc(alert.severity)}`;
    return (
      `<article class="alert-row is-compact zone-alert is-simulated ${severityClass}">` +
      '<span class="alert-body">' +
      `<span class="alert-top"><span class="badge ${severityClass}">${DSA.esc(DSA.severityLabel(alert.severity))}</span>` +
      '<span class="badge badge-simulated">Simulated</span>' +
      `<span class="alert-rule">${DSA.esc(DSA.ruleLabel(alert.rule))}</span></span>` +
      `<span class="alert-meta"><span class="mono">${DSA.esc(DSA.clock(alert.ts))}</span> · ${DSA.esc(DSA.humanize(alert.zone) || "unknown zone")}</span>` +
      `<span class="alert-message">${DSA.esc(alert.message)}</span>` +
      `<span class="alert-action"><span class="muted">Action:</span> ${DSA.esc(alert.action || "No recommended action recorded.")}</span>` +
      "</span></article>"
    );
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
      `<span class="badge sev-${DSA.esc(status)}">${DSA.esc(DSA.severityLabel(status))}</span>` +
      "</div>" +
      `<p class="zone-summary">${DSA.esc(summary)}</p>` +
      severityCountsRow(counts) +
      `<div class="zone-alerts">${rows.map(simulatedRow).join("")}</div>` +
      "</article>"
    );
  }

  function simulatedGroups(rows) {
    const order = ((state.payload && state.payload.zones) || []).map(
      (card) => card.zone
    );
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
    return known
      .concat(extra)
      .map((zone) => ({ zone: zone, rows: groups.get(zone) }));
  }

  function zoneCount(cards) {
    const total = cards.reduce(
      (sum, card) => sum + Number(card.alert_count || 0),
      0
    );
    const areas = cards.filter((card) => !card.unassigned).length;
    return (
      `${total} ${DSA.plural(total, "alert")} · ` +
      `${areas} ${DSA.plural(areas, "patrol area")}`
    );
  }

  function renderZones() {
    const payload = state.payload || {};
    const cards = Array.isArray(payload.zones) ? payload.zones : [];
    const grid = $("zone-grid");
    const status = $("zone-status");

    $("summary-text").textContent = payload.summary || "No summary available.";
    $("summary-status").innerHTML = "";
    grid.innerHTML = cards.map(zoneCard).join("");
    grid.setAttribute("aria-busy", "false");
    $("zone-count").textContent = zoneCount(cards);
    status.innerHTML = "";
    if (!cards.length) DSA.showEmpty(status, "No alerts recorded.");
    renderZoneMode();
  }

  async function loadZones() {
    const grid = $("zone-grid");
    grid.innerHTML = DSA.skeletonCards(3);
    grid.setAttribute("aria-busy", "true");
    try {
      state.payload = await DSA.apiGet(DSA.API.summaryZones);
      renderZones();
    } catch (error) {
      $("summary-text").textContent = "Summary unavailable.";
      DSA.showError($("summary-status"), "Summary unavailable.", loadZones);
      grid.innerHTML = "";
      grid.setAttribute("aria-busy", "false");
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
    $("zone-count").textContent =
      `${rows.length} simulated ${DSA.plural(rows.length, "alert")}`;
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
      if (state.source === "simulated") renderScenarios();
    } catch (error) {
      if (state.source === "simulated") {
        DSA.showError(grid, error.message, loadScenarios);
      }
    }
  }

  function renderZoneMode() {
    const simulated = state.source === "simulated";
    $("zone-mode-real").setAttribute("aria-pressed", String(!simulated));
    $("zone-mode-simulated").setAttribute("aria-pressed", String(simulated));
    $("zone-mode-note").hidden = !simulated;
    $("zone-grid").hidden = simulated;
    $("zone-status").hidden = simulated;
    $("simulated-section").hidden = !simulated;
  }

  function setZoneSource(source) {
    if (source !== "real" && source !== "simulated") return;
    if (source === state.source) return;
    state.source = source;
    DSA.updateParams({ source: source === "simulated" ? "simulated" : "" });
    renderZoneMode();
    if (source === "simulated") loadScenarios();
    else if (state.payload) renderZones();
    else loadZones();
  }

  function initZoneMode() {
    $("zone-mode-real").addEventListener("click", () => {
      setZoneSource("real");
      DSA.focusPressed($("zone-mode"));
    });
    $("zone-mode-simulated").addEventListener("click", () => {
      setZoneSource("simulated");
      DSA.focusPressed($("zone-mode"));
    });
  }

  function kpiCards(kpis) {
    const bySeverity = kpis.alerts_by_severity || {};
    const byType = kpis.entities_by_type || {};
    const severityLine = DSA.SEVERITIES.map(
      (severity) =>
        `<span class="sev-${severity}"><span class="sev-dot" aria-hidden="true"></span>${DSA.esc(bySeverity[severity] ?? 0)} ${DSA.esc(DSA.severityLabel(severity))}</span>`
    ).join(" · ");

    return (
      '<article class="kpi-card">' +
      '<p class="kpi-label">Alerts</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.alert_count ?? 0)}</p>` +
      `<p class="kpi-sub">${severityLine}</p>` +
      "</article>" +
      '<article class="kpi-card">' +
      '<p class="kpi-label">Detections</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.detection_count ?? 0)}</p>` +
      `<p class="kpi-sub">across ${DSA.esc(kpis.frame_count ?? 0)} frames</p>` +
      "</article>" +
      '<article class="kpi-card">' +
      '<p class="kpi-label">Entities</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.entity_count ?? 0)}</p>` +
      `<p class="kpi-sub">${DSA.esc(byType.person ?? 0)} person · ${DSA.esc(byType.vehicle ?? 0)} vehicle</p>` +
      "</article>" +
      '<article class="kpi-card">' +
      '<p class="kpi-label">Patrol legs</p>' +
      `<p class="kpi-value">${DSA.esc(kpis.leg_count ?? 0)}</p>` +
      `<p class="kpi-sub">${DSA.esc(kpis.frame_count ?? 0)} frames reviewed</p>` +
      "</article>"
    );
  }

  async function loadKpis() {
    const grid = $("kpi-grid");
    grid.innerHTML = DSA.skeletonCards(4);
    grid.setAttribute("aria-busy", "true");
    try {
      const data = await DSA.apiGet(DSA.API.kpis);
      grid.innerHTML = kpiCards(data || {});
      grid.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(grid, error.message, loadKpis);
    }
  }

  initZoneMode();
  renderZoneMode();
  loadKpis();
  loadZones().then(() => {
    if (state.source === "simulated") loadScenarios();
  });
})();
