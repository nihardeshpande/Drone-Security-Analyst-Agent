# 06 — rule-engine-schedule

**Feature:** 6 · **Name:** rule-engine-schedule · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Evaluate a fixed, deterministic rule set over the entity and telemetry tables — after-hours person, brief unexplained person, after-hours vehicle, multi-vehicle burst, battery < 20 %, altitude out of band, loitering — against per-zone schedules, and emit `alerts` plus assignment-format `events` rows into `data/droneops.db`. Each alert carries severity, a cooldown/dedup key, an evidence thumbnail and a **recommended action written offline by an LLM and cached in the alert row**.

**Problem.** Features 2, 3 and 5 produced the inputs (550 detections, 106 telemetry rows, 22 entities) but nothing decides what deserves attention. The dashboard's alert feed and severity-marked timeline (feature 9), its KPIs (`GET /api/kpis`), the QA agent's `get_alerts` tool (feature 10), and the simulated scenarios (feature 7) all need alert and event rows with a stable schema. Security facts must not be lost: leg B has two people moving through a basement exit before 08:00, leg C has four vehicles entering the main gate before 08:00 (both zones are closed then), and leg A's drone battery crosses 20 % mid-patrol. Every object and condition must alert, while repeated evaluation of the same condition must not produce per-frame spam.

**Expected outcome.** `python -m scripts.run_rules` writes **14 alerts** — critical 4, high 8, medium 2, low 0 — and **22 events** (one per entity) to `data/droneops.db`:

| # | rule | severity | zone | ts | subject |
|---|------|----------|------|----|---------|
| 1 | after_hours_person | critical | basement_exit | 2026-06-12T06:40:00.000Z | person entity 13 |
| 2 | brief_person | medium | basement_exit | 2026-06-12T06:40:00.000Z | person entity 13 (2.0 s dwell) |
| 3 | after_hours_vehicle | high | basement_exit | 2026-06-12T06:40:00.000Z | white-car entity 15 |
| 4 | after_hours_vehicle | high | basement_exit | 2026-06-12T06:40:00.000Z | black-car entity 16 |
| 5 | after_hours_person | critical | basement_exit | 2026-06-12T06:40:16.000Z | person entity 14 |
| 6 | brief_person | medium | basement_exit | 2026-06-12T06:40:16.000Z | person entity 14 (0.5 s dwell) |
| 7 | after_hours_vehicle | high | main_gate | 2026-06-12T06:50:00.500Z | red-car entity 17 |
| 8 | after_hours_vehicle | high | main_gate | 2026-06-12T06:50:03.000Z | black-sedan entity 18 |
| 9 | after_hours_person | critical | main_gate | 2026-06-12T06:50:05.000Z | person entity 20 |
| 10 | after_hours_person | critical | main_gate | 2026-06-12T06:50:05.500Z | worker entity 21 |
| 11 | after_hours_vehicle | high | main_gate | 2026-06-12T06:50:08.500Z | white-suv entity 22 |
| 12 | multi_vehicle_burst | high | main_gate | 2026-06-12T06:50:08.500Z | 3 vehicles within 10 s |
| 13 | after_hours_vehicle | high | main_gate | 2026-06-12T06:50:09.000Z | black-suv entity 19 |
| 14 | battery_low | high | perimeter_street | 2026-06-12T07:10:14.000Z | frame 29, 18.0 % |

Every alert has a non-empty action; a second run makes **zero new LLM calls** and leaves every alert and event row byte-identical.

## Scope

**Included**
- `app/config.py`: `ZONE_SCHEDULES` (open hours + event phrase per zone) and `RULES` (severity, cooldown, thresholds, static action fallback per rule).
- `app/db.py`: idempotent DDL for `alerts` and `events` (added to `SCHEMA`).
- `app/rules.py`: pure rule engine — schedule check, seven rule evaluators over in-memory entity/telemetry dicts, cooldown/dedup pass, message and event text formatting. No DB, no network, no VLM SDK.
- `scripts/run_rules.py`: offline CLI — DB reads, rule evaluation, action generation through the existing OpenRouter text path, transactional wholesale rebuild of `alerts` + `events`, action reuse by `dedup_key`, validation, summary, WAL checkpoint.
- Tests: unit tests for every rule, schedule boundary and dedup pass; seeded-DB integration tests with a fake action writer; no network, no key.
- Real-data acceptance over the committed `data/droneops.db` (one-time, laptop), then commit the updated DB.

