# 17 — caption-cleanup

**Feature:** 17 · **Name:** caption-cleanup · **Tier:** core · **Status:** implemented (2026-12-13); visual playback playtest pending

## Overview

**Purpose.** Replace the VLM's per-frame free prose with one deterministic, short display caption per frame, and make the `/video` caption panel show it as one stable sentence per moment. The original model caption is preserved as `raw_caption`; no VLM calls are made by this feature.

**Problem.** The committed DB has one caption per frame, but every frame is re-worded: 106 frames produce 106 distinct sentences (leg A 48/49 unique, B 34/34, C 23/23), and every adjacent pair differs. At 2 fps the `/video` panel replaces its text every 0.5 s; sentences average 18–23 words (44% exceed 20, max 33) and the panel has no reserved height, so the box both re-words and jumps. The UI also selects the *nearest* frame (`video_offset <= currentTime + 0.25`), so it can show the next frame's sentence up to 250 ms before that frame is visible. The result is the reported "several sentences / different sentences for the same moment" flicker. There is no append bug and no multi-sentence storage: all 106 captions are single sentences with no internal period.

**Expected outcome.** `vlm_cache.caption` holds a deterministic display caption built only from the frame's canonical detections and zone (max 20 words, one sentence, fixed vocabulary, no model-ese), and `vlm_cache.raw_caption` holds the original. All 106 clamped captions collapse to 24 unique on leg A, 4 on B and 7 on C; the maximum is 20 words. The `/video` panel shows the latest frame at or before `currentTime`, never appends, holds a caption for at least 1 s until the canonical detection set changes, updates immediately on seek, and renders object chips that always match the displayed caption. Offline search still finds frames by the original prose because `search_fts` indexes `raw_caption`.

## Scope

**Included**

- `app/captions.py` (new): a pure, deterministic caption builder — canonical detection grouping, object chips, and the display sentence. No DB, network, VLM or ffmpeg import.
- `app/config.py`: `CAPTION` settings (word cap, minimum display time, vehicle/person classes, colour aliases and order, zone fallback) plus a neutral `caption_phrase` on each `ZONE_SCHEDULES` entry.
- `app/db.py`: `vlm_cache.raw_caption` and `vlm_cache.objects_json` columns, with the existing `_add_missing_columns` migration pattern for committed DBs.
- `scripts/build_captions.py` (new): offline, idempotent, transactional rewrite of the committed 106 captions from cached detections; backfills `raw_caption` before overwriting `caption`; no VLM call.
- `scripts/run_vlm.py`: every new or re-used cache result writes `raw_caption`, the deterministic `caption`, `objects_json`, and mirrors the display caption onto `detections.caption`.
- `scripts/build_search_index.py`: index `COALESCE(v.raw_caption, v.caption)` so free-text recall is unchanged.
- `app/search.py`: expose `raw_caption` and `objects_json` in the shared frame row; add `frame_at(conn, leg, seconds)`.
- `app/routers/frames.py`: add `raw_caption` and parsed `objects` to `/api/frames/search`; add `GET /api/frames/at?leg=&t=` as the canonical seek lookup.
- `app/pages.py` + `app/templates/pages/video.html`: expose `CAPTION["min_display_ms"]` as `data-min-display-ms` on the caption panel.
- `app/static/js/core.js`: add `DSA.captionAt(rows, t)` (latest row with `video_offset <= t`).
- `app/static/js/video.js`: replace the nearest-frame caption lookup with the hold state machine, immediate seek update, and object-chip rendering.
- `app/static/styles.css`: caption text height reservation and object-chip styles.
- `tests/`: new `tests/test_captions.py`; update `tests/test_run_vlm.py`, `tests/test_api.py`, `tests/test_search.py` and `tests/test_dashboard.py`.
- The committed `data/droneops.db` is rewritten offline (captions, `objects_json`, `search_fts`) and committed with the feature.

**Excluded**

- Any new VLM call, prompt change or re-captioning pass. The 106 cached responses and 550 detections are the only inputs; `GEMINI_API_KEY`/`OPENROUTER_API_KEY` is never read.
- Entity identity, visits or first/last-seen data in captions. The builder consumes canonical detections + zone only (see Assumptions).
- Motion inference ("exiting", "entering") and scene nouns ("sidewalk", "garage door"). Detections carry no trajectory or scene labels, so the display captions state presence and count only.
- OCR, plate reads, face recognition, crops or bbox overlays.
- Rule, alert, event or entity-memory changes; they consume detections, not captions.
- Search-UI redesign; only the frame cards' caption text becomes the display caption.
- A frontend framework, build step, new runtime dependency, new service or deploy setting.
- A JS test runner or browser automation. UI behaviour is covered by source assertions plus the one-time manual play/seek checklist, matching feature 16's approach.
- Temporal smoothing in the data layer. The display caption remains a pure function of the frame; stability is the UI hold's job.
- Static-export changes (feature 14). It can dump the new fields unchanged.

**Constraints**

- Base branch: `feature/17-caption-cleanup`, stacked on `feature/16-multipage-dashboard`. Local `main` is stale (feature 1 only) and checked out in the separate worktree `D:/Flytbase-03`; `origin/main` is at `e0e45c6` (feature 15). Feature 16's multipage implementation is present on the base branch even though its spec still says "not implemented".
- No VLM/network call from `app/` or from this feature's scripts. `app/captions.py` is pure and importable by pytest with no key.
- Runtime stays read-only over SQLite; the app never calls `init_db` and never writes captions. All writing is offline and committed.
- Display captions are deterministic: identical canonical detection multisets + zone produce byte-identical text and `objects_json`, regardless of input order, DB row order, or re-runs.
- Runtime dependencies stay `requirements.txt`; no Python or JS package is added.
- All user-visible text is inserted with `textContent`/property assignment or `esc()`; no untrusted string reaches `innerHTML`.
- Timestamps are the stored UTC ISO-8601 strings; the UI formats them with the existing `DSA.clock`.

