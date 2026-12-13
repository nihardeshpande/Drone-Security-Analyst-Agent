"use strict";

/* Experiments: feature-13 sampling and entity-memory results. */

(function () {
  const DSA = window.DSA;
  const $ = (id) => document.getElementById(id);
  if (!$("experiments-fps")) return;

  const state = { experiments: null, loaded: false, loading: false, error: "" };

  function renderExperimentNotRun(container) {
    container.innerHTML = '<p><span class="badge">Not run yet</span></p>';
  }

  function experimentTable(caption, columns, rows) {
    const head = columns
      .map((column) => `<th scope="col">${DSA.esc(column)}</th>`)
      .join("");
    const body = rows
      .map(
        (row) =>
          `<tr${row.total ? ' class="is-total"' : ""}>${row.cells
            .map(
              (cell) =>
                `<td${cell.className ? ` class="${cell.className}"` : ""}>${DSA.esc(cell.text)}</td>`
            )
            .join("")}</tr>`
      )
      .join("");
    return (
      `<div class="experiment-table-wrap"><table class="experiment-table">` +
      `<caption class="sr-only">${DSA.esc(caption)}</caption>` +
      `<thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`
    );
  }

  function renderFpsExperiment(fps) {
    const container = $("experiments-fps");
    if (!fps) {
      renderExperimentNotRun(container);
      return;
    }
    const rows = (fps.rows || []).map((row) => ({
      cells: [
        { text: row.leg },
        { text: row.fps },
        { text: row.frames },
        { text: row.vlm_calls },
        {
          text: row.caught ? "Yes" : "No",
          className: row.caught ? "caught-yes" : "caught-no",
        },
      ],
    }));
    container.innerHTML = experimentTable(
      "Frames, VLM calls and target recall per sampling rate",
      ["Leg", "fps", "Frames", "VLM calls", "Person caught"],
      rows
    );
  }

  function renderMergeExperiment(merge) {
    const container = $("experiments-merge");
    if (!merge) {
      renderExperimentNotRun(container);
      return;
    }
    const strategyClass = {
      stateless: "strategy-stateless",
      stateful: "strategy-stateful",
    };
    const rows = (merge.rows || []).map((row) => ({
      cells: [
        { text: row.target },
        { text: row.strategy, className: strategyClass[row.strategy] || "" },
        { text: row.entities },
        { text: row.visits },
      ],
      total: String(row.target || "").startsWith("all "),
    }));
    container.innerHTML = experimentTable(
      "Stateless and stateful entity counts for leg B's person",
      ["Target", "Strategy", "Entities", "Visits"],
      rows
    );
  }

  const QA_METRICS = [
    ["hit_at_k", "Retrieval hit@6"],
    ["citation_validity", "Citation validity"],
    ["numeric_match", "Numbers match the DB"],
    ["refusal_accuracy", "Refusal accuracy"],
    ["report_link_validity", "Report links"],
    ["injection_safe", "Injection safety"],
  ];

  function renderQaExperiment(qa) {
    const container = $("experiments-qa");
    if (!qa || !qa.summary) {
      renderExperimentNotRun(container);
      return;
    }
    const summary = qa.summary;
    const rows = QA_METRICS.map(([key, label]) => ({
      cells: [
        { text: label },
        { text: `${Math.round(Number(summary[key] || 0) * 100)}%` },
      ],
    }));
    rows.push({
      cells: [
        { text: "Cases passed" },
        { text: `${summary.passed ?? 0} / ${summary.cases ?? 0}` },
      ],
      total: true,
    });
    container.innerHTML = experimentTable(
      "Assistant evaluation metrics",
      ["Metric", "Result"],
      rows
    );
  }

  function renderExperiments() {
    const data = state.experiments;
    const status = $("experiments-status");
    const retry = $("experiments-retry");
    const decision = $("experiments-decision");

    if (state.error) {
      status.textContent = `Results unavailable — ${state.error}`;
      retry.hidden = false;
      return;
    }
    if (!data) return;

    status.textContent = "";
    retry.hidden = true;
    const fps = data.fps;
    const merge = data.merge;
    const qa = data.qa;
    const available = [fps, merge, qa].filter(Boolean).length;
    $("experiments-count").textContent =
      available === 3 ? "Results" : available ? "Partial" : "Pending";
    if (!available) status.textContent = "No experiment results yet.";

    if (fps && fps.decision) {
      decision.textContent = `Chosen sampling: ${fps.decision.fps} fps — ${fps.decision.rationale}`;
      decision.hidden = false;
    } else {
      decision.hidden = true;
    }

    renderFpsExperiment(fps);
    renderMergeExperiment(merge);
    renderQaExperiment(qa);
  }

  async function loadExperiments() {
    if (state.loaded || state.loading) return;
    state.loading = true;
    state.error = "";
    $("experiments-status").textContent = "Loading experiment results…";
    $("experiments-retry").hidden = true;
    try {
      state.experiments = await DSA.apiGet(DSA.API.experiments);
      state.loaded = true;
    } catch (error) {
      state.error = error.message || "Request failed";
    } finally {
      state.loading = false;
      renderExperiments();
    }
  }

  $("experiments-retry").addEventListener("click", () => {
    state.loaded = false;
    state.error = "";
    loadExperiments();
  });

  loadExperiments();
})();