**Excluded**
- REST endpoints (feature 8, unbuilt): its `/api/alerts` router is a plain SELECT over these rows; `GET /api/alerts?leg=` resolves leg through `frame_id → frames.leg`, so no `leg` column is added here.
- Dashboard rendering, the severity-marked timeline and the alert feed (feature 9, unbuilt).
- Scripted `simulated` scenarios and the `simulated` flag on alert/event rows (feature 7, unbuilt): it will add the column and feed text-driven entities through `app/rules.py`; this feature does not anticipate that column.
- Streaming/real-time evaluation, notification delivery, alert acknowledgement, and summary/`qa_cache` writing (features 9/10, unbuilt).
- Any LLM call from `app/` or from the deployed runtime. Action generation is offline-only in `scripts/run_rules.py`.

**Constraints**
- All zones, schedules, thresholds, severities and cooldowns live in `app/config.py`; `app/rules.py` and `scripts/run_rules.py` hold no per-leg or per-zone numbers.
- Rules read `entities`, `entity_sightings`, `frames` and `telemetry`; they never modify frames, detections, telemetry or entities.
- Site clock = the time-of-day part of the ISO `ts` string (`HH:MM`). The simulator copies `clock_start` into `ts` on `ANCHOR_DATE`, so 06:40 in the clip is `06:40` in `ts`; no timezone conversion is modeled.
- Deterministic: identical DB contents + identical cached actions ⇒ identical alerts, events, ids and text. The LLM's wording is the only nondeterministic input and is persisted once (FR-13).
- Batch evaluation of all committed rows, not a stream. Re-running is the only refresh mechanism.
- `app/` gains DDL, config and pure logic only — no network, no `scripts/` import, no ffmpeg.

