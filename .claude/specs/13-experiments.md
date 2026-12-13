# 13 — experiments

**Feature:** 13 · **Name:** experiments · **Tier:** wow · **Status:** implemented (2026-12-13)

## Overview

**Purpose.** Run the two offline spikes that justify the pipeline's sampling and entity-memory choices: 1/2/4 fps recall-vs-cost on the sub-second person in legs B/C, and stateless vs stateful entity merging on leg B's person. Commit the measured numbers and render them as tables in the dashboard's Experiments tab, which feature 12 currently ships as an honest "not run yet" shell.

**Problem.** The project samples at a hard-coded 2 fps (`app/config.py: FPS = 2`) and merges detections with a zone + time-window rule (`ENTITY_MERGE`), but neither choice has evidence attached. A reviewer cannot tell whether 1 fps would miss the person visible for under a second, whether 4 fps buys any recall, or what a merge without temporal linking would report for the same person. The Experiments tab says "Not run yet" because no numbers exist.

**Expected outcome.** `python -m scripts.run_experiments` ingests and captions legs B/C at 1 and 4 fps in isolated scratch data dirs (2 fps is read from the committed baseline), measures frames, VLM calls and whether the target person is caught, computes stateless and stateful merge counts on leg B's person, and writes both result payloads to a new `experiment_results` table in the committed `data/droneops.db`. `GET /api/experiments` serves them as plain JSON; the Experiments tab renders a 6-row sampling table (with the chosen rate and rationale) and a merge-comparison table, falling back to "Not run yet" when a payload is absent. `pytest -q` stays green and no existing endpoint, row count or runtime dependency changes.

## Scope

**Included**
- `app/config.py`: an additive `EXPERIMENTS` block — tested rates, legs, recall target windows, merge targets and the recorded sampling decision; a comment on `FPS` pointing at the spike.
- `scripts/ingest_frames.py`: an `--fps INT` override (default `FPS = 2`) threaded through frame counting, timestamps, ffmpeg extraction and the per-leg count check, so the spike can extract at 1 and 4 fps without editing config. Existing 2 fps behaviour and CLI are unchanged.
- `scripts/run_experiments.py` (new): resumable offline spike. Ingests + captions 1/4 fps legs B/C into per-fps scratch dirs, measures recall vs cost, reads the 2 fps baseline from the committed DB, computes stateless/stateful merge counts from committed detections, writes both payloads to SQLite, and prints a summary table. `--experiment all|fps|merge` (default `all`), `--data-dir`, `--scratch-dir`, `--fps`/`--legs` filters not required.
- `app/db.py`: idempotent DDL for `experiment_results`.
- `app/routers/experiments.py` (new) + one import/include line in `app/main.py`: `GET /api/experiments`, plain JSON, read-only.
- `app/static/index.html`: Experiments tab body gains result-table containers, a decision line, status/Retry nodes and ids; the two cards keep their headings and "Not run yet" empty state.
- `app/static/app.js`: `API.experiments`, a lazy loader fired on first Experiments tab activation, cached response, tables/decision renderer, loading/empty/error/Retry states.
- `app/static/styles.css`: table/scroll and result-state styles using the existing tokens.
- `.gitignore`: `data/experiments/` (scratch frames/DBs/videos are never committed).
- Tests: new `tests/test_run_experiments.py` and `tests/test_experiment_api.py`; updates to `tests/test_ingest_frames.py` and `tests/test_dashboard.py`.
- One-time real run on the laptop; the committed `data/droneops.db` gains two `experiment_results` rows.