**Dependencies on other features**

- Feature 2 (`vlm-captioning-cache`) — implemented; supplies `vlm_cache` and `detections` for all 106 frames. This is the only dependency listed in `features.md`.
- Feature 3 (`telemetry-sim`) — implemented; supplies the zone, which selects the caption's location phrase. A frame without telemetry falls back to "in view".
- Feature 4 (`sqlite-index-search`) — implemented; supplies `search_fts`, `sanitize_query` and `search_frames`. This feature changes the indexed column from `caption` to `raw_caption`.
- Feature 5 (`entity-memory`) — implemented; its tables are deliberately not an input (see Assumptions). No entity rows change.
- Feature 8 (`rest-api`) — implemented; `/api/frames/search` gains fields and `/api/frames/at` is added.
- Features 9, 12 and 16 — implemented on the base branch; supply the `/video` page, caption panel, replay and `core.js`. Feature 16's fragment/script paths are the ones this spec edits.
- No unbuilt dependency blocks this feature.

## Assumptions and design decisions

- **`caption` becomes the display caption; `raw_caption` preserves the model text.** Existing consumers read `vlm_cache.caption`, so keeping the name avoids an API/consumer churn. `raw_caption` is backfilled from the current value before the first rewrite. `response_json` remains the raw model payload. `detections.caption` mirrors the display caption (it is denormalized and unused at runtime).
- **The builder does not read the entity tables.** The request says "detections and entities plus zone", but entity memory is intentionally coarse: entity 1 (white vehicle) covers all 49 leg-A frames and entity 2 (black) covers 40, so entity identity would collapse leg A to one sentence; and identical canonical detection sets map to *different* entities (leg B's person is entity 13 at 0–2 s but 16 at 16–16.5 s; leg C's black car is 18 at 3.0–4.5 s but 20 at 9.0–9.5 s), which violates "identical detection sets → identical captions". Entity type/colour is already derived from detections, so the detections are the complete input. The entity tables stay untouched.
- **Neutral zone phrases, not motion claims.** `ZONE_SCHEDULES` keeps its event phrase ("exiting the basement") for alerts/events, and gains a separate `caption_phrase` ("at the basement exit"). The request's "Black car exiting the basement; one person on the sidewalk." is the intended *shape* (object clause + person clause + location), not a literal template; both motion and "sidewalk" are unavailable from detections.
- **Counts are bucketed (1, 2, 3+ → "one", "two", "several").** Exact counts make the aerial leg re-word on every detector jitter (5↔6 white cars). Labels are canonicalised (`sedan/suv/pickup → car`, `trailer → truck`), colours are canonicalised (`gray → grey`, `dark → black`, unknown/null dropped), and person colours are never printed (avoiding loaded phrasing and irrelevant clothing noise).
- **`objects_json` is stored offline, not joined at runtime.** The builder already computes the chip buckets for the caption; storing them keeps the frame API a plain SELECT, keeps the static export trivial, and guarantees the chips and caption are derived from the same buckets.
- **FTS indexes the raw caption.** Terse display captions would lose search vocabulary ("aerial", "suburban", "overhead"). The raw text is the recall surface; the display text is the reading surface. `/api/frames/search` returns both.
- **The 1 s hold lives only in the UI.** It is a display policy, not a data transform. The caption, clock, zone and chips always describe the same displayed frame; the timeline shows the true playback position. At 5×/10× replay the hold is divided by `playbackRate` so a 10× replay does not show a caption 10 seconds behind.
- **`GET /api/frames/at` is the canonical seek contract.** The client's in-memory `DSA.captionAt` and the endpoint implement the same rule ("greatest `video_offset <= t`", no lookahead). The endpoint is tested by pytest and used as the deep-link fallback when the leg's frame list has not arrived; playback and timeline seeks use the in-memory path with no per-frame request.
- **`min_display_ms` stays in `app/config.py`.** The page renderer substitutes a `{{CAPTION_MIN_MS}}` token into the video fragment, so the threshold is not duplicated in JS and still follows the project's one-config rule.

## User stories

- **US-1 (reviewer playing footage):** As a reviewer playing any leg, I see one sentence at a time that stays put until the scene's objects change. *Acceptance:* during 1× playback the caption text never changes more often than once per second, never re-words without a canonical object change, and never appends.
- **US-2 (reviewer seeking):** As a reviewer clicking the timeline, a marker or an alert/event/frame link, I see the caption for that exact moment immediately. *Acceptance:* the displayed frame is the greatest `video_offset <= currentTime`; the clock, zone and chips switch at the same instant; no 1 s hold delays a seek.
- **US-3 (reviewer reading the panel):** As a reviewer, the caption and the chips under it always agree. *Acceptance:* every chip's object appears in the displayed sentence, and the chips never describe a different frame than the caption.
- **US-4 (search user):** As a reviewer searching free text, my original caption vocabulary still works. *Acceptance:* `q="aerial"` still returns the same 42 frames, `q="black" "car"` still returns 23, and result cards show the short display caption.
- **US-5 (developer):** As the developer re-running the offline pass, I get no VLM calls and an idempotent rewrite. *Acceptance:* `python -m scripts.build_captions` twice makes zero network calls and leaves `raw_caption` and every computed field unchanged on the second run.
- **US-6 (API/static-export consumer):** As the frames API or static exporter, I receive one row per frame with `caption`, `raw_caption` and structured `objects`; no response shape loses an existing field. *Acceptance:* `/api/frames/search?leg=B` returns 34 rows with all previous keys plus the new ones.
- **US-7 (feature 2 owner):** As the future VLM pass, a newly captioned frame lands with both the raw and display caption without a second rebuild. *Acceptance:* `run_vlm.write_result` writes `raw_caption`, display `caption`, `objects_json` and `detections.caption` on both the fresh-call and cache-reuse paths.

