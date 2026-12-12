# 02 — vlm-captioning-cache

**Feature:** 2 · **Name:** vlm-captioning-cache · **Tier:** core · **Status:** implemented (2026-12-12); vision pass runs on OpenRouter `qwen/qwen4-35b-a3b` (Gemini Flash retired / 73 s per frame — see External services)

## Overview

**Purpose.** Run one offline Gemini Flash vision pass over every extracted frame, producing a one-sentence caption and structured detections (person/vehicle, label, color, bbox, conf), cached in SQLite so the result is computed exactly once and never re-requested.

**Problem.** Downstream features need per-frame semantics: search (4) indexes captions, entities (5) and rules (6) consume detections, the dashboard (9) shows synced captions. Gemini is a metered external API — every frame must be captioned exactly once, offline, and the result committed so the deployed app never calls Gemini.

**Expected outcome.** `python -m scripts.run_vlm` captions all ~106 frames (A 49, B 34, C 23), writes `vlm_cache` + `detections` rows to `data/droneops.db`, and a second run makes zero VLM calls. Leg A detections include the white/grey cars; leg B the black car and both persons; leg C the red car and the worker.

## Scope

**Included**
- `scripts/run_vlm.py`: VLMDetector (Gemini Flash call + response parsing), batched and resumable frame loop, cache read/write, CLI.
- `app/perception.py`: `Detection` / `PerceptionResult` dataclasses, `Perception` protocol, `TextDetector` (scripted-text scenarios), shared parsing/validation helpers. Pure Python, no network, no VLM SDK import.
- `app/db.py`: idempotent DDL for `vlm_cache` and `detections` tables (added to `SCHEMA`).
- `app/config.py`: `VLM` settings block (model, RPM, retries, prompt temperature) and scripted-text keyword lists.
- Tests: unit tests for parsing/caching logic and a fake-detector integration test. No test ever calls Gemini.

**Excluded**
- FTS5 indexing (feature 4), entity merging (5), rules (6), the scripted pytest scenarios themselves (feature 7 — this feature only supplies TextDetector), API endpoints (8), live Gemini phrasing in the QA agent (10).
- Any VLM call from `app/` or from the deployed runtime. The Gemini SDK goes in `requirements-dev.txt`, never `requirements.txt`.
- Re-prompting/tuning for detection-box accuracy experiments (feature 13); the committed prompt just has to pass the per-leg acceptance checks.

