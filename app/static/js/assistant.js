"use strict";

/* Assistant: split chat/evidence view over the RAG endpoint (feature 21).
   Citations switch to the matching evidence card. URL state: ?q=. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("chat-form")) return;

  const state = {
    chat: [],
    chatBusy: false,
    sources: [],
    tab: "chat",
    evidenceToken: 0,
    lookups: { alert: null, entity: null },
  };

  const MODE_LABELS = {
    generated: "Model answer",
    extractive: "Extractive answer",
    general: "General guidance",
    cached: "Cached answer",
    report: "Report",
    refusal: "Not answered",
  };
  const DEGRADED_LABELS = {
    no_key: "No model key — extractive answer",
    timeout: "Model timed out — extractive answer",
    quota: "Model quota reached — extractive answer",
    error: "Model unavailable — extractive answer",
    empty: "Model returned nothing — extractive answer",
    daily_cap: "Daily model cap reached — extractive answer",
    no_kb: "Knowledge base not built — tool answer only",
    disabled: "Model disabled for this run",
  };

  function isNarrow() {
    return window.matchMedia && window.matchMedia("(max-width: 900px)").matches;
  }

  function applyTab() {
    const chat = $("chat-panel");
    const evidence = $("evidence-panel");
    const narrow = isNarrow();
    $("assistant-tab-chat").setAttribute("aria-pressed", String(state.tab === "chat"));
    $("assistant-tab-evidence").setAttribute("aria-pressed", String(state.tab === "evidence"));
    if (!narrow) {
      chat.hidden = false;
      evidence.hidden = false;
      return;
    }
    chat.hidden = state.tab !== "chat";
    evidence.hidden = state.tab !== "evidence";
  }

  function setTab(tab) {
    state.tab = tab;
    applyTab();
  }

  function renderChatSuggestions() {
    const box = $("chat-suggestions");
    box.innerHTML = DSA.SUGGESTIONS.map(
      (question) => `<button type="button" class="chip">${DSA.esc(question)}</button>`
    ).join("");
    box.querySelectorAll("button").forEach((button, index) => {
      button.addEventListener("click", () => sendQuestion(DSA.SUGGESTIONS[index]));
    });
  }

  function parseQuestion(question) {
    const text = String(question || "").toLowerCase();
    const chips = [];
    const zones = [
      ["perimeter street", "Perimeter street"],
      ["perimeter_street", "Perimeter street"],
      ["basement", "Basement exit"],
      ["main gate", "Main gate"],
      ["main_gate", "Main gate"],
    ];
    const zone = zones.find(([needle]) => text.includes(needle));
    if (zone) chips.push(`Zone · ${zone[1]}`);
    const severity = DSA.SEVERITIES.find((item) => text.includes(item));
    if (severity) chips.push(`Severity · ${DSA.severityLabel(severity)}`);
    const object = [
      ["person", "Person"],
      ["worker", "Worker"],
      ["truck", "Truck"],
      ["black car", "Black car"],
      ["white car", "White car"],
      ["red car", "Red car"],
      ["car", "Car"],
      ["vehicle", "Vehicle"],
    ].find(([needle]) => text.includes(needle));
    if (object) chips.push(`Object · ${object[1]}`);
    const clock = text.match(/\b\d{2}:\d{2}\b/);
    if (clock) chips.push(`Time · ${clock[0]}`);
    if (text.includes("report")) chips.push("Intent · Report");
    const alertId = text.match(/\balert[s]?\s+(\d+)/);
    if (alertId) chips.push(`Alert · ${alertId[1]}`);
    if (!chips.length) chips.push("Policy lookup");
    return chips;
  }

  function citationMap(sources) {
    const map = {};
    (sources || []).forEach((source) => {
      map[source.id] = source;
    });
    return map;
  }

  function answerHtml(message) {
    const byId = citationMap(message.sources);
    return DSA.esc(message.text).replace(/\[(S\d+)\]/g, (match, id) => {
      const source = byId[id];
      if (!source) return "";
      return (
        `<button type="button" class="cite-ref" data-source-id="${DSA.esc(id)}" ` +
        `title="${DSA.esc(source.title)}">${DSA.esc(id)}</button>`
      );
    });
  }

  function sourceChips(sources) {
    if (!sources || !sources.length) return "";
    const chips = sources
      .map(
        (source) =>
          `<a class="chip cite-chip" href="${DSA.esc(source.url)}">` +
          `<span class="mono">${DSA.esc(source.id)}</span> ${DSA.esc(source.title)}</a>`
      )
      .join("");
    return `<div class="msg-source-row" aria-label="Sources">${chips}</div>`;
  }

  function parsedRow(message) {
    const chips = parseQuestion(message.question || message.text);
    return (
      '<div class="parsed-row" aria-label="How the question was parsed">' +
      chips
        .map((chip) => `<span class="parsed-chip">Parsed: ${DSA.esc(chip)}</span>`)
        .join("") +
      "</div>"
    );
  }

  function renderMessage(message, index) {
    const retry = message.error
      ? `<button type="button" class="btn btn-ghost msg-retry" data-retry="${index}">Retry</button>`
      : "";
    const trace =
      message.trace && message.trace.length
        ? `<span class="msg-trace mono">${DSA.esc(message.trace.join(" · "))}</span>`
        : "";
    const answer =
      message.role === "assistant"
        ? `<span class="msg-body">${answerHtml(message)}</span>`
        : `<span class="msg-body">${DSA.esc(message.text)}</span>`;
    const report = message.report
      ? `<a class="btn btn-primary msg-report" href="${DSA.esc(message.report.url)}">${DSA.esc(
          message.report.title || "Open report"
        )}</a>`
      : "";
    const degraded = message.degraded
      ? `<span class="msg-degraded">${DSA.esc(
          DEGRADED_LABELS[message.degraded] || message.degraded
        )}</span>`
      : "";
    const mode =
      message.role === "assistant" && message.mode
        ? `<span class="msg-degraded">${DSA.esc(MODE_LABELS[message.mode] || message.mode)}</span>`
        : "";
    return (
      `<div class="msg msg-${DSA.esc(message.role)}${message.error ? " msg-error" : ""}">` +
      `${answer}` +
      (message.role === "assistant" ? parsedRow(message) : "") +
      `${sourceChips(message.sources)}${report}${mode}${degraded}${trace}${retry}</div>`
    );
  }

  function renderChat() {
    const log = $("chat-log");
    if (!state.chat.length) {
      log.innerHTML = '<p class="chat-empty">Ask a question to start.</p>';
      return;
    }
    log.innerHTML = state.chat.map(renderMessage).join("");
    log.querySelectorAll(".msg-retry").forEach((button) => {
      button.addEventListener("click", () => {
        const message = state.chat[Number(button.dataset.retry)];
        if (message && message.question) sendQuestion(message.question);
      });
    });
    log.querySelectorAll(".cite-ref").forEach((button) => {
      button.addEventListener("click", () => highlightSource(button.dataset.sourceId));
    });
    log.scrollTop = log.scrollHeight;
  }

  function renderEvidence(sources, question = "") {
    state.sources = Array.isArray(sources) ? sources : [];
    const list = $("evidence-list");
    $("evidence-count").textContent =
      `${state.sources.length} ${DSA.plural(state.sources.length, "source")}`;
    if (!state.sources.length) {
      DSA.showEmpty(list, "Sources appear here after an answer.");
      return Promise.resolve();
    }
    const token = ++state.evidenceToken;
    list.innerHTML = DSA.skeletonCards(2);
    list.setAttribute("aria-busy", "true");
    const needsEntity = state.sources.some(
      (source) => source.kind === "entity" && Number.isInteger(Number(source.ref_id))
    );
    return Promise.all([
      lookup("alert"),
      needsEntity ? lookup("entity") : [],
    ]).then(([alerts, entities]) => {
      if (token !== state.evidenceToken) return;
      const hasAlertEvidence = state.sources.some((source) =>
        ["alert", "entity", "zone"].includes(source.kind)
      );
      const related = hasAlertEvidence ? [] : relatedAlerts(question, alerts);
      list.innerHTML =
        state.sources
          .map((source) => sourceCard(source, alerts, entities))
          .join("") +
        (related.length
          ? '<h3 class="evidence-subhead">Related alert evidence</h3>' +
            related
              .map((alert) =>
                DSA.evidenceCard(alert, { kindLabel: "related alert" })
              )
              .join("")
          : "");
      list.setAttribute("aria-busy", "false");
      DSA.loadBoxes(list);
    });
  }

  function relatedAlerts(question, alerts) {
    const q = String(question || "").toLowerCase();
    const zones = [
      ["perimeter street", "perimeter_street"],
      ["perimeter_street", "perimeter_street"],
      ["basement", "basement_exit"],
      ["basement_exit", "basement_exit"],
      ["main gate", "main_gate"],
      ["main_gate", "main_gate"],
    ];
    const zone = zones.find(([needle]) => q.includes(needle));
    const severity = DSA.SEVERITIES.find((level) => q.includes(level));
    const rules = [];
    if (/after[- ]hours\s+person/.test(q)) rules.push("after_hours_person");
    if (/after[- ]hours\s+vehicle/.test(q)) rules.push("after_hours_vehicle");
    if (/loiter/.test(q)) rules.push("loitering");
    if (/battery/.test(q)) rules.push("battery_low");
    if (/altitude/.test(q)) rules.push("altitude_out_of_band");
    if (/burst/.test(q)) rules.push("multi_vehicle_burst");
    if (!zone && !severity && !rules.length) return [];
    return (alerts || [])
      .filter(
        (alert) =>
          (!zone || alert.zone === zone[1]) &&
          (!severity || alert.severity === severity) &&
          (!rules.length || rules.includes(alert.rule))
      )
      .sort(
        (left, right) =>
          DSA.severityRank(left.severity) - DSA.severityRank(right.severity) ||
          String(right.ts).localeCompare(String(left.ts))
      )
      .slice(0, 2);
  }

  async function lookup(kind) {
    if (state.lookups[kind]) return state.lookups[kind];
    const path = kind === "alert" ? DSA.API.alerts : DSA.API.entities;
    try {
      state.lookups[kind] = (await DSA.apiGet(path)) || [];
    } catch (error) {
      state.lookups[kind] = [];
    }
    return state.lookups[kind];
  }

  function genericEvidenceCard(source) {
    return (
      `<article class="evidence-card" data-source-id="${DSA.esc(source.id)}">` +
      `<span class="evidence-kind">${DSA.esc(source.kind || "source")} · ${DSA.esc(
        source.id
      )}</span>` +
      `<h3><a href="${DSA.esc(source.url)}">${DSA.esc(source.title)}</a></h3>` +
      `<p>${DSA.esc(source.snippet || "")}</p></article>`
    );
  }

  function entityEvidenceCard(source, entity) {
    return (
      `<article class="evidence-card" data-source-id="${DSA.esc(source.id)}">` +
      `<span class="evidence-kind">entity · ${DSA.esc(source.id)}</span>` +
      '<span class="media-frame" ' +
      `data-frame-id="${DSA.esc(entity.best_frame_id ?? "")}">` +
      `<img class="evidence-thumb" src="${DSA.esc(entity.thumb_url)}" alt="" loading="lazy">` +
      '<span class="bbox-layer"></span></span>' +
      '<div class="evidence-body">' +
      `<h3>${DSA.esc(DSA.entityTitle(entity))}</h3>` +
      `<p>${DSA.esc(source.snippet || "")}</p>` +
      '<div class="evidence-meta">' +
      `<span>${DSA.esc(DSA.humanize(entity.zone) || "unknown zone")}</span>` +
      `<span class="mono">${DSA.esc(entity.visits)} ${DSA.esc(
        DSA.plural(Number(entity.visits), "visit")
      )}</span></div>` +
      `<a class="btn evidence-open" href="/entities?zone=${encodeURIComponent(
        entity.zone || ""
      )}">Open entity</a></div></article>`
    );
  }

  function zoneEvidenceCard(source, alerts) {
    const rows = (alerts || []).filter((row) => row.zone === source.zone);
    if (!rows.length) return genericEvidenceCard(source);
    const worst = rows
      .slice()
      .sort(
        (left, right) =>
          DSA.severityRank(left.severity) - DSA.severityRank(right.severity) ||
          String(right.ts).localeCompare(String(left.ts))
      )[0];
    return DSA.evidenceCard(worst, {
      sourceId: source.id,
      kindLabel: `zone · ${source.id}`,
    });
  }

  function sourceCard(source, alerts, entities) {
    const refId = Number(source.ref_id);
    if (source.kind === "alert" && Number.isInteger(refId)) {
      const alert = (alerts || []).find((row) => Number(row.id) === refId);
      if (alert) {
        return DSA.evidenceCard(alert, {
          sourceId: source.id,
          kindLabel: `alert · ${source.id}`,
        });
      }
    }
    if (source.kind === "zone") return zoneEvidenceCard(source, alerts);
    if (source.kind === "entity" && Number.isInteger(refId)) {
      const entity = (entities || []).find((row) => Number(row.id) === refId);
      if (entity) return entityEvidenceCard(source, entity);
    }
    return genericEvidenceCard(source);
  }

  function highlightSource(sourceId) {
    const list = $("evidence-list");
    list.querySelectorAll(".evidence-card").forEach((card) => {
      card.classList.toggle("is-highlighted", card.dataset.sourceId === sourceId);
    });
    const target = list.querySelector(`[data-source-id="${sourceId}"]`);
    if (target && target.scrollIntoView) {
      target.scrollIntoView({
        behavior: DSA.prefersReducedMotion() ? "auto" : "smooth",
        block: "nearest",
      });
    }
    if (isNarrow()) setTab("evidence");
  }

  function historyPayload() {
    return state.chat
      .filter(
        (message) =>
          !message.error && (message.role === "user" || message.role === "assistant")
      )
      .map((message) => ({ role: message.role, text: message.text }))
      .slice(-6);
  }

  async function sendQuestion(question) {
    const text = String(question || "").trim();
    if (!text || state.chatBusy) return;

    const history = historyPayload();
    state.chatBusy = true;
    $("chat-send").disabled = true;
    $("chat-input").value = "";
    state.chat.push({ role: "user", text });
    renderChat();
    $("chat-log").setAttribute("aria-busy", "true");
    $("chat-status").textContent = "Thinking…";

    try {
      const data = await DSA.apiPost(DSA.API.assistant, { question: text, history });
      state.chat.push({
        role: "assistant",
        question: text,
        text: (data && data.answer) || "No answer returned.",
        sources: (data && data.sources) || [],
        report: (data && data.report) || null,
        mode: (data && data.mode) || "",
        degraded: (data && data.degraded) || "",
        trace: data && Array.isArray(data.tool_trace) ? data.tool_trace : [],
      });
      renderEvidence((data && data.sources) || [], text);
    } catch (error) {
      state.chat.push({ role: "assistant", text: error.message, error: true, question: text });
    } finally {
      state.chatBusy = false;
      $("chat-send").disabled = false;
      $("chat-log").setAttribute("aria-busy", "false");
      $("chat-status").textContent = "";
      renderChat();
    }
  }

  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    sendQuestion($("chat-input").value);
  });

  $("assistant-tab-chat").addEventListener("click", () => setTab("chat"));
  $("assistant-tab-evidence").addEventListener("click", () => setTab("evidence"));
  window.addEventListener("resize", applyTab);

  renderChatSuggestions();
  renderChat();
  renderEvidence([], "");
  applyTab();

  const initial = DSA.readParams().get("q");
  if (initial) {
    $("chat-input").value = initial;
    sendQuestion(initial);
  }
})();