**Dependencies on other features:** Feature 2 (vlm-captioning-cache) — implemented and merged; feature 3 (telemetry-sim) — implemented and merged; feature 5 (entity-memory) — implemented on `feature/05-entity-memory` (this spec's base branch), not yet merged to `main`, supplying `entities`/`entity_sightings`. Feature 1 supplies `frames`/thumbnails. Feature 4 (sqlite-index-search) is unmerged and **not a dependency** (no overlap). Features 7/8/9/10 are unbuilt consumers.

## Assumptions and design decisions

- **Controlled vs public zones.** `basement_exit` and `main_gate` are open 08:00–18:00 (closed otherwise); `perimeter_street` is always open. This makes 06:40/06:50 footage after hours while 07:10 street footage is not. Wrap-around windows are not modeled; neither 08:00–18:00 nor "always open" needs them.
- **One alert per rule per subject.** A rule's dedup subject is the entity for entity-based rules (after-hours person/vehicle, brief person, loitering) and the zone for telemetry/burst rules; `dedup_key = "{rule}:{subject}:{ts}"`, and the cooldown groups triggers by `(rule, subject)`. Repeated triggers of the same subject inside a cooldown window are suppressed. This is what turns 25 below-20 % battery frames into one alert, while each entering vehicle and each person keeps its own evidence. Collapsing a whole zone to one alert was considered and rejected: it would lose the black car exiting the basement and later gate entries, and it would attribute leg B's brief-person rule to the wrong person (the 2.0 s person at 06:40:00 instead of the 0.5 s person at 06:40:16).
- **Multi-vehicle burst is a controlled-zone rule.** A public street with normal traffic is not a burst; the rule only fires in zones that have open hours (`open_hours is not None`). Leg C qualifies (4 vehicles within 10 s); leg B has 2; leg A's 12 street vehicles are ignored.
- **"Unexplained" brief person excludes known roles.** A person entity shorter than 3 s triggers unless its labels include `worker` or `guard` (the VLM emits `worker` for the leg C worker). Without this, the worker's 2.5 s pass would alert as an intruder.
- **Events are object events.** One `events` row per entity at its `first_seen`, matching the assignment's log format ("Blue Ford F150 spotted at garage, 12:00."). Alerts have their own feed and do not duplicate into `events`. Non-entity alerts (battery, altitude) therefore have no event row.
- **Altitude band 30–120 m.** Leg A flies 36.385–60.0 m, so real footage never violates it; feature 7 scripts the violation. `battery_low` uses the existing `LOW_BATTERY_PCT = 20`.
- **Loitering threshold 10 s.** The longest real person dwell is 3.5 s (leg C); feature 7 scripts the loitering worker. A 10 s threshold avoids tagging ordinary pass-throughs.
- **Static action fallback.** If the LLM call still fails after the configured retries, the rule's `default_action` from config is stored instead of NULL so the dashboard always has an action; the script reports the failure and exits 1. The next run reuses the stored action and exits 0.

## User stories

- **US-1 (developer):** As the developer running the offline pipeline, one command turns entities and telemetry into the alert/event rows the dashboard reads. *Acceptance:* `python -m scripts.run_rules` prints `alerts: 14 rows (critical 4, high 8, medium 2, low 0), events: 22 rows` and the fourteen expected (rule, zone, ts) rows exist.
- **US-2 (dashboard, feature 9):** As the alert feed, I read every alert's severity, rule, zone, time, evidence thumbnail and recommended action. *Acceptance:* every `alerts` row has `severity` ∈ {critical, high, medium, low}, `evidence_thumb` resolving under `data/`, and non-empty `message`/`action`.
- **US-3 (feature 7 fixtures):** As a pytest fixture, I can drive the same rule logic with scripted entities and telemetry rows without a database, network or key. *Acceptance:* `app.rules.evaluate_entities([...])` returns triggers for a midnight person and a loitering worker with no DB or injection; actions are only relevant when running the CLI, where a fake writer is injected.
- **US-4 (developer):** As the developer re-running after a caption or entity rebuild, I get no new LLM calls and no churn. *Acceptance:* second run reports `actions: 0 new / 14 cached`; `alerts` and `events` rows compare equal (ids included).

## Functional requirements

- **FR-1 Zone schedules.** `app/config.py` gains:
  ```python
  # Open hours in site clock (HH:MM from telemetry ts); None = always open.
  ZONE_SCHEDULES = {
      "perimeter_street": {"open_hours": None,
                           "event_phrase": "on the perimeter street"},
      "basement_exit":    {"open_hours": ("08:00", "18:00"),
                           "event_phrase": "exiting the basement"},
      "main_gate":        {"open_hours": ("08:00", "18:00"),
                           "event_phrase": "at the main gate"},
  }
  ```
  A zone absent from the map (or `zone = "unknown"`) has no schedule: it never triggers after-hours or burst rules but may still trigger person-duration rules.
- **FR-2 Rule settings.** `app/config.py` gains (all thresholds, severities, cooldowns and static fallbacks in one place):
  ```python
  RULES = {
      "after_hours_person":  {"severity": "critical", "cooldown_sec": 300,
                              "default_action": "Challenge the person at the zone and verify their authorization."},
      "brief_person":        {"severity": "medium",   "cooldown_sec": 300,
                              "max_duration_sec": 3.0, "explained_labels": ("worker", "guard"),
                              "default_action": "Review the frames around the sighting and confirm whether the person entered the property."},
      "after_hours_vehicle": {"severity": "high",     "cooldown_sec": 300,
                              "default_action": "Contact the site guard and verify the vehicle's authorization."},
      "multi_vehicle_burst": {"severity": "high",     "cooldown_sec": 600,
                              "min_vehicles": 3, "window_sec": 10.0, "controlled_zones_only": True,
                              "default_action": "Check the gate camera and confirm each vehicle's entry approval."},
      "battery_low":         {"severity": "high",     "cooldown_sec": 600,
                              "default_action": "Return the drone to the dock and recharge before continuing the patrol."},
      "altitude_out_of_band":{"severity": "high",     "cooldown_sec": 300,
                              "min_altitude_m": 30.0, "max_altitude_m": 120.0,
                              "default_action": "Return the drone to its approved altitude band and check the flight plan."},
      "loitering":           {"severity": "medium",   "cooldown_sec": 600,
                              "min_dwell_sec": 10.0,
                              "default_action": "Send a guard to the zone to check on the person."},
  }
  ```
  Dict insertion order is the deterministic rule order used for triggering and alert ids.
- **FR-3 Alerts DDL.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE TABLE IF NOT EXISTS alerts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      rule TEXT NOT NULL,
      severity TEXT NOT NULL CHECK (severity IN ('critical','high','medium','low')),
      zone TEXT NOT NULL,
      ts TEXT NOT NULL,
      entity_id INTEGER REFERENCES entities(id),
      frame_id INTEGER REFERENCES frames(id),
      evidence_thumb TEXT NOT NULL,
      message TEXT NOT NULL,
      action TEXT,
      dedup_key TEXT NOT NULL UNIQUE
  );
  CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
  CREATE INDEX IF NOT EXISTS idx_alerts_rule_zone_ts ON alerts(rule, zone, ts);
  ```
  Columns match `architecture.md`. `action` is nullable: the rule pass writes it in the same transaction after action generation (FR-13), so every committed row has one; the fallback covers LLM failure. `dedup_key` is unique by construction (FR-12).
- **FR-4 Events DDL.** `app/db.py` `SCHEMA` gains (idempotent):
  ```sql
  CREATE TABLE IF NOT EXISTS events (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts TEXT NOT NULL,
      zone TEXT NOT NULL,
      entity_id INTEGER REFERENCES entities(id),
      frame_id INTEGER REFERENCES frames(id),
      text TEXT NOT NULL
  );
  CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
  ```
  Columns match `architecture.md`.
- **FR-5 Pure rule engine.** `app/rules.py` defines an immutable `Trigger` dataclass (`rule, severity, zone, ts, entity_id, frame_id, evidence_thumb, message`) and these pure functions, all operating on plain dicts (no DB, no network):
  - `is_open(zone, ts, schedules=ZONE_SCHEDULES) -> bool`
  - `evaluate_entities(entities, schedules=ZONE_SCHEDULES) -> list[Trigger]`
  - `evaluate_telemetry(rows) -> list[Trigger]`
  - `dedupe(triggers, rules=RULES) -> list[Trigger]`
  - `event_text(entity) -> str`
  Entity dicts carry `id, type, color, first_seen, last_seen, visits, zone, labels, best_frame_id, thumb_path`; telemetry dicts carry `leg, ts, zone, battery, altitude, frame_id, frame_thumb`.
- **FR-6 Schedule evaluation.** `is_open` compares the `HH:MM` part of `ts` with `open_hours` as `[start, end)`: `08:00` is open, `18:00` is closed, `00:00` and `06:40` are closed, `12:00` is open. `open_hours = None` is always open; a missing zone is treated as always open (no after-hours trigger), never an error.
- **FR-7 After-hours person / vehicle.** For each entity of type `person` or `vehicle` whose `first_seen` is outside its zone's open hours, emit a trigger: severity from FR-2, `ts = first_seen`, `zone` from the entity, `entity_id`, `frame_id = best_frame_id`, `evidence_thumb = thumb_path`. Messages: `After-hours person at {zone}, {HH:MM}.` and `After-hours vehicle at {zone}, {HH:MM}.` (zone display = underscore replaced by space).
- **FR-8 Brief unexplained person.** For a person entity with `last_seen - first_seen < max_duration_sec` (strict `<`, 3.0 s) and none of its `labels` in `explained_labels`, emit `Brief unexplained person at {zone}, {HH:MM}.` at `first_seen`. Role labels come from the entity's `features.labels`; a 3.0 s dwell exactly does not trigger.
- **FR-9 Multi-vehicle burst.** Group vehicle entities by zone. In a zone that is controlled (`open_hours is not None`, or every zone when `controlled_zones_only` is false), sort by `first_seen`; when at least `min_vehicles` (3) have first-seen timestamps within `window_sec` (10.0 s) of the group's earliest uncounted vehicle, emit one trigger at the `first_seen` of the vehicle that reaches the threshold. `entity_id`/`frame_id`/`evidence_thumb` are that completing entity's. Message: `{n} vehicles at {zone} within {window:g} s, {HH:MM}.` with `n = min_vehicles` (3).
- **FR-10 Battery and altitude.** Iterate telemetry rows joined to their frame. Emit `battery_low` for `battery < LOW_BATTERY_PCT` (strict; NULL skips) with `Drone battery at {battery:.0f}% on {zone}, {HH:MM}.`; emit `altitude_out_of_band` for `altitude` outside `[min_altitude_m, max_altitude_m]` (NULL skips; band edges are in-band) with `Drone altitude {altitude:g} m outside {min:g}-{max:g} m at {zone}, {HH:MM}.` Both use the telemetry row's `frame_id` and frame thumbnail as evidence; `entity_id` is NULL.
- **FR-11 Loitering.** For a person entity with `last_seen - first_seen >= min_dwell_sec` (10.0 s), emit `Person loitering at {zone} for {dwell:.0f} s, {HH:MM}.` at `last_seen` (the batch rebuild reports the completed dwell; a streaming engine would alert at the threshold crossing).
- **FR-12 Cooldown and dedup.** Sort triggers by `(ts, rule order, entity_id or 0, zone)`. Each trigger's dedup subject is `e{entity_id}` for entity-based rules (after-hours person/vehicle, brief person, loitering) and `zone` for burst/battery/altitude. For each `(rule, subject)`, keep the last emitted `ts`; suppress a trigger when `ts - last < cooldown_sec` (strict `<`), otherwise emit. `dedup_key = "{rule}:{subject}:{ts}"`. The pass is a pure function of the trigger list and FR-2. Consequences: each entity keeps its own alert (both leg B persons and all four main-gate vehicles alert); the 25 below-20 % battery frames for one zone collapse to one alert at the first one; repeated triggers for a subject after the rule's cooldown would alert again. The burst rule has the zone as subject, so it emits once per burst regardless of how many vehicles complete it.
- **FR-13 Actions.** `scripts/run_rules.py` generates a recommended action for every alert lacking one. It reuses `scripts.run_vlm.load_api_key("openrouter")` and the `VLM` retry/backoff/timeout/`requests_per_minute` settings, posting one text request per alert to the OpenRouter chat endpoint with model `VLM["models"]["openrouter"]`, temperature 0, a strict `{"action": str}` JSON schema, and a system prompt: *"You are a security operations assistant. Given one drone-security alert, reply with one imperative recommended action in at most 25 words, no preamble."* The user payload is the alert message plus severity, zone, time and entity facts. Before the rebuild, existing `(dedup_key, action)` pairs are loaded; a matching key with a non-NULL action is reused with **no call**. On final call failure after `max_retries`, the rule's `default_action` is stored, a warning is printed, and the run exits 1; otherwise a missing key before the first uncached alert exits 1 with `OPENROUTER_API_KEY not set — create .env (see README)`. If every alert already has an action, the script needs no key.
- **FR-14 Events.** One event per entity, emitted in entity-id order: `id = entity.id` (deterministic), `ts = first_seen`, `zone`, `entity_id`, `frame_id = best_frame_id`, and text `"{Color} {label} {phrase}, {HH:MM}."` where color is `.capitalize()` (`unknown` → `Unidentified`), label is the alphabetically first `features.labels` entry, and phrase is the zone's `event_phrase` (fallback `at {zone}`). Examples: leg B black car → `Black car exiting the basement, 06:40.`; leg C worker → `Orange worker at the main gate, 06:50.`
- **FR-15 Rebuild, validation and CLI.** `python -m scripts.run_rules [--data-dir PATH]`:
  1. Validate `entities` non-empty (`no entities rows — run scripts.build_entities first`) and `telemetry` non-empty (`no telemetry rows — run scripts.gen_telemetry first`); either failure exits 1 before any write.
  2. Read entities (with `features` JSON parsed, zone + labels), sightings are not needed, frames (`id, thumb_path`), telemetry joined to frames, and prior actions.
  3. Evaluate triggers (FR-7–11), dedupe (FR-12), build events (FR-14), generate missing actions (FR-13).
  4. In one transaction: `DELETE FROM alerts; DELETE FROM events;` then insert alerts (explicit ids 1..N from the sorted order) and events (explicit id = entity id). Verify written counts equal computed counts; a mismatch aborts the transaction.
  5. Print one summary line: `alerts: 14 rows (critical 4, high 8, medium 2, low 0), events: 22 rows, actions: 14 new / 0 cached`. Commit, `PRAGMA wal_checkpoint(TRUNCATE)`, close.
  Exit codes match features 1–5: 0 ok, 1 validation/runtime/LLM-fallback failure, 2 argparse.
- **FR-16 Schema idempotency.** `init_db` creates `alerts` and `events` on an existing DB without touching prior tables; the deployed runtime never writes either table.

## Non-functional requirements

- **Determinism:** identical DB contents and cached actions produce identical alerts, events, ids and text. Action wording is nondeterministic by nature; it is generated once and preserved across rebuilds by `dedup_key` (FR-13).
- **Performance:** rule evaluation is one pass over 22 entities and 106 telemetry rows, well under 100 ms. First run adds ~14 paced text calls (50–100 ms each plus `requests_per_minute` pacing, about a minute); re-runs make none.
- **Reliability:** alerts and events are written in one transaction; a failure leaves the prior rows intact. A failed action call falls back to the configured static action rather than leaving the dashboard blank.
- **Maintainability:** schedules, thresholds, severities, cooldowns and fallbacks all live in `app/config.py`; `app/rules.py` is pure and unit-testable; DB and LLM concerns stay in `scripts/run_rules.py`.
- **Static-export friendliness:** both tables are plain SQLite rows; feature 8's JSON endpoints are SELECTs.

## Flow

1. Developer runs `python -m scripts.run_rules` (offline, laptop), after build_entities.
2. The script validates entities and telemetry, reads entities/frames/telemetry, and calls the pure engine.
3. `evaluate_entities` emits after-hours person/vehicle, brief-person and burst triggers; `evaluate_telemetry` emits battery/altitude triggers; `dedupe` applies per-`(rule, subject)` cooldowns and assigns `dedup_key`s.
4. Events are derived one per entity; prior actions are matched by `dedup_key`; only new alerts trigger LLM calls.
5. One transaction replaces `alerts` and `events`; counts are verified, a summary printed, WAL checkpointed, connection closed.
6. `data/droneops.db` is committed; features 8/9/10 read the rows; the deployed app never re-runs the engine.

## Edge cases and error handling

- **Trigger exactly at cooldown boundary:** `ts - last == cooldown_sec` emits (strict `<` suppresses); tested.
- **Two triggers same ts, same rule, same zone** (the white and black vehicles at 06:40:00): distinct subjects, so both alert; their order is deterministic by entity id.
- **Battery below 20 % for 25 consecutive frames:** one alert at the first crossing (`07:10:14`, 18.0 %); the cooldown suppresses the remainder. If a later excursion starts more than 600 s after, a second alert is emitted.
- **CCTV rows have NULL battery/altitude:** both rules skip them.
- **Altitude exactly at 30 or 120 m:** in band (inclusive bounds); no alert.
- **Person dwell exactly 3.0 s / 10.0 s:** brief rule does not fire (strict `<`), loitering fires (inclusive `>=`).
- **Entity zone `unknown`** (no telemetry): no after-hours/burst trigger; brief/loitering still evaluate; alert `zone` stays `unknown`. Real frames all have telemetry (feature 3 acceptance), so this is degradation only.
- **Worker/guard labels:** excluded from brief-person; still subject to after-hours and loitering rules.
- **No entities or no telemetry:** exit 1 with the dependency hint before any write; existing alerts/events stay untouched.
- **LLM failure:** retries per `VLM`; then the rule's `default_action` is stored once, warning printed, exit 1. Re-run reuses it and exits 0.
- **No API key:** only required when at least one alert has no cached action; otherwise the script runs keyless.
- **Rebuild after entity/VLM changes:** wholesale replace; rows are complete for the current data, ids deterministic from sort order, actions reused only where `dedup_key` matches.
- **Simulated rows added later (feature 7):** this feature's tables are unaffected until feature 7 adds its flag and writes its own rows.

## Testing requirements

**Unit (no DB, no network, no key)**
- `test_is_open`: `basement_exit` 06:40 → closed; 08:00 → open; 17:59 → open; 18:00 → closed; 00:00 → closed; `perimeter_street` at 03:00 → open; unknown zone → open.
- `test_after_hours_triggers`: a black person entity in `basement_exit` at 06:40:00 → critical trigger with message `After-hours person at basement exit, 06:40.`; the same entity in `perimeter_street` → no trigger; a vehicle entity → high `after_hours_vehicle`.
- `test_brief_person`: dwell 0.5 s → medium trigger; 2.95 s → trigger; 3.0 s → none; labels `["worker"]` → none.
- `test_burst`: three vehicle entities first-seen 0.5/3.0/8.5 s in `main_gate` → one trigger at 8.5 s with `3 vehicles at main gate within 10 s, 06:50.`; two → none; three in `perimeter_street` → none; the same three with `controlled_zones_only=False` → one.
- `test_battery`: rows 23.0 → none, 18.0 → trigger at the row's ts with `18%`; NULL battery → none.
- `test_altitude`: 25.0 and 130.0 → triggers; 30.0/60.0/120.0 → none; NULL → none.
- `test_loitering`: dwell 10.0 s → trigger at `last_seen`; 9.5 s → none.
- `test_dedupe_cooldown`: same rule+subject triggers at 0 s and 299 s → one (first); at 0 s and 300 s → two; the same rule for two different entities or zones at the same ts → both; key format `rule:subject:ts` (`e13` for entities, zone for telemetry/burst).
- `test_event_text`: black vehicle, labels `["car","sedan","suv"]`, `basement_exit`, 06:40 → `Black car exiting the basement, 06:40.`; color `unknown` → `Unidentified car ...`.
- `test_schema_alerts_events`: `init_db` on a tmp DB creates both tables and indexes; `severity='urgent'` raises `IntegrityError`; a duplicate `dedup_key` raises.

**Integration (tmp DB seeded with frames, telemetry and detections; `scripts.build_entities.build_entities` produces entities; fake action writer injected)**
- `test_leg_b_alerts`: the feature-5 leg-B shape (34 frames; black car and white car throughout; persons 0–2 s and 16–16.5 s) → exactly 6 alerts: `after_hours_person` critical and `brief_person` medium for the 2.0 s person at 06:40:00, `after_hours_vehicle` high ×2 at 06:40:00, then `after_hours_person` critical and `brief_person` medium for the 0.5 s person at 06:40:16.
- `test_leg_c_alerts`: red car 0.5–1 s, black cars 3–4.5 s and 9–9.5 s, white suv 8.5 s, persons at 5–8.5 s and worker 5.5–8 s → exactly 7 alerts: `after_hours_vehicle` at 00.5/03.0/08.5/09.0 s, `after_hours_person` at 05.0 and 05.5 s, `multi_vehicle_burst` at 08.5 s; the worker raises no brief-person alert.
- `test_leg_a_battery_only`: leg A frames with the config battery profile and one vehicle entity → exactly 1 alert: `battery_low` at `2026-06-12T07:10:14.000Z` with `evidence_thumb` = frame 29's thumbnail; no after-hours alert.
- `test_battery_repetition_deduped`: 30 consecutive below-20 % telemetry rows → 1 alert (same zone subject).
- `test_events_one_per_entity`: event count equals entity count; ids equal entity ids; every text matches `^[A-Z][a-z]+ .+, \\d{2}:\\d{2}\\.$`.
- `test_actions_cached_rerun`: a counting fake writer → first run calls once per alert (6 in the leg-B seed); second run calls 0 and the alert/event row sets are identical (ids and values).
- `test_action_fallback`: writer raising on every attempt → rows written with the rule's `default_action`; `main()` returns 1.
- `test_missing_key`: uncached alerts with no env/key → 1 with the `.env` hint and no rows written; all actions pre-seeded → 0 with no key.
- `test_no_entities` / `test_no_telemetry`: exit 1 with the `build_entities` / `gen_telemetry` hint; no alert/event rows.
- `test_cli_data_dir`: `--data-dir` relocates DB and thumbnails lookup; argparse invalid flag exits 2.

**Real-data acceptance (one-time, laptop — SQL over `data/droneops.db` after the run; the tests above are what pytest asserts)**
- 14 alerts exactly as in the Overview table; rule/severity/zone/ts/dedup_key match, ids 1–14 in that order.
- `SELECT evidence_thumb FROM alerts` — 14 paths, each existing under `data/`; entity alerts point at the entity thumbnail (`thumbnails/B/B_0003.jpg` for entity 13, `thumbnails/B/B_0033.jpg` for entity 14, …), battery at `thumbnails/A/A_0028.jpg`.
- 22 events, one per entity, in assignment format; leg B black car = `Black car exiting the basement, 06:40.`.
- Every alert has non-empty `message` and `action`; actions read as imperative recommendations (spot-checked).
- Re-run: `actions: 0 new / 14 cached`; alert and event row sets identical, ids unchanged.

## Implementation plan

1. **Config + DDL.** `ZONE_SCHEDULES`, `RULES` (FR-1/2) and `alerts`/`events` DDL (FR-3/4). Verify: `test_schema_alerts_events` passes.
2. **Pure rule engine.** `is_open`, entity/telemetry evaluators, dedupe, event/message formatting in `app/rules.py` (FR-5–12, FR-14). Verify: all unit tests above pass with no DB.
3. **Script + actions.** DB reads, prior-action reuse, OpenRouter action writer + fallback, transactional rebuild, validation, summary, CLI (FR-13, FR-15/16). Verify: seeded-DB integration tests with the fake writer pass; `pytest -q` fully green; no test touches the network.
4. **Real run + acceptance.** Run over `data/`, SQL-verify the Overview table, 22 events and every action; re-run for idempotency and zero calls; commit `data/droneops.db` (implementation task, not this spec task).

## Acceptance checklist

- [x] `.claude/specs/06-rule-engine-schedule.md` exists with every section above.
- [x] `pytest -q` green (92 passed); no test needs network, an API key or ffmpeg.
- [x] `python -m scripts.run_rules` writes exactly 14 alerts (critical 4, high 8, medium 2, low 0) and 22 events.
- [x] Leg B fires after-hours person + after-hours vehicle + brief-person alerts at the Overview timestamps (both persons: 06:40:00 and 06:40:16).
- [x] Leg C fires after-hours vehicle (four entries) + multi-vehicle burst, plus after-hours person at 06:50:05 and 06:50:05.5.
- [x] A repeated trigger within cooldown is deduped: the below-20 % battery frames → one alert, while every vehicle entity keeps its own alert.
- [x] Daytime street footage fires no after-hours alert; leg A's only alert is battery_low at 07:10:14.
- [x] Every alert has severity, zone, evidence thumbnail and a non-empty recommended action; a second run makes zero new LLM calls and is row-identical.
- [x] Events are one per entity in assignment format (e.g. `Black car exiting the basement, 06:40.`).
- [x] `app/` gains config, DDL and pure rule logic only; no network/VLM/ffmpeg import enters the runtime path.

## UI/UX

Not applicable: offline engine and DB rows. The alert feed, timeline markers and event log are feature 9 (unbuilt); they consume these rows as-is.

## Backend / API contract

Not applicable: no endpoints here. Feature 8 (unbuilt) adds `GET /api/alerts?severity=&zone=&leg=` over `alerts` (leg resolved through `frames`) and `GET /api/events?from=&to=&zone=` over `events`.

## Data model

Two new tables in `data/droneops.db` created by the idempotent `init_db` and populated offline by `scripts/run_rules.py`, matching `architecture.md`'s listed columns. Deviations: `alerts.dedup_key` is declared `UNIQUE` (it is the rebuild/action-cache identity) and `alerts.action` is nullable at the DDL level while every committed row carries a value (FR-3, FR-13). `events.id` is set equal to the entity id so a wholesale rebuild reproduces ids exactly. No migration of existing tables; `frames`, `detections`, `telemetry`, `entities`, `entity_sightings` are read-only here. Indexes: `alerts(ts)`, `alerts(rule, zone, ts)`, `events(ts)` — enough for the feed, KPI and time-range paths at 14 alerts / 22 events.

## Security considerations

Not applicable beyond secrets: rule evaluation is local over project-owned data and no user input reaches a query. The `OPENROUTER_API_KEY` stays in `.env` (gitignored) and is never logged or committed; the deployed app needs no key because actions are committed in `data/droneops.db`. `app/rules.py` has no network path.

## External services and cost/rate limits

One OpenRouter text request per new alert — 14 on the first run, 0 on every re-run. At `qwen/qwen4-35b-a3b` pricing (≈$0.02/M in, $0.14/M out) and ~100 output tokens each, the full pass costs well under $0.001. Calls use the existing `VLM` retry/backoff/timeout and `requests_per_minute` pacing (10 RPM), so the first run takes about a minute. Timeouts, 429/5xx and unparseable responses retry then fall back to the configured static action; nothing is called at runtime or on deploy.