**Excluded**
- Detection-box accuracy (feature 13's features.md text is the fps + merge spike only; boxes remain gated and absent). No bbox crop, overlay, IoU scoring, tracking or re-ID.
- Per-frame or per-object ground truth annotation, video review tooling, or a human-labelling UI. Recall uses config-pinned time windows.
- Changing the committed 2 fps frames/detections/entities/alerts/events. The spike runs in scratch dirs; the committed dataset is untouched. If the decision changes `FPS`, regenerating the committed data is a separate follow-up (see FR-11).
- A chart, CSV export, filtering or history of experiment runs. The tab shows the latest payload per experiment.
- Any runtime VLM/LLM call, ffmpeg import in `app/`, new runtime package, build step or browser storage.
- Re-running feature 12's map/charts/replay/scenario work, or changing any existing endpoint shape.

**Constraints**
- 2 fps baseline comes from the committed DB (34 B + 23 C frames, one `vlm_cache` row per frame); only 1 and 4 fps are freshly captioned. This keeps the spike to ~145 paid calls instead of ~202 and reuses the already-reviewed baseline.
- Scratch data dirs are `data/experiments/fps1/` and `data/experiments/fps4/`, one DB + frames + thumbs + video copy each; `data/experiments/` is gitignored. The committed `data/` is read-only during the spike.
- Recall is a time-window measure, not identity tracking: a target is caught when a `person` detection has `video_offset` inside the configured window. Windows are fixed in config so every run is comparable and reproducible.
- The spike is deterministic given the cached VLM output: result rows are stable across re-runs; `generated_at` is the only changing field.
- `app/` gains only DDL, config and a thin SELECT router — no imports of `scripts/` or network code.
- The Experiments tab must remain static-export friendly: one plain GET returning JSON; no POST, no server state.

**Dependencies on other features**
- **Feature 2 (vlm-captioning-cache)** — implemented and merged: `scripts/run_vlm.run_leg`, the content-hash cache and `detections` rows are reused; the spike never re-captions a cached frame.
- **Feature 5 (entity-memory)** — implemented and merged: `ENTITY_MERGE` thresholds and the `scripts/build_entities` pure helpers (`bucket_color`, `segment`) define the stateful comparison.
- **Feature 1 (frame-ingest)** — implemented and merged; this feature adds its missing `--fps` override.
- **Feature 8 (rest-api)** — implemented on the base branch; supplies the router/dependency pattern used by `/api/experiments`.
- **Feature 12 (dashboard-wow)** — implemented on the base branch (branch tip `feature/12-dashboard-wow`), spec draft and not merged to main; it owns the Experiments tab shell this feature fills. No new tab or route is invented.
- **Feature 14 (export-static)** — a later consumer: `/api/experiments` is a plain GET so its export works unchanged.
- Branch note: local `main` (57d6cbd) is 18 commits behind and checked out in the separate worktree `D:/Flytbase-03`; this branch is cut from the current feature-12 tip, which is also `origin/feature/12-dashboard-wow`, so the spec sits with the implemented code and the feature-13 tab shell.

## Assumptions and design decisions

- **Baseline from committed data.** The 2 fps run already exists and is the deployed artifact; re-captioning it would spend calls to reproduce identical rows. Its frames, calls and caught flag are computed from `frames`/`vlm_cache`/`detections`.
- **Scratch, not regeneration.** Re-extracting frames into `data/` would clobber the committed 2 fps files and every downstream count. Per-fps scratch dirs isolate the spike; only the two result rows are committed.
- **Time-window recall.** Without labelled boxes, "caught" is the honest, reproducible question: does the run produce at least one person detection at the moment the target is visible? Windows are derived from the clip facts and the committed detections: B's second (top-left) person at 16.0 s; C's sub-second person seen only at 8.5 s at 2 fps. They live in config so they can be adjusted once after a 4 fps review without touching code.
- **Results in SQLite, not a JSON file.** The project convention is plain JSON endpoints over SQLite, and feature 14 dumps endpoints. Two rows in `experiment_results` keep that contract and avoid a new file-serving path.
- **Decision rule, not taste.** The chosen rate is the lowest tested fps that catches every target caught by any tested rate; 2 fps is therefore expected to win (1 fps misses C's 8.5 s person, 4 fps doubles cost with no extra recall). The rule is encoded in the script and the outcome is recorded in config.
- **Lazy tab fetch.** The Experiments tab fetches on first activation (and caches), so the Mission-control load path and its existing request count are unchanged.

## User stories

- **US-1 (reviewer, sampling evidence):** As a reviewer I can see whether lower or higher sampling rates catch the sub-second person, and what each costs. *Acceptance:* the Experiments tab shows six rows — B/C × 1/2/4 fps — with frames, VLM calls and caught/not; the 2 fps row matches the committed data; the decision line names the chosen rate.
- **US-2 (reviewer, merge evidence):** As a reviewer I can see what stateless merging would have reported for leg B's person. *Acceptance:* the merge table shows stateless vs stateful entities and visits for the sustained and brief persons plus totals, with a concrete difference (e.g. 5 vs 1 visits for the sustained person).
- **US-3 (developer):** As the developer I can re-run the spike without paying twice. *Acceptance:* a second `python -m scripts.run_experiments` run makes zero new VLM calls in the scratch DBs and rewrites identical rows; the committed frames/detections/entities counts are unchanged.
- **US-4 (deployer):** As the deployer the results survive with no key. *Acceptance:* after the one-time run and commit, `GET /api/experiments` serves both payloads from `data/droneops.db`; the page works with no `GEMINI_API_KEY`/`OPENROUTER_API_KEY` and no runtime VLM import.
- **US-5 (dashboard, feature 12 tab):** As the Experiments tab I consume one read-only JSON payload and render tables without changing my other view. *Acceptance:* the tab shows loading, results, empty ("Not run yet") and error/Retry states; Mission control, How-it-works and all existing panels are untouched.

## Functional requirements

- **FR-1 Experiment config.** `app/config.py` gains:
  ```python
  EXPERIMENTS = {
      "fps": (1, 2, 4),
      "legs": ("B", "C"),
      "fps_targets": {
          "B": {"window_sec": (15.75, 16.25), "label": "second person (top-left)"},
          "C": {"window_sec": (8.25, 8.75),  "label": "sub-second person"},
      },
      "merge": {
          "leg": "B",
          "kind": "person",
          "targets": (
              {"label": "sustained person", "window_sec": (0.0, 2.5)},
              {"label": "brief person",     "window_sec": (15.5, 17.0)},
          ),
      },
      "decision": {"fps": 2, "rationale": "<filled from the measured run>"},
  }
  ```
  The `FPS` assignment gains a comment naming the experiment (`# confirmed by feature 13: ...`). Windows are inclusive on both ends and measured in `video_offset` seconds from leg start.
- **FR-2 Ingest fps override.** `scripts/ingest_frames.py` accepts `--fps INT` (default `FPS`; reject `< 1` via argparse `type`/validation, exit 2). The value threads through `expected_frame_count`, `frame_timestamp`, `build_frame`, `extract_frames` (the ffmpeg `fps={fps}` filter) and `ingest_leg`; the count check and `VIDEO_OFFSET = index / fps` use it. With no flag, output is byte-identical to today's 2 fps run. Existing CLI flags, exit codes and the `(leg, video_offset)` upsert are unchanged.
- **FR-3 Scratch isolation.** `scripts/run_experiments.py` runs fresh 1/4 fps work in `<scratch>/fps{fps}/` (default `data/experiments/`), each with its own `droneops.db`, `frames/`, `thumbnails/` and `videos/`. It calls `scripts.ingest_frames.main(["--leg", leg, "--fps", str(fps), "--data-dir", dir])` and `scripts.run_vlm.run_leg` against that DB. It never opens the committed DB for writing during the fps phase and never writes rows into the committed `frames`/`detections`/`vlm_cache` tables. `data/experiments/` is added to `.gitignore`.
- **FR-4 FPS measurement.** For each leg in `EXPERIMENTS["legs"]` and each fps in `EXPERIMENTS["fps"]`:
  - `frames` = `COUNT(*) FROM frames WHERE leg = ?` in that rate's DB.
  - `vlm_calls` = `COUNT(*) FROM vlm_cache` joined to the leg's frames (one cache row per original call; stable across re-runs and equal to a fresh run's call count).
  - `person_detections` = count of `kind = 'person'` detections whose `video_offset` is inside the leg's `fps_targets.window_sec`.
  - `caught` = `person_detections > 0`.
  - Any `stats["failed"] > 0` aborts that leg (exit 1, no fps payload written); extraction count mismatch is an `IngestError` and aborts the same way. Re-running resumes from the cache (zero new calls for cached frames).
  - Row shape: `{"leg": "B", "fps": 1, "frames": 18, "vlm_calls": 18, "person_detections": 0, "caught": true, "target": "second person (top-left)"}`. Rows are ordered by `legs`, then `fps` ascending (six rows).
- **FR-5 Merge measurement.** From the committed `detections` (no VLM, no new rows) for `EXPERIMENTS["merge"].leg` and `kind`:
  - **stateful** = the shipped rule: group by `(zone, kind, bucket_color)` and call `scripts.build_entities.segment(detections, ENTITY_MERGE["merge_gap_sec"], ENTITY_MERGE["visit_gap_sec"])`; each returned entity has `visits`.
  - **stateless** = no temporal linking: every detection is its own entity with `visits = 1`.
  - Each entity is attributed to the first target whose `window_sec` contains its first detection's `video_offset`; entities outside every target count only in the totals.
  - Row shape: `{"leg": "B", "target": "sustained person", "strategy": "stateless", "entities": 5, "visits": 5}`; rows ordered by target (config order, then "all person detections"), then strategy (`stateless`, `stateful`). The totals row is target `all person detections`. Deterministic across re-runs.
- **FR-6 Result storage.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE TABLE IF NOT EXISTS experiment_results (
      experiment TEXT PRIMARY KEY CHECK (experiment IN ('fps','merge')),
      result_json TEXT NOT NULL,
      generated_at TEXT NOT NULL
  );
  ```
  The script writes both payloads in one transaction (`INSERT … ON CONFLICT(experiment) DO UPDATE`), verifies each stored string parses back to the computed dict, then commits and checkpoints WAL. Payloads:
  ```json
  {"rows": [...], "decision": {"fps": 2, "rationale": "..."}}
  {"rows": [...]}
  ```
  `generated_at` is a UTC ISO-8601 string. Only the two `experiment_results` rows change in the committed DB.
- **FR-7 Decision rule.** For the fps payload, `decision.fps` is the lowest tested rate whose caught-target set equals the union of caught-target sets across all tested rates (union empty → keep the current `FPS` and say no target was caught). `decision.rationale` cites the measured contrast (frames/calls and missed targets). The script prints the recommendation; the developer records it in `EXPERIMENTS["decision"]` and, if different from 2, in `FPS` (see FR-11 and the edge cases).
- **FR-8 Endpoint.** `app/routers/experiments.py` defines `GET /experiments` with `Depends(get_conn)`, included under `/api` in `app/main.py`. It selects both rows and returns:
  ```json
  {
    "generated_at": "2026-06-13T09:15:00.000Z",
    "fps": {"rows": [...], "decision": {...}},
    "merge": {"rows": [...]}
  }
  ```
  Missing rows are `null`; with no rows at all: `{"generated_at": null, "fps": null, "merge": null}`. No query parameters, auth, writes or server state; `generated_at` is the max stored timestamp.
- **FR-9 Experiments tab.** `#view-experiments` keeps its two cards and heading; adds `#experiments-count` (pill: `Results`, `Partial`, or `Pending`), `#experiments-status` (`role="status"`), `#experiments-fps`, `#experiments-merge`, `#experiments-decision` and `#experiments-retry` (hidden button). On first activation of the Experiments tab, `app.js` fetches `API.experiments` once (cached in `state.experiments`) and:
  - renders the fps table with columns Leg · fps · Frames · VLM calls · Person caught, rows in payload order; a cell carrying the caught flag reads `Yes`/`No` and also sets an `aria-label`/`title`;
  - renders the merge table with columns Target · Strategy · Entities · Visits;
  - renders `#experiments-decision` as `Chosen sampling: {fps} fps — {rationale}`;
  - replaces a null experiment's card body with the existing `Not run yet` badge and no table; when both are null the status reads `No experiment results yet`;
  - loading = `Loading experiment results…`; error = `Results unavailable` with `#experiments-retry` calling the loader again.
  No number, fps or row is hardcoded in HTML/JS; all values come from the payload. Values are inserted with `esc()`/`textContent`; tables use `<table>` + `<caption class="sr-only">` + `<th scope="col">` and sit in a horizontally scrollable wrapper.
- **FR-10 No regressions.** Existing `/api/*` routes, response shapes, `/media` Range behaviour and committed row counts (106 frames, 550 detections, 22 entities, 14 alerts, 22 events) are unchanged; `/api/kpis` reports the same counts before and after. `app/` still imports no `scripts/`, ffmpeg or network code; no runtime package or build step is added; all new data access is a read-only GET.
- **FR-11 Sampling decision recorded.** After the real run, `EXPERIMENTS["decision"]` contains the measured choice and a rationale citing numbers, and `FPS == EXPERIMENTS["decision"]["fps"]` (asserted in tests when a result row exists). If a rate other than 2 wins, the spec's one-time data regeneration is called out as the follow-up (`FPS` change alone would contradict the committed 2 fps frames); the result row still records the finding. The `FPS` comment points at the spike.
- **FR-12 CLI and summary.** `python -m scripts.run_experiments [--experiment all|fps|merge] [--data-dir PATH] [--scratch-dir PATH]`. Default `all`: fps needs a VLM key (fail fast with the `scripts.run_vlm` message), merge runs without one. It prints the fps table (leg, fps, frames, calls, caught), the merge table, the decision, and `experiments: fps + merge written` (or which part failed). Exit codes follow the project convention: 0 ok, 1 validation/runtime failure, 2 argparse.

## Non-functional requirements

- **Cost:** ~145 fresh VLM calls (1 fps B/C = 18 + 12; 4 fps B/C = 69 + 46) on OpenRouter `qwen/qwen4-35b-a3b`, roughly 20–30 minutes at ~5–10 s/frame and cents of spend; the 2 fps baseline uses zero new calls. Scratch caches make re-runs free.
- **Determinism:** identical committed input ⇒ identical result rows and decisions; only `generated_at` changes. The endpoint reflects stored rows byte-for-byte.
- **Reliability:** scratch writes are transactional per frame (feature 2); a crash resumes at the first uncached frame; a failed frame aborts the fps payload rather than reporting a false recall. The merge phase is a single deterministic read.
- **Performance:** `/api/experiments` is two row selects (milliseconds); the tab makes one request when first opened; no polling.
- **Maintainability:** rates, legs, windows and the decision live in `app/config.py`; the spike reuses `run_leg`, `segment`, `bucket_color` and the ingest CLI rather than duplicating them. Measurement functions are pure and testable without ffmpeg or a key.
- **Static-export friendliness:** plain GET JSON with no state; feature 14 can dump `/api/experiments` unchanged.

## Flow

1. Developer runs `python -m scripts.run_experiments` once on the laptop, with a VLM key in `.env`.
2. For each leg B/C and rate 1/4 fps: ingest into `data/experiments/fps{fps}/` with `--fps`; caption uncached frames with `run_leg`; count frames, calls and target-window person detections; compute `caught`.
3. For 2 fps: read the same numbers from the committed DB (`frames`, `vlm_cache`, `detections`) — no calls.
4. Compute the decision (lowest rate with full recall) and the merge comparison (stateless vs stateful entities/visits on leg B's person, per target and totals) from committed detections.
5. Write `fps` and `merge` payloads to `experiment_results` in `data/droneops.db`, print the tables, checkpoint and close.
6. Developer records the decision in `EXPERIMENTS["decision"]` (and `FPS` if it changed to a different rate with a regeneration follow-up note), runs `pytest -q`, and commits `data/droneops.db` plus code/tests.
7. At runtime, opening the Experiments tab fetches `GET /api/experiments` once and renders the two tables and the decision; with no rows the shell still shows "Not run yet".

## Edge cases and error handling

- **Missing VLM key:** fps phase exits 1 before any ingest/calls with `OPENROUTER_API_KEY not set — create .env (see README)`; `--experiment merge` still succeeds and writes only the merge row.
- **Frame caption failure:** `stats["failed"] > 0` aborts that leg's fps run, prints the failing frames, and writes no fps payload (a previously stored fps payload stays untouched); the merge row may still be written.
- **Extraction count mismatch / missing clip:** `ingest_frames` raises; the leg aborts with its message and no fps payload. Empty scratch dirs are safe to delete and re-run.
- **Re-run after a partial run:** scratch DB cache returns zero calls for completed frames; only missing frames are captioned. Idempotent upsert replaces result rows; row contents (except `generated_at`) are identical.
- **Duplicate frame content:** content hashes dedupe calls; `frames` may exceed `vlm_calls`. Both are reported as measured, not assumed equal.
- **Target window between samples (e.g. C at 1 fps):** no person detection falls inside `(8.25, 8.75)`; `caught = false`, which is the measurement, not an error.
- **Person outside the window / vehicle inside it:** excluded from `person_detections`; only `kind = 'person'` counts.
- **No person detections on a leg at a rate:** `caught = false`, row still reported.
- **Union of caught targets empty:** decision keeps the current `FPS` and the rationale states no target was caught; the tables still render.
- **Decision picks a rate other than 2:** config records it and `FPS` changes only together; regenerating the committed frames/detections/entities is a follow-up task (not silently mixed into this feature's commit).
- **Empty/missing result rows:** endpoint returns nulls; the tab shows `Not run yet` per card and `No experiment results yet` overall. No 404 or blank panel.
- **DB absent at request time:** `get_conn` raises 503 like every other endpoint; the tab shows its error + Retry.
- **Stale scratch dir from a different config:** `extract_frames` deletes `{leg}_*.jpg` before writing; per-fps dirs prevent cross-rate mixing. Frames for legs not re-run remain but are not measured.
- **Table overflow at 360 px:** the wrapper scrolls horizontally inside the panel; the page itself never scrolls sideways.

## Testing requirements

**Unit — pure measurement (no DB, no network, no ffmpeg)**
- `test_fps_targets`: B's window contains 16.0 and excludes 16.5; C's window contains 8.5 and excludes 8.0/9.0.
- `test_caught`: a person detection at 8.5 → `True`; at 8.0 → `False`; a vehicle at 8.5 → `False`; empty list → `False`.
- `test_decision_rule`: caught sets `{1: {"B"}, 2: {"B","C"}, 4: {"B","C"}}` → 2; all rates catch both → 1; only 4 catches C → 4; empty union → current `FPS`.
- `test_merge_counts`: synthetic leg B person detections at 0, 0.5, 1.0, 1.5, 2.0 and 16.0, 16.5 with a 4 s merge gap and 2 s visit gap → stateful 2 entities / 2 visits (sustained 1/1, brief 1/1); stateless 7 entities / 7 visits (sustained 5/5, brief 2/2); totals 2/2 vs 7/7.
- `test_payload_order`: fps rows ordered B, C × 1, 2, 4; merge rows ordered by target then `stateless`, `stateful`.

**Integration — tmp DB and fake detector**
- `test_ingest_fps_override`: `main(["--leg", "C", "--fps", "4", "--data-dir", tmp])` → 45–46 frames, offsets exactly `i / 4`, timestamps stepping 0.25 s, thumbs matching; the default (no flag) still yields the 2 fps counts.
- `test_fps_measurement_fake_detector`: seed a scratch DB with frames at 1 fps and 2 fps (dummy JPEG bytes on disk) and a `FakeDetector` returning a person detection only for the frame nearest 8.5 s; measure C → 1 fps `caught = False`, 2 fps `caught = True`, frames/calls recorded from `run_leg`.
- `test_merge_only_needs_no_key`: `main(["--experiment", "merge", "--data-dir", tmp])` with no env key → 0, one `merge` row, no `fps` row, no network.
- `test_results_roundtrip`: run the merge phase → `experiment_results` has exactly one `merge` row whose `result_json` parses and equals the computed payload; a second run leaves identical contents.
- `test_no_committed_writes`: snapshot committed frame/detection/entity counts, run the fake-detector fps phase against a tmp data dir, and assert the committed counts are unchanged.

**Contract — `tests/test_experiment_api.py` (TestClient, seeded DB)**
- `test_experiments_empty`: `init_db` on a tmp DB (no rows) → `200`, `{"generated_at": null, "fps": null, "merge": null}`.
- `test_experiments_populated`: insert one fps and one merge payload → JSON keys match, payloads round-trip, `generated_at` is the max of the stored timestamps.
- `test_experiments_is_read_only`: the request writes no rows (counts unchanged).
- `test_experiments_matches_config_decision`: with a stored fps payload, `payload.decision.fps == EXPERIMENTS["decision"]["fps"] == FPS` after the recorded real run.

**Dashboard — `tests/test_dashboard.py` (updated)**
- Add `experiments-count`, `experiments-status`, `experiments-fps`, `experiments-merge`, `experiments-decision`, `experiments-retry` to `PANEL_IDS`; add `/api/experiments` to `API_PATHS`.
- Keep the existing `Not run yet` body assertion; add state copy `Loading experiment results`, `No experiment results yet`, `Results unavailable` to the states test.
- Assert `app.js` contains a `getExperiments`/`loadExperiments` path and no hardcoded result numbers or `innerHTML` of payload data without `esc(`.
- Keep tab/map/source-contract and self-containment tests green.

**Regression**
- `pytest -q` green; no existing API test changes; `/api/kpis` counts unchanged; feature-11 deploy tests still pass (no new runtime package/build).

## Implementation plan

1. **Config + schema + fps override.** Add `EXPERIMENTS` and the `FPS` comment; add `experiment_results` DDL; add `--fps` to ingest and thread it through. Verify: `pytest tests/test_ingest_frames.py tests/test_build_entities.py -q`; a manual `--leg C --fps 4` extraction has 45–46 frames.
2. **Measurement + merge phase.** Implement target/caught/decision and stateless/stateful counters, payload builders and the DB upsert; wire `--experiment merge`. Verify: new unit tests and `python -m scripts.run_experiments --experiment merge` writes the merge row with the expected 5/1 and 2/1 contrast.
3. **FPS phase.** Implement scratch ingest + `run_leg` + measurement, caching and abort rules. Verify: fake-detector integration tests; a real `--experiment fps` run on B/C at 1/4 fps completes with no failures and prints six measured rows.
4. **Endpoint.** Add the router and include it. Verify: `pytest tests/test_experiment_api.py -q`; `curl /api/experiments` returns both payloads.
5. **Experiments tab.** Add the HTML ids, CSS and lazy loader/tables/states. Verify: `pytest tests/test_dashboard.py -q`; the tab renders both tables locally and falls back to "Not run yet" with an empty DB copy.
6. **Real run, decision and commit.** Run the full spike once; record the decision in config; run `pytest -q`; confirm committed frame/detection/entity/alert/event counts unchanged; commit the code, tests and `data/droneops.db` (implementation task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/13-experiments.md` exists with every section above.
- [x] `python -m scripts.run_experiments` reports six fps rows (B/C × 1/2/4) with fps, frames, VLM calls and caught/not; the 2 fps row matches the committed DB and makes no new calls.
- [x] The fps rows are reproducible by SQL against the committed/scratch DBs; `1 fps` vs `2 fps` vs `4 fps` numbers are reported rather than asserted, and the decision follows FR-7.
- [x] The merge table shows stateless vs stateful entities and visits for leg B's sustained and brief persons plus totals, with a concrete difference (sustained 5 vs 1, brief 2 vs 1, totals 7 vs 2).
- [x] `EXPERIMENTS["decision"]` names the chosen rate with a numeric rationale; `FPS` matches it; the `FPS` comment names the experiment.
- [x] `experiment_results` holds exactly the `fps` and `merge` rows; committed `frames` (106), `detections` (550), `entities` (22), `alerts` (14) and `events` (22) are unchanged.
- [x] `GET /api/experiments` returns `{generated_at, fps, merge}` with nulls for absent experiments; it is a read-only plain GET and `/api/kpis` is unchanged.
- [x] The Experiments tab renders both tables and the decision from the payload; loading, `Not run yet`, `No experiment results yet` and error/Retry states work; no values are hardcoded.
- [x] The tab is fetched lazily on first activation, cached, keyboard/assistive readable, and does not overflow at 360 px.
- [x] `pytest -q` is green, including updated ingest, dashboard and new experiment tests; no feature-2/5/8/9/12 endpoint, test or committed row regressed.
- [x] `app/` imports no `scripts/`, ffmpeg or network code; no runtime package, key or build step is added; the page works with no VLM key.
- [x] `data/experiments/` is gitignored and not committed; only `data/droneops.db` changes in `data/`.
- [x] Detection boxes remain absent and no accuracy is claimed.

## UI/UX

**Experiments tab.** The feature-12 tab bar and layout stay as-is. The two cards become result cards:

1. **Sampling rate vs. the sub-second person** — the card text stays, the `Not run yet` badge is replaced (when results exist) by a table: `Leg | fps | Frames | VLM calls | Person caught`; caught cells read `Yes`/`No` with a severity-neutral badge (`Yes` accent, `No` muted). Below it, `Chosen sampling: {fps} fps — {rationale}` in the mono/muted line.
2. **Stateless vs. stateful entity merging** — table: `Target | Strategy | Entities | Visits`, with the totals row visually separated by a top border. A one-line note states both counts come from the same leg B detections.
3. **Count pill** — `Results` when both payloads exist, `Partial` when one, `Pending` when none.
4. **Status** — a polite live region for loading/errors; the Retry button appears only on error.

**States.** Loading: `Loading experiment results…` with the existing skeleton language. Empty: each card keeps `Not run yet`; the status reads `No experiment results yet`. Error: `Results unavailable` + `Retry`. Success: tables + decision. No chart, no map, no playback interaction on this tab.

**Responsive and tone.** `.experiment-grid` already stacks below 900 px; each table sits in an `overflow-x:auto` wrapper so 360 px has no page-level scroll. Dark mission-control tokens only; mono for fps/counts, sans for labels; severity-free palette (accent for `Yes`, muted for `No`); no new fonts or colors.

## Backend / API contract

| Method | Route | Request | Response |
|---|---|---|---|
| GET | `/api/experiments` | none | `200` JSON `{generated_at, fps, merge}` |

```json
{
  "generated_at": "2026-06-13T09:15:00.000Z",
  "fps": {
    "rows": [
      {"leg": "B", "fps": 1, "frames": 18, "vlm_calls": 18, "person_detections": 0, "caught": true, "target": "second person (top-left)"}
    ],
    "decision": {"fps": 2, "rationale": "1 fps misses the leg C sub-second person; 2 fps catches every target with half of 4 fps's calls."}
  },
  "merge": {
    "rows": [
      {"leg": "B", "target": "sustained person", "strategy": "stateless", "entities": 5, "visits": 5}
    ]
  }
}
```

- No query parameters, auth, cookies or writes. `fps`/`merge` are `null` when absent; `generated_at` is `null` when neither exists.
- Errors: `503 {"detail": "database not initialized"}` when the DB is missing (shared `get_conn`); the tab renders any non-2xx `detail` with Retry.
- Existing routes are unchanged; the new route is additive and static-export friendly.

## Data model

New table in `data/droneops.db`, created by the existing idempotent `init_db`:

```sql
CREATE TABLE IF NOT EXISTS experiment_results (
    experiment TEXT PRIMARY KEY CHECK (experiment IN ('fps','merge')),
    result_json TEXT NOT NULL,
    generated_at TEXT NOT NULL
);
```

Two rows (`fps`, `merge`) written only by `scripts/run_experiments.py`; the runtime only SELECTs. No migration of existing tables; `frames`, `detections`, `vlm_cache`, `telemetry`, `entities`, `entity_sightings`, `alerts` and `events` are unchanged. Payload JSON is validated on write (parse-back equality) and stored as UTF-8 text.

## Security considerations

No user input reaches the script, query or renderer: the endpoint takes no parameters, and every rendered string originates from committed JSON generated from project-owned data and config. Tables are built with escaped/`textContent` values; no raw `innerHTML` of payload data; no `eval`/`new Function`; no new external host. The scratch and committed DBs contain only frame metadata and captions already committed; no secrets, keys or filesystem paths are exposed. The API remains read-only; the only write is the offline spike.

## External services and cost/rate limits

- **OpenRouter `qwen/qwen4-35b-a3b`** (the offline vision model from feature 2): ~145 fresh calls for 1/4 fps B/C (30 + 115), ~5–10 s each, roughly 20–30 minutes and cents of spend; the 2 fps baseline costs nothing. Per-frame caching in scratch DBs makes re-runs free; the script is resumable and respects the existing `VLM["requests_per_minute"]` pacing.
- **No runtime spend:** the deployed app reads the committed `experiment_results` rows; it makes no VLM/LLM/network call and needs no key.
- **No new browser dependency, map/tile API, storage service or Render setting.** The tab is one extra GET and two small tables.
