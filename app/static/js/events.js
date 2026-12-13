"use strict";

/* Event log: sortable assignment-format table, zone/window filters and CSV
   export. URL state: ?zone=, ?from=, ?to=, ?leg=. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("event-list")) return;

  const params = DSA.readParams();
  const state = {
    legs: [],
    entities: [],
    events: [],
    zone: params.get("zone") || "",
    leg: params.get("leg") || "",
    from: params.get("from") || "",
    to: params.get("to") || "",
    sort: { key: "ts", dir: 1 },
    timer: null,
  };

  function entityLabel(event) {
    if (event.entity_id == null) return "—";
    const match = state.entities.find((entity) => Number(entity.id) === Number(event.entity_id));
    return match ? DSA.entityTitle(match) : `Entity ${event.entity_id}`;
  }

  function sortedRows() {
    const key = state.sort.key;
    const dir = state.sort.dir;
    return state.events.slice().sort((left, right) => {
      let leftValue;
      let rightValue;
      if (key === "ts") {
        leftValue = String(left.ts);
        rightValue = String(right.ts);
      } else if (key === "zone") {
        leftValue = DSA.humanize(left.zone);
        rightValue = DSA.humanize(right.zone);
      } else if (key === "entity") {
        leftValue = entityLabel(left);
        rightValue = entityLabel(right);
      } else {
        leftValue = String(left.text);
        rightValue = String(right.text);
      }
      return String(leftValue).localeCompare(String(rightValue)) * dir ||
        Number(left.id) - Number(right.id);
    });
  }

  function footage(event) {
    const href = DSA.videoLink(event.leg, event.video_offset);
    if (!href) return '<span class="muted">No footage</span>';
    return `<a href="${DSA.esc(href)}">Open ${DSA.esc(DSA.clock(event.ts))}</a>`;
  }

  function renderTable() {
    const rows = sortedRows();
    const body = $("event-list");
    $("event-count").textContent =
      `${rows.length} ${DSA.plural(rows.length, "event")}`;
    if (!rows.length) {
      body.innerHTML =
        '<tr><td colspan="5"><p class="state state-empty">No events recorded.</p></td></tr>';
      body.setAttribute("aria-busy", "false");
      return;
    }
    body.innerHTML = rows
      .map(
        (event) =>
          "<tr>" +
          `<td class="mono"><time datetime="${DSA.esc(event.ts)}">${DSA.esc(
            DSA.clock(event.ts)
          )}</time></td>` +
          `<td>${DSA.esc(DSA.humanize(event.zone) || "unknown zone")}</td>` +
          `<td>${DSA.esc(event.text)}</td>` +
          `<td>${DSA.esc(entityLabel(event))}</td>` +
          `<td>${footage(event)}</td></tr>`
      )
      .join("");
    body.setAttribute("aria-busy", "false");
  }

  function queryPath() {
    const query = new URLSearchParams();
    if (state.zone) query.set("zone", state.zone);
    if (state.from) query.set("from", state.from);
    if (state.to) query.set("to", state.to);
    const suffix = query.toString();
    return suffix ? `${DSA.API.events}?${suffix}` : DSA.API.events;
  }

  async function loadEvents() {
    const body = $("event-list");
    body.innerHTML =
      '<tr><td colspan="5"><div class="skeleton skeleton-row"></div></td></tr>';
    body.setAttribute("aria-busy", "true");
    $("event-status").textContent = "Loading events…";
    try {
      const data = await DSA.apiGet(queryPath());
      state.events = Array.isArray(data) ? data : [];
      $("event-status").textContent = "";
      renderTable();
    } catch (error) {
      $("event-status").textContent = "";
      body.innerHTML =
        '<tr><td colspan="5"><div class="state state-error" role="alert">' +
        `<span>${DSA.esc(error.message)}</span>` +
        '<button type="button" class="btn btn-ghost">Retry</button>' +
        "</div></td></tr>";
      body.setAttribute("aria-busy", "false");
      const retry = body.querySelector("button");
      if (retry) retry.addEventListener("click", loadEvents);
      $("event-count").textContent = "—";
    }
  }

  function scheduleLoad() {
    if (state.timer) clearTimeout(state.timer);
    state.timer = setTimeout(() => {
      state.timer = null;
      loadEvents();
    }, 250);
  }

  function renderZoneOptions() {
    const select = $("event-zone");
    const zones = [];
    state.legs.forEach((leg) => {
      if (leg.zone && !zones.includes(leg.zone)) zones.push(leg.zone);
    });
    if (state.zone && !zones.includes(state.zone)) zones.push(state.zone);
    select.innerHTML = ['<option value="">All zones</option>']
      .concat(
        zones.map(
          (zone) =>
            `<option value="${DSA.esc(zone)}">${DSA.esc(DSA.humanize(zone))}</option>`
        )
      )
      .join("");
    select.value = state.zone;
    $("event-from").value = state.from;
    $("event-to").value = state.to;
  }

  function syncParams() {
    DSA.updateParams({
      zone: state.zone,
      leg: "",
      from: state.from,
      to: state.to,
    });
  }

  function exportCsv() {
    const rows = sortedRows();
    const header = ["Time", "Zone", "Event", "Entity", "Footage"];
    const lines = [header].concat(
      rows.map((event) => [
        DSA.clock(event.ts),
        DSA.humanize(event.zone) || "unknown zone",
        event.text,
        entityLabel(event),
        event.leg && event.video_offset != null ? "Open footage" : "No footage",
      ])
    );
    const body = lines
      .map((cells) =>
        cells
          .map((cell) => `"${String(cell ?? "").replaceAll('"', '""')}"`)
          .join(",")
      )
      .join("\n");
    const blob = new Blob([body], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "drone-security-events.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function loadLookups() {
    try {
      state.legs = (await DSA.apiGet(DSA.API.legs)) || [];
    } catch (error) {
      state.legs = [];
    }
    try {
      state.entities = (await DSA.apiGet(DSA.API.entities)) || [];
    } catch (error) {
      state.entities = [];
    }
    if (state.leg && !state.zone) {
      const leg = state.legs.find((item) => item.leg === state.leg);
      if (leg) state.zone = leg.zone;
    }
    renderZoneOptions();
    loadEvents();
  }

  $("event-zone").addEventListener("change", (event) => {
    state.zone = event.target.value;
    state.leg = "";
    syncParams();
    scheduleLoad();
  });
  $("event-from").addEventListener("input", (event) => {
    state.from = event.target.value.trim();
    syncParams();
    scheduleLoad();
  });
  $("event-to").addEventListener("input", (event) => {
    state.to = event.target.value.trim();
    syncParams();
    scheduleLoad();
  });
  $("event-clear").addEventListener("click", () => {
    state.zone = "";
    state.leg = "";
    state.from = "";
    state.to = "";
    renderZoneOptions();
    syncParams();
    loadEvents();
  });
  $("event-csv").addEventListener("click", exportCsv);

  document.querySelectorAll("#event-table .th-sort").forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.sort;
      if (state.sort.key === key) state.sort.dir *= -1;
      else state.sort = { key, dir: 1 };
      renderTable();
    });
  });

  loadLookups();
})();
