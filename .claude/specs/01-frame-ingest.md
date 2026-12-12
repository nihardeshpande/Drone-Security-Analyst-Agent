# 01 — frame-ingest

**Feature:** 1 · **Name:** frame-ingest · **Tier:** core · **Status:** spec (greenfield — nothing built yet)

## Overview

**Purpose.** Convert the three provided source clips into a deterministic, committed frame timeline: frame images, thumbnails, playable video copies in `data/`, and one `frames` row per sampled frame in SQLite.

**Problem.** Every downstream feature needs a stable frame identity and timestamp: VLM captioning (2) caches per frame, telemetry (3) joins by `ts`, search (4) indexes frames, entities (5) reference `best_frame_id`, rules (6) and the dashboard (9) seek the video by `video_offset`. Without a pinned clip→leg map and timestamp anchor, none of those joins are reproducible.

**Expected outcome.** `python -m scripts.ingest_frames` on this machine produces ~50/35/23 frames for legs A/B/C at 2 fps, writes them plus 320 px thumbnails under `data/`, copies the three clips into `data/videos/`, and fills `data/droneops.db` `frames` with no duplicates on re-run. `pytest -q` proves counts, timestamps, idempotency and failure modes.

## Scope

**Included**
- Initial scaffold: `app/__init__.py`, `app/config.py`, `app/db.py`, `scripts/__init__.py`, `scripts/ingest_frames.py`, `tests/test_ingest_frames.py`, `requirements-dev.txt`, `.gitignore`.
- `app/config.py` is the single source for: clip→leg map (A/B/C), source filenames, destination video filenames, leg kind (drone/cctv), zone name, clip duration, clock start, `FPS`, anchor date, thumbnail width/JPEG quality, motion-gating flag+threshold, and all data paths.
- Offline ingestion using `imageio-ffmpeg` (bundled ffmpeg binary; scripts only).
- Generated artifacts under `data/`: `videos/`, `frames/`, `thumbnails/`, `droneops.db` (committed during implementation, not by this spec task).

**Excluded**
- VLM captions/detections (feature 2), telemetry rows (3), search/FTS (4), entities (5), rules/alerts (6), API/media serving (8), dashboard (9).
- Motion-gated extraction (optional in `features.md`; deferred, config flag reserved).
- Frame downscaling: frames keep native ~960×540 resolution so VLM sees car colours/labels.
- Any change to `clips/` source files.

**Constraints**
- `app/` must never import `imageio_ffmpeg`, `ffmpeg`, OpenCV or anything from `scripts/`. Only `scripts/ingest_frames.py` shells out to the bundled ffmpeg.
- Runtime deploy deps must stay in `requirements.txt` only; `requirements-dev.txt` is for offline scripts/tests.
- Timestamps are UTC ISO-8601 strings (CLAUDE.md). Determinism: no wall-clock or machine-specific value in any row.
- Walking-skeleton order: leg A must work end-to-end first, then all three legs.

**Dependencies on other features:** none. Feature 1 is the root; every other feature depends on it. No existing specs exist yet, so features 2–14 are all unbuilt.

## User stories

- **US-1 (downstream pipeline):** As the offline VLM script, I can list leg A's frames in time order with `image_path`, so I can caption each image and key the cache by frame id. *Acceptance:* `SELECT * FROM frames WHERE leg='A' ORDER BY video_offset` returns contiguous offsets 0.0, 0.5, … and every `image_path` resolves to a non-empty JPEG under the data dir.
- **US-2 (analyst):** As the analyst, I can play `data/videos/legB_basement_exit.mp4` locally and seek to any moment. *Acceptance:* the file is byte-identical to its source and plays/seeks in a normal player or browser.
- **US-3 (developer):** As a developer re-running ingestion, I get the same rows and no duplicates. *Acceptance:* second run leaves `COUNT(*)`, ids and file contents unchanged.
- **US-4 (test suite):** As CI/pytest, I can run ingestion into a temporary data directory against the real clips. *Acceptance:* `--data-dir` isolates all writes; tests need no network and no Gemini key.

