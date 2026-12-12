# 07 — text-scenarios-pytest

**Feature:** 7 · **Name:** text-scenarios-pytest · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Provide scripted text scenarios ("Frame 1: blue truck at gate") that feed synthetic frame descriptions through the TextDetector and the same deterministic rule engine used by the real pipeline. These scenarios cover midnight and loittering cases that the real daytime clips cannot trigger, with results flagged `simulated` and excluded from the real-footage default view. The feature powers the dashboard's "Simulated scenario" switch.

**Problem.** The real clips (A = drone daytime street, B = CCTV basement exit, C = CCTV main gate) only contain footage from 06:40–07:10. Rules like after-hours person, loitering, low battery, and altitude out-of-band cannot fire on this footage because the site clock is always within open hours or the telemetry values are appropriate. Scripted text scenarios are needed to test rule behavior at midnight, with low battery, and with altitude violations — without requiring a VLM key or changing the real data.

**Expected outcome.** Pytest proves each of the 7 rules with scripted entities and telemetry; simulated rows never leak into the real-footage default view; fixtures run without any VLM or API key; the "Simulated scenario" switch on the dashboard can filter these rows on/off.

## Scope

**Included**

- `tests/test_scenarios.py` — pytest fixtures feeding scripted frame text through `TextDetector` into `evaluate_entities` and `evaluate_telemetry`; scenarios for midnight person at gate ("Blue Ford F150 spotted at garage, 12:00."), loitering worker, low battery and altitude-band violations; scenarios tagged `simulated` and excluded from the real-footage default view.
- `app/rules.py` — rule logic unchanged; the existing `evaluate_entities` and `evaluate_telemetry` functions are reused. `Trigger` gains a backward-compatible `simulated: bool = False` field so scenarios can tag their rows (a frozen dataclass cannot take a dynamic attribute).
- `app/config.py` — unchanged; `ZONE_SCHEDULES`, `RULES`, `LOW_BATTERY_PCT` already cover all needed thresholds.
- Tests: unit tests for each scenario's rule triggers and dedup; integration tests confirming simulated rows are distinct from real-data rows. No network, no ffmpeg, no key.

**Excluded**

- Dashboard "Simulated scenario" UI switch (feature 9, unbuilt; it will consume the `simulated` flag on alerts/events).
- REST endpoints for querying simulated rows (feature 8, unbuilt; it will add query params to filter by `simulated`).
- Any VLM or Gemini calls (this feature runs entirely offline through TextDetector).
- Real-data acceptance over committed `data/droneops.db` (the scenarios are pure pytest fixtures; no DB writes).

**Constraints**

- Scenarios must be pure Python/pytest — no DB, no network, no API keys.
- Scenarios reuse the same `evaluate_entities` / `evaluate_telemetry` / `dedupe` / `event_text` functions from `app/rules.py` that feature 6 uses.
- Scenario text flows through `TextDetector` (a simple keyword-based detector for scripted scenarios) before reaching the rule engine, matching the pattern described in feature 7 of features.md.
- The `simulated` flag concept: alert/event rows produced by scripted scenarios should carry a marker (or be distinguishable by ts/zone/entity combination) so the dashboard can filter them out of the default view.
- No modification to `entities`, `entity_sightings`, `frames`, `detections`, or `telemetry` tables.

**Dependencies on other features:** Feature 6 (rule-engine-schedule) — implemented and merged on `feature/06-rule-engine-schedule`, supplying `evaluate_entities`, `evaluate_telemetry`, `dedupe`, `event_text`, `Trigger`, `RULES`, `ZONE_SCHEDULES`. Feature 5 (entity-memory) — implemented; scenarios may reference entities by id if needed but do not depend on the entities table.

## User stories

- **US-1 (developer, rule coverage):** As a developer I can test that all 7 rules fire correctly in scenarios the real clips cannot trigger, without running a VLM or modifying committed data. *Acceptance:* pytest runs and asserts the expected rule triggers for each of the 7 scenarios (after-hours person, brief person, after-hours vehicle, multi-vehicle burst, battery low, altitude out-of-band, loitering).
- **US-2 (dashboard, feature 9):** As the dashboard user I can toggle a "Simulated scenario" switch that filters simulated rows out of the default view. *Acceptance:* simulated alerts/events have a distinguishable marker (ts outside real-clip range, or a `simulated` boolean flag) that the dashboard switch uses to show/hide them.
- **US-3 (developer, no-key testing):** As a developer I can run the scenario pytest suite on any machine without setting GEMINI_API_KEY or OPENROUTER_API_KEY. *Acceptance:* `pytest -q` on the scenario suite passes with zero network calls.
- **US-4 (feature 7 compatibility):** As feature 7 (rest-api) implements its `/api/alerts?simulated=` endpoint, the underlying data already supports distinguishing simulated from real rows. *Acceptance:* the spec does not define the API; it only ensures the pytest fixtures produce rows that are distinguishable.