## Functional requirements

### Data and offline build

- **FR-1 Schema and migration.** `app/db.py` adds two nullable columns to `vlm_cache` in both places:
  - `SCHEMA`'s `CREATE TABLE IF NOT EXISTS vlm_cache` gains `raw_caption TEXT` and `objects_json TEXT` (after `caption`).
  - `VLM_CACHE_COLUMNS = {"raw_caption": "TEXT", "objects_json": "TEXT"}` and `init_db` calls `_add_missing_columns(conn, "vlm_cache", VLM_CACHE_COLUMNS)`, so the committed DB gains the columns without a table rebuild.
  - No other table, index or column changes. `detections.caption` stays `TEXT NOT NULL`. `search_fts` is unchanged structurally.

- **FR-2 Config.** `app/config.py` gains a `CAPTION` block:
  ```python
  CAPTION = {
      "max_words": 20,
      "min_display_ms": 1000,
      "vehicle_classes": {
          "car": ("car", "sedan", "suv", "pickup"),
          "van": ("van",),
          "truck": ("truck", "trailer"),
      },
      "vehicle_class_order": ("car", "van", "truck", "vehicle"),
      "worker_labels": ("worker",),
      "person_class_order": ("person", "worker"),
      "color_aliases": {"gray": "grey", "dark": "black"},
      "color_order": (
          "black", "white", "grey", "silver", "red", "blue",
          "green", "yellow", "orange", "brown",
      ),
      "zone_fallback": "in view",
  }
  ```
  Each `ZONE_SCHEDULES` entry gains `"caption_phrase"`: `perimeter_street` → `"on the perimeter street"`, `basement_exit` → `"at the basement exit"`, `main_gate` → `"at the main gate"`. Existing keys (`open_hours`, `event_phrase`) are unchanged.

- **FR-3 Pure caption builder.** `app/captions.py` defines:
  ```python
  @dataclass(frozen=True)
  class CaptionObject:
      kind: str          # "vehicle" | "person"
      label: str         # car|van|truck|vehicle|person|worker
      color: str | None  # canonical vehicle colour; None for persons
      count: int         # bucket 1 | 2 | 3 (3 means "three or more")
      text: str          # chip label, e.g. "black car", "person"

  @dataclass(frozen=True)
  class Caption:
      text: str
      objects: tuple[CaptionObject, ...]

  def build_caption(detections, zone) -> Caption: ...
  def objects_json(caption: Caption) -> str: ...
  ```
  `detections` is an iterable of `(kind, label, color)` triples (`kind` `person|vehicle`; `label`/`color` lowercased or `None`). The module imports only `app.config`, `collections`, `json` and `dataclasses`; no DB/network/VLM/ffmpeg.

- **FR-4 Canonical grouping.** For each detection:
  - `kind == "person"`: class is `worker` when the label is in `CAPTION["worker_labels"]`, otherwise `person`; colour is ignored and stored as `None`.
  - `kind == "vehicle"`: class is the first key in `vehicle_classes` whose label tuple contains the label, else `vehicle`. Colour is lowercased, aliased through `color_aliases`, and kept only when it appears in `color_order`; otherwise `None`.
  - Any other `kind` is ignored.
  - Group by `(kind, class, color)` and count detections. The count bucket is `1` for one, `2` for two, and `3` for three or more. Duplicate detections of one bucket are counted, not deduplicated by bbox.

- **FR-5 Deterministic caption grammar.** The builder emits exactly one sentence:
  - Object order: vehicles first, then persons. Vehicle groups sort by `vehicle_class_order` then `color_order` (a `None` colour sorts last). Person groups sort by `person_class_order`.
  - Group phrase: `{one|two|several} {colour + " " if vehicle and colour}{singular|plural noun}`. Nouns: `car→cars`, `van→vans`, `truck→trucks`, `vehicle→vehicles`, `person→people`, `worker→workers`. Count 1 uses the singular; 2 and 3 use the plural. Persons never print a colour.
  - Group join inside a clause: `", "` between all but the last and `" and "` before the last (no Oxford comma).
  - Clause assembly: vehicle clause + `" " + zone phrase`; if persons exist too, append `"; " + person clause`; if only persons, person clause + `" " + zone phrase`; if no objects, `"No clearly visible objects " + zone phrase`.
  - Zone phrase: `ZONE_SCHEDULES.get(zone, {}).get("caption_phrase", CAPTION["zone_fallback"])`.
  - Capitalise the first character and append one `.`. The only punctuation is commas, one optional semicolon and the terminal period: no `!`, no `?`, no internal period, no newline.
  - Word cap: count whitespace-separated tokens. While over `max_words`, drop the last vehicle group, then the last person group, and rebuild. If every group is dropped, emit the empty-object sentence. The grammar's real-data maximum is 20, so truncation does not fire on the committed data.
  - Exact examples (asserted in tests):
    - `[(vehicle, sedan, black), (person, person, black)]`, zone `basement_exit` → `"One black car at the basement exit; one person."`
    - two white cars, `basement_exit` → `"Two white cars at the basement exit."`
    - three white cars, `basement_exit` → `"Several white cars at the basement exit."`
    - one white suv, one black truck, one worker, `main_gate` → `"One white car and one black truck at the main gate; one worker."`
    - no detections, `main_gate` → `"No clearly visible objects at the main gate."`
    - no zone → `"One black car in view."`
    - `car/sedan/suv` white + `gray`/`grey` + `dark`/`black` synonyms group together and produce the same caption as the canonical labels.
  - `objects_json` is `json.dumps([asdict(o) for o in objects], sort_keys=True, separators=(",", ":"))`; the chip `text` is `colour + " " + label` for vehicles and `label` for persons (lowercase).