**Constraints**
- Cache key is the SHA-256 of the frame image file bytes; a cached hash is never re-sent to Gemini.
- `app/` must not import the Gemini SDK, `scripts/`, or anything network-bound. `app/perception.py` is importable by pytest fixtures without any key.
- Detections and cache rows are written in one transaction per frame, so a crash mid-run leaves no partial frame and the run resumes cleanly.
- One VLM request per frame; ~106 requests total (the free tier's daily cap is far above this, RPM pacing only).

**Dependencies on other features:** Feature 1 (frame-ingest) — implemented and merged; `frames` rows and image files exist under `data/`. No unbuilt dependencies.

## User stories

- **US-1 (developer):** As the developer re-running the VLM pass, I make zero new API calls for already-cached frames. *Acceptance:* second run of `python -m scripts.run_vlm` reports `0 calls` for every leg and changes no rows.
- **US-2 (rule engine, feature 6):** As the rule engine, I can read a frame's detections as structured rows (kind, label, color, bbox, conf) joined by `frame_id`. *Acceptance:* `SELECT` on `detections` joins to `frames` and returns parsed, validated rows — no free text in typed fields.
- **US-3 (feature 7 test fixtures):** As a pytest fixture, I can construct detections from scripted text via TextDetector with no network and no key. *Acceptance:* `TextDetector().detect("Black car exiting basement")` yields a vehicle detection with color black, label car.
- **US-4 (search, feature 4):** As the search index builder, I can read one caption per frame. *Acceptance:* every frame has exactly one caption, retrievable even when the frame has zero detections.

## Functional requirements

- **FR-1 Perception types.** `app/perception.py` defines `Detection(kind, label, color, bbox, conf)` and `PerceptionResult(caption, detections)` dataclasses plus `Perception` protocol with `detect(source: str) -> PerceptionResult`. `kind` ∈ `person|vehicle`; `color` lowercase or `None`; `bbox` is `(x, y, w, h)` floats normalized to 0–1 (top-left origin) or `None`; `conf` ∈ [0,1].
- **FR-2 TextDetector.** Parses a scripted sentence (e.g. `"Blue Ford F150 spotted at garage, 12:00."`) into a `PerceptionResult`: caption = the sentence; detections parsed from leading `color? + label` words (keyword lists `PERSON_WORDS`, `VEHICLE_WORDS`, `COLOR_WORDS` in config). Unrecognized text yields an empty detection list, never an error.
- **FR-3 Config.** `app/config.py` gains `VLM = {"provider": "openrouter"|"gemini", "models": {...}, "requests_per_minute": 10, "max_retries": 3, "retry_backoff_sec": 20, "request_timeout_sec": 150, "max_output_tokens": 2000}` and the TextDetector keyword lists. Keys: `GEMINI_API_KEY` / `OPENROUTER_API_KEY`, selected by provider.
- **FR-4 Schema.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE TABLE IF NOT EXISTS vlm_cache (
    content_hash TEXT PRIMARY KEY,
    frame_id INTEGER NOT NULL UNIQUE REFERENCES frames(id),
    caption TEXT NOT NULL,
    model TEXT NOT NULL,
    response_json TEXT NOT NULL
  );
  CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    kind TEXT NOT NULL CHECK (kind IN ('person','vehicle')),
    label TEXT NOT NULL,
    color TEXT,
    bbox TEXT,
    conf REAL NOT NULL,
    caption TEXT NOT NULL
  );
  CREATE INDEX IF NOT EXISTS idx_detections_kind_label ON detections(kind, label);
  ```
  `detections.caption` is the frame caption denormalized onto each row (per `architecture.md`); `vlm_cache.caption` is the authoritative copy for frames with zero detections. `bbox` stored as `"x,y,w,h"` with 3 decimals.
- **FR-5 Cache key.** `content_hash = sha256(image file bytes).hexdigest()`, computed before any API call. A frame whose hash exists in `vlm_cache` is skipped entirely — no request, no row changes.
- **FR-6 Detectors.** `scripts/run_vlm.py` builds one request per frame: inline base64 JPEG + a fixed prompt requesting JSON `{"caption": str, "detections": [{"kind", "label", "color", "bbox": [x,y,w,h], "conf"}]}` at `temperature=0`. `OpenRouterDetector` (default) posts to `/api/v1/chat/completions` with a strict `json_schema` and reasoning disabled; `VLMDetector` keeps the Gemini SDK path. The prompt constrains `kind` to person|vehicle, colors to lowercase, bbox normalized, and the caption to a single sentence. Bbox parsing accepts both 0–1 `x,y,w,h` and Gemini-native 0–1000 `[ymin,xmin,ymax,xmax]`.
- **FR-7 Response handling.** Parse the JSON response; clamp `conf` to [0,1], clamp bbox coords to [0,1], drop invalid rows. If the response is unparseable or a request fails with 429/5xx, retry up to `max_retries` with `retry_backoff_sec` backoff; on final failure log the frame and continue (no rows for that frame; a later run retries it).
- **FR-8 Batch loop.** Process frames in `(leg, video_offset)` order. Per frame: hash → cache hit? skip : call Gemini → insert `vlm_cache` + `detections` rows in one transaction. A per-request delay enforces `requests_per_minute`. Any leg can be run alone; processed frames are never redone.
- **FR-9 Idempotent writes.** On a cache miss that turns into a write, existing `detections` rows for that `frame_id` are deleted and reinserted (re-run after `--force` produces no duplicates). Cache hits leave all rows untouched.
- **FR-10 CLI.** `python -m scripts.run_vlm [--leg A|B|C] [--data-dir PATH] [--limit N] [--force]`. `--limit N` processes only the first N uncached frames (useful for a trial run). `--force` re-calls Gemini for the selected frames and overwrites their rows. Prints per-leg summary: `leg A: 49 frames, 49 cached, 0 calls`. Exit codes match feature 1's convention (0 ok, 1 failure, 2 argparse).
- **FR-11 Env.** `GEMINI_API_KEY` loaded from `.env` (gitignored); the script fails fast with a clear message if missing. No key is needed for `app/perception.py` or any test.
- **FR-12 DB finalization.** Same as feature 1: commit, `PRAGMA wal_checkpoint(TRUNCATE)`, close; the committed `data/droneops.db` includes captions and detections.

## Non-functional requirements

- **Cost:** exactly one Gemini request per uncached frame (~106 total, well within the free tier); zero on re-run.
- **Reliability:** crash at any point loses at most the in-flight request; every completed frame is durable.
- **Determinism:** cache lookups and row writes are deterministic; VLM output itself is not, which is why it is cached and committed.
- **Maintainability:** Gemini SDK import exists only in `scripts/run_vlm.py`; parsing/validation helpers live in `app/perception.py` and are unit-testable.

## Flow

1. Developer runs `python -m scripts.run_vlm --leg A` (walking-skeleton order: leg A first, then all legs).
2. Script loads frames for the leg in time order; for each frame computes the content hash.
3. Hash in `vlm_cache` → skip. Otherwise call Gemini Flash with the frame image and the JSON prompt.
4. Parse + validate the response into caption + detections; write `vlm_cache` and `detections` rows in one transaction.
5. Per-leg summary; checkpoint and close. Re-running resumes at the first uncached frame.

## Edge cases and error handling

- **Rate limit (429) / transient 5xx:** retry with backoff up to `max_retries`; a still-failing frame is skipped and reported, and is retried on the next run (its hash is not yet cached).
- **Malformed VLM JSON or out-of-range values:** drop invalid detections but keep the caption if it parses; if nothing parses, skip the frame with a warning (it will be retried next run).
- **Frame image missing on disk:** fail the leg with a clear message listing the path (indicates ingestion was not run).
- **No `GEMINI_API_KEY`:** exit 1 before any request with `GEMINI_API_KEY not set — create .env (see README)`.
- **Empty detection list:** valid outcome; the caption still lands in `vlm_cache`, and `detections` gets no rows.
- **Same content in two frames:** the second frame reuses the cached response by hash; its `detections` rows are still written against its own `frame_id`.
- **Sub-second appearances (leg B top-left person, leg C bottom-left person):** 2 fps sampling may or may not catch them; that is acceptable and is quantified in feature 13.

## Testing requirements

**Unit (no network, no key)**
- `test_text_detector`: `"Blue Ford F150 spotted at garage, 12:00."` → caption equals the sentence; one detection: kind vehicle, label truck or f150 (per keyword list), color blue. `"person loitering at gate"` → kind person, color None. Gibberish → empty detections, no exception.
- `test_parse_vlm_response`: a canned Gemini JSON response string → correct `PerceptionResult`; conf 1.7 clamps to 1.0; bbox 12,34 normalized from out-of-range values; invalid kind `"truck"` on a detection row → row dropped, caption kept.
- `test_content_hash`: same file → same hash; different files → different hashes.
- `test_schema`: `init_db` creates `vlm_cache` + `detections` with the index; CHECK constraint rejects `kind='drone'`.

**Integration (fake detector injected, tmp DB)**
- `test_cache_skip`: pre-seed `vlm_cache` for a frame; run the loop with a detector that raises on call → zero calls, zero row changes.
- `test_full_pass_fake`: run the loop with a FakeDetector returning a canned result for every frame of a leg → every frame has `vlm_cache` + `detections` rows; caption denormalized on each detection row.
- `test_rerun_zero_calls`: run twice with a counting FakeDetector → second run call count 0, row count and contents unchanged.
- `test_force_overwrites`: `--force` re-calls and replaces rows without duplicates.

**Edge**
- `test_missing_key`: no env → exit 1, clear message.
- `test_retry_on_429`: detector raising 429 twice then succeeding → succeeded after retries within `max_retries`.

**Manual (one-time, laptop only)**
- Run `python -m scripts.run_vlm --limit 5` on leg A to sanity-check the prompt, then the full run over all legs; verify per-leg acceptance detections (below) by SQL inspection; commit the updated `data/droneops.db`.

## Implementation plan

1. **Types + TextDetector + schema** — `app/perception.py` (FR-1/2), `app/db.py` DDL (FR-4), config (FR-3). Verify: unit tests for parser and schema pass.
2. **VLMDetector + parsing** — request builder, JSON response parser, validation/clamping (FR-6/7) with canned responses. Verify: parser unit tests pass, no network in tests.
3. **Batch loop + cache + CLI** — hash, cache lookup, transactional write, pacing, retries, CLI flags (FR-5/8/9/10/11). Verify: fake-detector integration tests pass.
4. **Real run + acceptance** — trial `--limit 5` on leg A, tune prompt if needed, full run over A/B/C, SQL-verify per-leg expectations, `pytest -q`, commit `data/` (implementation task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/02-vlm-captioning-cache.md` exists with every section above.
- [x] `pytest -q` green (33 passed); no test makes a network call or needs `GEMINI_API_KEY`.
- [x] `app/` contains no Gemini SDK import; `requirements.txt` unchanged.
- [x] Re-running `python -m scripts.run_vlm` reports zero new VLM calls (49/34/23 cached, 0 calls) and changes no rows.
- [x] Leg A detections include white/grey cars (249 across 49 frames); leg B the black car (52) and both persons (0–2 s near x≈0.89, 16.0 s at x≈0.16); leg C the red car (2) and the worker (8 person detections).
- [x] Every caption is a single sentence (106/106); every frame has exactly one `vlm_cache` row.
- [x] `detections` rows validate: `kind` ∈ {person, vehicle}, `conf` ∈ [0,1], bbox normalized; 550 bboxes stored.