## Functional requirements

- **FR-1 Config.** `app/config.py` exposes `LEGS` keyed `"A"|"B"|"C"`, each with `source_clip`, `video_file`, `kind`, `zone`, `duration_sec`, `clock_start`; plus `ANCHOR_DATE="2026-06-12"`, `FPS=2`, `THUMB_WIDTH=320`, `FRAME_JPEG_Q=2`, `THUMB_JPEG_Q=5`, `MOTION_GATING={"enabled": False, "threshold": 0.03}`, and `ROOT/DATA_DIR/CLIPS_DIR/DB_PATH/FRAMES_DIR/THUMBS_DIR/VIDEOS_DIR`.
- **FR-2 Pinned mapping.** A=`leg1_perimeter_street_drone.mp4.mp4` → `legA_perimeter_street.mp4`, drone, zone `perimeter_street`, 24.704 s, clock `07:10:00`. B=`leg2_basement_exit_cctv.mp4.mp4` → `legB_basement_exit.mp4`, cctv, `basement_exit`, 17.216 s, `06:40:00`. C=`leg3_main_gate_cctv.mp4.mp4` → `legC_main_gate.mp4`, cctv, `main_gate`, 11.433 s, `06:50:00`.
- **FR-3 Video copy.** For each processed leg, copy the source clip to `<data>/videos/<video_file>`; skip the copy when the destination exists and is byte-identical (`filecmp.cmp`); force with `--force`.
- **FR-4 Extraction.** Invoke the bundled ffmpeg once per leg with `-filter_complex "[0:v]fps=2,split=2[f][t];[t]scale=320:-2[tt]"`, mapping full frames to `<data>/frames/<LEG>/<LEG>_%04d.jpg` (`-start_number 0`, `-q:v 2`) and thumbnails to `<data>/thumbnails/<LEG>/<LEG>_%04d.jpg` (`-q:v 5`).
- **FR-5 Timestamps.** Row `i` gets `video_offset = i / FPS` (seconds, REAL) and `ts = anchor + clock_start + i/FPS`, formatted with exactly 3 fractional digits and a `Z` suffix (e.g. leg B index 3 → `2026-06-12T06:40:01.500Z`).
- **FR-6 Row building.** A single pure function maps `(leg_id, index)` → `{leg, ts, video_offset, image_path, thumb_path}` where paths are data-dir-relative POSIX strings: `frames/A/A_0000.jpg`, `thumbnails/A/A_0000.jpg`.
- **FR-7 Schema.** `app/db.py` provides `connect(path)` (row factory, `PRAGMA journal_mode=WAL`, `foreign_keys=ON`) and `init_db(conn)` (idempotent DDL):
  ```sql
  CREATE TABLE IF NOT EXISTS frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    leg TEXT NOT NULL,
    ts TEXT NOT NULL,
    video_offset REAL NOT NULL,
    image_path TEXT NOT NULL,
    thumb_path TEXT NOT NULL,
    UNIQUE (leg, video_offset)
  );
  CREATE INDEX IF NOT EXISTS idx_frames_leg_ts ON frames(leg, ts);
  ```
- **FR-8 Idempotent upsert.** Insert rows with `ON CONFLICT(leg, video_offset) DO UPDATE SET ts=excluded.ts, image_path=excluded.image_path, thumb_path=excluded.thumb_path`; existing `id`s are preserved. All rows for a leg are written in one transaction.
- **FR-9 Count validation.** Before inserting, compute expected `ceil(duration_sec * FPS)` (A=50, B=35, C=23) and actual extracted-file count; fail the leg with a clear message if `|actual − expected| > 1`. Also fail if the source clip is missing/empty or the duration from `imageio_ffmpeg.count_frames_and_secs` differs from config by more than 0.1 s.
- **FR-10 CLI.** `python -m scripts.ingest_frames [--leg A|B|C] [--data-dir PATH] [--clips-dir PATH] [--force]`. Default processes all legs; `--data-dir` relocates DB/frames/thumbs/videos; `--clips-dir` relocates sources. Prints one summary line per leg (`leg A: 50 frames, 50 thumbs, video ok, 24.70s`). Exit 0 success, 1 runtime/validation failure, 2 argparse error.
- **FR-11 Cleanup.** Before extraction for a leg, remove stale `<LEG>_*.jpg` files in that leg's frame/thumb directories only, so a failed/partial run cannot leave extra images.
- **FR-12 DB finalization.** Commit, run `PRAGMA wal_checkpoint(TRUNCATE)`, and close so `data/droneops.db` is a single commit-ready file; `.gitignore` excludes `*.db-wal`, `*.db-shm`, `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`.
- **FR-13 Dependencies.** `requirements-dev.txt` contains `pytest` and `imageio-ffmpeg` with minimum versions; no runtime dependency is added by this feature.

