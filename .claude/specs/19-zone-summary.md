# 19 — zone-summary

**Feature:** 19 · **Name:** zone-summary · **Tier:** core · **Status:** spec written 2026-12-13 (not implemented)

## Overview

**Purpose.** Make the Overview answer "what happened, patrol area by patrol area": one template-composed site sentence followed by one card per zone in patrol order. Each card carries the zone's clock window, worst-severity badge, a 1–2 sentence narrative, severity counts, the entities seen, and **every** episode-level alert for that zone (time, rule, severity, recommended action), with each alert linking to `/video` at its moment. The same facts are served by `GET /api/summary/zones`. A Real/Simulated switch shows the scripted scenarios in a separate section.

**Problem.** Today `/` renders the single `/api/summary` sentence plus only the five latest alerts (`app/static/js/overview.js`); the other seven real alerts in the committed DB are invisible on the Overview. `zone_summaries` is listed in `architecture.md` but no table, writer or reader exists. `features.md` feature 19 asks for per-zone summaries, and feature 20 (`report-generation`) will consume the same table. Simulated scenario rows are only reachable on `/alerts`.

**Expected outcome.** The committed DB (12 alerts: `perimeter_street` 1 high; `basement_exit` 2 critical / 2 high / 2 medium; `main_gate` 1 critical / 4 high) renders three cards in patrol order with windows `07:10:00–07:10:24`, `06:40:00–06:40:17`, `06:50:00–06:50:11`. Every alert appears in exactly one card, and the card totals equal `/api/kpis.alert_count = 12`. The site sentence is `"12 alerts across 3 patrol areas between 06:40 and 07:10: 3 critical, 7 high, 2 medium and 0 low; 20 entities tracked."`. The page works with no API key and makes no runtime LLM call. An optional offline Gemini pass can replace a card's template sentence only after a strict number/name/sentence check; rejected text never reaches the page.

## Scope

**Included**

- `app/config.py`: a `ZONE_SUMMARY` block (Gemini model, requests-per-minute, timeout, sentence cap). No changes to zones, schedules, rules, thresholds, legs or simulated scenarios.
- `app/db.py`: `zone_summaries(zone TEXT PRIMARY KEY, text TEXT NOT NULL)` in `SCHEMA`; `init_db` creates it on an existing DB.
- `app/routers/overview.py`: pure fact/sentence builders, `zone_facts(conn)`, `summary_zones(conn)` and `GET /api/summary/zones`. `/api/summary`, `/api/kpis` and `/api/legs` keep their exact contracts.
- `scripts/build_zone_summaries.py` (new): offline template facts, optional Gemini polish, strict validator, cache writes, no-op without a key.
- `app/templates/pages/overview.html`: replace the Latest alerts panel with the patrol-area panel, the Real/Simulated switch and a separate simulated section.
- `app/static/js/overview.js`: site sentence, zone cards, all alerts with `/video` links, entity chips, simulated grouping, loading/empty/error states, `?source=` URL state.
- `app/static/js/core.js`: `API.summaryZones = "/api/summary/zones"`.
- `app/static/styles.css`: zone grid/card/chips/alert-list styles and a `sev-clear` badge; tokens only; responsive.
- `app/pages.py`: Overview description no longer mentions "five latest alerts".
- `data/droneops.db`: add the empty `zone_summaries` table via `init_db` and commit; optional accepted polished rows if a key is available during implementation.
- Tests: `tests/test_api.py`, `tests/test_dashboard.py`, new `tests/test_zone_summary.py`, optional committed-DB assertion in `tests/test_deploy.py`.

**Excluded**

- Changing `/api/summary`, `/api/kpis`, `/api/alerts`, `/api/legs`, the rule engine, alert generation, entity merging, events, telemetry, captions, Q&A/RAG or `/reports`.
- A new page, nav entry, auth, filtering UI, polling, storage, cookies, analytics, or any new JS/CSS library.
- Persisting simulated rows in SQLite or returning them from `/api/summary/zones`; the simulated view reuses `/api/scenarios`.
- Polishing the site sentence; only zone narratives can be polished offline.
- Report rendering (feature 20). This feature defines the table reports will read later.

**Constraints**

- Runtime is read-only. Every count, time and alert list is SQL-derived; `app/` makes no LLM call, network call, ffmpeg import or DB write.
- The endpoint and Overview must work with an empty `zone_summaries` table and no `GEMINI_API_KEY`.
- `app/` imports no `scripts`, `google` or `genai`; `tests/test_api.py::test_no_offline_imports` must stay green. The offline builder imports `google.genai` lazily, exactly as `scripts/build_qa_cache.py` does.
- No build step. Same-origin scripts only; Chart.js is not needed on this page.
- Design tokens from CLAUDE.md; 360–1440px+; no horizontal page scroll.
- Determinism: the same DB + config produce byte-identical sentences and JSON ordering.

**Dependencies on other features**

- **Feature 6 (rule-engine-schedule)** — implemented; supplies `alerts.zone`, `severity`, `ts`, `first_ts`, `last_ts`, `frame_count`, `duration_sec`, `action`.
- **Feature 15 (alert-episodes)** — implemented; one row per entity+rule episode, so a card lists episodes, not frames.
- **Feature 16 (multipage-dashboard)** — implemented; supplies the layout, page registry and the `core.js` / page-script split. Its note that `/` must not call the absent `/api/summary/zones` is superseded here.
- **Feature 18 (telemetry-charts-fix)** — unrelated and not required.
- **Feature 20 (report-generation)** — unbuilt; will read `zone_summaries`. This spec defines the table it needs.

