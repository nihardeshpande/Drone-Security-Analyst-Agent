"use strict";

/* Alerts: evidence-card grid with severity/zone filter chips, search,
   grouping, sorting and incident-report selection. URL state:
   ?severity=, ?zone=, ?leg=, ?source=real|simulated. */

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
    source: DSA.sourceMode(params),
    severity: params.get("severity") || "",
    zone: params.get("zone") || "",
    leg: params.get("leg") || "",
    search: "",
    group: "",
    sort: "newest",
    selected: new Set(),
  };

  function renderAlertFilters() {
    const box = $("alert-filters");
    box.hidden = state.source === "simulated";
    const counts = (state.kpis && state.kpis.alerts_by_severity) || {};
    const total = state.kpis ? state.kpis.alert_count : null;
    const items = [["", "All", total]].concat(
      DSA.SEVERITIES.map((severity) => [
        severity,
        DSA.severityLabel(severity),
        counts[severity],
      ])
    );
    box.innerHTML = items
      .map(
        ([value, name, count]) =>
          `<button type="button" class="chip" data-severity="${DSA.esc(value)}" ` +
          `aria-pressed="${value === state.severity}">` +
          `<span class="sev-dot ${value ? `sev-${DSA.esc(value)}` : ""}" aria-hidden="true"></span>` +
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
    box.hidden = state.source === "simulated";
    const items = [["", "All zones"]].concat(
      zoneOptions().map((zone) => [zone, DSA.humanize(zone)])
    );
    box.innerHTML = items
      .map(
        ([value, name]) =>
          `<button type="button" class="chip" data-zone="${DSA.esc(value)}" ` +
          `aria-pressed="${value === state.zone}">${DSA.esc(name)}</button>`
      )
      .join("");
    box.querySelectorAll("button").forEach((button) => {
      button.addEventListener("click", () => {
        state.zone = button.dataset.zone || "";
        state.leg = "";
        DSA.updateParams({ zone: state.zone, leg: "" });
        renderZoneFilters();
        DSA.focusPressed(box);
        loadAlerts();
      });
    });
  }

  function matchesSearch(alert) {
    if (!state.search) return true;
    const haystack = [
      alert.message,
      alert.rule,
      DSA.ruleLabel(alert.rule),
      alert.zone,
      DSA.humanize(alert.zone),
      alert.action,
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(state.search.toLowerCase());
  }

  function filteredRows() {
    let rows = state.alerts.filter(matchesSearch);
    if (state.sort === "severity") {
      rows = rows.slice().sort(
        (left, right) =>
          DSA.severityRank(left.severity) - DSA.severityRank(right.severity) ||
          String(right.ts).localeCompare(String(left.ts))
      );
    } else {
      rows = rows.slice().sort(
        (left, right) =>
          String(right.ts).localeCompare(String(left.ts)) ||
          Number(right.id) - Number(left.id)
      );
    }
    return rows;
  }

  function groupRows(rows) {
    if (!state.group) return null;
    const groups = new Map();
    rows.forEach((alert) => {
      const key =
        state.group === "zone"
          ? DSA.humanize(alert.zone) || "Unknown zone"
          : DSA.ruleLabel(alert.rule);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(alert);
    });
    return Array.from(groups.entries()).sort((left, right) =>
      String(left[0]).localeCompare(String(right[0]))
    );
  }

  function attachSelection() {
    document.querySelectorAll("#alert-list input[type=checkbox]").forEach((input) => {
      input.addEventListener("change", () => {
        const id = Number(input.value);
        if (input.checked) state.selected.add(id);
        else state.selected.delete(id);
        renderSelection();
      });
    });
  }

  function renderSelection() {
    const bar = $("alert-selection");
    if (state.source === "simulated") {
      bar.hidden = true;
      return;
    }
    const ids = Array.from(state.selected).sort((left, right) => left - right);
    bar.hidden = ids.length === 0;
    $("alert-selection-count").textContent =
      `${ids.length} ${DSA.plural(ids.length, "alert")} selected`;
    $("generate-report").href =
      ids.length ? `/reports?type=incident&alert_ids=${ids.join(",")}` : "/reports";
  }

  function renderRows(rows) {
    const list = $("alert-list");
    const simulated = state.source === "simulated";
    if (!rows.length) {
      const message = simulated
        ? "No simulated scenarios available."
        : state.severity
          ? `No ${state.severity} alerts.`
          : state.zone
            ? "No alerts match these filters."
            : "No alerts recorded.";
      DSA.showEmpty(list, message);
      return;
    }
    const card = (alert) =>
      DSA.evidenceCard(alert, {
        selectable: !simulated,
        checked: state.selected.has(Number(alert.id)),
        simulated,
      });
    const groups = groupRows(rows);
    if (!groups) {
      list.innerHTML = rows.map(card).join("");
    } else {
      list.innerHTML = groups
        .map(
          ([label, alerts]) =>
            '<section class="alert-group">' +
            `<h3 class="alert-group-title">${DSA.esc(label)}` +
            `<span>${alerts.length} ${DSA.esc(DSA.plural(alerts.length, "alert"))}</span></h3>` +
            `<div class="alert-grid">${alerts.map(card).join("")}</div></section>`
        )
        .join("");
    }
    list.setAttribute("aria-busy", "false");
    attachSelection();
    renderSelection();
    DSA.loadBoxes(list);
  }

  async function loadAlerts() {
    const list = $("alert-list");
    list.innerHTML = DSA.skeletonCards(3);
    list.setAttribute("aria-busy", "true");
    const query = new URLSearchParams();
    if (state.severity) query.set("severity", state.severity);
    if (state.zone) query.set("zone", state.zone);
    if (state.leg) query.set("leg", state.leg);
    const path = query.toString() ? `${DSA.API.alerts}?${query}` : DSA.API.alerts;
    try {
      const data = await DSA.apiGet(path);
      state.alerts = Array.isArray(data) ? data : [];
      state.selected = new Set(
        Array.from(state.selected).filter((id) =>
          state.alerts.some((alert) => Number(alert.id) === id)
        )
      );
      const rows = filteredRows();
      const total = state.kpis ? state.kpis.alert_count : state.alerts.length;
      $("alert-count").textContent =
        `${rows.length} of ${total} ${DSA.plural(total, "alert")}`;
      renderRows(rows);
    } catch (error) {
      DSA.showError(list, error.message, loadAlerts);
    }
  }

  async function loadScenarios() {
    const list = $("alert-list");
    if (!Array.isArray(state.scenarios)) {
      list.innerHTML = DSA.skeletonCards(3);
      list.setAttribute("aria-busy", "true");
      try {
        const data = await DSA.apiGet(DSA.API.scenarios);
        state.scenarios = Array.isArray(data) ? data : [];
      } catch (error) {
        DSA.showError(list, error.message, loadScenarios);
        return;
      }
    }
    state.alerts = state.scenarios;
    state.selected = new Set();
    const rows = filteredRows();
    $("alert-count").textContent =
      `${rows.length} simulated ${DSA.plural(rows.length, "alert")}`;
    renderRows(rows);
    $("alert-mode-note").hidden = false;
  }

  async function loadKpis() {
    try {
      state.kpis = (await DSA.apiGet(DSA.API.kpis)) || {};
      renderAlertFilters();
      if (state.source === "real") loadAlerts();
    } catch (error) {
      renderAlertFilters();
      if (state.source === "real") loadAlerts();
    }
  }

  async function loadLegs() {
    try {
      state.legs = (await DSA.apiGet(DSA.API.legs)) || [];
    } catch (error) {
      state.legs = [];
    }
    renderZoneFilters();
  }

  function clearFilters() {
    state.severity = "";
    state.zone = "";
    state.leg = "";
    state.search = "";
    $("alert-search").value = "";
    DSA.updateParams({ severity: "", zone: "", leg: "", source: state.source === "simulated" ? "simulated" : "" });
    renderAlertFilters();
    renderZoneFilters();
    if (state.source === "simulated") {
      state.alerts = state.scenarios || [];
      $("alert-count").textContent =
        `${state.alerts.length} simulated ${DSA.plural(state.alerts.length, "alert")}`;
      renderRows(filteredRows());
    } else {
      loadAlerts();
    }
  }

  $("alert-search").addEventListener("input", (event) => {
    state.search = event.target.value.trim();
    renderRows(filteredRows());
  });
  $("alert-group").addEventListener("change", (event) => {
    state.group = event.target.value;
    renderRows(filteredRows());
  });
  $("alert-sort").addEventListener("change", (event) => {
    state.sort = event.target.value;
    renderRows(filteredRows());
  });
  $("alert-clear").addEventListener("click", clearFilters);

  renderAlertFilters();
  renderZoneFilters();
  renderSelection();
  $("alert-mode-note").hidden = state.source !== "simulated";
  loadLegs();
  if (state.source === "simulated") loadScenarios();
  else loadKpis();
})();