- **FR-6 Offline rebuild script.** `scripts/build_captions.py` (new), invoked as `python -m scripts.build_captions [--data-dir PATH]`:
  1. `connect` + `init_db` (applies FR-1), then validate: zero `frames` → exit 1 with `no frames rows — run scripts.ingest_frames first`; a frame without a `vlm_cache` row → report the ids and exit 1 with `N frames without captions — run scripts.run_vlm first`.
  2. In one transaction: `UPDATE vlm_cache SET raw_caption = caption WHERE raw_caption IS NULL`; for every frame read its detections and telemetry zone, call `build_caption`, and update `vlm_cache.caption`, `vlm_cache.objects_json` and `detections.caption` for that frame. `raw_caption` is never overwritten once set.
  3. Verify every cache row has non-null `raw_caption`, `caption` and `objects_json`; verify every `caption` is one sentence with `<= max_words` words; print `captions: 106 frames (A 49, B 34, C 23), 106 raw preserved, 35 unique display captions` (the exact unique count is computed at run time).
  4. Commit, `PRAGMA wal_checkpoint(TRUNCATE)`, close. Exit codes 0 ok, 1 validation/runtime failure, 2 argparse error.
  - Idempotent: a second run leaves every row unchanged. No detector, key, `urllib`, `google.genai` or `requests` import.
  - The script does not rebuild `search_fts`; the flow runs `scripts.build_search_index` immediately after it.

- **FR-7 VLM write path.** `scripts/run_vlm.py::write_result` fetches the frame's zone (`frames LEFT JOIN telemetry` on `(leg, ts)`), builds `Caption` from `result.detections`, and writes `raw_caption = result.caption`, `caption = caption.text`, `objects_json = objects_json(caption)` and `detections.caption = caption.text`. This applies to the fresh-call path and the content-hash reuse path (`overwrite=False`). `response_json` stays the raw model payload. Existing caption tests that assert `vlm_cache.caption == model caption` move that assertion to `raw_caption`.

- **FR-8 Raw-caption search.** `scripts/build_search_index.py` reads `SELECT v.frame_id, COALESCE(v.raw_caption, v.caption) AS text FROM vlm_cache v ORDER BY v.frame_id` and inserts `text` into `search_fts`. The row count stays one per cached frame. `scripts/build_captions.py` must be followed by `python -m scripts.build_search_index`; the flow and acceptance steps state this. Free-text results are unchanged from feature 4 (verified: `"aerial"` 42, `"overhead"` 27, `"suburban"` 30, `"sidewalk"` 7, `"black" "car"` 23). Display captions are not indexed.

### API and UI

- **FR-9 Frame row contract.** `app/search.py` `FRAME_COLUMNS` selects `v.caption`, `v.raw_caption` and `v.objects_json` in addition to the existing columns. It gains:
  ```python
  def frame_at(conn, leg, seconds):
      return conn.execute(
          f"{FRAME_COLUMNS} WHERE f.leg = ? AND f.video_offset <= ? "
          "ORDER BY f.video_offset DESC LIMIT 1",
          (leg, seconds),
      ).fetchone()
  ```
  `app/routers/frames.py` uses one `_frame_payload(row)` helper for both routes:
  `{id, leg, ts, video_offset, image_path, thumb_path, thumb_url, caption, raw_caption, objects, zone}`, where `objects` is `json.loads(objects_json)` or `[]` when the column is null. All previous keys remain; `caption` is the display text; `raw_caption` is the model text.

- **FR-10 Seek endpoint.** `GET /api/frames/at?leg=<A|B|C>&t=<seconds>` returns the FR-9 object for the greatest `video_offset <= t` on that leg. `leg` and `t` are required (missing or non-numeric → FastAPI `422`). No matching frame (unknown leg, negative `t`, empty table) → `404 {"detail": "frame not found"}`. `t` beyond the last offset returns the last frame. The endpoint is read-only and has no query-string escaping concerns beyond FastAPI's types.

- **FR-11 Client lookup.** `app/static/js/core.js` gains:
  ```js
  function captionAt(rows, t) {
    let found = null;
    const time = Number(t);
    for (const row of rows || []) {
      if (Number(row.video_offset) <= time + 1e-6) found = row;
      else break;
    }
    return found;
  }
  ```
  It assumes the rows are sorted by `video_offset` (video.js already sorts them) and is exposed on `window.DSA`. No other module duplicates the selection loop.

- **FR-12 Caption state machine.** `app/static/js/video.js` replaces `updateCaption`'s nearest-frame logic (`+ 0.25`) with:
  - `state.caption = { row: null, shownAt: 0 }`, reset on leg change.
  - On a normal `timeupdate`: `row = DSA.captionAt(rows, player.currentTime)`; if `row` is null show `"No caption for this moment."`; if `row.caption` equals the displayed `state.caption.row.caption`, keep the displayed row unchanged (hold); otherwise update only when `Date.now() - state.caption.shownAt >= holdMs`, where `holdMs = (Number(panel.dataset.minDisplayMs) || 1000) / Math.max(1, player.playbackRate || 1)`.
  - An update assigns `caption-text.textContent = row.caption`, `caption-clock.textContent = DSA.clock(row.ts)`, `caption-zone.textContent = DSA.humanize(row.zone) || "unknown zone"`, renders the chips, sets `state.caption = {row, shownAt: Date.now()}`. It never appends or concatenates.
  - Explicit seeks — `seekPlayer`, timeline click, marker click, deep-link/`loadedmetadata`, leg selection and the first render after frames load — call `onTimeUpdate(true)`/`updateCaption(..., true)` so the hold is bypassed and the caption updates immediately.
  - The `timeupdate` listener calls `onTimeUpdate(false)`; only explicit calls pass `true` (the DOM event object must never be treated as "immediate").
  - Loading, empty, error and retry copy remain exactly today's strings: `"Captions load with the video."`, `"No captions for this leg."`, `"No caption for this moment."`, `"No caption for this frame."`, `--:--:--`, `—`, and the error message + Retry. `showCaptionError` and the loading/empty branches reset `state.caption.row = null`.
  - The panel's clock, zone and chips describe the *displayed* caption's frame, not the latest `timeupdate`; this keeps the box internally consistent while the text is held. The timeline independently shows the true playback position.

