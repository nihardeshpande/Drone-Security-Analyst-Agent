# AI_LOG — alert episodes (feature 15)

Offline rebuild from the cached detections in `data/droneops.db`. No VLM pass,
no network call: recommended actions were reused per `(rule, zone)`.

## Diagnosis

The alert feed repeated one physical object because entity memory keyed on
exact `(zone, kind, colour)` while the VLM flipped colour/label mid-object:

- **Leg C worker** — entity 20 (`person/black`, frames 143, 150) and entity 21
  (`worker/orange`, frames 144–149) are one pedestrian on one continuous
  0.5 s trajectory. Two `after_hours_person` alerts.
- **Leg C black car** — entity 22 (`suv/white`, frame 150) and entity 19
  (`suv/car/black`, frames 151–152) are one car continuing across the colour
  flip. Two `after_hours_vehicle` alerts; the burst alert pointed at the
  one-frame white fragment.
- **Latent per-row rules** — battery/altitude emitted one trigger per telemetry
  row (21 raw `battery_low` triggers from 14.0–24.0 s), collapsed only by the
  600 s cooldown; the burst rule stored one vehicle id instead of the group.

## Before → after

| leg | alerts before | alerts after | entities before | entities after |
|---|---|---|---|---|
| A | 1 | 1 | 12 | 12 |
| B | 6 | 6 | 4 | 4 |
| C | 7 | 5 | 6 | 4 |
| **total** | **14** | **12** | **22** | **20** |

Severity after: critical 3, high 7, medium 2, low 0. Events: 22 → 29
(20 `first_seen` + 9 `left`, one pair per episode where the object left before
the leg ended). Sightings stay 206.

The two merges are exactly the fragmented worker and the fragmented car.
Leg A and leg B are unchanged.

## Verification

- `python -m scripts.build_entities` → `entities: 20 rows (A 12, B 4, C 4)`.
- `python -m scripts.run_rules` →
  `alerts: 12 rows (critical 3, high 7, medium 2, low 0), events: 29 rows, actions: 0 new / 12 cached`.
- Second run yields an identical alert/event snapshot (`0 new / 12 cached`).
- Every alert has `first_ts <= last_ts`, `duration_sec == last_ts - first_ts`,
  `frame_count >= 1`, and a resolving `evidence_frame_id`.
- `/api/alerts` → 12 rows, no duplicate `(rule, entity, first_ts)`; burst
  `entities` = `[17, 18, 20]`.
- `/api/kpis` → 12 alerts, 20 entities (3 person / 17 vehicle), 29 events.
- `/api/legs` → A 1, B 6, C 5 alerts; A 12, B 4, C 4 entities.
- `/api/events` → 29 rows, 20 `first_seen` + 9 `left`.
- `pytest -q` → 208 passed, 1 skipped.
