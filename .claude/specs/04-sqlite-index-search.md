# 04 — sqlite-index-search

**Feature:** 4 · **Name:** sqlite-index-search · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Give the system indexed, SQLite-native search over the footage: an FTS5 free-text index over frame captions (and, later, event text) plus query helpers for the three dashboard search paths — time range, object chips, free text — with clean empty-result handling.

**Problem.** The dashboard's frame-search panel (feature 9) and the QA agent's `search_frames` tool (feature 10) need to find frames by time range, by object ("person", "car by color", "truck") and by free text. The data is already in `data/droneops.db` (`frames`, `vlm_cache` captions, `detections`), but there is no FTS index and no shared query layer — feature 8's `/api/frames/search?leg=&from=&to=&objects=&q=` needs exactly one module to call, and both consumers must return an empty list for an impossible query, not an error.

**Expected outcome.** `python -m scripts.build_search_index` populates a `search_fts` FTS5 virtual table from the 106 cached captions into `data/droneops.db`; `app/search.py` exposes `search_frames(conn, ...)` composing the three paths; time-range, object-chip and free-text searches each return the expected leg-A frames; `car:black` and free text `"black" "car"` both find the leg B basement-exit frames; an impossible query returns `[]`.

## Scope

**Included**
- `app/search.py`: query helpers over a `sqlite3.Connection` — `search_by_time`, `search_by_object`, `search_free_text`, and the composing `search_frames` — plus free-text sanitization and chip parsing. Pure Python, no network, no ffmpeg, no VLM SDK.
- `app/db.py`: idempotent FTS5 DDL for the `search_fts` virtual table (added to `SCHEMA`).
- `app/config.py`: `OBJECT_CHIPS` definitions (person, car, truck) including the grey/gray color alias.
- `scripts/build_search_index.py`: offline, idempotent full rebuild of `search_fts` from `vlm_cache` captions; `--data-dir`; exit codes per convention.
- Tests: unit tests for sanitization/chip parsing/schema and integration tests over a seeded tmp DB. No network, no ffmpeg, no key.
- Verification that the existing indexes `idx_frames_leg_ts` and `idx_detections_kind_label` (created by features 1–2) cover the time and object paths — no new B-tree indexes are needed at 106 frames.

**Excluded**
- REST endpoints (feature 8) — this feature provides the functions feature 8's router will call, no HTTP here.
- Event text rows in `search_fts` (feature 6, unbuilt): the schema accepts `kind='event'` rows, but nothing writes them yet; feature 6's spec will require its run to add them. Marked as an unbuilt dependency.
- Entity merging (5), rules/alerts (6), dashboard rendering (9), QA intent routing (10). No pagination, relevance ranking or fuzzy matching — plain FTS5 implicit-AND queries only.

