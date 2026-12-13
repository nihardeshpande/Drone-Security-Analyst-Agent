"use strict";

/* Overview: AI summary, four KPI cards and the five latest alerts. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("summary-text")) return;

  function episodeSuffix(alert) {
    const meta = [];
    if (alert.duration_sec != null && Number.isFinite(Number(alert.duration_sec))) {
      meta.push(`${Number(alert.duration_sec).toFixed(1)} s`);
    }
    if (alert.frame_count != null && Number.isFinite(Number(alert.frame_count))) {
      meta.push(`${Number(alert.frame_count)} ${DSA.plural(Number(alert.frame_count), "frame")}`);
    }
    return meta.length ? ` · ${DSA.esc(meta.join(" · "))}` : "";
  }

  function alertRow(alert) {
    const severityClass = `sev-${DSA.esc(alert.severity)}`;
    const href = DSA.videoLink(alert.leg, alert.video_offset);
    const label =
      `${DSA.severityLabel(alert.severity)} alert: ${alert.message} at ` +
      `${DSA.humanize(alert.zone) || "unknown zone"}, ${DSA.clock(alert.ts)}.` +
      (href ? " Open the footage." : "");
    const open = href
      ? `<a class="alert-row is-compact ${severityClass}" href="${DSA.esc(href)}" aria-label="${DSA.esc(label)}">`
      : `<article class="alert-row is-compact ${severityClass}">`;
    const close = href ? "</a>" : "</article>";
    return (
      open +
      '<span class="alert-body">' +
      `<span class="alert-top"><span class="badge ${severityClass}">${DSA.esc(DSA.severityLabel(alert.severity))}</span>` +
      `<span class="alert-rule">${DSA.esc(DSA.ruleLabel(alert.rule))}</span></span>` +
      `<span class="alert-meta">${DSA.esc(DSA.humanize(alert.zone) || "unknown zone")} · ` +
      `<span class="mono">${DSA.esc(DSA.clock(alert.ts))}</span>${episodeSuffix(alert)}</span>` +
      `<span class="alert-message">${DSA.esc(alert.message)}</span>` +
      `<span class="alert-action"><span class="muted">Action:</span> ${DSA.esc(alert.action || "No recommended action recorded.")}</span>` +
      "</span>" +
      close
    );
  }

  async function loadSummary() {
    const text = $("summary-text");
    const status = $("summary-status");
    text.textContent = "Loading the patrol summary…";
    status.innerHTML = "";
    try {
      const data = await DSA.apiGet(DSA.API.summary);
      text.textContent = (data && data.overall) || "No summary available.";
    } catch (error) {
      text.textContent = "Summary unavailable.";
      DSA.showError(status, error.message, loadSummary);
    }
  }

  function kpiCards(kpis) {
    const bySeverity = kpis.alerts_by_severity || {};
    const byType = kpis.entities_by_type || {};
    const severityLine = DSA.SEVERITIES
      .map(
        (severity) =>
          `<span class="sev-${severity}"><span class="sev-dot" aria-hidden="true"></span>${DSA.esc(bySeverity[severity] ?? 0)} ${DSA.esc(DSA.severityLabel(severity))}</span>`
      )
      .join(" · ");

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

  async function loadLatestAlerts() {
    const list = $("latest-alert-list");
    list.innerHTML = DSA.skeletonRows(3);
    list.setAttribute("aria-busy", "true");
    try {
      const data = await DSA.apiGet(DSA.API.alerts);
      const rows = (Array.isArray(data) ? data : [])
        .slice()
        .sort(
          (left, right) =>
            String(right.ts).localeCompare(String(left.ts)) ||
            Number(right.id) - Number(left.id)
        );
      const latest = rows.slice(0, 5);
      $("latest-alert-count").textContent =
        rows.length > 5 ? `5 latest of ${rows.length}` : `${rows.length} alerts`;

      if (!latest.length) {
        DSA.showEmpty(list, "No alerts recorded.");
        return;
      }
      list.innerHTML = latest.map(alertRow).join("");
      list.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(list, error.message, loadLatestAlerts);
    }
  }

  loadSummary();
  loadKpis();
  loadLatestAlerts();
})();
