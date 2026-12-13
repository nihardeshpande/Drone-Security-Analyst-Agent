"use strict";

/* Reports: scope controls, alert checkboxes, live printable preview and
   downloads. URL state: ?type=, ?zone=, ?severity=, ?from=, ?to=, ?alert_ids=. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("report-form")) return;

  const params = DSA.readParams();
  const state = {
    legs: [],
    alerts: [],
    doc: null,
    type: ["site", "zone", "incident"].includes(params.get("type"))
      ? params.get("type")
      : "site",
    zone: params.get("zone") || "",
    severity: params.get("severity") || "",
    from: params.get("from") || "",
    to: params.get("to") || "",
    alertIds: (params.get("alert_ids") || "")
      .split(",")
      .map((value) => Number(value))
      .filter((value) => Number.isInteger(value) && value > 0)
      .sort((left, right) => left - right),
    timer: null,
  };

  function query() {
    const q = new URLSearchParams();
    q.set("type", state.type);
    if (state.type !== "site" && state.zone) q.set("zone", state.zone);
    if (state.severity) q.set("severity", state.severity);
    if (state.from) q.set("from", state.from);
    if (state.to) q.set("to", state.to);
    if (state.type === "incident") {
      state.alertIds.forEach((id) => q.append("alert_ids", String(id)));
    }
    return q;
  }

  function syncUrl() {
    DSA.updateParams({
      type: state.type,
      zone: state.type === "site" ? "" : state.zone,
      severity: state.severity,
      from: state.from,
      to: state.to,
      alert_ids:
        state.type === "incident" && state.alertIds.length
          ? state.alertIds.join(",")
          : "",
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

  function renderControls() {
    $("report-type").value = state.type;
    $("report-severity").value = state.severity;
    $("report-from").value = state.from;
    $("report-to").value = state.to;
    $("report-zone").hidden = state.type === "site";
    const zoneField = $("report-zone").closest(".report-field");
    if (zoneField) zoneField.hidden = state.type === "site";
    $("report-alert-picker").hidden = state.type !== "incident";

    const select = $("report-zone");
    const options = [["", "All areas"]].concat(
      zoneOptions().map((zone) => [zone, DSA.humanize(zone)])
    );
    select.innerHTML = options
      .map(
        ([value, name]) =>
          `<option value="${DSA.esc(value)}">${DSA.esc(name)}</option>`
      )
      .join("");
    select.value = state.zone;
  }

  function alertOption(alert) {
    const severityClass = `sev-${DSA.esc(alert.severity)}`;
    const checked = state.alertIds.includes(Number(alert.id));
    return (
      '<label class="report-alert-option">' +
      `<input type="checkbox" value="${DSA.esc(alert.id)}"${checked ? " checked" : ""}>` +
      '<span class="report-alert-option-body">' +
      `<span class="report-alert-option-top"><span class="badge ${severityClass}">${DSA.esc(DSA.severityLabel(alert.severity))}</span>` +
      `<span class="mono">${DSA.esc(DSA.clock(alert.ts))}</span>` +
      `<span class="muted">${DSA.esc(DSA.humanize(alert.zone) || "unknown zone")}</span>` +
      `<span class="report-alert-option-rule">${DSA.esc(DSA.ruleLabel(alert.rule))}</span></span>` +
      `<span class="report-alert-option-text">${DSA.esc(alert.message)}</span>` +
      "</span></label>"
    );
  }

  function renderAlertPicker() {
    const list = $("report-alert-list");
    if (!state.alerts.length) {
      DSA.showEmpty(list, "No alerts recorded.");
      return;
    }
    list.innerHTML = state.alerts.map(alertOption).join("");
    list.setAttribute("aria-busy", "false");
  }

  function renderAlertPickerError(error) {
    const list = $("report-alert-list");
    list.innerHTML = "";
    DSA.showError(list, error.message, loadAlerts);
  }

  async function loadLegs() {
    try {
      state.legs = (await DSA.apiGet(DSA.API.legs)) || [];
    } catch (error) {
      state.legs = [];
      DSA.showError($("report-status"), error.message, loadLegs);
    }
    if (state.type === "zone" && !state.zone && state.legs.length) {
      state.zone = state.legs[0].zone;
    }
    renderControls();
  }

  async function loadAlerts() {
    const list = $("report-alert-list");
    list.innerHTML = DSA.skeletonRows(3);
    list.setAttribute("aria-busy", "true");
    try {
      state.alerts = (await DSA.apiGet(DSA.API.alerts)) || [];
      renderAlertPicker();
    } catch (error) {
      state.alerts = [];
      renderAlertPickerError(error);
    }
  }

  function selectedIds() {
    const inputs = $("report-alert-list").querySelectorAll("input[type=checkbox]");
    return Array.from(inputs)
      .filter((input) => input.checked)
      .map((input) => Number(input.value))
      .filter((value) => Number.isInteger(value) && value > 0)
      .sort((left, right) => left - right);
  }

  function setSelection(ids) {
    state.alertIds = ids.slice().sort((left, right) => left - right);
    $("report-alert-list")
      .querySelectorAll("input[type=checkbox]")
      .forEach((input) => {
        input.checked = state.alertIds.includes(Number(input.value));
      });
    syncUrl();
    schedulePreview();
  }

  function renderStatus() {
    const status = $("report-status");
    const doc = state.doc;
    if (!doc) return;
    const total = Number(doc.summary.counts.total || 0);
    const zones = doc.summary.zones.length;
    $("report-count").textContent =
      `${total} ${DSA.plural(total, "alert")}`;

    const empty =
      !doc.alerts.length &&
      !doc.timeline.length &&
      !doc.entities.length &&
      !doc.telemetry.length &&
      !doc.summary.zones.length;
    if (empty) {
      DSA.showEmpty(status, "Nothing in this scope.");
      return;
    }
    const asOf = doc.header.data_as_of
      ? ` · data as of ${DSA.clock(doc.header.data_as_of)}`
      : "";
    status.textContent =
      `${total} ${DSA.plural(total, "alert")} · ` +
      `${zones} ${DSA.plural(zones, "patrol area")}${asOf}`;
    status.setAttribute("aria-busy", "false");
  }

  async function refreshPreview() {
    syncUrl();
    const q = query();
    const path = `${DSA.API.reports}?${q.toString()}`;
    const view = `/reports/view?${q.toString()}`;
    const status = $("report-status");

    $("report-count").textContent = "…";
    status.textContent = "Loading report…";
    status.setAttribute("aria-busy", "true");

    try {
      state.doc = await DSA.apiGet(path);
      $("report-preview").src = view;
      $("report-markdown").href = `${DSA.API.reportsMarkdown}?${q.toString()}`;
      renderStatus();
    } catch (error) {
      $("report-count").textContent = "—";
      $("report-status").textContent = "";
      DSA.showError(status, error.message, refreshPreview);
    }
  }

  function schedulePreview() {
    if (state.timer) clearTimeout(state.timer);
    state.timer = setTimeout(refreshPreview, 250);
  }

  function printReport() {
    const frame = $("report-preview");
    try {
      frame.contentWindow.focus();
      frame.contentWindow.print();
    } catch (error) {
      window.open(frame.src, "_blank", "noopener");
    }
  }

  function downloadJson() {
    if (!state.doc) return;
    const blob = new Blob([JSON.stringify(state.doc, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `report-${state.type}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $("report-type").addEventListener("change", () => {
    state.type = $("report-type").value;
    if (state.type === "zone" && !state.zone && state.legs.length) {
      state.zone = state.legs[0].zone;
    }
    renderControls();
    schedulePreview();
  });
  $("report-zone").addEventListener("change", () => {
    state.zone = $("report-zone").value;
    schedulePreview();
  });
  $("report-severity").addEventListener("change", () => {
    state.severity = $("report-severity").value;
    schedulePreview();
  });
  $("report-from").addEventListener("input", () => {
    state.from = $("report-from").value.trim();
    schedulePreview();
  });
  $("report-to").addEventListener("input", () => {
    state.to = $("report-to").value.trim();
    schedulePreview();
  });
  $("report-alert-list").addEventListener("change", () => {
    setSelection(selectedIds());
  });
  $("report-alert-select-all").addEventListener("click", () => {
    setSelection(state.alerts.map((alert) => Number(alert.id)));
  });
  $("report-alert-clear").addEventListener("click", () => setSelection([]));
  $("report-print").addEventListener("click", printReport);
  $("report-json").addEventListener("click", downloadJson);

  renderControls();
  loadLegs().then(() => {
    loadAlerts();
    refreshPreview();
  });
})();
