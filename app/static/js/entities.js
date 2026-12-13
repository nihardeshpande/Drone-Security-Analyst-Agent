"use strict";

/* Entity memory cards with a first→last mini timeline. URL state:
   ?zone=, ?leg=. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("entity-grid")) return;

  const params = DSA.readParams();
  const state = {
    entities: [],
    legs: [],
    zone: params.get("zone") || "",
    leg: params.get("leg") || "",
  };

  function resolveZone() {
    if (state.zone) return state.zone;
    if (!state.leg) return "";
    const leg = state.legs.find((item) => item.leg === state.leg);
    return leg ? leg.zone : "";
  }

  function timelineBounds(rows) {
    const times = rows
      .flatMap((entity) => [Date.parse(entity.first_seen), Date.parse(entity.last_seen)])
      .filter((value) => Number.isFinite(value));
    if (!times.length) return null;
    return { min: Math.min(...times), max: Math.max(...times) };
  }

  function timeline(entity, bounds) {
    if (!bounds || bounds.max === bounds.min) return "";
    const start = Date.parse(entity.first_seen);
    const end = Date.parse(entity.last_seen);
    const left = Math.max(0, Math.min(100, ((start - bounds.min) / (bounds.max - bounds.min)) * 100));
    const width = Math.max(1, Math.min(100 - left, ((end - start) / (bounds.max - bounds.min)) * 100));
    return (
      '<div class="entity-timeline" aria-hidden="true">' +
      `<span class="entity-span" style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></span>` +
      `<span class="entity-tick" style="left:${left.toFixed(1)}%"></span>` +
      `<span class="entity-tick" style="left:${(left + width).toFixed(1)}%"></span>` +
      "</div>" +
      `<p class="entity-timeline-label">${DSA.esc(DSA.clock(entity.first_seen))} → ` +
      `${DSA.esc(DSA.clock(entity.last_seen))} · ${DSA.esc(entity.visits)} ` +
      `${DSA.esc(DSA.plural(Number(entity.visits), "visit"))}</p>`
    );
  }

  function render(rows) {
    const grid = $("entity-grid");
    const total = state.entities.length;
    $("entity-count").textContent =
      rows.length === total
        ? `${total} ${DSA.plural(total, "entity", "entities")}`
        : `${rows.length} of ${total} ${DSA.plural(total, "entity", "entities")}`;
    if (!rows.length) {
      DSA.showEmptyAction(
        grid,
        state.zone ? "No entities tracked in this zone." : "No entities tracked.",
        "/search",
        "Search the frames"
      );
      return;
    }
    const bounds = timelineBounds(state.entities);
    grid.innerHTML = rows
      .map(
        (entity) =>
          '<article class="entity-card">' +
          `<img src="${DSA.esc(entity.thumb_url)}" alt="" loading="lazy">` +
          '<div class="entity-body">' +
          '<div class="entity-top">' +
          `<span class="badge badge-${DSA.esc(entity.type)}">${DSA.esc(
            DSA.titleCase(entity.type)
          )}</span>` +
          `<span class="entity-color"><span class="color-dot" style="--dot:${
            DSA.colorHex(entity.color)
          }"></span>${DSA.esc(entity.color || "unknown")}</span></div>` +
          `<h3 class="entity-title">${DSA.esc(DSA.entityTitle(entity))}</h3>` +
          timeline(entity, bounds) +
          '<dl class="entity-meta">' +
          `<div><dt>First seen</dt><dd><time class="mono" datetime="${DSA.esc(
            entity.first_seen
          )}">${DSA.esc(DSA.clock(entity.first_seen))}</time></dd></div>` +
          `<div><dt>Last seen</dt><dd><time class="mono" datetime="${DSA.esc(
            entity.last_seen
          )}">${DSA.esc(DSA.clock(entity.last_seen))}</time></dd></div>` +
          `<div><dt>Visits</dt><dd class="mono">${DSA.esc(entity.visits)}</dd></div>` +
          `<div><dt>Zone</dt><dd>${DSA.esc(
            DSA.humanize(entity.zone) || "unknown"
          )}</dd></div>` +
          "</dl></div></article>"
      )
      .join("");
    grid.setAttribute("aria-busy", "false");
  }

  async function loadEntities() {
    const grid = $("entity-grid");
    grid.innerHTML = DSA.skeletonCards(3);
    grid.setAttribute("aria-busy", "true");
    try {
      state.entities = (await DSA.apiGet(DSA.API.entities)) || [];
      const zone = resolveZone();
      const rows = zone
        ? state.entities.filter((entity) => entity.zone === zone)
        : state.entities;
      render(rows);
    } catch (error) {
      DSA.showError(grid, error.message, loadEntities);
    }
  }

  async function loadLegs() {
    try {
      state.legs = (await DSA.apiGet(DSA.API.legs)) || [];
    } catch (error) {
      state.legs = [];
    }
    loadEntities();
  }

  loadLegs();
})();