- **FR-13 Object chips.** `app/templates/pages/video.html` adds `<ul class="caption-objects" id="caption-objects" aria-label="Objects in this caption"></ul>` directly after `#caption-text`. `video.js` clears it and appends one `<li class="object-chip">` per `row.objects` entry, using `textContent = obj.text`; an empty list renders as an empty `<ul>` (no `hidden`), so the row keeps its reserved height. The chips render only on the same call that updates the caption, so they never describe a different frame. No chip is interactive; no count is printed in the chip.
  - `.object-chip` uses the panel/border/muted tokens, a compact pill (`border: 1px solid var(--border)`, `border-radius: 999px`, `padding: 2px 8px`, `font-size: 11px`).
  - `.caption-objects { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0 0; padding: 0; list-style: none; min-height: 1.6em; }`.

- **FR-14 Layout stability and config plumbing.**
  - `app/static/styles.css`: `.caption-text` gains `min-height: 4.5em` (three 1.5-line-height lines at 13px); at `max-width: 460px` it becomes `min-height: 6em` (four lines). The chip row's `min-height` reserves one row. Text wraps; nothing is clipped.
  - `app/pages.py` imports `CAPTION` and `render_page` substitutes `{{CAPTION_MIN_MS}}` with `str(CAPTION["min_display_ms"])`; the replacement runs after `{{BODY}}` inserts the fragment so the token inside `video.html` is resolved.
  - `video.html`'s `#caption-panel` gains `data-min-display-ms="{{CAPTION_MIN_MS}}"`; `video.js` reads it and falls back to 1000 if the attribute is absent or non-numeric.
  - The caption swap has no transition or animation, so `prefers-reduced-motion` needs no special case.

- **FR-15 Runtime isolation and no cost.** `app/` gains no import of `imageio`, `ffmpeg`, `google.genai`, `openai`, `requests`, `urllib.request` or `scripts.*`; `app/captions.py` is deterministic and imports only config/stdlib. The deployed app makes no VLM/LLM call, needs no key, and writes nothing to SQLite. The only external service is none.

## Non-functional requirements

- **Determinism.** Identical canonical detection multisets + zone produce identical `caption` and `objects_json`; input order, SQL order and repeated runs do not matter. The rebuild is idempotent and transactional.
- **Performance.** The offline rebuild is one pass over 106 frames / 550 detections in one transaction (well under a second). `frame_at` and the frame list are indexed `frames(leg, ts)` scans over 106 rows. The browser performs one in-memory scan of ≤49 sorted rows per `timeupdate`; no per-frame network request.
- **Cost.** Zero VLM/LLM calls, zero API keys, zero network egress. The DB grows by two small columns over 106 rows plus 106 `objects_json` strings.
- **Reliability.** A missing `raw_caption`/`objects_json` degrades to `null`/`[]`, never a 500. A missing DB is the existing 503. A caption lookup with no matching frame renders a readable empty state. The second rebuild leaves rows unchanged.
- **Maintainability.** The canonical vocabulary and thresholds live in `app/config.py`; the builder is a small pure module; the UI has one lookup helper and one state machine. No per-leg or per-frame hardcoding.
- **Accessibility.** The caption is a normal `<p>` (no live region, so it is not announced every second); chips are an `<ul aria-label>` of text `<li>`s; object identity is conveyed by text, not colour alone; the panel keeps its clock/zone; controls and focus behaviour are unchanged.
- **Responsive.** The caption and chips wrap at 360px with no horizontal page scroll; the reserved heights prevent the panel from jumping between the common 2/3/4-line cases.

## Flow

1. **Offline ingest (unchanged):** `scripts.ingest_frames` → `scripts.run_vlm` writes raw captions/detections (now with the FR-7 raw+display fields).
2. **Offline caption rebuild:** `python -m scripts.build_captions` backfills `raw_caption` from the old `caption`, computes the display caption and `objects_json` from cached detections + telemetry zone, mirrors `detections.caption`, verifies the invariants, and prints the summary. No key, no network.
3. **Offline search rebuild:** `python -m scripts.build_search_index` indexes `COALESCE(raw_caption, caption)`; `search_fts` still has 106 frame rows. `data/droneops.db` is committed.
4. **Video load:** `/video` → `video.js` fetches `/api/legs`, then per leg `/api/frames/search?leg=` (rows now carry `caption`, `raw_caption`, `objects`), `/api/alerts?leg=` and `/api/telemetry?leg=`.
5. **Playback:** each `timeupdate` selects `captionAt(rows, currentTime)` and applies the 1 s hold; the caption/clock/zone/chips update together only when the display text changes and the hold has elapsed.
6. **Seek:** a timeline/marker click, deep link, leg switch or alert/event/frame link sets `currentTime` and forces an immediate caption update; the selected frame is the greatest `offset <= t`. The optional `/api/frames/at` call covers the deep-link case before the frame list arrives.
7. **Search:** `/search` still sends free text to `/api/frames/search?q=`; FTS matches raw captions; cards show the display `caption`.
8. **No runtime writes or VLM calls:** the app reads the committed DB and serves JSON/HTML.

## Edge cases and error handling

