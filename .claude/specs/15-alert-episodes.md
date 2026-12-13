# 15 — alert-episodes

**Feature:** 15 · **Name:** alert-episodes · **Tier:** core · **Status:** not implemented (spec written 2026-12-13)

## Overview

**Purpose.** Make every alert an **episode**: one row per rule per entity per continuous sighting, carrying `first_ts`, `last_ts`, duration, frame count and a single evidence frame. Collapse the event log to episode rows (`first_seen` / `left`) and remove the entity-memory fragmentation that makes one physical object appear several times.

**Problem.** The alert feed repeats the same object. Diagnosis over the committed DB (106 frames, 550 detections, 22 entities, 206 sightings, 14 alerts, 22 events) shows the live cause is **entity-memory fragmentation**, not per-frame alert rows:

- **Leg C worker** — one pedestrian detected as `person/black` (frames 143, 150; entity 20) and `worker/orange` (frames 144–149; entity 21), one continuous 0.5 s bbox trajectory. Fragmentation produces **two `after_hours_person` alerts**.
- **Leg C black car** — one vehicle detected as `suv/white` (frame 150; entity 22) then `black` (frames 151–152; entity 19), the same box continuing across the colour flip. Fragmentation produces **two `after_hours_vehicle` alerts**, and the `multi_vehicle_burst` alert is attached to the one-frame white fragment instead of listing the burst.
- **Latent per-frame rules exist** — `evaluate_telemetry` emits one trigger per telemetry row (21 raw `battery_low` triggers from 14.0–24.0 s), collapsed only by the 600 s cooldown; `_burst` emits one alert per group of three and stores only the last vehicle's id.

The current `/api/alerts` therefore has no literal one-row-per-frame duplicates, but it has **14 rows for 12 real events**. This feature fixes the real causes and represents alerts as episodes.

**Expected outcome.** After an offline rebuild from cached detections (zero VLM/LLM calls):

| # | rule | severity | zone | first_ts | last_ts | frames | entity(ies) | evidence frame |
|---|------|----------|------|----------|---------|--------|-------------|----------------|
| 1 | after_hours_person | critical | basement_exit | 06:40:00.000Z | 06:40:02.000Z | 5 | 13 | 102 |
| 2 | brief_person | medium | basement_exit | 06:40:00.000Z | 06:40:02.000Z | 5 | 13 | 102 |
| 3 | after_hours_vehicle | high | basement_exit | 06:40:00.000Z | 06:40:16.500Z | 34 | 14 | 128 |
| 4 | after_hours_vehicle | high | basement_exit | 06:40:00.000Z | 06:40:16.500Z | 34 | 15 | 128 |
| 5 | after_hours_person | critical | basement_exit | 06:40:16.000Z | 06:40:16.500Z | 2 | 16 | 132 |
| 6 | brief_person | medium | basement_exit | 06:40:16.000Z | 06:40:16.500Z | 2 | 16 | 132 |
| 7 | after_hours_vehicle | high | main_gate | 06:50:00.500Z | 06:50:01.000Z | 2 | 17 | 134 |
| 8 | after_hours_vehicle | high | main_gate | 06:50:03.000Z | 06:50:04.500Z | 4 | 18 | 142 |
| 9 | after_hours_person | critical | main_gate | 06:50:05.000Z | 06:50:08.500Z | 8 | 19 (merged former 20+21) | 148 |
| 10 | after_hours_vehicle | high | main_gate | 06:50:08.500Z | 06:50:09.500Z | 3 | 20 (merged former 22+19) | 150 |
| 11 | multi_vehicle_burst | high | main_gate | 06:50:00.500Z | 06:50:08.500Z | 9 | 17, 18, 20 | 150 |
| 12 | battery_low | high | perimeter_street | 07:10:14.000Z | 07:10:24.000Z | 21 | — | 29 |

Totals: **12 alerts** (critical 3, high 7, medium 2, low 0; leg A 1 / B 6 / C 5), **20 entities** (A 12, B 4, C 4), **206 sightings**, **29 events** (20 `first_seen` + 9 `left`). A second run makes **0 new LLM calls** and is row-identical.

## Scope

**Included**
- `app/config.py`: `EPISODE_GAP_S = 4.0` (one config value for episode splitting and the `left` heuristic).
- `scripts/build_entities.py`: deterministic fragment-merge post-pass (FR-2) and deterministic id renumbering (FR-3); full rebuild writes 20 entities / 206 sightings.
- `app/rules.py`: pure episode derivation, per-episode entity rules, telemetry episode grouping, burst aggregation listing entities, episode-key dedup, `event_left_text`.
- `app/db.py`: `alerts` gains `first_ts`, `last_ts`, `duration_sec`, `frame_count`, `evidence_frame_id`, `entities`; `events` gains `kind`; idempotent `ALTER TABLE` migration for the committed DB.
- `scripts/run_rules.py`: read sightings, build episodes, rebuild alerts/events, action cache keyed by `(rule, zone)`, validation and summary.
- `app/routers/alerts.py` and `app/routers/events.py`: expose the new fields; keep every existing field, filter and ordering.
- `app/static/app.js`: show episode `duration_sec` and `frame_count` in the alert meta; render event `kind` without redesign.
- Tests updated/added; committed `data/droneops.db` rebuilt; new `AI_LOG.md` with before/after counts.
- Real-data acceptance over the committed DB.

