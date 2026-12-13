"use strict";

/* Shared shell: URL filters, data-source switch, global search, keyboard
   shortcuts and the shortcuts panel. Page scripts own page state only. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("global-search")) return;

  const params = DSA.readParams();
  const zoneSelect = $("zone-filter");
  const legSelect = $("leg-filter");
  const source = DSA.sourceMode(params);

  function currentParams() {
    return new URLSearchParams(window.location.search);
  }

  function reloadWith(values) {
    const next = currentParams();
    Object.entries(values).forEach(([key, value]) => {
      if (value === "" || value == null) next.delete(key);
      else next.set(key, String(value));
    });
    const query = next.toString();
    window.location.assign(
      window.location.pathname + (query ? `?${query}` : "")
    );
  }

  function setPressed(button, pressed) {
    if (button) button.setAttribute("aria-pressed", String(Boolean(pressed)));
  }

  function initFilters() {
    if (zoneSelect) zoneSelect.value = params.get("zone") || "";
    if (legSelect) {
      const leg = params.get("leg") || "";
      const match = legSelect.querySelector(`option[value="${leg}"]`);
      legSelect.value = match ? leg : "";
    }
  }

  function initSource() {
    const page = document.body.dataset.page || "";
    if (page === "overview") {
      const switchEl = $("source-switch");
      if (switchEl) switchEl.remove();
      return;
    }
    setPressed($("source-real"), source === "real");
    setPressed($("source-simulated"), source === "simulated");
    if (source === "simulated" && !["overview", "alerts"].includes(page)) {
      $("source-note").hidden = false;
    }
    $("source-real").addEventListener("click", () => {
      if (source === "real") return;
      reloadWith({ source: "" });
    });
    $("source-simulated").addEventListener("click", () => {
      if (source === "simulated") return;
      reloadWith({ source: "simulated" });
    });
  }

  function initGlobalSearch() {
    const input = $("global-search");
    const form = $("global-search-form");

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const query = input.value.trim();
      const values = { q: query };
      if (zoneSelect && zoneSelect.value) values.zone = zoneSelect.value;
      if (legSelect && legSelect.value) values.leg = legSelect.value;
      DSA.navigate("/search", values);
    });

    $("global-ask").addEventListener("click", () => {
      const query = input.value.trim();
      if (query) DSA.navigate("/assistant", { q: query });
      else window.location.assign("/assistant");
    });
  }

  function initFilterEvents() {
    if (zoneSelect) {
      zoneSelect.addEventListener("change", () => {
        const zone = zoneSelect.value;
        const leg = legSelect ? legSelect.value : "";
        const legOption = leg ? legSelect.querySelector(`option[value="${leg}"]`) : null;
        const keepLeg = legOption && legOption.dataset.zone === zone;
        reloadWith({ zone, leg: keepLeg ? leg : "" });
      });
    }
    if (legSelect) {
      legSelect.addEventListener("change", () => {
        const leg = legSelect.value;
        const option = legSelect.querySelector(`option[value="${leg}"]`);
        reloadWith({ leg, zone: option ? option.dataset.zone || "" : "" });
      });
    }
  }

  function inEditable(target) {
    return Boolean(
      target &&
        (target.closest("input, textarea, select, [contenteditable='true']") ||
          target.isContentEditable)
    );
  }

  function initShortcuts() {
    const panel = $("shortcuts-panel");
    let lastG = 0;

    function setPanel(open) {
      panel.hidden = !open;
    }

    $("shortcuts-close").addEventListener("click", () => setPanel(false));
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") setPanel(false);
    });

    document.addEventListener("keydown", (event) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const editable = inEditable(event.target);

      if (event.key === "Escape" && !panel.hidden) {
        setPanel(false);
        return;
      }

      if (event.key === "/" && !editable) {
        event.preventDefault();
        $("global-search").focus();
        return;
      }

      if (event.key === "?" && !editable) {
        event.preventDefault();
        setPanel(panel.hidden);
        return;
      }

      if (editable) return;

      if (event.key === "g" || event.key === "G") {
        lastG = Date.now();
        return;
      }
      if ((event.key === "a" || event.key === "A") && Date.now() - lastG < 1400) {
        lastG = 0;
        setPanel(false);
        window.location.assign("/alerts");
      }
    });
  }

  initFilters();
  initSource();
  initGlobalSearch();
  initFilterEvents();
  initShortcuts();
})();