## Non-functional requirements

- **Performance:** full 3-clip ingest completes in well under 30 s on the laptop (one ffmpeg process per leg).
- **Determinism:** identical config + clips ⇒ identical row values, filenames and ordering; no timestamps from the system clock.
- **Disk/cost:** roughly 50–110 JPEG frames at ~960×540 plus 320 px thumbs; no network calls and no VLM spend.
- **Reliability:** a partial failure leaves no rows for that leg (transaction) and is recoverable by re-running; existing ids and downstream references are never renamed.
- **Maintainability:** all tunables and clip facts in one file; no ffmpeg import outside `scripts/`.

## Flow

1. Developer runs `python -m scripts.ingest_frames` (optionally `--leg A` first, per walking-skeleton order).
2. Script resolves and validates the source clip (exists, non-empty, probed duration ≈ config).
3. Copy source → `data/videos/<video_file>` unless already identical.
4. Delete stale `<LEG>_*.jpg` files for the leg; run the bundled ffmpeg with `fps=2`, split full/thumbnail outputs.
5. Count outputs, compare to `ceil(duration × 2)`; on mismatch, fail the leg.
6. Build rows for indices `0..N-1`, upsert them in one transaction, checkpoint and close.
7. Print per-leg summary; exit 0.

## Edge cases and error handling

- **Missing/empty source clip:** fail with `leg X: source clip not found/empty: <path>`; no rows for that leg; other legs still run (default mode reports all failures).
- **Duration drift:** config vs probe differs > 0.1 s → fail with both values and "update app/config.py".
- **Frame-count drift:** actual vs expected differs > 1 → fail before insert (files may remain; next run cleans/replaces them).
- **ffmpeg nonzero exit:** surface the last stderr lines and fail the leg; no rows.
- **Re-run:** files are overwritten with identical content, rows upsert by `(leg, video_offset)`; `id`s and row count unchanged.
- **Clock crossing midnight:** timestamp math uses `datetime + timedelta`, so a synthetic clock near 23:59 rolls to the next day correctly.
- **Existing DB from later features:** `CREATE TABLE IF NOT EXISTS` never drops data; only `frames` rows are upserted.
- **WAL sidecars:** checkpoint + close removes pending WAL content; sidecars are gitignored.
- **Invalid `--leg`:** argparse exits 2 with the allowed choices.
- **Frames at native resolution:** no scaling is applied to full frames, so no aspect-ratio edge case; `scale=320:-2` produces an even-height thumbnail.

## Testing requirements

**Unit (no ffmpeg)**
- `test_expected_counts`: `ceil(duration*FPS)` for A/B/C == 50/35/23.
- `test_row_build`: leg B index 0 → ts `2026-06-12T06:40:00.000Z`, offset 0.0, `frames/B/B_0000.jpg`, `thumbnails/B/B_0000.jpg`; index 3 → ts `…06:40:01.500Z`, offset 1.5.
- `test_midnight_rollover`: clock `23:59:59`, index 4 → `…T00:00:01.000Z`.
- `test_paths_posix`: no backslashes in stored paths.
- `test_schema_and_upsert`: `init_db` creates table + `idx_frames_leg_ts`; inserting the same `(leg, video_offset)` twice yields one row with the updated ts and an unchanged id.