**Excluded**
- Any VLM/Gemini call or `scripts/run_vlm.py` run — this feature rebuilds only from cached `detections`/`entities`.
- A general multi-object tracker (IoU/Kalman/ReID) or bbox-association rewrite. The fragment fix is the narrow, deterministic contiguity rule in FR-2.
- New dashboard pages, filters, or a redesign of the alert feed. The existing alert card gains two metadata values only.
- Report generation (feature 20), zone summaries (feature 19), and the RAG assistant (feature 21).
- Changing frame ingest, VLM captions/detections, or telemetry generation.
- Removing `RULES[*]["cooldown_sec"]` from config; the engine stops reading it, but the key stays (no unrelated cleanup).

**Constraints**
- Offline-only: no network, no API key, no VLM on re-run. The only optional model call is the existing OpenRouter action writer, and it must not be needed on the real data.
- Deterministic: identical DB contents and cached actions ⇒ identical entities, alerts, events and ids across re-runs.
- `app/` remains read-only at runtime; `init_db`'s column migration runs offline/at boot but writes no data.
- SQLite + stdlib only; no new dependency. Python 3.11+.
- Timestamps stay UTC ISO-8601 strings; severity values stay `critical | high | medium | low`.
- Backward compatibility: `alerts.ts` remains the episode start and `alerts.frame_id` remains the evidence frame, so `/api/alerts`, the timeline seek, KPI counts and the QA `get_alerts` tool keep working without a client change.

**Dependencies on other features:** Feature 5 (entity-memory) and feature 6 (rule-engine-schedule) are the direct dependencies; both are implemented on `main` at this branch's base. Feature 8 (rest-api) supplies `/api/alerts`, `/api/events`, `/api/kpis`, `/api/legs`; feature 9/12 (dashboard) consumes the alert/event fields; feature 7 (text-scenarios-pytest) consumes the pure rule engine and must keep working for synthetic entities without sightings. No dependency is unbuilt.

## Assumptions and design decisions