## UI/UX

Not applicable: offline script; captions surface in the dashboard via feature 9.

## Backend / API contract

Not applicable: no endpoints in this feature. `detections`/`vlm_cache` are exposed later through `/api/frames/search` (features 4, 8).

## Data model

New tables `vlm_cache` (FR-4) and `detections` (FR-4) in `data/droneops.db`, created by the idempotent `init_db`. Deviation from `architecture.md`: the cache table is added because the cache key is the content hash, not the frame id, and captions must survive frames with zero detections. No migration of existing tables; `frames` rows are read-only here.

## Security considerations

`GEMINI_API_KEY` stays in `.env` (gitignored) and is never logged or committed. Frame images are project-owned; no user data enters the VLM request beyond the frame JPEG.

## External services and cost/rate limits

OpenRouter `qwen/qwen4-35b-a3b` at ~$0.02/M in, $0.14/M out: one request per uncached frame (~106), ≈5–10 s each, well under $0.01 for the full pass; reasoning disabled (the model otherwise burns the whole output budget on hidden reasoning and returns empty content). Gemini Flash stays available via `VLM.provider = "gemini"` but is retired as `gemini-2.0-flash` and measured ~73 s/frame as `gemini-3.8-flash` here. Each result is cached permanently in SQLite; the deployed app performs zero VLM calls.
