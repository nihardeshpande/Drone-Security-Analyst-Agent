"use strict";

/* Assistant: RAG answers with citations, sources and report links (feature 21). */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("chat-form")) return;

  const state = { chat: [], chatBusy: false };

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

  function renderChatSuggestions() {
    const box = $("chat-suggestions");
    box.innerHTML = DSA.SUGGESTIONS.map(
      (question) => `<button type="button" class="chip">${DSA.esc(question)}</button>`
    ).join("");
    box.querySelectorAll("button").forEach((button, index) => {
      button.addEventListener("click", () => sendQuestion(DSA.SUGGESTIONS[index]));
    });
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
      return `<a class="cite-ref" href="${DSA.esc(source.url)}" title="${DSA.esc(source.title)}">${id}</a>`;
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

  function sourceDetails(sources) {
    if (!sources || !sources.length) return "";
    const items = sources
      .map(
        (source) =>
          `<li><a href="${DSA.esc(source.url)}">${DSA.esc(source.id)} · ${DSA.esc(source.title)}</a>` +
          `<span class="snippet">${DSA.esc(source.snippet)}</span></li>`
      )
      .join("");
    return (
      `<details class="msg-sources"><summary>Sources used (${sources.length})</summary>` +
      `<ul>${items}</ul></details>`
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
      ? `<a class="btn btn-primary msg-report" href="${DSA.esc(message.report.url)}">Open report</a>`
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
      `${answer}${sourceChips(message.sources)}${sourceDetails(message.sources)}` +
      `${report}${mode}${degraded}${trace}${retry}</div>`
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
    log.scrollTop = log.scrollHeight;
  }

  function historyPayload() {
    return state.chat
      .filter((message) => !message.error && (message.role === "user" || message.role === "assistant"))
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
        text: (data && data.answer) || "No answer returned.",
        sources: (data && data.sources) || [],
        report: (data && data.report) || null,
        mode: (data && data.mode) || "",
        degraded: (data && data.degraded) || "",
        trace: data && Array.isArray(data.tool_trace) ? data.tool_trace : [],
      });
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

  renderChatSuggestions();
  renderChat();
})();
