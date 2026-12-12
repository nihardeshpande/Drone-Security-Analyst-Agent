# 05 — entity-memory

**Feature:** 5 · **Name:** entity-memory · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Turn per-frame `detections` into persistent **entities** — unique objects ("black car", "worker in orange") tracked across frames — with visit counts and a best-frame thumbnail each, written to `entities` + `entity_sightings` by an offline rebuild script.

**Problem.** Detections are frame-local: leg B contains 52 separate black-vehicle detections that are all the same physical car exiting the basement, and two disjoint person clusters that are two different people. The dashboard's entity cards (feature 9), the rule engine's brief-person and multi-vehicle rules (feature 6) and the QA agent's `get_entity` tool (feature 10) all need object-level rows — first seen, last seen, visits, thumbnail — not raw detections. Nothing computes those today: `data/droneops.db` (106 frames, 550 detections, telemetry complete) has no `entities` tables.

**Expected outcome.** `python -m scripts.build_entities` merges the 550 detections into **22 entities** (leg A 12, leg B 4, leg C 6) in `data/droneops.db`: leg B yields exactly one black-car entity (06:40:00–06:40:16.5, 1 visit) plus one sustained person entity (06:40:00–02) and one brief person entity (06:40:16–16.5); leg C's red car (06:50:00.5–01) is distinct from its two black-car entities (06:50:03–04.5 and 06:50:09–09.5). Every entity has type, color, first/last seen, visits, best frame and thumbnail. Re-running the script is idempotent.

## Scope

**Included**
- `app/db.py`: idempotent DDL for `entities` and `entity_sightings` (added to `SCHEMA`).
- `app/config.py`: `ENTITY_MERGE` — merge-gap and visit-gap thresholds plus the cross-clip flag.
- `scripts/build_entities.py`: offline, deterministic, idempotent full rebuild — color bucketing, merge segmentation, visit counting, best-frame selection, `--data-dir` CLI, exit codes per convention.
- Tests: unit tests for bucketing/segmentation and integration tests over seeded tmp DBs, mirroring `tests/test_search.py`'s seeding helpers. No network, no ffmpeg, no key.
- Real-data acceptance over the committed `data/droneops.db` (one-time, laptop): entity counts and per-entity facts asserted via SQL; committed DB updated by the script.

**Excluded**
- REST endpoints (feature 8, unbuilt): its `/api/entities` routers do plain SELECTs over `entities`/`entity_sightings`. No `app/` query module is added — the consists-of list has none, and the queries are single-table selects.
- Rule-engine consumption (feature 6, unbuilt): reads `entities` rows; its spec defines how.
- Bbox-association / stateful tracking and detection crops: the entity thumbnail is the best frame's existing thumbnail, not a cropped patch. Stateful-vs-stateless comparison is feature 13 (experiments, unbuilt) — this feature ships the stateless merge.
- Events/alerts/summaries writing, pagination, any dashboard rendering (feature 9, unbuilt).

