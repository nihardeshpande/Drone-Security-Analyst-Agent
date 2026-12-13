"use strict";

/* Assistant: the feature-10 chat, preserved on its own page. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("chat-form")) return;

  const state = { chat: [], chatBusy: false };

  function renderChatSuggestions() {
    const box = $("chat-suggestions");
    box.innerHTML = DSA.SUGGESTIONS.map(
      (question) => `<button type="button" class="chip">${DSA.esc(question)}</button>`
    ).join("");
    box.querySelectorAll("button").forEach((button, index) => {
      button.addEventListener("click", () => sendQuestion(DSA.SUGGESTIONS[index]));
    });
  }

  function renderChat() {
    const log = $("chat-log");
    if (!state.chat.length) {
      log.innerHTML = '<p class="chat-empty">Ask a question to start.</p>';
      return;
    }

    log.innerHTML = state.chat
      .map((message, index) => {
        const retry = message.error
          ? `<button type="button" class="btn btn-ghost msg-retry" data-retry="${index}">Retry</button>`
          : "";
        const trace = message.trace ? `<span class="msg-trace mono">${DSA.esc(message.trace)}</span>` : "";
        return `<div class="msg msg-${DSA.esc(message.role)}${message.error ? " msg-error" : ""}">${DSA.esc(message.text)}${trace}${retry}</div>`;
      })
      .join("");

    log.querySelectorAll(".msg-retry").forEach((button) => {
      button.addEventListener("click", () => {
        const message = state.chat[Number(button.dataset.retry)];
        if (message && message.question) sendQuestion(message.question);
      });
    });
    log.scrollTop = log.scrollHeight;
  }

  async function sendQuestion(question) {
    const text = String(question || "").trim();
    if (!text || state.chatBusy) return;

    state.chatBusy = true;
    $("chat-send").disabled = true;
    $("chat-input").value = "";
    state.chat.push({ role: "user", text });
    renderChat();
    $("chat-status").textContent = "Thinking…";

    try {
      const data = await DSA.apiPost(DSA.API.qa, { question: text });
      state.chat.push({
        role: "assistant",
        text: (data && data.answer) || "No answer returned.",
        trace: data && Array.isArray(data.tool_trace) ? data.tool_trace.join(" · ") : "",
      });
    } catch (error) {
      state.chat.push({ role: "assistant", text: error.message, error: true, question: text });
    } finally {
      state.chatBusy = false;
      $("chat-send").disabled = false;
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