- **Diagnosis drives the fix.** Entity fragmentation is repaired in `scripts/build_entities.py`; per-row telemetry and burst triggers are repaired in `app/rules.py`. The alert schema becomes episode-level. Both causes are addressed; the online app needs no new logic.
- **Fragment-merge signature = complementary frames over a contiguous run.** Two fragments of the same `(zone, kind)` are the same object when their sighting-frame sets are **disjoint** and their union is a **contiguous** frame-id range (`max - min + 1 == len(union)`). This is the signature of the VLM flipping colour/label while still detecting the object every 0.5 s. It merges exactly `[20,21]` and `[22,19]` on the real DB and nothing else: leg A fragments overlap each other in frames (multiple cars per frame), and leg C's red car (frames 134–135) and black sedan (139–142) leave frames 136–138 empty, so their union is not contiguous. The rule is conservative: a missing detection breaks the run.
- **Colour and label are not merge keys in the post-pass.** The VLM emits `person`/`worker` and `white`/`black` for the same object; using them as keys is what fragmented the object. The merged entity keeps the majority colour for display (ties → earliest `first_seen`, then lowest member id) and the union of labels.
- **Episode = sightings of one entity with gaps ≤ `EPISODE_GAP_S`.** `EPISODE_GAP_S = 4.0` matches `ENTITY_MERGE.merge_gap_sec` and the data: the leg B two-person gap is 14 s, the leg C black-car pair after merge is continuous, and the red/black main-gate cars are 2.0 s apart but remain separate entities (the merge pass already separated them).
- **One alert per rule per episode, no time-based suppression.** Each episode yields at most one trigger per rule, so the old cooldown is unnecessary for entity rules. `dedupe()` remains as a deterministic exact-key guard. A later re-entry episode (gap > `EPISODE_GAP_S`) alerts again, which the cooldown would have wrongly suppressed.
- **Telemetry is episode-based.** Battery/altitude group consecutive violating rows; a recovery row or a gap > `EPISODE_GAP_S` starts a new episode. The 21 below-20 % battery rows become one alert at 07:10:14 with `last_ts` 07:10:24. The evidence frame is the first violating frame (the brief's "highest confidence/largest box" rule applies to detections, not telemetry).
- **Bursts list their vehicles.** Each burst window emits one alert whose `entities` JSON array contains every vehicle id in the window, not just the completing one. A 6-vehicle burst is one alert listing 6, not two alerts of 3.
- **Events are first_seen/left pairs, not per-frame rows.** `first_seen` at episode start uses the assignment format. `left` is emitted at episode end only when the leg continues for more than `EPISODE_GAP_S` after the last sighting (`leg_end_ts - last_ts > EPISODE_GAP_S`); an object still present at the end of its leg gets no false "left".
- **Actions are cached per `(rule, zone)`.** The episode-key change would otherwise invalidate the action cache and force new OpenRouter calls. Existing `(rule, zone) → action` pairs cover all 7 real pairs, so the first post-change rebuild also makes zero calls.
- **Ids are reassigned deterministically after merging.** The build is already a wholesale rebuild; renumbering in `(leg order, first sighting)` order gives 20 stable ids. Old ids 20–22 disappear; tests assert facts/counts, not pre-merge ids.

## User stories

- **US-1 (analyst):** As an analyst reading the feed, I see one alert when the worker crosses the gate, not "person" and "worker" duplicates. *Acceptance:* leg C has exactly one `after_hours_person` alert whose `entities`/entity covers the worker, and exactly three `after_hours_vehicle` alerts (red + two black cars).
- **US-2 (analyst):** As an analyst, each alert tells me how long the episode lasted and how many frames support it. *Acceptance:* every alert row has `first_ts`, `last_ts`, `duration_sec = last_ts - first_ts`, `frame_count ≥ 1`, and a non-null `evidence_frame_id` resolving to a frame.
- **US-3 (dashboard, feature 9/12):** As the alert feed and timeline, I keep the same `ts`, `frame_id`, `leg`, `video_offset`, `evidence_url` fields and gain episode metadata. *Acceptance:* no dashboard query changes are required for existing behaviour; the alert meta can render `duration_sec`/`frame_count`.
- **US-4 (rule engine, feature 7):** As a scripted scenario, I can still pass synthetic entities without sightings and get the same rule triggers. *Acceptance:* the existing scenario tests pass after their dedupe expectations are updated; a synthetic entity is treated as a single episode.
- **US-5 (developer):** As the developer re-running offline, I make zero VLM/LLM calls and get identical rows. *Acceptance:* `python -m scripts.run_rules` after the first rebuild reports `actions: 0 new / 12 cached`, and `python -m scripts.run_vlm` is not invoked.
- **US-6 (QA agent, feature 10):** As the `get_alerts` tool, my counts and latest alert reflect episodes. *Acceptance:* the tool returns 12 rows over the real DB; severity counts 3/7/2/0.

## Functional requirements

- **FR-1 Episode gap config.** `app/config.py` gains:
  ```python
  # One alert per entity episode: consecutive sightings closer than this are
  # one episode; a longer gap starts a new episode and a new alert.
  EPISODE_GAP_S = 4.0
  ```
  `ENTITY_MERGE` is unchanged. No other threshold is added.
- **FR-2 Entity fragment merge.** `scripts/build_entities.py` runs a deterministic post-pass after the existing colour-bucket segmentation:
  1. Group candidate entities by `(zone, kind)`; sort each group by `(min sighting frame_id, entity id)`.
  2. Merge fragment `B` into fragment `A` when they share `(zone, kind)`, their `entity_sightings.frame_id` sets are disjoint, and `max(union) - min(union) + 1 == len(union)` (the union is a contiguous frame run). Merge into the earliest qualifying fragment; iterate until stable.
  3. The merged entity: `first_seen`/`last_seen` = min/max member sighting ts; `features.detections` = sum; `features.labels` = sorted union; `color` = member colour with the most detections (tie → earliest `first_seen`, then lowest member id); `visits` = recomputed over the merged ts-sorted detections with `ENTITY_MERGE.visit_gap_sec`; `best_frame_id`/`thumb_path` = `best_detection` over all member detections (highest `conf`, then largest parseable bbox area, then earliest ts, then lowest detection id); sightings = union of member sighting rows.
  4. Never merge across zones/legs or when a frame contains both fragments. On the real DB the pass merges exactly `[20, 21]` (person) and `[22, 19]` (vehicle); leg A and B are unchanged.
- **FR-3 Deterministic entity ids.** After merging, assign ids `1..N` in `(leg config order A,B,C, first sighting ts, frame_id, detection id)` order, i.e. the same order the current build uses, with the merged entity occupying its earliest member's position. Expected: 20 entities (A 12, B 4, C 4); 206 sightings unchanged.
- **FR-4 Episode derivation (pure).** Add to `app/rules.py`:
  ```python
  def episodes_from_sightings(sightings, gap=EPISODE_GAP_S) -> list[dict]
  ```
  `sightings` are dicts with `frame_id`, `ts`, `zone`, and (where available) `conf`, `bbox`. Output episodes ordered by `first_ts`, each: `entity_id`, `zone`, `first_ts`, `last_ts`, `duration_sec = last_ts - first_ts`, `frame_count` (distinct frames), `evidence_frame_id` (best member detection per the FR-2 tie-break), `last_frame_id`, `evidence_thumb`. A gap strictly greater than `gap` starts a new episode. `duration_sec` is rounded to 3 decimals.
- **FR-5 Entity rules per episode.** `evaluate_entities` iterates an entity's episodes (synthesizing one episode from `first_seen`/`last_seen`, `frame_count=1`, `evidence_frame_id=best_frame_id` when no episode list is supplied, preserving feature 7):
  - `after_hours_person` / `after_hours_vehicle`: one trigger per episode whose `first_ts` is outside the zone's open hours; `ts = first_ts`, evidence = episode evidence.
  - `brief_person`: one trigger per episode with `duration_sec < 3.0` and no label in `explained_labels` (labels are the entity union).
  - `loitering`: one trigger per episode with `duration_sec >= 10.0`, `ts = last_ts`.
  - Triggers carry `first_ts`, `last_ts`, `duration_sec`, `frame_count`, `evidence_frame_id`, `entities` (None for entity rules).
- **FR-6 Telemetry episodes.** `evaluate_telemetry` scans rows in `(leg, ts)` order. For `battery_low` and `altitude_out_of_band` independently, group consecutive violating rows; a non-violating row or an inter-row gap `> EPISODE_GAP_S` ends the episode. Emit one trigger per episode: `ts = first_ts` of the episode, `last_ts` = last violating ts, `duration_sec = last_ts - first_ts`, `frame_count` = rows in the episode, `frame_id`/`evidence_frame_id` = first violating row's frame, `entity_id` NULL, message from the first violating row (existing wording). The real battery episode is 07:10:14–07:10:24, 21 rows, 10.0 s. Altitude has no real violation; feature 7 scenarios cover it.
- **FR-7 Burst aggregation.** For each controlled zone (`open_hours is not None`), sort vehicle entities by first-episode `first_ts`. Take the earliest ungrouped vehicle as the window start and include every later vehicle with `first_ts - window_start <= window_sec`. If the window holds at least `min_vehicles`, emit **one** trigger listing every vehicle in the window and mark them grouped; otherwise advance one vehicle. The trigger: `ts` = the `min_vehicles`-th vehicle's `first_ts` (the confirming moment), `first_ts` = window's earliest `first_ts`, `last_ts` = confirming moment, `duration_sec` = the difference, `frame_count` = union of the group's sighting frames, `entity_id` = the confirming vehicle, `entities` = JSON list of all window vehicle ids (sorted), evidence = the confirming vehicle's best frame. Message: `"{n} vehicles at {zone} within {window:g} s, {HH:MM}."` with `n = len(window)`. On the real data: one alert, `entities = [17, 18, 20]`, `ts = 06:50:08.500Z`, first_ts 06:50:00.500Z, frame_count 9.
- **FR-8 Episode-key dedup.** `subject()` is unchanged (`e{entity_id}` for entity rules, zone for telemetry/burst). `dedup_key = f"{rule}:{subject}:{first_ts}"`. `dedupe()` sorts deterministically and drops only exact duplicate keys; it no longer suppresses by `RULES[*]["cooldown_sec"]`. The engine stops reading `cooldown_sec`; the config key stays for compatibility. Tests that asserted time-based suppression are rewritten to assert one trigger per episode and a second alert for a second episode.
- **FR-9 Alerts schema + migration.** `app/db.py` fresh DDL adds:
  ```sql
  first_ts TEXT,
  last_ts TEXT,
  duration_sec REAL,
  frame_count INTEGER,
  evidence_frame_id INTEGER REFERENCES frames(id),
  entities TEXT
  ```
  to `alerts` (after `ts` / `frame_id` respectively). `init_db` adds any missing column to an existing DB with idempotent `ALTER TABLE alerts ADD COLUMN ...`, guarded by `PRAGMA table_info(alerts)`; no data rewrite. Semantics: `ts = first_ts` (back-compat), `frame_id = evidence_frame_id` (back-compat), `duration_sec = last_ts - first_ts` (3 decimals), `frame_count ≥ 1`, `entities` = JSON array string for `multi_vehicle_burst`, NULL otherwise. `dedup_key` stays UNIQUE with the FR-8 format.
- **FR-10 Events schema + first/left rows.** `app/db.py` adds `kind TEXT NOT NULL DEFAULT 'first_seen' CHECK (kind IN ('first_seen','left'))` to `events` (fresh DDL + idempotent `ALTER TABLE`; existing rows default to `first_seen`). For every entity episode:
  - one `first_seen` row at `first_ts`, `frame_id = evidence_frame_id`, `text = event_text(entity)` (existing format);
  - one `left` row at `last_ts` when `leg_end_ts[leg] - last_ts > EPISODE_GAP_S`, `frame_id = last_frame_id`, `text = f"{display} {label} left {zone display}, {HH:MM}."` (new `event_left_text`).
  Rows are sorted by `(ts, kind 'first_seen' before 'left', zone, entity_id)` and assigned ids `1..N`. Expected: 29 rows (20 first_seen + 9 left).
- **FR-11 Action cache per `(rule, zone)`.** Before the transactional rebuild, `scripts/run_rules.py` reads `SELECT rule, zone, action FROM alerts WHERE action IS NOT NULL ORDER BY ts, id` and keeps the first action per pair. Each trigger reuses that action with no call. A pair with no cached action follows the existing rules: `writer` injected in tests, otherwise `load_api_key("openrouter")`; a missing key exits 1 with the `.env` hint before any write; a writer failure stores `default_action`, prints a warning and exits 1. All 7 real `(rule, zone)` pairs exist, so the rebuild makes **0** calls.
- **FR-12 Run-rules flow.** `python -m scripts.run_rules [--data-dir PATH]`:
  1. Validate `entities` and `telemetry` non-empty (existing hints, exit 1 before writes).
  2. Read entities, their sightings, frames (including per-leg `MAX(ts)`), telemetry joined to frames, and prior actions.
  3. Build entity episodes (FR-4), evaluate (FR-5–7), dedup (FR-8), build events (FR-10), resolve actions (FR-11).
  4. In one transaction `DELETE FROM alerts; DELETE FROM events;` and insert; verify written counts; abort on mismatch.
  5. Print `alerts: 12 rows (critical 3, high 7, medium 2, low 0), events: 29 rows, actions: 0 new / 12 cached`, checkpoint WAL, close. Exit codes: 0 ok, 1 validation/action failure, 2 argparse.
- **FR-13 Alerts API.** `GET /api/alerts` keeps its filters and `ORDER BY a.ts, a.id`, and returns every existing field plus `first_ts`, `last_ts`, `duration_sec`, `frame_count`, `evidence_frame_id`, and `entities` (parsed JSON array or `[]`), with `evidence_url` unchanged. No duplicate `(rule, entity/episode)` pairs: 12 rows on the real DB.
- **FR-14 Events API.** `GET /api/events` keeps its filters and ordering and adds `kind` (`first_seen` | `left`). Existing fields are unchanged.
- **FR-15 KPIs and summaries.** No router code change is required: `overview.py` counts alert rows. Expected real values: `/api/kpis` → `alert_count 12`, `alerts_by_severity {critical 3, high 7, medium 2, low 0}`, `entity_count 20`, `entities_by_type {person 3, vehicle 17}`, `event_count 29`, `frame_count 106`, `detection_count 550`, `leg_count 3`; `/api/legs` alert counts A 1 / B 6 / C 5; `/api/summary` reflects the same.
- **FR-16 Dashboard metadata.** `app/static/app.js` alert card shows `duration_sec` (one decimal, e.g. `2.0 s`) and `frame_count` (e.g. `5 frames`) in the alert meta when present. The event log renders `left` rows from their text; no layout or filter change.
- **FR-17 Zero-call rebuild.** A rebuild over the post-change DB with no injected writer and no API key must succeed with `0 new / 12 cached`. `scripts/run_vlm.py` is not run; no frame, detection or telemetry row is written.
- **FR-18 AI_LOG.md.** Create `AI_LOG.md` at the repo root with the diagnosis (two fragmented pairs, 21 raw battery triggers), a before/after table per leg, the entity/sighting/event counts, and the zero-call proof.

## Non-functional requirements

- **Determinism:** identical DB + cached actions ⇒ identical entities, alerts, events, ids and text. The merge, episode split, burst window and left heuristic are ordered rules, not set iteration.
- **Offline and keyless:** no VLM, no network on the rebuild; the OpenRouter action writer is not needed for the real data. Re-running is idempotent (wholesale rebuild).
- **Performance:** one pass over 550 detections, 206 sightings and 106 telemetry rows; the rule pass is well under 100 ms. No per-entity query loops that rescan detections.
- **Reliability:** entity, alert and event writes are transactional; a crash leaves the prior rows intact. Empty inputs exit 1 with the existing dependency hints.
- **Backward compatibility:** existing alert/event JSON fields, filters, ordering, `video_offset` seeking and KPI shapes are preserved; only additive fields and counts change.
- **Maintainability:** the only new threshold is `EPISODE_GAP_S` in `app/config.py`; `app/rules.py` stays pure (no DB/network); DB reads and action I/O stay in `scripts/run_rules.py`.

## Flow

1. Developer runs `python -m scripts.build_entities` offline. The script groups detections as today, runs the FR-2 fragment merge, renumbers entities, and rewrites `entities`/`entity_sightings` (20 / 206).
2. `python -m scripts.run_rules` reads entities, sightings, frames and telemetry; computes episodes (FR-4); evaluates entity and telemetry episodes plus bursts (FR-5–7); dedups by episode key (FR-8).
3. Prior actions are read per `(rule, zone)`; every real pair is cached, so no model call is made.
4. One transaction replaces `alerts` (12) and `events` (29); counts are verified, the summary printed, WAL checkpointed.
5. The committed `data/droneops.db` serves `/api/alerts` (12 episode rows with evidence and durations), `/api/events` (first_seen/left), and the unchanged KPI/summary/legs endpoints. The deployed app remains read-only and keyless.
6. `AI_LOG.md` records the before/after counts.

## Edge cases and error handling

- **Two objects of the same kind present simultaneously:** their sighting sets overlap, so FR-2 never merges them (leg B white/black vehicles; leg A street traffic).
- **Missing frames between fragments:** the union is not contiguous, so the fragments stay separate (leg C red car vs black sedan; leg B's two persons, 14 s apart).
- **VLM flips colour/label mid-object:** merged when the frame run is contiguous and complementary (worker `person`↔`worker`, car `white`↔`black`).
- **Entity with multiple episodes:** each episode gets its own alert and its own `dedup_key`; a re-entry after a gap > `EPISODE_GAP_S` alerts again. `visits` is recomputed over the merged detections.
- **Episode exactly at the gap:** a gap `== EPISODE_GAP_S` stays in one episode (strict `>` splits).
- **Telemetry rows exactly at the threshold:** battery `== 20` is not low (strict `<`); altitude `30`/`120` are in band. A missing battery/altitude is skipped and ends the current episode.
- **Battery episode at the end of the leg:** the last violating row closes the run at end-of-input; `last_ts` is that row's ts (07:10:24), not the leg end.
- **Burst with more than `min_vehicles`:** one alert listing all vehicles in the window (6 → one alert); two vehicles → no alert; public zones (`open_hours is None`) → no alert.
- **Burst window with an extra vehicle just outside `window_sec`:** the greedy window stops at the first vehicle beyond the window; the next window starts there.
- **Left event at the leg end:** an entity present in the leg's last frame gets no `left` row (e.g. leg B vehicles 14/15, leg C merged car). An entity absent for more than `EPISODE_GAP_S` before the end gets one (leg B entity 13, leg C red/black cars, six leg A cars).
- **Alert with no evidence frame** (telemetry or synthetic scenario): `evidence_frame_id`/`frame_id` are NULL; the row still renders and the API still returns it. On the real DB every alert has a valid frame.
- **Synthetic entity without sightings** (feature 7): one episode from `first_seen`/`last_seen`, `frame_count=1`, evidence = `best_frame_id`; the rules produce the same triggers. Scenario rows are never persisted.
- **No entities / no telemetry:** exit 1 with the existing hints; existing alert/event rows stay untouched.
- **Missing action for a new `(rule, zone)` pair:** key required; missing key exits 1 before writing; a failed call falls back to `default_action` and exits 1, and the next run reuses it.
- **Re-run after a rebuild:** wholesale delete + insert; ids and rows are reproduced deterministically.

## Testing requirements

**Unit — `tests/test_build_entities.py`, `tests/test_rules.py` (no DB/network/key)**
- `test_fragment_merge_contiguous`: seeded fragments `person/black` frames 1–2 and `person/orange` frames 3–8 (disjoint, contiguous union) → one entity; labels `["person","worker"]`; first/last span; detections summed.
- `test_fragment_no_merge_overlap`: two fragments with a shared frame → two entities.
- `test_fragment_no_merge_gap`: frames 1–2 and 6–8 (union not contiguous) → two entities.
- `test_fragment_no_merge_other_zone`: same frame pattern in different zones → two entities.
- `test_fragment_merge_deterministic`: same seed in different insertion order → identical entity rows and ids; re-run idempotent.
- `test_entity_count_real_shape`: the feature-5 leg-B/leg-C seed (with the fragmented worker/car) → 20-shape counts (A 12, B 4, C 4); sightings unchanged.
- `test_episodes_from_sightings`: sightings at 0, 0.5, 4.5, 5.0 s with `EPISODE_GAP_S=4.0` → 2 episodes (0–0.5, 4.5–5.0); duration/frame_count correct; evidence frame is the highest-conf member, ties largest bbox, then earliest ts, then lowest detection id.
- `test_episode_rules`: one entity with two episodes outside hours → two `after_hours_*` triggers with distinct keys; brief/loitering evaluate per episode; a 3.0 s episode is not brief.
- `test_telemetry_episode`: 21 below-20 % rows 14.0–24.0 s → one `battery_low` trigger with `framecount 21`, `duration 10.0`, `ts 07:10:14`; a recovery row in the middle → two episodes; altitude episode equivalent.
- `test_burst_lists_entities`: 3 vehicles at 0.5/3.0/8.5 s → one trigger, `entities=[1,2,3]`, message `3 vehicles ...`; 6 within 10 s → one trigger listing 6; 2 → none; street zone → none.
- `test_dedupe_episode_keys`: identical keys collapse; the same rule/entity with a different `first_ts` (second episode) is kept; keys match `rule:subject:first_ts`.
- `test_event_left_text`: color/label/zone → `Black person left basement exit, 06:40.`; unknown color → `Unidentified car ...`.
- `test_schema_migration`: `init_db` on an old-shape `alerts`/`events` DB adds the new columns without deleting rows; a second `init_db` is a no-op; the `kind` CHECK rejects an unknown value.

**Integration — `tests/test_run_rules.py`, `tests/test_api.py`, `tests/test_deploy.py` (tmp DB seeded with frames, telemetry, detections; fake action writer)**
- `test_leg_b_alerts`: 6 alerts exactly as the Overview rows 1–6, each with `first_ts`, `last_ts`, `frame_count`, `evidence_frame_id`; two persons, two vehicles; `after_hours_vehicle` count 2.
- `test_leg_c_alerts`: 5 alerts exactly as rows 7–11; `after_hours_vehicle` 3, `after_hours_person` 1 (merged worker), `multi_vehicle_burst` 1 with `entities=[17,18,20]`; no rule/entity pair appears twice.
- `test_leg_a_battery_episode`: 1 alert, `battery_low`, 07:10:14–07:10:24, `frame_count 21`, evidence frame 29; no after-hours alert.
- `test_no_duplicate_rule_entity_pairs`: for every leg, `GROUP BY rule, entity_id (or episode key) HAVING COUNT(*) > 1` returns no rows; the same check over `dedup_key` is empty.
- `test_events_first_and_left`: 29 rows; 20 `first_seen` + 9 `left`; ids 1..29; every text matches the first/left patterns; the six leg-A left rows and the leg-B/C left rows are the expected set.
- `test_actions_cached_by_rule_zone`: seed a prior DB with actions; a counting fake writer → 0 calls on rebuild; delete one `(rule, zone)` action → exactly 1 call; all rows of that pair carry the action.
- `test_zero_calls_real_shape`: the full real-shape seed with cached actions and no key → exit 0, 0 calls.
- `test_alerts_api_episode_fields`: `/api/alerts` returns 12 rows; key set includes the new fields; `entities` parses to a list for the burst and `[]` otherwise; `first_ts == ts`, `frame_id == evidence_frame_id`; every `evidence_url` resolves; filters/order unchanged.
- `test_events_api_kind`: `/api/events` rows include `kind`; filters and ordering unchanged.
- `test_kpis_and_legs_updated`: 12 alerts (3/7/2/0), 20 entities (person 3 / vehicle 17), 29 events, A 1 / B 6 / C 5; `/api/summary` text matches.
- `test_feature7_scenarios_still_pass`: all scenario/rule tests pass with synthetic entities (single-episode fallback) after dedupe expectations are updated.
- `test_deploy_counts`: `EXPECTED_COUNTS` updated to frames 106, detections 550, telemetry 106, entities 20, entity_sightings 206, alerts 12, events 29, qa_cache 2.

**Real-data acceptance (one-time, laptop — SQL/curl over the committed `data/droneops.db`)**
- `entities` = 20 (A 12, B 4, C 4); `entity_sightings` = 206; `alerts` = 12 (A 1, B 6, C 5; 3/7/2/0); `events` = 29 (20 first_seen + 9 left).
- The leg C merged worker has one `after_hours_person` alert; the merged black car has one `after_hours_vehicle` alert; the burst lists `[17,18,20]`.
- Every alert: `first_ts <= last_ts`, `duration_sec == round(last-first, 3)`, `frame_count >= 1`, `evidence_frame_id` resolves to a frame under `data/`, `evidence_thumb` exists.
- `python -m scripts.run_rules` twice: second run `0 new / 12 cached`, rows and ids identical.
- `curl /api/alerts` → 12; `/api/kpis` → the FR-15 values; `/api/legs` → A 1/B 6/C 5; `/api/events` → 29 with `kind`.

## Implementation plan

1. **Entity merge + rebuild.** Add `EPISODE_GAP_S` (FR-1) and the FR-2/FR-3 post-pass in `scripts/build_entities.py`. Verify with unit tests and a real `python -m scripts.build_entities`: 20 entities (A 12, B 4, C 4), 206 sightings, leg C `[20,21]` and `[22,19]` merged, leg A/B unchanged.
2. **Pure episode engine.** Add `episodes_from_sightings`, per-episode entity rules, telemetry episode grouping, burst aggregation, episode-key dedup and `event_left_text` in `app/rules.py` (FR-4–8). Verify: new unit tests plus the existing feature-7 scenario tests (with updated dedupe expectations) pass with no DB/network.
3. **Schema + run-rules.** Add the alert/event columns and idempotent migration (FR-9/10), sighting/episode reads, the event pairs, and the `(rule, zone)` action cache (FR-10–12). Verify: seeded integration tests, exact 12/29 counts, zero-call rebuild.
4. **API + dashboard + tests.** Expose the new alert/event fields (FR-13/14), show duration/frame count in `app.js` (FR-16), and update `test_api.py`, `test_deploy.py`, `test_qa.py` expectations (FR-15). Verify: `pytest -q` fully green.
5. **Real-data rebuild + log.** Run the offline pipeline over `data/`, SQL/curl-verify the FR/acceptance values, run twice for idempotency and zero calls, write `AI_LOG.md` (FR-18), commit `data/droneops.db` and the log (implementation task, not this spec task).

## Acceptance checklist

- [ ] `.claude/specs/15-alert-episodes.md` exists with every section above.
- [ ] Leg B and leg C have at most one alert per rule per entity per episode; exact counts asserted in pytest: A 1, B 6, C 5 (12 total).
- [ ] Leg C's worker is one entity/one `after_hours_person` alert; its black cars are three vehicle entities/three `after_hours_vehicle` alerts; no duplicated object.
- [ ] Alert rows store `first_ts`, `last_ts`, `duration_sec`, `frame_count`, `evidence_frame_id`; every real alert has a valid evidence frame.
- [ ] `/api/alerts` returns 12 rows with no duplicate `(rule, entity/episode)` pairs and no raw-frame duplicates.
- [ ] KPI/summary/legs counts update: 12 alerts (3/7/2/0), 20 entities (person 3 / vehicle 17), 29 events.
- [ ] Event log has 20 `first_seen` + 9 `left` rows, not per-frame rows.
- [ ] Battery is one episode alert (21 frames, 07:10:14–07:10:24); altitude is episode-based for scenarios.
- [ ] Multi-vehicle burst is one alert listing its entities (`[17,18,20]` on real data).
- [ ] The brief-person rule still fires (leg B persons 13 and 14).
- [ ] Re-run from cached detections makes zero VLM/LLM calls; `actions: 0 new / 12 cached`; second rebuild row-identical.
- [ ] `pytest -q` green; no test needs network, an API key, ffmpeg or a VLM.
- [ ] `AI_LOG.md` records before/after alert counts per leg.
- [ ] `app/` remains read-only at runtime and has no new dependency; the deployed app needs no key.

## UI/UX

The alert feed keeps its current card (severity badge, rule, zone, time, evidence thumbnail, message, action) and adds `duration_sec` and `frame_count` to the meta line when present (e.g. `basement exit · 06:40 · 2.0 s · 5 frames`). The event log keeps its list and renders `left` rows from their text. No new pages, filters, loading/empty/error states or responsive behaviour are added; the existing states are unchanged. A burst alert can show `3 vehicles` from its message and does not need a new widget.

## Backend / API contract

| Method | Route | Change |
|---|---|---|
| GET | `/api/alerts` | Response rows gain `first_ts`, `last_ts`, `duration_sec`, `frame_count`, `evidence_frame_id`, `entities` (array). Existing `ts`, `frame_id`, `leg`, `video_offset`, `evidence_url`, filters and ordering unchanged; 12 rows on real data. |
| GET | `/api/events` | Response rows gain `kind` (`first_seen` \| `left`). Existing fields/filters/order unchanged; 29 rows on real data. |
| GET | `/api/kpis`, `/api/summary`, `/api/legs` | Contract unchanged; counts now 12 alerts / 20 entities / 29 events. |
| POST | `/api/qa`, media routes | Unchanged. |

No auth, no writes at runtime, no new endpoint. `entities` is a JSON array in the alert row; the API parses it (rows with no list return `[]`).

## Data model

`alerts` gains six columns (`first_ts TEXT`, `last_ts TEXT`, `duration_sec REAL`, `frame_count INTEGER`, `evidence_frame_id INTEGER REFERENCES frames(id)`, `entities TEXT`) and keeps `ts`/`frame_id` as compatibility aliases (`ts = first_ts`, `frame_id = evidence_frame_id`). `events` gains `kind TEXT NOT NULL DEFAULT 'first_seen' CHECK (kind IN ('first_seen','left'))`. `entities` and `entity_sightings` keep their schema; the fragment merge changes rows, not columns. `init_db` applies idempotent `ALTER TABLE ... ADD COLUMN` migrations guarded by `PRAGMA table_info`, so the committed DB upgrades in place; the offline rebuild then populates every new field. No indexes are added: 12 alerts / 29 events / 20 entities are small, and the existing `alerts(ts)`, `alerts(rule, zone, ts)` and `events(ts)` indexes keep the feed and KPI paths fast. No changes to `frames`, `detections`, `telemetry`, `vlm_cache`, `search_fts`, `qa_cache` or `experiment_results`.

## Security considerations

No user input reaches the new SQL; all filters stay bound parameters. The feature reads project-owned SQLite and writes only offline. `OPENROUTER_API_KEY` remains in `.env` (gitignored), is never logged or committed, and is not needed for the real-data rebuild because actions are cached per `(rule, zone)`; the deployed app still reads no key. No new file-serving or network surface is added.

## External services and cost/rate limits

None on the real-data rebuild: zero VLM calls and zero LLM calls because every `(rule, zone)` action is cached (12 alerts → 7 distinct pairs). If a future rebuild introduces a new pair, the existing OpenRouter path applies with the `VLM` retry/backoff/timeout and 10 RPM pacing; at the current model pricing a single action is well under $0.001. No runtime or deploy calls.
