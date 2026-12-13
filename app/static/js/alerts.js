"use strict";

/* Alerts: episode feed, severity/zone filters and the simulated switch.
   URL state: ?severity=, ?zone=, ?source=real|simulated. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("alert-list")) return;

  const params = DSA.readParams();
  const state = {
    kpis: null,
    legs: [],
    alerts: [],
    scenarios: null,
    severity: params.get("severity") || "",
    zone: params.get("zone") || "",
    source: params.get("source") === "simulated" ? "simulated" : "real",
  };

  function renderAlertFilters() {
    const box = $("alert-filters");
    const counts = (state.kpis && state.kpis.alerts_by_severity) || {};
    const total = state.kpis ? state.kpis.alert_count : null;
    const items = [["", "All", total]].concat(
      DSA.SEVERITIES.map((severity) => [severity, DSA.severityLabel(severity), counts[severity]])
    );

    box.innerHTML = items
      .map(
        ([value, name, count]) =>
          `<button type="button" class="chip" data-severity="${DSA.esc(value)}" aria-pressed="${value === state.severity}">` +
          `${DSA.esc(name)}${count != null ? ` <span class="chip-count">${DSA.esc(count)}</span>` : ""}` +
          "</button>"
      )
      .join("");

    box.querySelectorAll("button").forEach((button) => {
      button.addEventListener("click", () => {
        state.severity = button.dataset.severity || "";
        DSA.updateParams({ severity: state.severity });
        renderAlertFilters();
        DSA.focusPressed(box);
        loadAlerts();
      });
    });
  }

  function zoneOptions() {
    const zones = [];
    state.legs.forEach((leg) => {
      if (leg.zone && !zones.includes(leg.zone)) zones.push(leg.zone);
    });
    if (state.zone && !zones.includes(state.zone)) zones.push(state.zone);
    return zones;
  }

  function renderZoneFilters() {
    const box = $("alert-zone-filters");
    const items = [["", "All zones"]].concat(
      zoneOptions().map((zone) => [zone, DSA.humanize(zone)])
    );
    box.innerHTML = items
      .map(
        ([value, name]) =>
          `<button type="button" class="chip" data-zone="${DSA.esc(value)}" aria-pressed="${value === state.zone}">${DSA.esc(name)}</button>`
      )
      .join("");

    box.querySelectorAll("button").forEach((button) => {
      button.addEventListener("click", () => {
        state.zone = button.dataset.zone || "";
        DSA.updateParams({ zone: state.zone });
        renderZoneFilters();
        DSA.focusPressed(box);
        loadAlerts();
      });
    });
  }

  async function loadKpis() {
    try {
      state.kpis = (await DSA.apiGet(DSA.API.kpis)) || {};
      renderAlertFilters();
    } catch (error) {
      /* The feed still renders; only chip counts are missing. */
    }
  }

  async function loadLegs() {
    try {
      state.legs = (await DSA.apiGet(DSA.API.legs)) || [];
      renderZoneFilters();
    } catch (error) {
      state.legs = [];
      renderZoneFilters();
    }
  }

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

  function realAlertRow(alert) {
    const severityClass = `sev-${DSA.esc(alert.severity)}`;
    const href = DSA.videoLink(alert.leg, alert.video_offset);
    const label =
      `${DSA.severityLabel(alert.severity)} alert: ${alert.message} at ` +
      `${DSA.humanize(alert.zone) || "unknown zone"}, ${DSA.clock(alert.ts)}.` +
      (href ? " Open the footage." : "");
    const open = href
      ? `<a class="alert-row ${severityClass}" href="${DSA.esc(href)}" aria-label="${DSA.esc(label)}">`
      : `<article class="alert-row ${severityClass}">`;
    const close = href ? "</a>" : "</article>";
    return (
      open +
      `<img class="alert-thumb" src="${DSA.esc(alert.evidence_url)}" alt="" loading="lazy">` +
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

  function simulatedAlertRow(alert) {
    const severityClass = `sev-${DSA.esc(alert.severity)}`;
    return (
      `<article class="alert-row is-simulated ${severityClass}">` +
      '<span class="sim-thumb" aria-hidden="true">SIM</span>' +
      '<span class="alert-body">' +
      `<span class="alert-top"><span class="badge ${severityClass}">${DSA.esc(DSA.severityLabel(alert.severity))}</span>` +
      '<span class="badge badge-simulated">Simulated</span>' +
      `<span class="alert-rule">${DSA.esc(DSA.ruleLabel(alert.rule))}</span></span>` +
      `<span class="alert-meta">${DSA.esc(DSA.humanize(alert.zone) || "unknown zone")} · <span class="mono">${DSA.esc(DSA.clock(alert.ts))}</span></span>` +
      `<span class="alert-message">${DSA.esc(alert.message)}</span>` +
      `<span class="alert-action"><span class="muted">Action:</span> ${DSA.esc(alert.action || "No recommended action recorded.")}</span>` +
      "</span></article>"
    );
  }

  async function loadAlerts() {
    const list = $("alert-list");
    list.innerHTML = DSA.skeletonRows(3);
    list.setAttribute("aria-busy", "true");
    const query = new URLSearchParams();
    if (state.severity) query.set("severity", state.severity);
    if (state.zone) query.set("zone", state.zone);
    const path = query.toString() ? `${DSA.API.alerts}?${query}` : DSA.API.alerts;

    try {
      const data = await DSA.apiGet(path);
      state.alerts = Array.isArray(data) ? data : [];
      $("alert-count").textContent =
        `${state.alerts.length} ${DSA.plural(state.alerts.length, "alert")}`;

      if (!state.alerts.length) {
        const message = state.severity
          ? `No ${state.severity} alerts.`
          : state.zone
            ? "No alerts match these filters."
            : "No alerts recorded.";
        DSA.showEmpty(list, message);
        return;
      }
      list.innerHTML = state.alerts.map(realAlertRow).join("");
      list.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(list, error.message, loadAlerts);
    }
  }

  async function loadScenarios() {
    const list = $("alert-list");
    if (Array.isArray(state.scenarios)) {
      renderScenarioAlerts(state.scenarios);
      return;
    }
    list.innerHTML = DSA.skeletonRows(3);
    list.setAttribute("aria-busy", "true");
    $("alert-count").textContent = "…";
    try {
      const data = await DSA.apiGet(DSA.API.scenarios);
      state.scenarios = Array.isArray(data) ? data : [];
      if (state.source === "simulated") renderScenarioAlerts(state.scenarios);
    } catch (error) {
      if (state.source === "simulated") {
        $("alert-count").textContent = "—";
        DSA.showError(list, error.message, loadScenarios);
      }
    }
  }

  function renderScenarioAlerts(rows) {
    const list = $("alert-list");
    $("alert-count").textContent = `${rows.length} simulated ${DSA.plural(rows.length, "alert")}`;
    if (!rows.length) {
      DSA.showEmpty(list, "No simulated scenarios available.");
      return;
    }
    list.innerHTML = rows.map(simulatedAlertRow).join("");
    list.setAttribute("aria-busy", "false");
  }

  function renderAlertMode() {
    $("mode-real").setAttribute("aria-pressed", String(state.source === "real"));
    $("mode-simulated").setAttribute("aria-pressed", String(state.source === "simulated"));
    $("alert-filters").hidden = state.source === "simulated";
    $("alert-zone-filters").hidden = state.source === "simulated";
    $("alert-mode-note").hidden = state.source === "real";
  }

  function setAlertSource(source) {
    if (source !== "real" && source !== "simulated") return;
    if (source === state.source) return;
    state.source = source;
    state.severity = "";
    state.zone = "";
    renderAlertMode();
    renderAlertFilters();
    renderZoneFilters();
    if (source === "real") {
      DSA.updateParams({ source: "", severity: "", zone: "" });
      loadAlerts();
    } else {
      DSA.updateParams({ source: "simulated", severity: "", zone: "" });
      loadScenarios();
    }
  }

  function initAlertMode() {
    $("mode-real").addEventListener("click", () => {
      setAlertSource("real");
      DSA.focusPressed($("alert-mode"));
    });
    $("mode-simulated").addEventListener("click", () => {
      setAlertSource("simulated");
      DSA.focusPressed($("alert-mode"));
    });
  }

  initAlertMode();
  renderAlertMode();
  renderAlertFilters();
  renderZoneFilters();
  loadKpis();
  loadLegs();
  if (state.source === "simulated") loadScenarios();
  else loadAlerts();
})();