- **Frame with zero detections** (leg C frames 1.5–2.5): `"No clearly visible objects <zone phrase>."` and an empty chip list.
- **Missing telemetry zone:** use `"in view"`; never `"unknown zone"` inside the generated sentence. The API may still return `zone: null`, and the panel's zone fallback stays `"unknown zone"` when no caption is available.
- **Unknown vehicle label** (`bus`, `motorcycle`, …): class `vehicle` → `"one vehicle"`/`"two vehicles"`/`"several vehicles"`.
- **Unknown/null colour** (`mauve`, `null`): colour omitted; the group is still counted (`"one car"`, `"two cars"`).
- **Person labels:** only `worker` is preserved; `person`, `man`, `pedestrian`, etc. all become `person`. Person colours are never printed.
- **Duplicate detections in one frame** (five white vehicles in leg A frame 0): grouped and counted; counts are bucketed, so 5 and 6 both say "several".
- **Count bucket boundary** (2→3): the text legitimately changes from "two" to "several"; the UI hold still spaces it ≥1 s.
- **Long caption >20 words:** drop whole vehicle groups from the end, then person groups, rebuild; the real-data maximum is exactly 20, so no committed caption is truncated.
- **`raw_caption` missing on a legacy row:** the rebuild backfills it from `caption` in the same transaction before computing the display text. Running the rebuild twice never overwrites it.
- **A frame without a `vlm_cache` row** (possible only if two frames had identical image bytes, which the committed data does not): the rebuild reports the frame ids and exits 1; the operator runs `scripts.run_vlm` first.
- **New frame captioned after the rebuild:** `run_vlm` writes both fields (FR-7); run `build_search_index` to add it to FTS. The app needs no restart.
- **`run_vlm --force`:** replaces `raw_caption` with the new model sentence and recomputes the display fields for that frame; `detections.caption` follows.
- **`objects_json` null or malformed:** the API returns `[]` for null; malformed JSON is a programming/ops error (the committed data is generated) and is not silently repaired.
- **Seek before the first offset / negative `t`:** `/api/frames/at` returns 404; the panel shows `"No caption for this moment."` if it somehow selects nothing. The UI clamps seeks to `[0, duration]`.
- **Seek beyond the last offset:** `/api/frames/at` returns the last frame; the UI's existing duration clamp already prevents this.
- **Seek during playback:** `seekPlayer`/`onLoadedMetadata` pass `immediate=true`; the 1 s hold does not delay a seek.
- **5×/10× replay:** `holdMs` is divided by `playbackRate`, so the caption stays proportionally current instead of lagging seconds behind.
- **Leg switch:** reset `state.caption` so the new leg's first caption appears immediately; the loading/empty/error branches clear the displayed row.
- **Captions request fails:** the existing error message + Retry renders; chips are cleared; the rest of `/video` (map, charts, replay) stays usable.
- **API unavailable:** `/api/frames/at` is a deep-link fallback only; its failure never blocks the in-memory caption path.
- **Reduced motion:** no CSS transition is added; captions swap instantly.
- **360px width:** chips wrap, the caption reserves four lines, and the page has no horizontal scroll.

## Testing requirements

**Unit — `tests/test_captions.py` (pure, no DB, no network)**
- `test_vehicle_label_canonicalisation`: `car`, `sedan`, `suv` and `pickup` all become one `car` group; `van` stays van; `truck`/`trailer` become truck; an unknown label becomes `vehicle`.
- `test_color_canonicalisation`: `gray` and `grey` group together; `dark` and `black` group together; `None`/`null`/unknown colours group under a `None` colour and are omitted from the sentence.
- `test_person_canonicalisation`: `worker` stays worker; `person`/`man`/`pedestrian` become person; person colour is `None` in both the caption and the objects.
- `test_exact_grammar`: the FR-5 examples, asserting the full `Caption.text`:
  - one black car + one person at `basement_exit` → `"One black car at the basement exit; one person."`
  - two white cars → `"Two white cars at the basement exit."`
  - three white cars → `"Several white cars at the basement exit."`
  - one white suv + one black truck + one worker at `main_gate` → `"One white car and one black truck at the main gate; one worker."`
  - no detections → `"No clearly visible objects at the main gate."`
  - `zone=None` → `"One black car in view."`
- `test_object_order_and_text`: vehicles before persons; class then colour order; `objects[i].text` is `"black car"`, `"white car"`, `"person"`, `"worker"`; vehicle counts are bucketed 1/2/3.
- `test_determinism`: shuffling the input detections produces identical `text` and `objects_json`; two calls with the same inputs are byte-identical.
- `test_word_cap`: a synthetic set with many colour/class groups yields `<= 20` words, ends with one period, and drops whole groups (never cuts mid-phrase); the real-data max is 20.
- `test_single_sentence`: across a broad corpus of synthetic sets, `text.count(".") == 1`, `text.endswith(".")`, and no `!`, `?` or newline exists.
- `test_no_model_ese`: no output contains `aerial`, `overhead`, `perspective`, `captures` or `shows`.
- `test_objects_json`: compact, sorted-key JSON parses to the same objects returned by the builder.
- `test_empty_and_zero`: empty detection list, empty `features`, repeated re-runs.

