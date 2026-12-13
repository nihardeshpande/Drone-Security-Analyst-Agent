"use strict";

/* Event log: ordered first_seen/left rows, seekable when footage exists. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("event-list")) return;

  function eventRow(event) {
    const href = DSA.videoLink(event.leg, event.video_offset);
    const label =
      `${DSA.clock(event.ts)} ${DSA.humanize(event.zone) || "unknown zone"}: ${event.text}.` +
      (href ? " Open the footage." : "");
    const body =
      '<div class="event-meta">' +
      `<time class="mono" datetime="${DSA.esc(event.ts)}">${DSA.esc(DSA.clock(event.ts))}</time>` +
      `<span class="leg-tag">${DSA.esc(event.leg ?? "?")}</span>` +
      `<span>${DSA.esc(DSA.humanize(event.zone) || "unknown zone")}</span></div>` +
      `<p class="event-text">${DSA.esc(event.text)}</p>`;
    if (href) {
      return (
        `<li class="event-row"><a class="event-link" href="${DSA.esc(href)}" aria-label="${DSA.esc(label)}">` +
        body +
        "</a></li>"
      );
    }
    return `<li class="event-row">${body}</li>`;
  }

  async function loadEvents() {
    const list = $("event-list");
    list.innerHTML = DSA.skeletonRows(3);
    list.setAttribute("aria-busy", "true");

    try {
      const data = await DSA.apiGet(DSA.API.events);
      const rows = Array.isArray(data) ? data : [];
      $("event-count").textContent = `${rows.length} ${DSA.plural(rows.length, "event")}`;

      if (!rows.length) {
        DSA.showEmpty(list, "No events recorded.", "li");
        return;
      }
      list.innerHTML = rows.map(eventRow).join("");
      list.setAttribute("aria-busy", "false");
    } catch (error) {
      DSA.showError(list, error.message, loadEvents, "li");
    }
  }

  loadEvents();
})();
