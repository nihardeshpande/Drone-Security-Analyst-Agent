# 03 — telemetry-sim

**Feature:** 3 · **Name:** telemetry-sim · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Generate simulated telemetry — time, x/y site-plan position, altitude, battery, zone — for every leg, stored as `telemetry` rows in SQLite, joined to `frames` by timestamp. Telemetry is the **only** source of the zone name downstream (features 5, 6, 8, 9).

**Problem.** Downstream features need, per frame, a zone name and (for the drone leg) a flight position and battery/altitude signal: the rule engine (6) evaluates the battery <20 % rule and zone schedules, the dashboard (9) and patrol map (12) read position/battery/altitude by `ts`, and `GET /api/telemetry?leg=` (8) serves the rows. The real clips carry no flight controller or camera metadata, so the telemetry is simulated from per-leg scenarios in `app/config.py` — deterministic, committed, never recomputed at runtime.

**Expected outcome.** `python -m scripts.gen_telemetry` writes one `telemetry` row per `frames` row (A 49, B 34, C 23) into `data/droneops.db`, each carrying its leg's zone; the drone leg's battery profile crosses 20 % at the scripted moment (first frame below 20 % at `video_offset` 14.0 s, ts `2026-06-12T07:10:14.000Z`); a second run changes nothing.

## Scope

**Included**
- `scripts/gen_telemetry.py`: frame reader, scenario interpolation, row builder, idempotent upsert, CLI.
- `app/config.py`: `TELEMETRY` per-leg scenario block (drone waypoints; CCTV camera positions) and `LOW_BATTERY_PCT`.
- `app/db.py`: idempotent DDL for the `telemetry` table (added to `SCHEMA`).
- Tests: unit tests for interpolation/row building/schema and integration tests over a seeded tmp DB. No network, no ffmpeg, no key.