**Integration — offline rebuild and API (tmp DB seeded like `tests/test_search.py` / `tests/test_api.py`)**
- `test_rebuild_preserves_raw`: seed `vlm_cache.caption` with raw prose + detections + telemetry; run `build_captions`; `raw_caption` equals the seed, `caption` equals the builder, `detections.caption` mirrors it, `objects_json` parses.
- `test_rebuild_idempotent`: run twice; compare full `vlm_cache` and `detections` rows — identical, `raw_caption` unchanged.
- `test_rebuild_requires_captions`: a frame without a `vlm_cache` row → exit 1 with the run_vlm hint; zero frames → exit 1 with the ingest hint.
- `test_search_indexes_raw`: after the rebuild and `build_search_index`, a query matching only raw prose (`"aerial"`) returns the frame; a query matching display text still resolves through raw.
- `test_frames_api_fields`: `/api/frames/search?leg=B` rows include `caption`, `raw_caption`, `objects`; `objects` matches the caption's groups and is ordered vehicles-then-persons; all previous `FRAME_KEYS` still exist.
- `test_frames_at`: with seeded offsets 0, 0.5, …, `?leg=B&t=6.4` → the 6.0 row and its `caption`; `t=6.5` → 6.5; `t=0` → 0.0; `t=100` → last; `t=-1` → 404; unknown leg → 404; missing/non-numeric `t` or missing `leg` → 422.
- `test_objects_json_null`: a seeded row without `objects_json` returns `objects: []`, not an error.

**Real-data acceptance (one-time, laptop, after `build_captions` + `build_search_index`)**
- 106 frames, 106 `vlm_cache` rows; every row has non-null `raw_caption`, `caption`, `objects_json`; every display caption is one sentence with `<= 20` words.
- Unique display captions: leg A 24, leg B 4, leg C 7 (down from 48/34/23); max words A 20, B 14, C 9.
- Examples match FR-5: leg B 0.0 `"One black car and two white cars at the basement exit; one person."`; leg B 5.0 `"Two black cars and two white cars at the basement exit."`; leg C 0.0 `"No clearly visible objects at the main gate."`; leg C 5.0 `"One person at the main gate."`; leg C 5.5+ `"One worker at the main gate."`; leg A 0.0 `"Several white cars and one white van on the perimeter street."`; leg A 3.0 `"One black car, several white cars, two silver cars, one white van and one black truck on the perimeter street."` (20 words).
- Consecutive frames with identical `objects_json` have identical `caption` (0 violations in the committed data).
- Search is unchanged: the verified counts `"aerial"` 42, `"overhead"` 27, `"suburban"` 30, `"sidewalk"` 7, `"black" "car"` 23.
- `pytest -q` fully green, including the updated `test_run_vlm`, `test_api`, `test_search` and `test_dashboard` suites; no test makes a network call or needs a key.

**UI source assertions — extend `tests/test_dashboard.py`**
- `core.js` defines `captionAt` and it is in the shared-helper list; `video.js` calls `DSA.captionAt` and contains no `+ 0.25`/`time + 0.25` caption tolerance.
- `video.js` assigns captions with `textContent` and contains no `caption-text` append/`+=`.
- `/video` HTML contains `id="caption-objects"` and `data-min-display-ms="1000"`; `video.js` reads `dataset.minDisplayMs` and has an `immediate`/seek path.
- The `captionAt` source shows `video_offset` and `<=`; the hold constant is present and divided by playback rate (source-level assertion).
- `styles.css` contains `.caption-objects`, `.object-chip`, and the caption `min-height`; the `CAPTION_MIN_MS` token renders on `/video` only.
- The existing `"Captions load"` state copy remains.

**Manual acceptance (one-time, laptop, committed DB)**
- Play each leg at 1×: the sentence changes no more than once per second, never appends, and the panel does not jump between 2/3/4-line layouts. Leg B's caption changes roughly 6 times in 17 s, leg C 9 times in 11.5 s, leg A 22 times in 24 s (the aerial scene genuinely changes); no two changes occur within 1 s.
- Seek by clicking the timeline at several offsets: the caption, clock, zone and chips update immediately and match the frame at or before the click.
- Pause on a frame: the chips name the objects in the displayed sentence; pausing again on the same caption run does not re-word.
- 5×/10× replay: captions advance without multi-second lag and alert toasts still fire.
- `/search` results still show the short display caption; free-text searches from feature 4 return the same frames.
- No console errors; no failed assets; 360px layout has no horizontal scroll.

## Implementation plan

1. **Config + pure builder.** Add `CAPTION` and `caption_phrase` (FR-2); implement `app/captions.py` (FR-3–5). Verify: `tests/test_captions.py` unit tests pass with no DB/network.
2. **Schema + offline rebuild.** Add the `vlm_cache` columns and migration (FR-1); implement `scripts/build_captions.py` (FR-6); update `run_vlm.write_result` (FR-7). Verify: seeded integration tests for raw preservation, idempotency and the run_vlm write path pass.
3. **Search + API.** Switch `build_search_index` to `raw_caption` (FR-8); add the frame-row fields and `frame_at` (FR-9, FR-10). Verify: search counts unchanged on the seeded DB; `/api/frames/at` boundary tests pass.
4. **Real-data rebuild.** Run `build_captions` and `build_search_index` on `data/droneops.db`; SQL-verify the unique counts, word maxima, examples, identical-set equality and search counts; commit the DB (implementation task, not this spec task).
5. **UI.** Add `captionAt` (FR-11); replace the caption lookup with the hold state machine (FR-12); add chips and the reserved-height CSS (FR-13, FR-14); wire the `{{CAPTION_MIN_MS}}` token. Verify: source assertions, rendered `/video` HTML, and the manual play/seek checklist.
6. **Regression and acceptance.** Update the existing caption tests, run `pytest -q`, then complete the real-data and manual acceptance checklist; fix any console/layout issue found.

## Acceptance checklist