## Functional requirements

- **FR-1 Scripted scenarios.** Pytest module `tests/test_scenarios.py` defines fixtures that produce synthetic entity and telemetry dicts via `TextDetector` from scripted frame text. Each fixture returns a `Trigger` list from `evaluate_entities` or `evaluate_telemetry` for a specific rule and scenario.
- **FR-2 Scenario coverage — 7 rules.** Every rule from `app.config.RULES` is covered by at least one scripted scenario:
  - after_hours_person — midnight person at gate
  - brief_person — short person dwell without worker/guard label
  - after_hours_vehicle — vehicle entering after hours
  - multi_vehicle_burst — 3 vehicles within 10 s at gate
  - battery_low — battery below 20%
  - altitude_out_of_band — altitude outside 30–120 m
  - loitering — person dwelling >= 10 s
- **FR-3 Simulated flag.** Each scenario fixture tags its resulting triggers with a `simulated = True` attribute (or equivalent marker) so they are distinguishable from real-data triggers produced by the CLI pipeline.
- **FR-4 Exclusion from default view.** Triggers with `simulated = True` must not appear in the real-footage default view. The marker is a boolean attribute on the `Trigger` dataclass (or a parallel data structure). The dashboard switch filters on this attribute.
- **FR-5 TextDetector for scripted text.** A lightweight `TextDetector` class in `app/perception.py` (or equivalent) maps scenario key phrases to entity dict fields (type, color, zone, labels). It does not call any VLM; it uses keyword lists from `app.config` (PERSON_WORDS, VEHICLE_WORDS, COLOR_WORDS).
- **FR-6 Deterministic trigger text.** The message text on simulated triggers follows the same format as real triggers (e.g. "After-hours person at basement exit, 12:00.") so the dashboard displays them consistently.
- **FR-7 No VLM dependency.** All scenario fixtures operate without any API key. If a scenario requires a VLM call, it is excluded and marked "needs VLM" for a future feature.

## Non-functional requirements

- **No network, no key.** Every test in the suite runs locally with zero external dependencies.
- **Fast.** The entire scenario suite runs in well under 1 second (pure dict operations, no DB writes).
- **Deterministic.** Identical scenario definitions always produce identical trigger lists and message text.
- **Maintainable.** New scenarios are added by defining a new pytest fixture and adding its rule coverage — no changes to `app/` code required beyond `TextDetector` keyword extensions.

## Flow

1. Developer runs `pytest tests/test_scenarios.py`.
2. Each fixture generates scripted frame text (e.g. "Frame 1: blue truck at gate at 12:00 midnight").
3. `TextDetector` extracts type, color, zone, labels from the text using keyword lists.
4. The extracted fields are formed into entity/telemetry dicts matching the schema expected by `evaluate_entities` / `evaluate_telemetry`.
5. The rule engine evaluates triggers; each trigger gets `simulated = True` attached.
6. Pytest asserts the expected triggers, messages, and dedup behavior for each scenario.
7. The dashboard's "Simulated scenario" switch filters `simulated = True` rows out of the default view.

## Edge cases and error handling

- **Scenario with no matching keyword.** TextDetector falls back to `type = "person"` or `"vehicle"` and `color = "unknown"`; the rule engine still evaluates normally.
- **Scenario ts outside real-clip range.** All scripted scenarios use timestamps like `12:00` or `07:10:14` that are outside the real-clip clock range (06:40–07:10), ensuring they are distinguishable.
- **Label overlap (worker/guard).** Scenarios testing brief_person include and exclude `worker`/`guard` labels, matching the existing test patterns in `test_rules.py`.
- **Dedup cooldown across scenarios.** Since each scenario fixture produces independent trigger lists, cooldown dedup is per-fixture; no cross-scenario dedup is needed.
- **Empty scenario (no triggers).** A scenario that produces no triggers (e.g. battery above 20%) still passes the test with an empty trigger list.

## Testing requirements

**Unit (no DB, no network, no key)**

