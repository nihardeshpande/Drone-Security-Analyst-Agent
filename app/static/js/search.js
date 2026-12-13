"use strict";

/* Frame search: leg, time range, object chips and text. URL state:
   ?leg=, ?from=, ?to= (UTC ISO-8601), ?objects=, ?q=. Results link to /video. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("search-results")) return;

  const params = DSA.readParams();
  const urlState = {
    leg: params.get("leg") || "",
    zone: params.get("zone") || "",
    from: params.get("from") || "",
    to: params.get("to") || "",
    objects: params.get("objects") || "",
    q: params.get("q") || "",
  };

  const state = {
    legs: [],
    searchDomain: null,
    search: { leg: "", chip: "", from: 0, to: 0, span: 0 },
    searchTimer: null,
    searchController: null,
  };

  function clampNumber(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  async function loadLegs() {
    try {
      state.legs = (await DSA.apiGet(DSA.API.legs)) || [];
      renderSearchLegs();
    } catch (error) {
      state.legs = [];
      renderSearchLegs();
    }
  }

  function configureRange(minMs, maxMs) {
    const span = Math.max(0, (maxMs - minMs) / 1000);
    const from = $("search-from");
    const to = $("search-to");

    [from, to].forEach((input) => {
      input.min = "0";
      input.max = String(span || 1);
      input.step = "0.5";
      input.disabled = span === 0;
    });
    from.value = "0";
    to.value = String(span);

    state.search.from = 0;
    state.search.to = span;
    state.search.span = span;
    updateRangeLabels();
  }

  function updateRangeLabels() {
    const domain = state.searchDomain;
    if (!domain) return;
    const from = Number($("search-from").value);
    const to = Number($("search-to").value);
    $("search-from-label").textContent = DSA.clockFromMs(domain.minMs + from * 1000);
    $("search-to-label").textContent = DSA.clockFromMs(domain.minMs + to * 1000);
  }

  function clampRange(changed) {
    const from = $("search-from");
    const to = $("search-to");
    let fromValue = Number(from.value);
    let toValue = Number(to.value);

    if (fromValue > toValue) {
      if (changed === "from") toValue = fromValue;
      else fromValue = toValue;
      from.value = String(fromValue);
      to.value = String(toValue);
    }

    state.search.from = fromValue;
    state.search.to = toValue;
    updateRangeLabels();
  }

  function applyUrlFilters() {
    const domain = state.searchDomain;
    if (!domain) return;

    if (urlState.leg) {
      state.search.leg = DSA.resolveLeg(urlState.leg, state.legs) || urlState.leg;
    } else if (urlState.zone) {
      const byZone = state.legs.find((leg) => leg.zone === urlState.zone);
      if (byZone) state.search.leg = byZone.leg;
    }
    if (urlState.objects) state.search.chip = urlState.objects;
    if (urlState.q) $("search-q").value = urlState.q;

    const span = state.search.span;
    let fromValue = 0;
    let toValue = span;

    if (urlState.from) {
      const ms = Date.parse(urlState.from);
      if (Number.isFinite(ms)) {
        fromValue = clampNumber((ms - domain.minMs) / 1000, 0, span);
      }
    }
    if (urlState.to) {
      const ms = Date.parse(urlState.to);
      if (Number.isFinite(ms)) {
        toValue = clampNumber((ms - domain.minMs) / 1000, 0, span);
      }
    }
    if (fromValue > toValue) fromValue = toValue;

    $("search-from").value = String(fromValue);
    $("search-to").value = String(toValue);
    state.search.from = fromValue;
    state.search.to = toValue;
    updateRangeLabels();
    renderSearchLegs();
    renderSearchChips();
  }

  function buildSearchPath() {
    const query = new URLSearchParams();
    const domain = state.searchDomain;

    if (state.search.leg) query.set("leg", state.search.leg);
    if (domain) {
      const from = Number($("search-from").value);
      const to = Number($("search-to").value);
      const max = Number($("search-to").max);
      if (from > 0) query.set("from", new Date(domain.minMs + from * 1000).toISOString());
      if (to < max) query.set("to", new Date(domain.minMs + to * 1000).toISOString());
    }
    if (state.search.chip) query.set("objects", state.search.chip);

    const text = $("search-q").value.trim();
    if (text) query.set("q", text);

    const suffix = query.toString();
    return suffix ? `${DSA.API.frames}?${suffix}` : DSA.API.frames;
  }

  function writeSearchParams() {
    const domain = state.searchDomain;
    const values = {
      leg: state.search.leg,
      zone: "",
      objects: state.search.chip,
      q: $("search-q").value.trim(),
    };
    if (domain) {
      const from = Number($("search-from").value);
      const to = Number($("search-to").value);
      const max = Number($("search-to").max);
      values.from = from > 0 ? new Date(domain.minMs + from * 1000).toISOString() : "";
      values.to = to < max ? new Date(domain.minMs + to * 1000).toISOString() : "";
    }
    DSA.updateParams(values);
  }

  function scheduleSearch(delay) {
    if (state.searchTimer) clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => {
      state.searchTimer = null;
      runSearch();
    }, delay);
  }

  async function runSearch() {
    if (state.searchController) state.searchController.abort();
    const controller = new AbortController();
    state.searchController = controller;

    const results = $("search-results");
    results.innerHTML = DSA.skeletonCards(4);
    results.setAttribute("aria-busy", "true");

    try {
      const data = await DSA.apiGet(buildSearchPath(), controller.signal);
      if (controller.signal.aborted) return;
      renderSearchResults(Array.isArray(data) ? data : []);
    } catch (error) {
      if (error.name === "AbortError") return;
      DSA.showError(results, error.message, runSearch);
    } finally {
      if (state.searchController === controller) {
        state.searchController = null;
        results.setAttribute("aria-busy", "false");
      }
    }
  }

  function renderSearchResults(rows) {
    const results = $("search-results");
    $("search-count").textContent = `${rows.length} ${DSA.plural(rows.length, "frame")}`;

    if (!rows.length) {
      DSA.showEmptyAction(results, "No frames match these filters.", "/search", "Clear filters");
      return;
    }

    results.innerHTML = rows
      .map((row) => {
        const href = DSA.videoLink(row.leg, row.video_offset);
        const label =
          `Frame at ${DSA.clock(row.ts)} on leg ${row.leg}. ` +
          `${row.caption || "No caption."} Open the footage.`;
        return (
          `<a class="frame-card" href="${DSA.esc(href)}" aria-label="${DSA.esc(label)}">` +
          `<img src="${DSA.esc(row.thumb_url)}" alt="" loading="lazy">` +
          `<span class="frame-top"><span class="mono">${DSA.esc(DSA.clock(row.ts))}</span>` +
          `<span class="leg-tag">${DSA.esc(row.leg)}</span></span>` +
          `<span class="frame-zone">${DSA.esc(DSA.humanize(row.zone) || "unknown zone")}</span>` +
          `<span class="frame-caption">${DSA.esc(row.caption || "No caption for this frame.")}</span>` +
          `<span class="frame-caption-hover">${DSA.esc(
            row.caption || "No caption for this frame."
          )}</span></a>`
        );
      })
      .join("");

    results.setAttribute("aria-busy", "false");
  }

  function renderSearchLegs() {
    const box = $("search-legs");
    const items = [["", "All", "All patrol legs"]].concat(
      state.legs.map((leg) => [leg.leg, leg.leg, DSA.humanize(leg.zone)])
    );

    box.innerHTML = items
      .map(
        ([value, label, title]) =>
          `<button type="button" class="chip" data-leg="${DSA.esc(value)}" title="${DSA.esc(title)}" ` +
          `aria-pressed="${value === state.search.leg}">${DSA.esc(label)}</button>`
      )
      .join("");

    box.querySelectorAll("button").forEach((button) => {
      button.addEventListener("click", () => {
        state.search.leg = button.dataset.leg || "";
        writeSearchParams();
        renderSearchLegs();
        DSA.focusPressed(box);
        scheduleSearch(0);
      });
    });
  }

  function renderSearchChips() {
    const box = $("search-chips");
    box.innerHTML = DSA.SEARCH_CHIPS.map(
      ([value, label]) =>
        `<button type="button" class="chip" data-chip="${DSA.esc(value)}" aria-pressed="${value === state.search.chip}">${DSA.esc(label)}</button>`
    ).join("");

    box.querySelectorAll("button").forEach((button) => {
      button.addEventListener("click", () => {
        const value = button.dataset.chip || "";
        state.search.chip = value === state.search.chip ? "" : value;
        writeSearchParams();
        renderSearchChips();
        DSA.focusPressed(box);
        scheduleSearch(0);
      });
    });
  }

  function clearSearch() {
    state.search.leg = "";
    state.search.chip = "";
    $("search-q").value = "";
    if (state.searchDomain) {
      $("search-from").value = "0";
      $("search-to").value = String(state.search.span || 0);
      updateRangeLabels();
      state.search.from = 0;
      state.search.to = state.search.span || 0;
    }
    renderSearchLegs();
    renderSearchChips();
    DSA.updateParams({ leg: "", zone: "", objects: "", q: "", from: "", to: "" });
    scheduleSearch(0);
  }

  async function initSearch() {
    const results = $("search-results");
    results.innerHTML = DSA.skeletonCards(4);
    results.setAttribute("aria-busy", "true");
    $("search-count").textContent = "—";

    try {
      const data = await DSA.apiGet(DSA.API.frames);
      const rows = Array.isArray(data) ? data : [];
      const times = rows.map((row) => Date.parse(row.ts)).filter((value) => Number.isFinite(value));

      if (!rows.length || !times.length) {
        DSA.showEmpty(results, "No frames match these filters.");
        $("search-count").textContent = "0 frames";
        return;
      }

      const minMs = Math.min(...times);
      const maxMs = Math.max(...times);
      state.searchDomain = { minMs, maxMs };
      configureRange(minMs, maxMs);
      renderSearchChips();
      applyUrlFilters();
      runSearch();
    } catch (error) {
      DSA.showError(results, error.message, initSearch);
      $("search-count").textContent = "—";
    }
  }

  $("search-form").addEventListener("submit", (event) => event.preventDefault());
  $("search-from").addEventListener("input", () => {
    clampRange("from");
    writeSearchParams();
    scheduleSearch(150);
  });
  $("search-to").addEventListener("input", () => {
    clampRange("to");
    writeSearchParams();
    scheduleSearch(150);
  });
  $("search-q").addEventListener("input", () => {
    writeSearchParams();
    scheduleSearch(300);
  });
  $("search-clear").addEventListener("click", clearSearch);

  loadLegs().then(initSearch);
})();