- [x] `.claude/specs/17-caption-cleanup.md` exists with every section above.
- [x] `vlm_cache` has `raw_caption` and `objects_json` on both fresh and committed DBs; `init_db` migrates an existing DB idempotently.
- [x] Every one of the 106 frames has exactly one non-null display `caption`, one non-null `raw_caption`, and parseable `objects_json`; every display caption is one sentence of at most 20 words.
- [x] Display captions are deterministic: identical canonical detection sets + zone produce identical text/objects regardless of input order or re-runs.
- [x] The committed DB's display captions collapse to 24 unique on leg A, 4 on B and 7 on C; the FR-5 examples match exactly and the maximum is 20 words.
- [x] `python -m scripts.build_captions` makes zero VLM/network calls; a second run leaves every row unchanged and never overwrites `raw_caption`.
- [x] `python -m scripts.build_search_index` indexes raw captions; the feature-4 free-text counts (`aerial` 42, `overhead` 27, `suburban` 30, `sidewalk` 7, `black` `car` 23) are unchanged.
- [x] `/api/frames/search` still returns every previous field and adds `raw_caption` and ordered `objects`; `/api/frames/at?leg=&t=` returns the greatest `video_offset <= t` or 404, with 422 for missing/non-numeric inputs.
- [ ] `/video` shows the latest frame at or before `currentTime` (no `+0.25`), never appends, holds a caption for at least 1 s until the display text changes, updates immediately on seek, and renders chips that match the displayed caption. *(Implemented and source-asserted; one-time visual playtest pending.)*
- [ ] The caption panel no longer jumps between common 2/3/4-line states; chips wrap at 360px with no horizontal scroll. *(CSS implemented; visual check pending.)*
- [ ] 5×/10× replay scales the hold and does not leave the caption seconds behind; alert toasts still fire in order. *(Implemented and source-asserted; visual check pending.)*
- [x] `pytest -q` is fully green (232 passed, 1 skipped); no test needs a key, network, ffmpeg or a browser; the app stays read-only and adds no runtime dependency.
- [x] No entity, rule, alert, event, detection or FTS-structure change beyond the caption text/columns and the index's source column.

## UI/UX

**Screen:** `/video` caption panel (`#caption-panel`), directly under the player and timeline, above the leg summary.

**Layout:** the existing meta row (`#caption-clock`, `#caption-zone`), the caption paragraph `#caption-text`, then the object-chip list `#caption-objects`. The text reserves at least three lines (four below 460px); the chip row reserves one line. The rest of the page is unchanged.

**States:**

| State | Panel |
|---|---|
| Loading | `Captions load with the video.` · `--:--:--` · `—` · empty chips |
| Empty leg | `No captions for this leg.` · `--:--:--` · `—` · empty chips |
| No frame at this moment | `No caption for this moment.` · `--:--:--` · `—` · empty chips |
| Success | one display sentence · the displayed frame's clock/zone · one chip per canonical object |
| Held | the previous success values remain until ≥1 s and a new display text |
| Error | `detail` message + Retry · `--:--:--` · `—` · empty chips |

**Interaction:** play/pause is native video; timeline and marker clicks seek; alert/event/frame links deep-link to `/video?leg=&t=`. Every explicit seek updates the caption immediately. Playback alone is subject to the 1 s hold. Chips are static text, never buttons.

**Responsive:** 360px–1440px+; the caption wraps and the chips wrap; no horizontal page scroll. At ≥1100px the panel spans the player column as today.

**Accessibility:** the caption is a normal paragraph (no `aria-live`, to avoid per-second announcements); the chip list has an `aria-label`; object identity is text, not colour alone; the existing focus, skip-link, nav and reduced-motion behaviour is untouched.

## Backend / API contract

| Method | Route | Request | Success | Errors |
|---|---|---|---|---|
| GET | `/api/frames/search` | `leg`, `from`, `to`, `objects`, `q` (unchanged) | 200 array; each row adds `raw_caption: string\|null` and `objects: [{kind,label,color,count,text}]` | existing behaviour |
| GET | `/api/frames/at` | `leg` (required), `t` (seconds, required) | 200 FR-9 frame object for the greatest `video_offset <= t` | 404 `{"detail":"frame not found"}`; 422 for missing/non-numeric parameters |

`objects` is the parsed `objects_json` (or `[]` when null). `count` is the display bucket 1/2/3 (3 = "three or more"); `text` is the chip label. All existing fields and filters are unchanged; no auth, CORS, headers or writes are added. `app/` remains read-only.

## Data model

`data/droneops.db`, `vlm_cache` (the authoritative per-frame display record):

| Column | Change |
|---|---|
| `caption` | now the deterministic display caption (was raw VLM prose) |
| `raw_caption` | **new** `TEXT`; the original model sentence, preserved/backfilled |
| `objects_json` | **new** `TEXT`; compact JSON array of display objects (buckets + chip text) |
| `content_hash`, `frame_id`, `model`, `response_json` | unchanged (`response_json` still holds the raw model payload) |

`detections.caption` mirrors the display caption; detections themselves are unchanged. `search_fts` structure is unchanged; its `kind='frame'` rows now index `COALESCE(raw_caption, caption)`. No new tables or indexes. The committed DB is rebuilt offline by `scripts/build_captions.py` and `scripts/build_search_index.py`; the runtime never writes it. The `init_db` migration uses the existing `_add_missing_columns` helper, so existing committed DBs are upgraded in place.

## Security considerations

- **No untrusted text in the builder:** captions are generated from a fixed vocabulary over DB detection values; the only free text is the raw caption, which is stored, not rendered into the builder.
- **XSS:** the UI inserts the display caption and chip text with `textContent`; no caption string reaches `innerHTML`. The API returns plain JSON.
- **No secrets or external calls:** the rebuild reads the committed DB only; no key, network, `.env` or outbound service. The app remains read-only and keyless.
- **Privacy:** person colours are deliberately not printed; no new personal data is derived. Raw captions are already committed in `response_json` and remain available to search.

## External services and cost/rate limits

None. This feature makes no VLM/LLM call and reads no API key; the 106 cached responses are the only source. The offline rebuild and index rebuild are local SQLite passes. The DB grows by two small columns across 106 rows and the `search_fts` text is the same size. No Render setting, dependency or deploy step changes; the deployed app serves the committed results as before.