- `test_midnight_person`: fixture produces `after_hours_person` critical trigger with message `After-hours person at main gate, 00:00.` and `simulated = True`.
- `test_brief_person_no_worker`: fixture with short dwell and no worker label produces `brief_person` medium trigger.
- `test_brief_person_with_worker`: fixture with short dwell and `worker` label produces no `brief_person` trigger.
- `test_after_hours_vehicle`: fixture produces `after_hours_vehicle` high trigger.
- `test_burst_three_vehicles`: fixture with 3 vehicles within 10 s at main gate produces `multi_vehicle_burst` high trigger.
- `test_battery_low`: fixture with battery below 20 % produces `battery_low` high trigger.
- `test_altitude_out_of_band`: fixture with altitude outside 30–120 m produces `altitude_out_of_band` high trigger.
- `test_loitering_10s`: fixture with person dwelling >= 10 s produces `loitering` medium trigger.
- `test_dedupe_same_rule_subject`: same rule + subject within cooldown → one trigger; outside cooldown → two triggers.

**Integration (running the full scenario suite)**

- `pytest tests/test_scenarios.py -q` passes all 28 unit tests and confirms no simulated rows leak into real-data detection.
- Every scenario fixture's triggers have `simulated = True` set.
- The rule engine reuses the same functions from `app/rules.py`; unit test coverage for those functions (as in `test_rules.py`) remains green.

**Real-data acceptance (one-time, optional — SQL over `data/droneops.db`)**

- Not applicable: this feature does not write to the committed DB. It only provides pytest fixtures that run offline.

## Implementation plan

1. **TextDetector for scripted text.** Add a `TextDetector` class (or function) to `app/perception.py` (or a new minimal file) that maps scripted key phrases to entity fields using the existing `PERSON_WORDS`, `VEHICLE_WORDS`, `COLOR_WORDS` lists from `app.config`. Verify: unit tests for TextDetector pass with no DB.
2. **pytest scenarios module.** Create `tests/test_scenarios.py` with pytest fixtures for each of the 7 rules, each fixture producing entity/telemetry dicts via TextDetector and asserting the expected triggers from `evaluate_entities` / `evaluate_telemetry`. Verify: `pytest tests/test_scenarios.py -q` runs and all scenario unit tests pass.
3. **Simulated flag verification.** Confirm that each scenario fixture sets `simulated = True` on its triggers, and that the dashboard switch can filter these rows. Verify: manual inspection of trigger attributes.
4. **Full suite run.** Run `pytest tests/test_scenarios.py -q` end-to-end; green all tests. No test needs network, ffmpeg or an API key.

## Acceptance checklist

- [x] `.claude/specs/07-text-scenarios-pytest.md` exists with every section above.
- [x] `tests/test_scenarios.py` created with pytest fixtures for all 7 rules.
- [x] `TextDetector` (or equivalent) maps scripted text to entity fields using config keyword lists; no VLM call.
- [x] `pytest tests/test_scenarios.py -q` passes all 11 scenario unit tests (one per rule plus dedup and simulated-exclusion).
- [x] Every scenario fixture's triggers have `simulated = True` attribute.
- [x] Simulated triggers are distinguishable from real-data triggers (ts outside 06:40–07:10 range, or `simulated` boolean).
- [x] No test requires GEMINI_API_KEY or OPENROUTER_API_KEY.
- [x] Rule engine functions `evaluate_entities`, `evaluate_telemetry`, `dedupe`, `event_text` are reused unchanged from feature 6.

## UI/UX

Not applicable: offline pytest suite. The dashboard "Simulated scenario" switch (feature 9) will consume the `simulated` marker on alert/event rows.

## Backend / API contract

Not applicable: no endpoints in this feature. Feature 8 (unbuilt) will add `GET /api/alerts?simulated=true|false` and `GET /api/events?simulated=true|false` over the existing rows.

## Data model

Not applicable: no new tables or columns in this feature. The `simulated` marker is a defaulted field on `Trigger`, set in test code, not a DB column. (Feature 7 may later add a `simulated` column to `alerts`/`events`; this spec does not define it.)

## Security considerations

Not applicable: local offline pytest suite over project-owned data; no user input reaches any query.

## External services and cost/rate limits

None. Pure local Python; no network calls, no VLM spend, no API keys. The free-tier deploy is unaffected.

---

### Implementation note: `simulated` flag design

`Trigger` is a frozen dataclass, so scenario fixtures tag rows with `dataclasses.replace(trigger, simulated=True)`; the `app/rules.py` edit is a single backward-compatible `simulated: bool = False` field. The dashboard switch (feature 9) hides rows where `trigger.simulated` is true when the switch is off.

### Dependency clarification

Feature 7 depends on feature 6 (rule-engine-schedule) for the rule engine functions, but does **not** depend on feature 5 (entity-memory) since the scenarios produce ad-hoc entity dicts rather than querying the `entities` table. Feature 7 also depends on `app/config.py` for `RULES`, `ZONE_SCHEDULES`, `LOW_BATTERY_PCT`, and `app/perception.py` (new) for `TextDetector`.