**Constraints**
- `app/` gains DDL and config only — no imports, no logic; all merge logic lives in `scripts/build_entities.py` (importable by pytest, like `scripts.build_search_index`).
- Zone comes only from `telemetry` (feature 3's rule), joined per frame; a frame without a telemetry row degrades to zone `NULL` in sightings and an `unknown` merge bucket, never an error.
- Detections are never modified; `entities`/`entity_sightings` are written only by the offline script. The deployed app never writes them.
- Deterministic: same DB contents ⇒ same entity rows, same ids, regardless of re-runs.
- ISO-8601 UTC string comparison for gaps (lexicographic `ts` ordering is chronological for this format, as in features 1–4).

**Dependencies on other features:** Feature 2 (vlm-captioning-cache) — implemented and merged; its 550 `detections` rows are the input. Feature 3 (telemetry-sim) — implemented and merged; its `telemetry` rows supply the zone (the merge key). Feature 1 (frame-ingest) — implemented and merged; `frames` supply `ts`/`thumb_path`. Feature 4 (sqlite-index-search) — implemented on `feature/04-sqlite-index-search`, not yet merged to main; **not a dependency** (no overlap — this feature touches no search code). Features 6/8/9/10 — unbuilt consumers of this feature's tables.

## User stories

- **US-1 (rule engine, feature 6):** As the brief-person rule, I can distinguish a person entity seen for 2 s from one seen for 0.5 s by reading `entities.first_seen`/`last_seen`. *Acceptance:* the leg B sustained person (06:40:00–02) and brief person (06:40:16–16.5) are separate `entities` rows with the exact first/last-seen values.
- **US-2 (dashboard, feature 9):** As the entity-cards panel, I read one row per object with thumbnail, type/color, first seen, last seen and visits. *Acceptance:* every `entities` row has non-null `type`, `visits ≥ 1`, `best_frame_id` and `thumb_path` that resolve to an existing frame thumbnail.
- **US-3 (developer):** As the developer re-running the build after a re-caption, I get a clean rebuild, not layered state. *Acceptance:* running `python -m scripts.build_entities` twice leaves `COUNT(*)` and every row unchanged; the rebuild is wholesale (delete + insert), so stale entities from a previous run never survive.
- **US-4 (QA agent, feature 10):** As the `get_entity` tool, I can list an entity's sighting frames to answer "when was the black car seen?". *Acceptance:* the leg B black-car entity has one `entity_sightings` row per frame it appears in (34 frames), each with the frame's `ts` and zone.

## Functional requirements

- **FR-1 Entity DDL.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE TABLE IF NOT EXISTS entities (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      type TEXT NOT NULL CHECK (type IN ('person','vehicle')),
      color TEXT,
      features TEXT NOT NULL,
      first_seen TEXT NOT NULL,
      last_seen TEXT NOT NULL,
      visits INTEGER NOT NULL,
      best_frame_id INTEGER NOT NULL REFERENCES frames(id),
      thumb_path TEXT NOT NULL
  );
  CREATE TABLE IF NOT EXISTS entity_sightings (
      entity_id INTEGER NOT NULL REFERENCES entities(id),
      frame_id INTEGER NOT NULL REFERENCES frames(id),
      ts TEXT NOT NULL,
      zone TEXT,
      UNIQUE (entity_id, frame_id)
  );
  ```
  Columns match `architecture.md`. `type` = the detection `kind`; `color` stores the bucket value from FR-3 (`unknown` for NULL detections color); `features` = JSON per FR-8. No migration of existing tables.
- **FR-2 Merge config.** `app/config.py` gains:
  ```python
  # Entity memory: merge detections of the same zone+type+color bucket;
  # gaps larger than merge_gap_sec start a new entity, gaps larger than
  # visit_gap_sec (within one entity) increment the visit count.
  ENTITY_MERGE = {
      "merge_gap_sec": 4.0,
      "visit_gap_sec": 2.0,
      "cross_clip": False,  # same car in zones B and C stays two entities
  }
  ```
  `merge_gap_sec` = 4 s chosen against the real data: the leg C black-car gap is 4.5 s (two cars, matching the clip facts) and the leg B person gap is 14 s (two people); both split. The leg B black car is continuous (max 0.5 s gaps), so it stays one entity. `cross_clip: False` keys merging on zone; `True` (unused) would drop zone from the key.
- **FR-3 Color bucketing.** `bucket_color(color)` normalizes a detection color for the merge key: `None` → `"unknown"`, `"gray"` → `"grey"` (the VLM emits both spellings; mirrors `COLOR_ALIASES`), everything else passes through unchanged (`"dark"`, `"silver"`, … stay as-is). The bucket value is stored in `entities.color`.
- **FR-4 Merge rule.** With `cross_clip = False`, detections are grouped by `(zone, kind, bucket_color)` — zone from `telemetry` via the frame (`LEFT JOIN`; missing → `"unknown"` bucket), kind = person|vehicle, color = FR-3 bucket. Within a group, detections are processed in `(ts, frame_id, detection id)` order: a detection whose gap from the entity's last detection exceeds `merge_gap_sec` starts a **new entity**; a gap exceeding `visit_gap_sec` (but within the merge window) increments the current entity's `visits`. **Label is not a distinguishing feature** — `car`, `sedan`, `suv` of the same color merge (features.md names type+color as the distinguishing feature). Multiple same-bucket detections in one frame (leg B has two black cars per frame at several offsets) merge into one entity; one frame contributes one sighting (FR-5).
- **FR-5 Sightings.** One `entity_sightings` row per distinct frame per entity: `(entity_id, frame_id)` UNIQUE, `ts` = the frame's `ts`, `zone` = the frame's telemetry zone (`NULL` when absent). Entity `first_seen`/`last_seen` = min/max sighting `ts`.
- **FR-6 Best frame.** `best_frame_id` = the frame of the entity's highest-`conf` detection, tie-broken deterministically by `(conf DESC, ts ASC, detection id ASC)` (ties exist in the data — e.g. leg B black-car conf 1.0 at 06:40:13.5 and 14.5). `thumb_path` = that frame's existing `thumb_path` — no new files, no crops. `entities.best_frame_id` references `frames(id)`.
- **FR-7 Rebuild script.** `scripts/build_entities.py` — full wholesale rebuild in one transaction: `DELETE FROM entity_sightings`, `DELETE FROM entities`, then insert all rows; idempotent by construction (same shape as `scripts/build_search_index.py`). Validation: zero `detections` rows → exit 1 with `no detections rows — run scripts.run_vlm first`. After the write, verify written counts equal computed counts. Entity ids are assigned deterministically by processing order: legs A, B, C (config order), groups in first-sighting order, entities within a group in `first_seen` order. CLI: `python -m scripts.build_entities [--data-dir PATH]`; exit codes 0 ok, 1 validation/runtime failure, 2 argparse error. Prints one summary line: `entities: 22 rows (A 12, B 4, C 6)`. Commits, runs `PRAGMA wal_checkpoint(TRUNCATE)`, closes (FR-9 of features 1–4 pattern).
- **FR-8 Features JSON.** `entities.features` stores `{"zone": <zone>, "labels": [<distinct detection labels, sorted>], "detections": <detection count>}` — e.g. the leg B black car: `{"zone": "basement_exit", "labels": ["car", "sedan", "suv"], "detections": 52}`.

## Non-functional requirements

- **Determinism:** identical DB contents ⇒ identical entity rows and ids across re-runs, regardless of insertion order of the detections.
- **Performance:** the whole rebuild is one pass over 550 detections + one transaction; runs in well under a second. No per-entity queries in a loop that re-scan `detections`.
- **Maintainability:** both thresholds and the cross-clip flag live in `app/config.py` (`ENTITY_MERGE`); the script holds no per-leg or hardcoded vocabulary.
- **Reliability:** the rebuild is transactional — a crash mid-build leaves the previous tables intact; queries against an unbuilt (empty) `entities` return `[]`, not errors.
- **Static-export friendliness:** the tables are plain SQLite rows consumed later by feature 8's JSON endpoints.

## Flow

1. Developer runs `python -m scripts.build_entities` (offline, laptop).
2. The script validates `detections` exist, then in one transaction: deletes old `entity_sightings`/`entities`, groups detections by `(zone, kind, color bucket)`, segments them into entities by the merge gap, counts visits, picks best frames, writes `entities` + `entity_sightings`, verifies counts, prints the summary, checkpoints WAL, closes.
3. The committed `data/droneops.db` now carries 22 entity rows; `git add data/` on the implementation branch.
4. Features 6/8/10 read the tables via plain SELECTs; no runtime component ever writes them.

## Edge cases and error handling

- **Two detections of the same bucket in one frame** (leg B at 06:40:05.0 has two black cars): merged into the same entity; the frame yields exactly one sighting row (UNIQUE `(entity_id, frame_id)`).
- **`NULL` detection color** (leg A has 7): bucket `unknown`, stored as `entities.color = 'unknown'`.
- **`gray` vs `grey`** (leg A has 2 + 5): one `grey` bucket per zone. `'dark'` (12 in leg A) is left as its own bucket — collapsing it into `black` is not requested.
- **Tied best-frame confidences** (leg B black car: conf 1.0 twice): deterministic tie-break `conf DESC, ts ASC, detection id ASC`.
- **Frame without telemetry:** zone `NULL` in `entity_sightings`, `unknown` in the merge key and features JSON — degrades, never errors. (All 106 real frames have telemetry; feature 3's acceptance guarantees this.)
- **Empty DB / no detections:** script exits 1 with the `run_vlm` hint; consumers see empty tables.
- **Gap exactly at a threshold** (4.0 s or 2.0 s): gaps *exceeding* the threshold split/visit (`>`), so a 4.0 s gap keeps the entity and increments visits only if > 2.0 s (it does: visits += 1). The 4.5 s leg C gap splits because 4.5 > 4.0.
- **Cross-clip same object** (a black car in both B and C): `cross_clip = False` → two entities (different zones). Enabling the flag would merge them by dropping zone from the key — documented behavior, not exercised by default.
- **Rebuild after a re-caption** (feature 2 re-run): wholesale delete + insert; entity ids change but rows are complete and consistent — nothing downstream persists ids across rebuilds (features 6/8/10 read current ids only).

## Testing requirements

**Unit (no DB)**
- `test_bucket_color`: `gray` → `grey`; `None` → `unknown`; `grey` → `grey`; `dark` → `dark`; case as stored (values are lowercase in the DB).
- `test_segmentation`: on a synthetic ts list, gaps of 0.5 s keep one entity; a 4.5 s gap → 2 entities; a 14 s gap → 2 entities; a 3.5 s gap → 1 entity with `visits = 2`; a 2.0 s gap → 1 entity, `visits = 1` (threshold is `>`).
- `test_best_frame`: among `(conf 0.9, ts early)`, `(conf 1.0, ts later)`, `(conf 1.0, ts earliest-of-ties)`, the highest conf wins; conf ties pick earliest ts; full ties pick lowest detection id.
- `test_schema_entities`: `init_db` on a tmp DB creates `entities` and `entity_sightings`; the `(entity_id, frame_id)` UNIQUE constraint rejects a duplicate sighting row.

**Integration (tmp DB seeded with frames, detections, telemetry — helpers mirroring `tests/test_search.py`)**
- `test_leg_b_scenario`: seed 6 B-frames spanning 0–16.5 s with black-car detections throughout (0.5 s spacing), person detections at 0–2 s and at 16–16.5 s. Build → exactly 1 black-car entity (first_seen/last_seen = span, visits = 1) + 2 person entities (sustained: 5 sightings; brief: 2 sightings) + 1 white-car entity if seeded.
- `test_leg_c_scenario`: red car at 0.5–1.0 s, black cars at 3–4.5 s and 9–9.5 s (4.5 s gap) → red entity distinct from both black entities; 2 black-car entities, 1 each.
- `test_duplicate_same_frame`: two same-bucket detections in one frame → 1 sighting row, 1 entity.
- `test_best_frame_thumb`: entity's `best_frame_id`/`thumb_path` point at the highest-conf detection's frame and its thumbnail.
- `test_cross_leg_no_merge`: identical type+color detections in legs B and C (different zones) → 2 entities.
- `test_no_telemetry_zone`: frame without a telemetry row → sighting `zone` NULL, entity still built under the `unknown` zone bucket.
- `test_rebuild_idempotent`: run `build_entities` twice → identical `entities` and `entity_sightings` rows (compare full row sets, not just counts).
- `test_empty_db`: fresh DB, no detections → `main()` returns 1 with the run_vlm hint.

**Real-data acceptance (one-time, laptop — SQL over `data/droneops.db` after the script run; the integration tests above are what pytest asserts)**
- Total: `entities` = 22 (A 12, B 4, C 6).
- Leg B: one black-car entity `{first_seen 06:40:00, last_seen 06:40:16.5, visits 1, detections 52}`; sustained person `{06:40:00–06:40:02, visits 1, 5 sightings}`; brief person `{06:40:16–06:40:16.5, visits 1, 2 sightings}`; one white-car entity `{06:40:00–06:40:16.5, visits 1}`.
- Leg C: red car `{06:50:00.5–06:50:01, visits 1}`; black sedan `{06:50:03–06:50:04.5, visits 1}`; black suv/car `{06:50:09–06:50:09.5, visits 1}`; worker orange `{06:50:05.5–06:50:08, visits 1}`; person black `{06:50:05–06:50:08.5, visits 2}` (3.5 s internal gap); white suv `{06:50:08.5, visits 1}`.
- Every entity: `type` ∈ {person, vehicle}, `visits ≥ 1`, `thumb_path` exists on disk under `data/`, `best_frame_id` resolves, `features` JSON parses.
- Re-run → row-identical.

## Implementation plan

1. **DDL + config + bucketing** — `SCHEMA` tables (FR-1), `ENTITY_MERGE` (FR-2), `bucket_color` (FR-3). Verify: `test_bucket_color`, `test_schema_entities` (init_db creates both tables) pass.
2. **Merge logic** — segmentation, visits, sightings, best-frame, features JSON (FR-4–6, FR-8) as pure functions in `scripts/build_entities.py`. Verify: segmentation/best-frame unit tests + the seeded-DB integration tests pass; `pytest -q` fully green.
3. **Script + real-data acceptance** — CLI wrapper, transaction, validation, checkpoint (FR-7); run over `data/`, SQL-verify the 22-entity expectations above, re-run for idempotency, commit `data/` (implementation task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/05-entity-memory.md` exists with every section above.
- [x] `pytest -q` green (71 passed); no test needs network, ffmpeg or an API key.
- [x] `python -m scripts.build_entities` writes 22 entities (A 12, B 4, C 6) + 206 sightings; a second run is row-identical.
- [x] Leg B yields one black-car entity + one sustained person entity + one brief person entity (with the exact first/last-seen spans above).
- [x] Leg C's red car and black cars are distinct entities (red ≠ either black; the two black cars are separate entities per the 4.5 s gap).
- [x] Each entity has a thumbnail (`thumb_path` resolving under `data/`) and correct `first_seen`/`last_seen`/`visits`; expected entity counts asserted in pytest (integration scenarios).
- [x] `app/` gains only DDL + config — no logic, no imports beyond what exists; the deployed app never writes entity tables.
- [x] Zone in entity rows originates only from `telemetry` (FR-4); cross-clip merging is off by default.

## UI/UX

Not applicable: offline rebuild + SQLite tables. The entity cards (thumbnail, type/color, first seen, last seen, visits) are feature 9, unbuilt; they render `GET /api/entities` rows shaped by these tables.

## Backend / API contract

Not applicable: no endpoints in this feature. Feature 8 (unbuilt) adds `GET /api/entities` and `GET /api/entities/{id}` as plain SELECTs over `entities` joined to `entity_sightings` for the sightings list.

## Data model

Two new tables in `data/droneops.db` (FR-1), created by the idempotent `init_db` and populated offline by `scripts/build_entities.py` per `architecture.md`'s listed columns. `UNIQUE (entity_id, frame_id)` on `entity_sightings` enforces one sighting per frame and doubles as the `entity_id`-prefixed access path (22 entities × ≤49 sightings — no further indexes needed at this scale). No migration of existing tables; `frames`, `detections`, `telemetry` are read-only here. `entities.best_frame_id` keeps the FK to `frames`.

## Security considerations

Not applicable: local offline rebuild over project-owned data; no user input reaches any query (the script's only input is `--data-dir`); the deployed app only reads.

## External services and cost/rate limits

None. Pure local SQLite; no network calls, no VLM spend, no API keys. The free-tier deploy is unaffected (committed `data/droneops.db` grows by two populated tables, a few KB).