**Excluded**
- Search/FTS (4), entity merging (5), rules/alerts (6), API endpoints (8), dashboard/map rendering (9, 12). The map itself is feature 12; this feature only stores the x/y path it will consume.
- Real flight-controller / MAVLink / EXIF metadata parsing — the telemetry is simulated by design.
- Schedules and thresholds (feature 6's config); this feature stores data only.
- Any runtime component: `app/` gains only config constants and DDL; no serving, no background generation.

**Constraints**
- One telemetry row per frame, keyed `(leg, ts)` with the ts string copied verbatim from `frames` — the join is exact, so "every frame resolves to exactly one zone" holds by construction.
- `app/` must not import anything from `scripts/` or anything network/ffmpeg-bound.
- Determinism: no wall-clock or machine-specific value in any row; identical config + frames ⇒ identical telemetry rows.
- `lat`/`lon` are stored as NULL everywhere (see Data model); position is x/y normalized to 0–1, top-left origin, as consumed by feature 12's SVG site plan.
- Zone values come from `LEGS[leg]["zone"]` (set in feature 1) but downstream code reads them **only** from `telemetry`, never from config or `frames`.

**Dependencies on other features:** Feature 1 (frame-ingest) — implemented and merged; `frames` rows exist. Feature 2 (vlm-captioning-cache) — implemented on this branch's base; not a data dependency (telemetry never reads detections), but its spec/code share `app/config.py` and `app/db.py`, so this branch is stacked on it. No unbuilt dependencies.

## User stories

- **US-1 (rule engine, feature 6):** As the rule engine, I can resolve every frame to exactly one zone and read the drone's battery at that frame's timestamp. *Acceptance:* `SELECT t.zone, t.battery FROM frames f JOIN telemetry t ON f.leg = t.leg AND f.ts = t.ts WHERE f.leg='A'` returns one row per frame with zone `perimeter_street`; battery decreases monotonically.
- **US-2 (dashboard/map, features 9/12):** As the dashboard, I can draw the drone's path and a battery/altitude series indexed by frame ts. *Acceptance:* `SELECT ts, x, y, altitude, battery FROM telemetry WHERE leg='A' ORDER BY ts` returns 49 rows with x/y/altitude/battery all non-NULL; CCTV legs return fixed x/y with battery/altitude NULL.
- **US-3 (developer):** As the developer re-running the generator, I get identical rows and no duplicates. *Acceptance:* second run of `python -m scripts.gen_telemetry` leaves `COUNT(*)`, ids and values unchanged.

## Functional requirements

- **FR-1 Config.** `app/config.py` gains:
  ```python
  LOW_BATTERY_PCT = 20

  TELEMETRY = {
      "A": {  # drone: waypoint lists (t, value) piecewise-linear in video_offset
          "path": [(0.0, 0.08, 0.82), (12.0, 0.45, 0.50), (24.704, 0.90, 0.18)],
          "altitude": [(0.0, 45.0), (12.0, 60.0), (24.704, 35.0)],
          "battery": [(0.0, 95.0), (10.0, 65.0), (14.0, 18.0), (24.704, 10.0)],
      },
      "B": {"camera_pos": (0.50, 0.50)},  # cctv: fixed position, zone only
      "C": {"camera_pos": (0.50, 0.50)},
  }
  ```
  The 10–14 s battery segment is the scripted low-battery dip: battery crosses `LOW_BATTERY_PCT` at t ≈ 13.83 s, so the first frame below 20 % is at `video_offset` 14.0. Leg A's altitude stays in the 35–60 m band so real footage never fires feature 6's altitude rule (violations come from feature 7's scripted scenarios).
- **FR-2 Interpolation.** A pure function `interp(waypoints, t)` (in `scripts/gen_telemetry.py`) does piecewise-linear interpolation over `(t, value)` pairs, clamped at both ends (t before the first or after the last waypoint returns the endpoint value). Waypoint lists must be non-empty, sorted by t, and start at t ≤ 0.0 — anything else fails fast with a clear message naming the config key. Path waypoints are `(t, x, y)` triples interpolated segment-wise.
- **FR-3 Schema.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE TABLE IF NOT EXISTS telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    leg TEXT NOT NULL,
    ts TEXT NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    lat REAL,
    lon REAL,
    altitude REAL,
    battery REAL,
    zone TEXT NOT NULL,
    UNIQUE (leg, ts)
  );
  CREATE INDEX IF NOT EXISTS idx_telemetry_leg_ts ON telemetry(leg, ts);
  ```
- **FR-4 Row building.** Read `frames` rows for the leg in `video_offset` order; for each, build one telemetry row with `ts` copied verbatim from the frame row. Drone leg (kind `drone`): `x`/`y` from `path`, `altitude` from `altitude`, `battery` from `battery`, each interpolated at the frame's `video_offset`; values rounded to 3 decimals. CCTV legs (kind `cctv`): `x`/`y` from `camera_pos`; `altitude`/`battery` NULL. All legs: `lat`/`lon` NULL, `zone` = `LEGS[leg]["zone"]`. The mapping is a pure function of `(leg config, frame row)` — unit-testable without a DB.
- **FR-5 Idempotent upsert.** Insert with `ON CONFLICT(leg, ts) DO UPDATE SET x=excluded.x, y=excluded.y, lat=excluded.lat, lon=excluded.lon, altitude=excluded.altitude, battery=excluded.battery, zone=excluded.zone`; existing ids preserved. All rows for a leg are written in one transaction; a failure rolls back that leg only.
- **FR-6 CLI.** `python -m scripts.gen_telemetry [--leg A|B|C] [--data-dir PATH] [--force]`. Default processes all legs; `--data-dir` relocates the DB (`--force` accepted for convention-compatibility: with the upsert in place it deletes and regenerates the leg's rows; default behaviour is already idempotent). Prints one summary line per leg (`leg A: 49 telemetry rows`). Exit codes match features 1–2: 0 ok, 1 validation/runtime failure, 2 argparse error.
- **FR-7 Validation.** Before generating, verify the leg has `frames` rows (`SELECT COUNT(*) FROM frames WHERE leg = ?`); zero rows fails that leg with `leg X: no frames rows — run scripts.ingest_frames first`. After upsert, verify the written count equals the frame count; a mismatch fails the leg.
- **FR-8 DB finalization.** Same as features 1–2: commit, `PRAGMA wal_checkpoint(TRUNCATE)`, close; the committed `data/droneops.db` includes telemetry rows.

## Non-functional requirements

- **Determinism:** identical config + frames ⇒ byte-identical row values; no wall-clock reads anywhere.
- **Performance:** full generation over all 106 frames completes in well under 1 s (pure arithmetic + one transaction per leg).
- **Maintainability:** all scenario numbers live in `app/config.py`; the generator has no hardcoded per-leg values.
- **Reliability:** a partial failure leaves no rows for that leg (transaction) and is recoverable by re-running.

## Flow

1. Developer runs `python -m scripts.gen_telemetry` (optionally `--leg A` first, per walking-skeleton order).
2. Script validates the leg's `frames` rows exist; reads them in `video_offset` order.
3. For each frame, interpolate the leg's scenario at `video_offset` and build the row (FR-4).
4. Upsert all rows for the leg in one transaction; verify the count (FR-5/7).
5. Per-leg summary; checkpoint and close. Re-running is a no-op upsert.

## Edge cases and error handling

- **Leg with no frames rows:** fail that leg with the FR-7 message; other legs still run; exit 1 if any selected leg failed.
- **Re-run:** upsert by `(leg, ts)` leaves ids and row count unchanged.
- **Frames added by a re-ingest (new offsets):** those frames get telemetry rows on the next run; existing rows are untouched.
- **Malformed waypoint list** (empty, unsorted, first t > 0, path triples of wrong length): fail fast before any write, naming the config key.
- **video_offset past the last waypoint** (e.g. frames at 24.5 s with waypoints ending at 24.704 — or a config whose last waypoint ends early): clamp to the last waypoint value (FR-2).
- **Midnight rollover:** not applicable — ts strings are copied verbatim from `frames`; no timestamp math happens here.
- **Invalid `--leg`:** argparse exits 2 with the allowed choices.
- **Existing DB from later features:** `CREATE TABLE IF NOT EXISTS` never drops data; only `telemetry` rows are upserted.

## Testing requirements

**Unit (no DB, no ffmpeg)**
- `test_interp`: mid-segment value (e.g. `interp([(0,95),(10,65)], 5)` → 80); clamped before first and after last waypoint; `(t, x, y)` path triples interpolate both components.
- `test_battery_crossing`: interpolating leg A's battery at each frame offset 0.0…24.0 in 0.5 steps → the first offset with battery < `LOW_BATTERY_PCT` is exactly 14.0 (value 18.0 at 14.0; 23.875 at 13.5).
- `test_row_build_drone`: leg A config + a synthetic frame row (offset 12.0) → x=0.45, y=0.50, altitude=60.0, battery 41.5, zone `perimeter_street`, lat/lon NULL.
- `test_row_build_cctv`: leg B config + frame row → x=0.5, y=0.5, battery NULL, altitude NULL, zone `basement_exit`.
- `test_zone_names`: `LEGS`-derived zone for A/B/C == `perimeter_street`/`basement_exit`/`main_gate`.
- `test_malformed_waypoints`: empty list, unsorted list, first t > 0 → ValueError naming the key.
- `test_schema_and_upsert`: `init_db` creates `telemetry` + `idx_telemetry_leg_ts`; inserting the same `(leg, ts)` twice yields one row with updated values and unchanged id.

**Integration (tmp DB seeded with synthetic `frames` rows; no ffmpeg)**
- `test_full_generation`: seed 10/8/6 synthetic frames rows (A/B/C) with realistic ts strings → run the generator → each frame joins exactly one telemetry row (`GROUP BY` join count == 1 everywhere); zones per leg correct; A rows have non-NULL battery/altitude, B/C rows have NULL.
- `test_rerun_idempotent`: run twice → same row count, same ids, same values.
- `test_leg_filter`: `--leg B` writes only B rows.
- `test_new_frame_added`: insert one extra frame row, re-run → exactly that frame gains a telemetry row; others untouched.

**Edge**
- `test_no_frames`: empty `frames` table → exit 1, stderr names the leg and the ingest hint, no telemetry rows.
- `test_invalid_leg`: argparse exit 2.

**Manual (one-time, laptop only)**
- Run `python -m scripts.gen_telemetry` against the real `data/droneops.db`; SQL-verify: 49/34/23 rows, every frame joins one row, first battery < 20 at `2026-06-12T07:10:14.000Z`; commit the updated `data/droneops.db` (implementation task, not this spec task).

## Implementation plan

1. **Config + DDL + interpolation** — `TELEMETRY`/`LOW_BATTERY_PCT` (FR-1), `telemetry` DDL (FR-3), `interp` with fail-fast validation (FR-2). Verify: `test_interp`, `test_battery_crossing`, `test_malformed_waypoints`, `test_schema_and_upsert` pass.
2. **Row builder + upsert + CLI** — pure row builder (FR-4), transactional upsert + validation (FR-5/7), CLI flags and exit codes (FR-6). Verify: `test_row_build_*`, `test_zone_names` and the seeded-DB integration tests pass; `pytest -q` fully green.
3. **Real run + acceptance** — run over `data/`, SQL-verify the per-leg acceptance checks, re-run for idempotency, commit `data/` (implementation task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/03-telemetry-sim.md` exists with every section above.
- [x] `pytest -q` green (58 passed); no test needs network, ffmpeg or an API key.
- [x] Every `frames` row resolves to exactly one `telemetry` row via the `(leg, ts)` join (49/34/23 rows; 0 unmatched, 0 multi-joined of 106 frames).
- [x] Legs A/B/C map to zones perimeter_street/basement_exit/main_gate; downstream zone reads come only from `telemetry`.
- [x] Battery profile crosses 20 % at the scripted moment: first frame below `LOW_BATTERY_PCT` is `video_offset` 14.0, ts `2026-06-12T07:10:14.000Z` (18.0 %).
- [x] Timestamps line up with frame ts: every telemetry ts is byte-identical to its frame's ts.
- [x] Drone rows carry x/y/altitude/battery (interpolated, 3-decimal rounding); CCTV rows carry fixed x/y only; lat/lon NULL everywhere.
- [x] Re-running `python -m scripts.gen_telemetry` is idempotent: no duplicate rows, ids preserved, values unchanged.

## UI/UX

Not applicable: offline script; telemetry is visualized later by feature 9 (KPIs) and feature 12 (patrol map, charts).

## Backend / API contract

Not applicable: no endpoints in this feature. Rows are exposed later through `GET /api/telemetry?leg=` and joined into frame/search responses (features 4, 8).

## Data model

New table `telemetry` (FR-3) in `data/droneops.db`, created by the idempotent `init_db`. Deviation from `architecture.md`: `lat`/`lon` columns exist but are stored NULL — position is x/y normalized 0–1 (top-left origin) as consumed by feature 12's SVG site plan; adding a second geo-representation now would be unused by any downstream feature. No migration of existing tables; `frames` rows are read-only here.

## Security considerations

Not applicable: offline local tooling over project-owned data; no untrusted input, secrets, or user data. The deployed app never runs this script.

## External services and cost/rate limits

None. Pure local simulation; no network calls, no VLM spend, no API keys. The free-tier deploy is unaffected.