**Constraints**
- `app/` must not import anything from `scripts/` or anything network/ffmpeg-bound.
- Captions are read from `vlm_cache` (the authoritative copy; frames with zero detections still have one); `detections.caption` is not a search source.
- The zone in search results comes only from `telemetry` via a `LEFT JOIN` on `(leg, ts)` (feature 3's rule); a frame without a telemetry row yields zone `NULL`, never an error.
- Free text must never reach FTS5 raw: user input can contain FTS5 operators/quotes, so the query is rebuilt from tokens before `MATCH`.
- Deterministic: same DB contents ⇒ same index rows and same query results; no wall-clock, no randomness.

**Dependencies on other features:** Feature 1 (frame-ingest) and feature 2 (vlm-captioning-cache) — implemented and merged; `frames`, `vlm_cache`, `detections` rows exist. Feature 3 (telemetry-sim) — implemented and merged; its `telemetry` rows supply the zone (LEFT JOIN, so absence degrades to `NULL` rather than failing). Feature 6 (events) — **unbuilt**; `search_fts` reserves `kind='event'` for it and this feature ships without event rows.

## User stories

- **US-1 (REST API, feature 8):** As the `/api/frames/search` router, I can call one function with optional leg, time range, object chip and free-text filters and get a plain list of frame rows. *Acceptance:* `search_frames(conn, leg="A", ts_from=..., ts_to=..., chip="car", q="parking")` returns frame rows sorted by `(leg, ts)`, each carrying caption and zone; every combination of absent filters works.
- **US-2 (QA agent, feature 10):** As the QA agent's `search_frames` tool, I can run each path standalone and get an answer, never an exception, for any query shape. *Acceptance:* unknown chip `"boat"`, empty `q`, impossible time range → `[]` in all cases.
- **US-3 (developer):** As the developer re-running the index builder, I get the same index and no duplicates. *Acceptance:* a second run of `python -m scripts.build_search_index` leaves `COUNT(*)` and row contents of `search_fts` unchanged (106 `frame` rows).

## Functional requirements

- **FR-1 FTS schema.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    text,
    kind UNINDEXED,   -- 'frame' now; 'event' reserved for feature 6
    ref_id UNINDEXED  -- frames.id, later events.id
  );
  ```
  A standalone (non-external-content) table: one row per indexed text, rebuilt wholesale by FR-2. Frame queries filter `kind = 'frame'`.
- **FR-2 Index build.** `scripts/build_search_index.py` reads every caption as `SELECT v.frame_id, v.caption FROM vlm_cache v` and writes one `search_fts` row per caption: `text = caption`, `kind = 'frame'`, `ref_id = frame_id`. Full rebuild in one transaction: `DELETE FROM search_fts` then insert all — idempotent by construction. Validation: `SELECT COUNT(*) FROM frames` == 0 → exit 1 with `no frames rows — run scripts.ingest_frames first`; frames without a `vlm_cache` caption are reported (`N frames without captions — run scripts.run_vlm first`) as a warning on stdout, build still succeeds. After the write, verify the written count equals the caption count. CLI: `python -m scripts.build_search_index [--data-dir PATH]`. Exit codes match features 1–3: 0 ok, 1 validation/runtime failure, 2 argparse error. Prints one summary line: `search_fts: 106 frame rows`.
- **FR-3 Time path.** `search_by_time(conn, leg=None, ts_from=None, ts_to=None) -> list[sqlite3.Row]` selects from `frames` using `idx_frames_leg_ts` (optional `leg = ?`, optional `ts >= ?` / `ts <= ?` — ISO-8601 UTC strings compare lexicographically), `LEFT JOIN telemetry t ON t.leg = f.leg AND t.ts = f.ts` for `zone`, `LEFT JOIN vlm_cache v ON v.frame_id = f.id` for `caption`. Result rows: `id, leg, ts, video_offset, image_path, thumb_path, caption, zone`, ordered by `(leg, ts)`. No filters → all frames.
- **FR-4 Object path.** `search_by_object(conn, chip) -> list[sqlite3.Row]` parses `chip` as `name[:color]` (e.g. `person`, `car`, `car:black`) against `OBJECT_CHIPS` (FR-7): `name` must match a chip key, `color` is optional and must be a known `COLOR_WORDS` token (with `grey` matching both `grey` and `gray` stored values). The query selects `DISTINCT frame_id` from `detections` with `kind = ?` and `label IN (<chip labels>)` — using `idx_detections_kind_label` — plus `color IN (<color or alias>)` when given, then returns the same row shape as FR-3 for those frame ids, ordered by `(leg, ts)`. An unknown chip name, unknown color or a chip with no matches → `[]`.
- **FR-5 Free-text path.** `search_free_text(conn, q) -> list[sqlite3.Row]`: sanitize `q` by tokenizing on `[a-z0-9]+` (case-insensitive) and joining the tokens double-quoted with single spaces (FTS5 implicit AND: `"black" "car"`); no raw operator, quote or bracket reaches `MATCH`. A query with zero tokens → `[]`. The query is `SELECT ref_id FROM search_fts WHERE search_fts MATCH ? AND kind = 'frame'`, then the same row shape as FR-3 for those frame ids, ordered by `(leg, ts)`.
- **FR-6 Composition.** `search_frames(conn, leg=None, ts_from=None, ts_to=None, chip=None, q=None) -> list[sqlite3.Row]` applies whichever filters are present with AND semantics: intersect the frame-id sets from FR-3/FR-4/FR-5 (all queries return their frame ids via the shared row shape, so the composition intersects on `id` and re-sorts by `(leg, ts)`). Every filter optional; none given → all frames. This is the single entry point feature 8's `/api/frames/search` and feature 10's tool will call.
- **FR-7 Chips config.** `app/config.py` gains:
  ```python
  OBJECT_CHIPS = {
      "person": {"kind": "person", "labels": None},          # any label of that kind
      "car": {"kind": "vehicle", "labels": ["car", "sedan", "suv", "van"]},
      "truck": {"kind": "vehicle", "labels": ["truck", "pickup"]},
  }
  COLOR_ALIASES = {"grey": ("grey", "gray")}  # VLM emits both spellings
  ```
  Labels reflect the actual detection vocabulary in the committed DB (car, sedan, suv, van, pickup, truck, trailer, person, worker); `labels: None` means any label. The chip list is what the dashboard (feature 9) renders.
- **FR-8 Empty-result contract.** No combination of well-formed filters may raise: zero matches, unknown chip, empty free text, `ts_from > ts_to`, empty tables → `[]` every time. The only error paths are programming errors (bad connection), not query shapes.
- **FR-9 DB finalization.** Same as features 1–3: the build script commits, runs `PRAGMA wal_checkpoint(TRUNCATE)`, closes; the committed `data/droneops.db` includes the populated `search_fts`.

## Non-functional requirements

- **Determinism:** identical DB contents ⇒ identical index rows and identical query results, regardless of insert order or re-runs.
- **Performance:** each helper query over the 106-frame DB completes in well under 10 ms (index lookups + small joins); the rebuild is one transaction over 106 rows.
- **Maintainability:** chip definitions and color aliases live in `app/config.py`; `app/search.py` holds no per-leg or hardcoded vocabulary.
- **Reliability:** the rebuild is transactional — a crash mid-build leaves the previous index intact; queries against an unbuilt (empty) index return `[]`, not errors.

## Flow

1. Developer runs `python -m scripts.build_search_index` (offline, laptop).
2. Script validates frames/captions exist, deletes `search_fts` contents and inserts one `frame` row per cached caption in one transaction; verifies the count; prints the summary; checkpoints and closes.
3. At runtime, feature 8's router (and feature 10's tool) calls `app/search.search_frames(conn, ...)` with the request's filters; the helper composes the indexed paths and returns frame rows.
4. No runtime component ever writes `search_fts`; the deployed app queries only.

## Edge cases and error handling

- **FTS5 operator/quote input** (`"black car" AND *`, `NEAR(`, `"`): the sanitizer rebuilds the query from `[a-z0-9]+` tokens, so operators become literals or vanish; never an `fts5 syntax error`.
- **Empty or punctuation-only `q`:** zero tokens → `[]` without touching FTS.
- **Unknown chip (`boat`) / unknown color (`car:mauve`):** `[]`, not an error — the dashboard's chips come from `OBJECT_CHIPS` anyway.
- **`grey` vs `gray`:** both spellings exist in `detections.color` (e.g. leg A has 4 `grey` + 2 `gray` cars); `COLOR_ALIASES` makes `car:grey` match both.
- **`ts_from > ts_to`:** empty range → `[]`.
- **Frame with no caption (uncaptioned frame):** still returned by time/object paths with `caption = NULL`; absent from free-text results. The build script warns about it (FR-2).
- **Frame with no telemetry row:** zone `NULL` (LEFT JOIN), row still returned.
- **Empty DB / unbuilt index:** all helpers → `[]`; build script → exit 1 with the ingest hint.
- **Composed filters with disjoint matches:** intersection is empty → `[]`.
- **FTS5 on the deploy target:** the committed DB ships with the index built; `CREATE VIRTUAL TABLE IF NOT EXISTS` is a no-op at startup, and the app only queries. Local SQLite 3.50.4 has FTS5; Render's stock Python bundles it too, verified as part of feature 11's deploy checklist — if it were missing, only search would degrade, and the fix is a one-line guard in feature 8.
- **Rebuild after feature 6 lands:** the wholesale rebuild deletes `event` rows too; feature 6's spec must therefore rebuild event rows itself (or this script must read them) — noted here so feature 6's spec addresses it.

## Testing requirements

**Unit (no DB, no network)**
- `test_sanitize_query`: `"black car"` → `"black" "car"`; `"NEAR(x) AND \"y\""` → `"near" "x" "and" "y"` (all tokens quoted literals); `"..."` → empty → `None`; plain word → quoted word.
- `test_parse_chip`: `person` → kind person, any label; `car:black` → vehicle, labels [car, sedan, suv, van], color black; `car:grey` → colors (grey, gray); `boat` → None; `car:mauve` → None; `Car:Black` → case-insensitive.
- `test_schema_fts`: `init_db` on a tmp DB creates `search_fts` (queryable via `SELECT count(*) FROM search_fts`); inserting a `frame` row and matching it with `MATCH` works.

**Integration (tmp DB seeded with synthetic frames, vlm_cache, detections, telemetry; index built by the script's build function)**
- `test_time_path`: seed 6 A-frames + 4 B-frames with distinct ts; `search_by_time(leg="A")` → 6 rows ordered by ts with zone from telemetry; `ts_from`/`ts_to` slice returns the middle 4; `ts_from > ts_to` → `[]`.
- `test_object_path`: seed detections (black sedan, white car, person); `car:black` → only the black-sedan frame; `person` → person frame; `truck` → `[]` (none seeded); unknown chip → `[]`.
- `test_free_text_path`: seed captions; `search_free_text("black car")` → exactly the frames whose captions contain both words; `search_free_text("zzz-nonexistent")` → `[]`; punctuation-only query → `[]`.
- `test_composition`: chip + time range + q intersect — a frame matching only two of three filters is excluded; single-filter calls match the standalone helpers.
- `test_build_idempotent`: run the build twice → same `COUNT(*)`, same rows (`kind='frame'`); rebuild after extra caption rows adds them without duplicates.
- `test_empty_db`: fresh DB, no seeds → all helpers `[]`; build script → exit 1 with the ingest hint.

**Real-data acceptance (one-time, laptop only — SQL over `data/droneops.db` after running the script)**
- Time: `search_by_time(leg="A", ts_from="2026-06-12T07:10:00.000Z", ts_to="2026-06-12T07:10:10.000Z")` → the 21 frames at offsets 0–10 s.
- Chips (verified): `car:black` → 79 frames (A 39, B 34, C 6); `truck` → 6 leg A frames (5 black/white truck detections); `person` → legs B (7) and C (8).
- Free text (verified): `"black" "car"` → 23 frames (B 22, C 1). Exact-token FTS gives 22 leg B frames; a `LIKE '%black%' AND '%car%'` substring check gives 25 because three captions say "cars" (a distinct FTS token).
- Impossible: `search_frames(leg="A", chip="person")` → `[]` (leg A has zero person detections); also an impossible free-text query → `[]`.
- Rebuild re-run → 106 `frame` rows unchanged (implementation task, not this spec task).

## Implementation plan

1. **DDL + config + parsers** — FTS DDL (FR-1), `OBJECT_CHIPS`/`COLOR_ALIASES` (FR-7), sanitizer + chip parser (FR-5/4 parsing). Verify: `test_sanitize_query`, `test_parse_chip`, `test_schema_fts` pass.
2. **Search helpers** — `search_by_time` / `search_by_object` / `search_free_text` / `search_frames` (FR-3–6, FR-8). Verify: the seeded-DB integration tests pass; `pytest -q` fully green.
3. **Build script + real-data acceptance** — `scripts/build_search_index.py` (FR-2, FR-9), run over `data/`, SQL-verify the real-data checks above, re-run for idempotency, commit `data/` (implementation task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/04-sqlite-index-search.md` exists with every section above.
- [x] `pytest -q` green (67 passed); no test needs network, ffmpeg or an API key.
- [x] `python -m scripts.build_search_index` populates `search_fts` with one `frame` row per cached caption (106); a second run changes nothing.
- [x] Search by time range, object chip and free text each return the expected frames for leg A (time slice 21 frames; `car:black`, `truck`, `person` return the expected legs).
- [x] `car:black` and free text `"black" "car"` find the leg B basement-exit frames.
- [x] An impossible query returns an empty list, not an error (unknown chip, empty `q`, `ts_from > ts_to`, operator-laden `q`, empty DB).
- [x] Existing indexes `idx_frames_leg_ts` and `idx_detections_kind_label` are exercised by the time and object paths; no new B-tree indexes added.
- [x] `app/` gains no network/ffmpeg/VLM import; the deployed app only queries the index.

## UI/UX

Not applicable: SQLite index + query helpers. The search UI (time slider, object chips, FTS box, thumbnail grid) is feature 9; the chips it renders come from `OBJECT_CHIPS`.

## Backend / API contract

Not applicable: no endpoints in this feature. `search_frames` is the single function feature 8's `GET /api/frames/search?leg=&from=&to=&objects=&q=` will call, mapping `from`/`to` → `ts_from`/`ts_to` and `objects` → `chip`.

## Data model

New FTS5 virtual table `search_fts` (FR-1) in `data/droneops.db`, created by the idempotent `init_db` and populated offline by `scripts/build_search_index.py`. Standalone content (not external-content) so captions now and event text later (feature 6, unbuilt) share one index with `kind`/`ref_id` discriminator columns. No migration of existing tables; `frames`, `vlm_cache`, `detections`, `telemetry` are read-only here. The existing `idx_frames_leg_ts` and `idx_detections_kind_label` cover the time and object paths.

## Security considerations

Not applicable: local/offline indexing over project-owned data; the deployed app only queries. Free text is sanitized before `MATCH`, so no SQL or FTS5 injection surface through `q`.

## External services and cost/rate limits

None. Pure local SQLite; no network calls, no VLM spend, no API keys. The free-tier deploy is unaffected (queries over the committed DB only).