**Integration (real clips, `tmp_path` data dir)**
- `test_ingest_leg_a`: 49–51 rows; offsets 0.0… step 0.5; every image and thumb exists with a JPEG SOI marker and non-zero size; video copy exists and equals the source; ts monotonic.
- `test_rerun_idempotent`: second full run → same row count, same ids, same file contents, zero duplicate `(leg, video_offset)`.
- `test_ingest_all_legs`: per-leg counts within ±1 of 50/35/23; three videos present; zones from config available for later joins.
- `test_leg_filter`: `--leg B` writes only B rows/files.

**Edge**
- `test_missing_clip`: empty `--clips-dir` → exit 1, stderr names the missing file, no rows.
- `test_corrupt_clip`: 0-byte mp4 → exit 1, no rows.
- `test_invalid_leg`: argparse exit 2.

**Manual**
- Play a copied video and seek mid-way (Range serving is feature 8; local playback proves the copy).
- Re-run the full ingest and confirm identical counts.

## Implementation plan

1. **Scaffold + config + DB helper** — `app/__init__.py`, `app/config.py` (FR-1/FR-2), `app/db.py` (FR-7), `requirements-dev.txt`, `.gitignore`. Verify: config imports; tmp DB schema/upsert test passes.
2. **Video copy + probe** — source resolution, `imageio_ffmpeg.read_metadata`, duration validation, `shutil.copy2` with equality skip. Verify: leg A video copied and byte-identical; duration probe matches 24.704 ±0.1.
3. **Frame + thumbnail extraction** — ffmpeg command builder, stale-file cleanup, output counting vs `ceil(duration*2)`. Verify: leg A produces 50 frames/50 thumbs; thumb width 320; full frame ~956×538.
4. **Rows + timestamps + upsert** — pure row builder (FR-5/6), transaction upsert (FR-8), CLI (FR-10). Verify: DB rows queried in order; re-run test green.
5. **All legs + full suite + artifacts** — run all three legs, `pytest -q`, confirm summary counts, leave generated `data/` ready to commit (implementation commit is a later task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/01-frame-ingest.md` exists with every section above.
- [x] Config durations match probed clips: A 24.704 s, B 17.216 s, C 11.433 s (±0.1).
- [x] Leg A yields 49–51 frames + thumbnails (~48 per `features.md`); B 34–35; C 22–23 (measured: A 49, B 34, C 23).
- [x] Every `frames` row has `leg`, `ts`, `video_offset`, `image_path`, `thumb_path`; images/thumbs exist.
- [x] `ts` = 2026-06-12 + brief clock + offset, UTC ISO-8601 with milliseconds, monotonic 0.5 s steps.
- [x] Clips copied to `data/videos/` byte-identically and seek locally (ffmpeg seek at 5 s succeeds on all three).
- [x] Re-running is idempotent: no duplicate `(leg, video_offset)` rows, ids preserved.
- [x] Missing/corrupt clip fails nonzero with a clear message and no partial rows.
- [x] `pytest -q` green after implementation (12 passed).

## UI/UX

Not applicable: this feature is an offline script; the dashboard is feature 9.

## Backend / API contract

Not applicable: no endpoints in this feature; media/Range serving is feature 8. `frames` rows are exposed later through `/api/frames/search`.

## Data model

`frames(id INTEGER PK AUTOINCREMENT, leg TEXT NOT NULL, ts TEXT NOT NULL, video_offset REAL NOT NULL, image_path TEXT NOT NULL, thumb_path TEXT NOT NULL, UNIQUE(leg, video_offset))`, index `idx_frames_leg_ts(leg, ts)`. `image_path`/`thumb_path` are data-dir-relative POSIX paths. No migrations: DB file is created from empty and DDL is idempotent. Later features add their own tables; none are created here.

## Security considerations

Not applicable: offline local tooling over project-owned clips; no untrusted network input, secrets, or user data. The deployed app never runs this script.

## External services and cost/rate limits

None. `imageio-ffmpeg` runs locally; no Gemini or other network calls. The free-tier deploy is unaffected.