## Assumptions and design decisions

- **`alerts.zone` is the partition key.** Every alert belongs to exactly one card. Configured zones are the unique zones in `LEGS` insertion order (perimeter_street, basement_exit, main_gate). Any alert zone not configured is appended as an `unassigned` card (sorted by zone) so the "every alert exactly once" invariant holds even for old/bad data.
- **Windows are patrol windows, not alert ranges.** `start = clock_start`, `end = clock_start + duration_sec`, seconds floored (`24.704` → `24`). Cards are in patrol order, not clock order, so the page reads 07:10, 06:40, 06:50.
- **Two pure sentence builders.** `_site_sentence(...)` and `_zone_sentence(...)` are pure functions of the fact dict. The offline builder uses the same facts and template; the exact strings are in FR-4.
- **The endpoint trusts `zone_summaries` because the writer validates first.** Only text that passes the number/name/sentence check is stored. `--force` clears existing rows before rebuilding, so a rejected new candidate cannot leave stale text. The runtime never re-validates or calls Gemini.
- **One chip per entity.** Entities are grouped by `json.loads(features)["zone"]`, ordered `first_seen, id` (matching `/api/entities`). A chip is `DSA.entityTitle(entity) · N visits`.
- **Card alerts are the feed's rows.** The endpoint imports `app.routers.alerts.alerts` and calls it per zone (as `app/qa.py` already does), so the shape and `ORDER BY ts, id` are identical to `/api/alerts`; no second serializer can drift. `id`, `leg`, `video_offset`, `evidence_url`, `action`, `duration_sec`, `frame_count` all survive.
- **Simulated data stays in-process.** `/api/scenarios` is reused; the Overview groups rows by zone in JS. The real endpoint never reads scenarios, so simulated rows cannot affect KPI/zone totals. Simulated cards have no video links and no entity chips.
- **Status.** Worst severity present (`critical > high > medium > low`), else `"clear"`. `counts` always has all four keys, zeros included.
- **Site count.** The site sentence counts configured patrol areas and all alerts (including an unassigned card's alerts), so the severity totals always equal the KPI total. In the unknown-zone edge case the site sentence still says "3 patrol areas" while a fourth, marked `unassigned`, card follows.
- **Switch labels stay `Real footage` / `Simulated scenario`**, matching `/alerts`; `?source=simulated` is the only URL state on `/`.

## User stories

- **US-1 (reviewer, site overview).** As a reviewer I open `/` and read one sentence that tells me how many alerts occurred, when, and how severe. *Acceptance:* the sentence is exactly the committed-DB string in FR-4 and stays one sentence.
- **US-2 (reviewer, patrol areas).** As a reviewer I see one card per zone in patrol order with the clock window, worst-severity badge, narrative, severity counts, entity chips and every alert for that zone. *Acceptance:* three cards in the order `perimeter_street`, `basement_exit`, `main_gate`; the card counts sum to 12; every alert appears once; each linked alert opens `/video?leg=…&t=…` at the right moment.
- **US-3 (reviewer, empty zone).** As a reviewer I see when a zone had no alerts but normal activity. *Acceptance:* a no-alert card says `No alerts.` and names the entities/window seen from SQL; no blank panel.
- **US-4 (reviewer, simulated).** As a reviewer I can switch to scripted scenarios without polluting the real view. *Acceptance:* the real cards disappear, a separately headed simulated section appears, simulated rows have no footage links, and switching back restores the cached real cards; `?source=simulated` is shareable.
- **US-5 (developer, facts).** As the developer I can prove facts come from SQL and the invariants hold. *Acceptance:* `pytest` asserts per-zone alert counts sum to `/api/kpis.alert_count`, every alert id appears exactly once, windows/order are exact, and `/api/summary/zones` returns no simulated row.
- **US-6 (developer, offline polish).** As the developer I can improve a card's wording offline without risking invented facts. *Acceptance:* the builder rejects an invented number/name or a third sentence and leaves the template; accepted text is cached; a cached zone skips Gemini; with no key nothing is written.
- **US-7 (developer, no key).** As the operator of the deployed app I need no key. *Acceptance:* the endpoint and Overview render the template strings with `GEMINI_API_KEY` unset; `app/` imports no model SDK.

## Functional requirements

- **FR-1 Schema and config.** `app/db.py` adds to `SCHEMA`: `CREATE TABLE IF NOT EXISTS zone_summaries (zone TEXT PRIMARY KEY, text TEXT NOT NULL);`. `init_db` creates it on existing DBs; no other table, index, column or row changes. `app/config.py` adds:
  ```python
  ZONE_SUMMARY = {
      "gemini_model": VLM["models"]["gemini"],
      "requests_per_minute": VLM["requests_per_minute"],
      "timeout_sec": 60,
      "max_sentences": 2,
  }
  ```
  The committed `data/droneops.db` is migrated offline and committed with the empty table (or accepted rows when a key is available).

- **FR-2 Endpoint contract.** `GET /api/summary/zones` returns `200` JSON `{ "summary": <string>, "zones": [<card>, ...] }`; no request parameters, auth or writes. A missing DB keeps the existing `503 {"detail": "database not initialized"}` behavior from `get_conn`. Card keys are exactly `zone, label, order, unassigned, window, status, counts, alert_count, entities, alerts, summary`. Entity keys are exactly `id, type, color, visits, first_seen, last_seen, thumb_url`. Alert objects have exactly the `/api/alerts` row keys (`ALERT_KEYS` in `tests/test_api.py`). `window` is `{"start": "HH:MM:SS", "end": "HH:MM:SS"}` or `null`; `counts` is `{"critical", "high", "medium", "low"}`; `status` is one of those four or `"clear"`. Cards are ordered by `LEGS` order, then unassigned zones sorted by `zone`; `order` is 1-based.

- **FR-3 Fact building.** `zone_facts(conn)` returns the payload with template sentences and no `zone_summaries` lookup. `summary_zones(conn)` calls `zone_facts` and then replaces each card's `summary` with `zone_summaries.text` when a row exists for that zone. Windows are `min(clock_start)` / `max(clock_start + duration_sec)` across legs mapped to the zone, floored to whole seconds. Alert lists are `list_alerts(zone=zone, conn=conn)` (imported from `app.routers.alerts`), so all episode rows and feed ordering are preserved. The site entity count is `SELECT COUNT(*) FROM entities`; the site first/last times are the earliest/latest configured window in `HH:MM`.

- **FR-4 Exact sentence templates.** Use the existing `_plural` helper. `first`/`last` for alerts are `ts[11:16]`; window bounds are `HH:MM:SS`.
  ```python
  def _times(first_hm, last_hm):
      return f"at {first_hm}" if first_hm == last_hm else f"from {first_hm} to {last_hm}"

  # Site: one sentence. total includes unassigned alerts; zones is the configured count.
  if total == 0:
      f"No alerts across {zones} patrol {_plural(zones, 'area')} between {first} and {last}; "
      f"{entities} {_plural(entities, 'entity', 'entities')} tracked."
  else:
      f"{total} {_plural(total, 'alert')} across {zones} patrol {_plural(zones, 'area')} "
      f"between {first} and {last}: {c} critical, {h} high, {m} medium and {l} low; "
      f"{entities} {_plural(entities, 'entity', 'entities')} tracked."

  # Zone with alerts.
  f"{n} {_plural(n, 'alert')} ({c} critical, {h} high, {m} medium, {l} low) "
  f"{_times(first_hm, last_hm)}; " + (
      "outside the configured patrol areas." if unassigned else
      f"{p} {_plural(p, 'person', 'people')} and {v} {_plural(v, 'vehicle')} tracked."
  )

  # Zone with no alerts.
  f"No alerts. {p} {_plural(p, 'person', 'people')} and {v} {_plural(v, 'vehicle')} "
  f"were tracked between {start_full} and {end_full}."
  # ...or, when there are no entities:
  f"No alerts. No objects were tracked between {start_full} and {end_full}."
  ```
  Committed-DB examples:
  - Site: `12 alerts across 3 patrol areas between 06:40 and 07:10: 3 critical, 7 high, 2 medium and 0 low; 20 entities tracked.`
  - `perimeter_street`: `1 alert (0 critical, 1 high, 0 medium, 0 low) at 07:10; 0 people and 12 vehicles tracked.`
  - `basement_exit`: `6 alerts (2 critical, 2 high, 2 medium, 0 low) at 06:40; 2 people and 2 vehicles tracked.`
  - `main_gate`: `5 alerts (1 critical, 4 high, 0 medium, 0 low) at 06:50; 1 person and 3 vehicles tracked.`
  - Empty-zone fixture: `No alerts. No objects were tracked between 06:50:00 and 06:50:11.`

- **FR-5 All alerts, with links.** A card's `alerts` contains every row for that zone, in `/api/alerts` order (`ts, id`), not a top-N. `leg` and `video_offset` come from the existing `LEFT JOIN frames`; the front end builds `/video?leg=<leg>&t=<video_offset>` with `DSA.videoLink`. If an alert has no frame (`leg`/`video_offset` null), it is still listed and rendered as a non-link row; it is never dropped.

- **FR-6 Entities seen.** Entities are grouped by `json.loads(features)["zone"]`, ordered `first_seen, id`. Each card returns `id, type, color, visits, first_seen, last_seen, thumb_url` (`thumb_url` via `app.deps.thumb_url`). A zone with no entities returns `[]`.

- **FR-7 Status and counts.** `counts` counts the card's alerts by severity with all four keys. `alert_count = sum(counts.values())`. `status` is the first present severity in `("critical", "high", "medium", "low")`, else `"clear"`.

- **FR-8 Unassigned invariant.** After the configured cards, query `SELECT DISTINCT zone FROM alerts`, append every zone not configured (sorted by zone) with `unassigned: true`, `window: null`, `label` = zone title-cased, entities `[]`, and the zone-with-alerts template ending `outside the configured patrol areas.`. Its alerts use the same serializer. The total of all cards' `alert_count` equals `/api/kpis.alert_count`; the site sentence's severity totals include these alerts, while its "patrol areas" count is the configured count.

- **FR-9 Overview markup.** Keep `#summary-panel` (`#summary-text`, `#summary-status`) and `#kpi-grid`. Remove `#latest-alerts`, `#latest-alert-count`, `#latest-alert-list`. Add one panel with:
  `#patrol-panel`, `#patrol-title`, `#zone-count`, `#zone-mode` (buttons `#zone-mode-real`, `#zone-mode-simulated`), `#zone-mode-note` (hidden), `#zone-grid` (skeletons initially), `#zone-status`, and a separate `#simulated-section` (hidden) containing `#simulated-title` and `#simulated-zone-grid`. No new script or vendor file; the page still loads `core.js` then `overview.js`.

- **FR-10 Overview behaviour.** On load, fetch `/api/kpis` (unchanged KPI grid) and `/api/summary/zones`. Put `data.summary` into `#summary-text` with `textContent`. Render one `article.zone-card` per card containing: zone label; `span.zone-window.mono` `start – end` (omit when null); `span.badge.sev-<status>` with `DSA.severityLabel(status)` (`Clear` for clear); `p.zone-summary` = card summary; a severity-count row with `sev-dot` spans; entity chips (`span.object-chip`, `DSA.entityTitle(entity)` plus `DSA.plural(visits, "visit")`); and a `ul.zone-alerts` with every alert. An alert row is an `<a class="alert-row is-compact sev-<severity>">` when `DSA.videoLink(leg, video_offset)` is non-null, else an `<article>`; it shows `DSA.clock(ts)`, `DSA.ruleLabel(rule)`, a severity badge, `message` and `Action: <action>`, with an accessible name including the rule, zone and time. `#zone-count` reads `"<total> alerts · <n> patrol areas"` (or `"1 alert…"`). No card is blank; a no-alert card shows its template summary (`No alerts. …`) and no alert list. Errors use `DSA.showError` with Retry; an empty payload uses `DSA.showEmpty`. All API strings are escaped with `DSA.esc` or assigned with `textContent`; no unescaped `innerHTML`.

- **FR-11 Simulated section and URL state.** Read `?source=` on load (`simulated` selects the simulated view, anything else real). The switch buttons mirror `/alerts`: `aria-pressed`, `DSA.updateParams({source})`, `DSA.focusPressed`, `#zone-mode-note` visible only in simulated mode, `#zone-grid` hidden in simulated mode and `#simulated-section` hidden in real mode. On first switch, fetch `/api/scenarios` and cache it in page state. Group rows by `zone`; order zones by the real payload's order with any unknown zones appended; render cards with the same severity counts/status, a summary `"<n> simulated alerts (<c> critical, <h> high, <m> medium, <l> low)."`, a `SIM` marker and rows showing time, rule, severity, message and action. Simulated rows are never links, never include entity chips, and never enter the real grid. An empty simulated payload shows `No simulated scenarios available.`; an error shows Retry.

- **FR-12 Offline builder.** `scripts/build_zone_summaries.py` exposes `build_phraser(api_key)`, `validate(text, card)`, `build_summaries(conn, phraser=None, force=False, sleep=time.sleep, pacing_sec=None)` and `main(argv=None, phraser=None, sleep=time.sleep)`. Usage: `python -m scripts.build_zone_summaries [--data-dir DIR] [--force] [--no-polish]`. It opens the DB with `init_db` (creating `zone_summaries`), builds facts with `zone_facts`, and for each configured zone:
  - skips without a call when a cached row exists and `--force` is not set;
  - with `--force`, deletes that zone's existing row before calling (rejected candidates therefore fall back to the template);
  - calls the phraser for a missing zone, pacing with `60 / ZONE_SUMMARY["requests_per_minute"]` between actual calls;
  - validates the response (FR-13); writes accepted text with `INSERT … ON CONFLICT(zone) DO UPDATE`;
  - keeps the template on any API/parse/validation failure, prints the reason to stderr, and continues;
  - with no key or `--no-polish`, makes no calls and writes/deletes nothing;
  - checkpoints WAL and prints `zone_summaries: N polished, M kept, K rejected, J cached`.
  `GeminiPhraser` mirrors `scripts/build_qa_cache.py::GeminiPhraser` (lazy `google.genai` import, `ZONE_SUMMARY` model/timeout, temperature 0) and uses a system prompt: "Rewrite this patrol-area summary in one or two sentences. Preserve every number, time, zone name, rule, colour and severity exactly. Do not add or infer facts. Return only the summary." The user content contains the card label, the template summary and the card facts as JSON.

- **FR-13 Validator.** `validate(text, card)` returns `(accepted: bool, reason: str)`. It strips surrounding whitespace/quotes/code fences, rejects empty text, newlines, more than `ZONE_SUMMARY["max_sentences"]` sentences (split on `.`/`!`/`?` followed by space or end), and text over 400 characters. It then tokenizes times (`\d{1,2}:\d{2}(?::\d{2})?`) and numbers (`\d+(?:\.\d+)?`). Every time/number token must appear in the allowed set built from the card facts: alert total and severity counts; entity total, type counts and visits; every alert `frame_count`/`duration_sec`; every alert `first_ts`/`last_ts` `HH:MM`; the window `HH:MM:SS` and `HH:MM`; ids and other numeric fields present in the fact payload. Any other digit token is rejected as invented. Name checks: reject any configured zone label other than this card's; reject any configured rule display phrase (`rule.replace("_", " ")`) that is not used by this card's alerts; reject any `COLOR_WORDS` colour not present in the card's entities. Generic words (alert, person, people, vehicle, vehicles, zone name, times, severity words) are allowed. A rejected candidate is never written.

- **FR-14 Wiring.** `app/static/js/core.js` adds `summaryZones: "/api/summary/zones"` to the frozen `API` map. `app/pages.py` changes the Overview description to `"Patrol-area summary with per-zone alert cards and links to the footage."` (and matching title copy if desired). No `main.py` route change is needed because the overview router is already mounted at `/api`.

- **FR-15 Tests.** `pytest` must cover the exact site/zone strings, card order/windows/status/counts/entities, all-alert coverage and KPI totals, video-link fields, no-alert wording, cached polished text, the unassigned card, the simulated separation, the validator and the builder's no-key/cache/force/pacing paths, plus the updated dashboard panel/endpoint/style contracts. Concrete cases are in *Testing requirements*.

- **FR-16 No regressions.** `/api/summary`, `/api/kpis`, `/api/legs`, `/api/alerts`, `/api/events`, search, entities, telemetry, QA, media Range and the static-export shape are unchanged. The committed alert/event/entity/frame counts stay 12/29/20/106. `app/` stays keyless, read-only, and free of offline imports.

## Non-functional requirements

- **Performance.** One page request triggers one `/api/summary/zones` call plus one `/api/kpis` call. The endpoint runs a handful of queries over 12 alerts and 20 entities (alerts per zone, entities, distinct alert zones, cached texts, counts); no N+1 over frames and no polling.
- **Reliability.** A missing `zone_summaries` row falls back to the template. A failing/unvalidated polish is never stored. If `/api/summary/zones` fails, the hero shows `Summary unavailable.` with Retry and the KPI grid still renders; no panel is blank. A failing simulated fetch does not disturb the real grid.
- **Accessibility.** Switch buttons are native `<button>`s with `aria-pressed`; cards use headings; alert rows are links or articles with accessible names; severity is conveyed by text plus colour; focus-visible and reduced-motion come from the existing token layer; no keyboard trap.
- **Security.** All API-derived strings (zone labels, summaries, messages, actions, entity labels) are escaped/property-assigned; no `eval`/`new Function`; no storage, cookies or analytics; no new outbound request; the offline LM path is not reachable from `app/`.
- **Maintainability.** Sentences are pure functions; alert rows reuse the feed's serializer; zones/legs come from `app/config.py`; the template is the single fallback; no duplicated clock/escape helpers (use `DSA`).
- **Deployability.** No new runtime package (`google-genai` remains dev-only), no Render setting, no build step; the committed DB carries the new table.

## Flow

1. **Offline, once:** after `run_rules`, run `python -m scripts.build_zone_summaries` (no key) → `init_db` creates `zone_summaries`; no rows are written; commit `data/droneops.db`. With a key, the same command validates and caches polished zone texts (at most 3 calls, cached zones skipped).
2. **Request:** `GET /api/summary/zones` → `summary_zones(conn)` → `zone_facts(conn)` builds windows/counts/entities/alerts/templates, then cached `zone_summaries.text` replaces matching card summaries.
3. **Page:** `/` renders the hero, KPI grid, patrol panel and hidden simulated section; `overview.js` fetches `/api/kpis` and `/api/summary/zones`, fills the sentence and cards, and wires the switch.
4. **Alert click:** `/video?leg=A&t=14.0` opens the patrol player at that moment.
5. **Switch:** `?source=simulated` → fetch/group `/api/scenarios` → separate simulated section; switching back re-renders the cached real payload.
6. No network beyond same-origin API and Google Fonts; no runtime LLM, ffmpeg or SQLite write.

## Edge cases and error handling

- **Zone with no alerts.** Card keeps its window/status `clear`/counts zeros/entities; summary uses the `No alerts.` template; no empty alert list is rendered.
- **Zone with no entities.** Summary says `No objects were tracked between …`; no chip row.
- **Alert with no frame.** Listed but not linked (`leg`/`video_offset` null). It still counts toward the zone and the KPI total.
- **Alert zone outside `LEGS`.** Appended `unassigned` card, still counted; site severity totals include it; site patrol-area count stays the configured count.
- **Two legs mapped to one zone.** One card; window is the min start / max end across those legs; alerts come from `alerts.zone`, so both legs appear.
- **No alerts anywhere.** Every configured card shows the empty template; site sentence starts `No alerts across …`; cards still render.
- **Cached polish is stale/absent.** Absent → template. Stale text is prevented by rebuilding the cache after `run_rules`; `--force` clears rejected candidates.
- **Gemini rate limit/timeout/empty response.** The builder prints the reason, keeps the template, continues, and exits successfully; no row is written.
- **No key / `--no-polish`.** No calls, no writes, exit 0; the page is unchanged.
- **`zone_summaries` missing from an old DB.** The implementation migrates and commits; tests call `init_db`; the runtime does not create schema.
- **API failure or empty payload.** Hero error+Retry; patrol panel error+Retry or `No alerts recorded.`; KPI grid still renders.
- **360px viewport.** One column; long entity/alert text wraps; no horizontal scroll.
- **Simulated switch before/after data arrives.** Simulated fetch is lazy; the note and section appear only after the rows arrive; the real grid is never mixed with simulated rows.

## Testing requirements

**`tests/test_api.py` (updated)**

- Add `ZONE_KEYS = {"zone","label","order","unassigned","window","status","counts","alert_count","entities","alerts","summary"}` and `ZONE_ENTITY_KEYS = {"id","type","color","visits","first_seen","last_seen","thumb_url"}`.
- `test_summary_zones`: over the existing 2-alert fixture, assert the exact site string `2 alerts across 3 patrol areas between 06:40 and 07:10: 1 critical, 1 high, 0 medium and 0 low; 3 entities tracked.`; zone order `["perimeter_street","basement_exit","main_gate"]`; windows `{"07:10:00","07:10:24"}`, `{"06:40:00","06:40:17"}`, `{"06:50:00","06:50:11"}`; statuses `high`, `critical`, `clear`; counts; alert ids `[1]`, `[2]`, `[]`; exact zone summaries as in FR-4; A entities `[1,2]`, B `[3]`, C `[]`; each alert appears exactly once and equals the matching `/api/alerts?zone=…` row; `sum(card["alert_count"]) == /api/kpis["alert_count"]`.
- `test_summary_zones_cached_text`: insert `zone_summaries("perimeter_street", "One high alert on the perimeter street at 07:10; one person and one vehicle tracked.")`; the A card uses it verbatim, B/C keep templates; structured facts are unchanged.
- `test_summary_zones_unassigned`: insert alert id 3 with `zone="roof"`, `severity="medium"`, frame C0 and a unique dedup key; the response has four cards, the last `{zone:"roof", label:"Roof", unassigned:true, window:null, status:"medium"}`, its alert listed; every alert id appears exactly once; total counts still equal `/api/kpis.alert_count` (3).
- `test_summary_zones_missing_db`: the endpoint returns the existing 503 JSON when the DB is absent (same pattern as `test_missing_db`).

**`tests/test_zone_summary.py` (new)**

- `test_site_sentence` / `test_zone_sentence`: pure-function cases for 0/1/many alerts, same/different minutes, people/vehicles singular/plural, no entities, and the unassigned suffix; exact strings above.
- `test_window_and_order`: `zone_facts` over a seeded DB (or the fixture) yields patrol order and floored windows; a second leg mapped to the same zone widens the window.
- `test_committed_zone_counts_match_kpis`: open the committed `data/droneops.db` through `TestClient(app)` with no dependency override; assert `/api/summary/zones` has 12 alerts across the three cards, severity totals `3/7/2/0`, every alert id 1–12 exactly once, and `sum(card["alert_count"]) == /api/kpis["alert_count"]`.
- `test_init_db_creates_zone_summaries`: fresh DB + `init_db` has the table; running `init_db` twice is idempotent.
- `test_validate_accepts_template_like_text`: the FR-4 strings and a paraphrased two-sentence version pass.
- `test_validate_rejects_invented_number`: `"7 alerts …"` for a 1-alert card fails with a number reason.
- `test_validate_rejects_other_zone_or_rule_or_colour`: a basement card mentioning `main gate`, `loitering` (not in its alerts) or `red` (not in its entities) fails.
- `test_validate_rejects_three_sentences_or_empty`.
- `test_build_summaries_valid_and_rejected`: a `FakePhraser` returning valid text writes one row and stats `polished`; one returning an invented number writes nothing (`rejected`) and the endpoint still returns the template.
- `test_build_summaries_cached_skips_and_force_rebuilds`: an existing row with a phraser that raises is skipped (`cached`); `force=True` calls and replaces; a rejected forced candidate deletes the old row (template fallback).
- `test_build_summaries_no_key`: `phraser=None` writes and deletes nothing, stats `kept` for each configured zone.
- `test_build_summaries_pacing`: two calls sleep `60 / ZONE_SUMMARY["requests_per_minute"]` once, not before the first.
- `test_build_phraser_none`: `build_phraser(None)` and `build_phraser("")` are `None`.

**`tests/test_dashboard.py` (updated)**

- `PANEL_IDS["/"] = ("summary-text", "kpi-grid", "zone-grid", "zone-mode", "simulated-zone-grid")`; assert `latest-alert-list`/`latest-alerts` are absent.
- `API_PATHS` gains `/api/summary/zones`; `test_dashboard_references_every_used_endpoint` then requires it in the page JS.
- Overview is still exactly `core.js` + `overview.js`; no CDN; no vendor.
- `test_deep_link_contract`: `overview.js` reads `params.get("source")` and uses `updateParams`.
- Source assertions: `overview.js` contains `DSA.videoLink`, `DSA.entityTitle`, `DSA.severityLabel`, `No alerts`, `aria-busy`, `Simulated`, and separate real/simulated render paths; it does not redefine shared helpers.
- CSS assertions: `.zone-grid`, `.zone-card`, `.zone-alert`, `.badge.sev-clear` (or `.sev-clear`) and `.zone-summary` exist; existing token/focus/a11y assertions stay green.
- State copy: keep every current `STATE_COPY` phrase; new copy includes `Loading`, `No alerts`, `Retry`, `No simulated scenarios`.

**`tests/test_deploy.py` (optional, additive)**

- Assert the committed DB exposes `zone_summaries` and `PRAGMA integrity_check` still returns `ok`; `EXPECTED_COUNTS` is unchanged.

**Manual acceptance**

- `pytest -q` green; `curl /api/summary/zones | jq` shows the exact site string, three cards in order, 12 alerts once each, and `sum(alert_count) == /api/kpis.alert_count`.
- Browser at 1440px and 360px: three cards, all alerts, each link opens the right `/video` moment; no console errors; the simulated switch shows only the separate section; switching back restores the real cards.
- Run the builder with no key (no changes) and with a key if available (accepted rows only); inspect a deliberately bad response to confirm rejection.
- Deploy from `main`: the page renders with no key and no network beyond same-origin assets.

## Implementation plan

1. **Schema + pure facts.** Add `zone_summaries` to `SCHEMA` and `ZONE_SUMMARY` to config; add `zone_facts`, `_site_sentence`, `_zone_sentence`, window/entity/count helpers and the `summary_zones` wrapper to `app/routers/overview.py`. Verify: pure sentence/window tests.
2. **Endpoint + API tests.** Wire `@router.get("/summary/zones")`; add the fixture tests for order, windows, counts, entities, alerts, cached text and unassigned cards. Verify: `pytest tests/test_api.py -q`.
3. **Offline builder + validator.** Add `scripts/build_zone_summaries.py` with lazy Gemini, cache skip/force, pacing, stats and strict validation; add `tests/test_zone_summary.py`. Verify: new tests plus `test_no_offline_imports`.
4. **Migrate and commit data.** Run `python -m scripts.build_zone_summaries` (no key) → table created, no rows; checkpoint; run the committed-DB tests. Verify: `pytest tests/test_deploy.py tests/test_zone_summary.py -q`; `data/droneops.db` committed.
5. **Overview UI.** Replace the fragment's Latest alerts panel with the patrol panel/simulated section; rewrite `overview.js`; add the `core.js` API key and CSS; update `pages.py` description and `tests/test_dashboard.py`. Verify: `pytest -q`; browser checks at 1440/360, keyboard, no console errors, simulated switch.
6. **Polish + acceptance + deploy.** If a key is available, run the builder and confirm only accepted rows are stored; otherwise confirm template-only. Run the full `pytest -q`; merge and redeploy; verify the deployed `/` and `/api/summary/zones` with no key and HTTP Range video seeking still returning 206.

## Acceptance checklist

- [ ] `GET /api/summary/zones` returns `{summary, zones}` with three cards in patrol order: `perimeter_street`, `basement_exit`, `main_gate`.
- [ ] Windows are `07:10:00–07:10:24`, `06:40:00–06:40:17`, `06:50:00–06:50:11`; statuses are `high`, `critical`, `clear`.
- [ ] Every alert in `/api/alerts` appears in exactly one card; per-zone `alert_count` values sum to `/api/kpis.alert_count` (12 in the committed DB; asserted in pytest).
- [ ] Each card lists all its episode-level alerts with time, rule, severity and recommended action; each linked alert opens `/video` at its `leg`/`video_offset`.
- [ ] `perimeter_street` shows 12 vehicle chips, `basement_exit` 2 people + 2 vehicles, `main_gate` 1 person + 3 vehicles; each chip includes visits.
- [ ] A zone with no alerts says `No alerts.` and states what normal activity was seen (or that none was) from SQL.
- [ ] The site sentence is exactly the FR-4 committed-DB string and is one sentence.
- [ ] The Overview keeps the KPI grid, removes the Latest alerts panel, and renders the site sentence plus the cards with loading/empty/error states.
- [ ] The Simulated switch shows a separately headed section with only `/api/scenarios` rows, no video links and no mixed real cards; `?source=simulated` is shareable and switching back restores real cards.
- [ ] `zone_summaries` exists in the committed DB; an accepted cached text is served verbatim; a rejected candidate leaves the template; a cached zone makes no Gemini call.
- [ ] With no `GEMINI_API_KEY`, the endpoint and page work with templates; `app/` imports no model SDK and makes no runtime LLM call.
- [ ] `pytest -q` is green, including the updated API/dashboard tests and the new zone-summary tests; no existing API/media contract regressed.
- [ ] The deployed URL serves the page and endpoint with no key; video Range seeking still returns 206.

## UI/UX

**Overview layout.** The existing hero keeps the `AI summary` eyebrow and the four KPI cards; `#summary-text` becomes the single site sentence. Below it, one full-width patrol panel: panel head (`Patrol areas` eyebrow, `Alerts by patrol area` heading, `#zone-count` pill `12 alerts · 3 patrol areas`), a Real/Simulated chip switch, and a responsive grid of three cards (one column below ~720px). Each card is a bordered `--panel-2` surface with: a header row (sentence-case zone name, mono window `07:10:00 – 07:10:24`, right-aligned severity badge); the 1–2 sentence narrative; a four-item severity count row with dots; a wrapped chip row of entities (`White vehicle · 1 visit`); and the alert list. Alert rows reuse the compact feed row: severity left border, badge + rule + mono time, the message, and `Action:` text. No latest-alerts panel remains.

**States.** Loading: three skeleton cards and `Loading patrol areas…`; empty zone: the `No alerts.` template and no list; page error: `Patrol areas unavailable.` + Retry in the grid, `Summary unavailable.` in the hero, KPI grid still renders; simulated empty: `No simulated scenarios available.`; simulated error: Retry in the simulated section. No bordered box is ever blank.

**Responsive.** 360–1440px+, 16px page gutter at phone width, cards and chips wrap, alert text uses `overflow-wrap: anywhere`, no horizontal page scroll; the window/status header stacks on narrow cards.

**Tone.** Dark mission control, existing tokens only: bg `#0B1220`, panel `#121A2B`, panel-2 `#0E1626`, border `#24304A`, text `#E6EDF7`, muted `#8CA0BF`, accent `#38BDF8`; severity colours as defined; mono for windows, times and counts. `Clear` uses the low colour (`#34D399`) and a `sev-clear` badge class. No new fonts or colours.

## Backend / API contract

| Method | Route | Request | Response |
|---|---|---|---|
| GET | `/api/summary/zones` | none | `200` JSON object; `503` if the DB is missing |

```json
{
  "summary": "12 alerts across 3 patrol areas between 06:40 and 07:10: 3 critical, 7 high, 2 medium and 0 low; 20 entities tracked.",
  "zones": [
    {
      "zone": "perimeter_street",
      "label": "Perimeter street",
      "order": 1,
      "unassigned": false,
      "window": {"start": "07:10:00", "end": "07:10:24"},
      "status": "high",
      "counts": {"critical": 0, "high": 1, "medium": 0, "low": 0},
      "alert_count": 1,
      "entities": [
        {
          "id": 1, "type": "vehicle", "color": "white", "visits": 1,
          "first_seen": "2026-06-12T07:10:00.000Z",
          "last_seen": "2026-06-12T07:10:24.000Z",
          "thumb_url": "/media/thumbs/A/A_0012.jpg"
        }
      ],
      "alerts": [
        {
          "id": 12, "rule": "battery_low", "severity": "high",
          "zone": "perimeter_street", "ts": "2026-06-12T07:10:14.000Z",
          "first_ts": "2026-06-12T07:10:14.000Z",
          "last_ts": "2026-06-12T07:10:24.000Z",
          "duration_sec": 10.0, "frame_count": 21,
          "leg": "A", "video_offset": 14.0, "entity_id": null,
          "frame_id": 29, "evidence_frame_id": 29,
          "message": "Drone battery at 18% on perimeter street, 07:10.",
          "action": "Recall the drone to base for immediate battery swap; assign backup unit to patrol perimeter street until replacement returns.",
          "evidence_thumb": "thumbnails/A/A_0028.jpg",
          "evidence_url": "/media/thumbs/A/A_0028.jpg",
          "entities": []
        }
      ],
      "summary": "1 alert (0 critical, 1 high, 0 medium, 0 low) at 07:10; 0 people and 12 vehicles tracked."
    }
  ]
}
```

No auth, query parameters, writes or new response codes. `/api/summary`, `/api/kpis`, `/api/legs`, `/api/alerts`, `/api/events`, `/api/frames/search`, `/api/entities`, `/api/telemetry`, `/api/scenarios`, `/api/experiments` and `/api/qa` are unchanged.

## Data model

```sql
CREATE TABLE IF NOT EXISTS zone_summaries (
    zone TEXT PRIMARY KEY,
    text TEXT NOT NULL
);
```

- **Rows.** Zero rows is the normal no-key state; the endpoint then serves templates. Rows contain only validated offline polish, one per configured zone. No runtime writer.
- **Migration.** `init_db` executes `SCHEMA`, so existing DBs gain the table. The committed `data/droneops.db` is migrated offline and committed; `alerts` (12), `events` (29), `entities` (20), `frames` (106) and every other count are unchanged.
- **Indexes.** None needed; the primary key is the only lookup.
- **Writer.** `scripts/build_zone_summaries.py` (offline, optional key).

## Security considerations

- **XSS.** Every API string (zone label, template/polished summary, alert message/action/rule, entity type/color) is passed through `DSA.esc` or `textContent`; no unescaped interpolation into `innerHTML`; links are built from `DSA.videoLink` with a resolved leg and numeric offset.
- **No runtime model.** `app/` imports no `google`/`genai`/network module; the offline builder is the only caller, and it is never imported by `app/`. The deployed service is keyless.
- **Read-only.** No writes, uploads, storage, cookies, analytics, credentials or new outbound calls at runtime. The only SQL is SELECT; the only new table is read.
- **Input handling.** No request parameters; all values come from the committed DB. The URL state is limited to `?source=simulated` and is read with `URLSearchParams`, never used in a query.
- **Third-party code.** None added; no CDN.

## External services and cost/rate limits

- **Runtime: none.** The page and endpoint make no external request beyond the existing Google Fonts stylesheet, which degrades to system fonts.
- **Offline, optional Gemini.** At most one request per configured zone (3), paced at `60 / requests_per_minute` (10 rpm by default), with existing rows skipped and no retries beyond the existing pattern. No key, quota error or invalid output leaves the template in place; the committed app still works. `google-genai` remains in `requirements-dev.txt`, never in `requirements.txt`.
