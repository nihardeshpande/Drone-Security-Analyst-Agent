"use strict";

/* Entity memory cards. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("entity-grid")) return;

  async function loadEntities() {
    const grid = $("entity-grid");
    grid.innerHTML = DSA.skeletonCards(3);
    grid.setAttribute("aria-busy", "true");

    try {
      const data = await DSA.apiGet(DSA.API.entities);
      const rows = Array.isArray(data) ? data : [];
      $("entity-count").textContent =
        `${rows.length} ${DSA.plural(rows.length, "entity", "entities")}`;

      if (!rows.length) {
        DSA.showEmpty(grid, "No entities tracked.");
        return;
      }

      grid.innerHTML = rows
        .map(
          (entity) =>
            '<article class="entity-card">' +
            `<img src="${DSA.esc(entity.thumb_url)}" alt="" loading="lazy">` +
            '<div class="entity-body">' +
            '<div class="entity-top"><span class="badge badge-' + DSA.esc(entity.type) + '">' + DSA.esc(DSA.titleCase(entity.type)) + "</span>" +
            `<span class="entity-color"><span class="color-dot" style="--dot:${DSA.colorHex(entity.color)}"></span>${DSA.esc(entity.color || "unknown")}</span></div>` +
            `<h3 class="entity-title">${DSA.esc(DSA.entityTitle(entity))}</h3>` +
            '<dl class="entity-meta">' +
            `<div><dt>First seen</dt><dd><time class="mono" datetime="${DSA.esc(entity.first_seen)}">${DSA.esc(DSA.clock(entity.first_seen))}</time></dd></div>` +
            `<div><dt>Last seen</dt><dd><time class="mono" datetime="${DSA.esc(entity.last_seen)}">${DSA.esc(DSA.clock(entity.last_seen))}</time></dd></div>` +
            `<div><dt>Visits</dt><dd class="mono">${DSA.esc(entity.visits)}</dd></div>` +
            `<div><dt>Zone</dt><dd>${DSA.esc(DSA.humanize(entity.zone) || "unknown")}</dd></div>` +
            "</dl></div></article>"
        )
        .join("");
      grid.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(grid, error.message, loadEntities);
    }
  }

  loadEntities();
})();
