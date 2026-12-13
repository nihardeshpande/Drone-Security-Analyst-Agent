# 20 — report-generation

**Feature:** 20 · **Name:** report-generation · **Tier:** core · **Status:** implemented 2026-12-13 (pytest green; A4 PDF verified)

## Overview

**Purpose.** Turn the committed patrol data into printable, deterministic reports. Three types share one builder: a **site patrol report** (all patrol areas), a **zone report** (one patrol area), and an **incident report** (selected alert ids). `build_report(conn, params)` returns one structured `ReportDoc` that the JSON API, the Markdown download, the printable HTML view and (in feature 21) the assistant all consume. `GET /api/reports` serves the JSON; `GET /api/reports/markdown` serves the same document as Markdown; `GET /reports/view` renders a light-paper A4 document with print CSS and page breaks so the browser's Save as PDF works without a PDF library. `/reports` becomes a working builder with scope filters, alert checkboxes, a live preview and a Print button.

**Problem.** Today `/reports` is a static placeholder (`reports-placeholder`); there is no `/api/reports`, no report builder and no printable surface. The alert feed, event log and zone summaries are only readable one panel at a time and cannot be handed to a client as a shift/incident record. Feature 19 now supplies per-zone facts and template summaries; feature 15 supplies episode-level alerts. The data needed for a report already exists in SQLite, so the missing piece is one deterministic composition layer and its three outputs.

**Expected outcome.** With the committed DB, a default site report contains: 12 alerts (3 critical / 7 high / 2 medium / 0 low), 29 timeline events, 20 entities and telemetry for legs A/B/C, with `data_as_of = 2026-06-12T07:10:24.000Z`. A `basement_exit` report contains 6 alerts, 5 events, 4 entities and telemetry for leg B. An incident report for alerts `1,3,7` contains 3 alerts, 11 events, 3 referenced entities and telemetry for B/C. Identical params against the same DB produce byte-identical JSON, Markdown and HTML. An unknown/empty scope returns a clear empty report, never an error. No key, model, network or new dependency is used.

## Scope

**Included**

- `app/config.py`: a `REPORTS` block with the site name, data notes and method limits. No changes to zones, schedules, rules, thresholds, legs or telemetry scenarios.
- `app/reports.py` (new): param normalization, row selection, `build_report(conn, params)`, `render_markdown(doc)` and `render_html(doc)`; pure template strings; no FastAPI imports.
- `app/routers/reports.py` (new): `GET /api/reports`, `GET /api/reports/markdown`, `GET /reports/view`; shared param validation; 503 from the existing `get_conn`.
- `app/main.py`: mount the reports router at `/api` and the view router at the root.
- `app/templates/pages/reports.html`: replace the placeholder with the report builder (form, alert picker, status, iframe preview, actions).
- `app/static/js/reports.js` (new): controls, URL state, alert checkboxes, live preview, Print, JSON/Markdown download, loading/empty/error states.
- `app/static/js/core.js`: `API.reports` and `API.reportsMarkdown`.
- `app/static/report.css` (new): light-paper report styles, A4 print contract and page breaks.
- `app/static/styles.css`: report-builder controls/preview styles using the existing dark tokens.
- `app/pages.py`: Reports description and page script.
- Tests: new `tests/test_reports.py`; update `tests/test_dashboard.py` (panel ids, API paths, placeholder test, deep-link/source assertions).
- `data/droneops.db`: unchanged. The report reads `alerts`, `events`, `entities`, `telemetry`, `frames` and `zone_summaries`; no table, column or row is added.

**Excluded**

- Any schema change, migration, new index or new committed data file.
- A PDF library, headless browser, print service or client-side PDF generation.
- Any runtime model call, Gemini/OpenRouter call, network request or API key.
- A new page in the nav, auth, pagination, storage, cookies, analytics, polling or a new JS/CSS library.
- Changing `/api/alerts`, `/api/events`, `/api/entities`, `/api/telemetry`, `/api/kpis`, `/api/summary`, `/api/summary/zones`, `/api/legs`, search, QA or media.
- Report scheduling, emailing, sharing, saved reports or a report history.
- The feature-21 assistant's retrieval flow; it only reuses `build_report`.

**Constraints**

- Runtime dependencies remain `requirements.txt` only. `app/` imports no `scripts`, ffmpeg, imageio, model SDK or network module; `tests/test_api.py::test_no_offline_imports` stays green.
- No build step. Same-origin scripts only; Chart.js is not used. The printable document links `/static/report.css`; Google Fonts is the only external style request.
- Deterministic by construction: no wall clock, no random ids, no `set` iteration, no locale-dependent formatting. All timestamps are the committed UTC ISO-8601 strings.
- All DB-derived text is escaped in HTML and Markdown.
- The report works with `GEMINI_API_KEY` unset and makes no model call.
- Design tokens apply to `/reports`; the printable document is deliberately light paper for A4 legibility.
- Base branch: `feature/20-report-generation`, cut from `feature/19-zone-summary` at `2df2fb4` because feature 19 is not yet merged into `origin/main`. Local `main` is stale (feature 1 only).

**Dependencies on other features**

- **Feature 15 (alert-episodes)** — implemented; supplies `first_ts`, `last_ts`, `duration_sec`, `frame_count`, `evidence_frame_id`, `entities`, `leg`, `video_offset`, `evidence_url`.
- **Feature 19 (zone-summary)** — implemented on this base; supplies `zone_facts`, `summary_zones`, `_site_sentence`, `_zone_sentence`, `_times`, `_plural` and the `zone_summaries` table. Feature 20 imports these helpers and does not duplicate them.
- **Feature 18 (telemetry-charts-fix)** — implemented; every leg now has a telemetry series (A 25 rows, B 17, C 12), so the snapshot covers all three legs.
- **Feature 16 (multipage-dashboard)** — implemented; supplies the page table, fragments, shared layout and `DSA` helpers.
- **Feature 21 (security-rag-assistant)** — unbuilt; it will call `build_report` and cite report sections. This spec keeps the builder free of request and page state so it can.

## Assumptions and design decisions

- **One builder, three renderings.** `build_report` returns a JSON-ready `ReportDoc`; `render_markdown` and `render_html` are pure functions of that doc. The API route, Markdown route, view route and future assistant all call the same builder, so counts and wording cannot drift.
- **Detection is by id, rows come from the existing serializers.** Alerts are read with `app.routers.alerts.alerts()` (so the row shape, `entities` parsing and `evidence_url` match `/api/alerts`), events with `app.routers.events.events()`, entities with `app.routers.entities.entities()`. Filtering by time/severity/ids happens in Python over those rows; no second serializer exists.
- **Feature 19 is reused at the template level.** The executive summary uses `zone_facts` for cards/windows/entities, `summary_zones` for cached text when the report is unfiltered, and `_site_sentence` / `_zone_sentence` / `_times` for all recomputed text. A filtered report never serves a cached zone sentence that describes different counts.
- **`data_as_of`, not `generated_at`.** The header shows the latest timestamp present in the report scope (alerts' `last_ts`/`ts`, events' `ts`, entities' `last_seen`, telemetry `ts`, frames' `ts`). There is no wall clock anywhere, so the same DB + params produce byte-identical output. An empty scope has `data_as_of: null`.
- **Scope is explicit.** `site` covers every configured patrol area plus any unassigned alert zone. `zone` covers exactly one zone, derived from `leg` or named by `zone`. `incident` covers the selected alert ids, then optionally narrows them by zone/leg, time and severity; its events are those in the selected alerts' zones and its entities are the ones those alerts reference.
- **Episode overlap, not episode start.** A time range includes an alert when `[ts, last_ts]` overlaps `[from, to]`, so a long episode that started before `from` still appears. Events and telemetry use their `ts`; entities use `[first_seen, last_seen]`.
- **`leg` and `zone` are mutually consistent.** For `type=zone`, exactly one is required; both is allowed only when `LEGS[leg]["zone"] == zone`. For `type=site`, both are ignored (a site report is all areas). For `type=incident`, they are optional filters on the selected alerts. Unknown `leg` is a 422; unknown `zone` is an empty scope, not an error.
- **`alert_ids` is only read for incidents.** Repeated `alert_ids=1&alert_ids=2`; duplicates collapse and ids sort ascending. A non-incident report ignores the parameter. Missing/nonexistent ids simply select nothing and produce the empty report.
- **`severity` filters alerts only.** Timeline, entities and telemetry are not severity-filtered; the header echoes the filter so the reader knows.
- **Empty scope is a valid report.** `type=zone&zone=roof` with no rows and `type=incident` with no ids return `200` with `summary.headline = "Nothing in this scope."`, zero counts and empty sections; `/reports/view` still prints a valid A4 page.
- **Print is light paper.** `report.css` uses a white surface, dark ink and darker severity accents; the on-screen `/reports/view` is the same document, so the preview is faithful. The dashboard `/reports` builder keeps the dark mission-control tokens.
- **The preview is an iframe.** `/reports` points `#report-preview` at `/reports/view?...` and prints it via `contentWindow.print()`. This keeps one HTML renderer and avoids duplicating print markup in JS.
- **`build_report(conn, params)`.** All data access in this project takes a connection; feature 21 can pass its own. `params` is the dict returned by `normalize_report_params(...)`.

## User stories

- **US-1 (reviewer, site report).** As a reviewer I open `/reports`, leave the type on Site, and see the whole patrol in one printable document. *Acceptance:* the preview shows 12 alerts (3/7/2/0), the feature-19 site sentence, all three zone cards, 29 timeline events, 12 alert cards with evidence and actions, 20 entities and A/B/C telemetry; Print opens the browser print dialog on an A4 page.
- **US-2 (reviewer, zone report).** As a reviewer I choose Basement exit and get only that area. *Acceptance:* 6 alerts, 5 events, 4 entities, leg B telemetry; counts equal `/api/summary/zones` for that zone; the headline is that card's summary.
- **US-3 (reviewer, incident report).** As a reviewer I tick alerts `1, 3, 7` and get an incident record. *Acceptance:* 3 alerts in `ts,id` order, counts 1 critical / 2 high, 11 events in the two involved zones, referenced entities `13,14,17`, B/C telemetry, and a headline naming the selected count.
- **US-4 (reviewer, downloads).** As a reviewer I can download the same report as JSON and Markdown. *Acceptance:* the Markdown link returns `text/markdown` with `report-site.md`; the JSON button downloads the exact fetched JSON with the stable key order; both carry the same counts as the preview.
- **US-5 (reviewer, empty scope).** As a reviewer I filter to something with no data. *Acceptance:* the preview/print shows `Nothing in this scope.` with zero counts and empty sections; the API returns `200`, not an error.
- **US-6 (developer, determinism).** As the developer I can prove the output is composed only of DB rows and templates. *Acceptance:* two builds with identical params serialize identically; `app/reports.py` contains no wall-clock call; no model/network import exists.
- **US-7 (feature 21, reuse).** As the assistant I can call `build_report(conn, params)` and read the structured doc. *Acceptance:* the builder returns plain JSON-native dicts and does not import FastAPI, open a page or render HTML unless asked.
- **US-8 (operator, keyless deploy).** As the operator I need no key and no new dependency. *Acceptance:* `pytest -q` and `/reports` work with `GEMINI_API_KEY` unset; `requirements.txt` is unchanged.

## Functional requirements

- **FR-1 Config.** `app/config.py` adds:
  ```python
  # Printable reports (feature 20). Facts come from SQL; prose is template text.
  # No wall clock and no model call, so identical params produce identical output.
  REPORTS = {
      "site_name": "Flytbase site",
      "data_notes": (
          "Footage covers the daytime patrol window only (06:40–07:10 UTC).",
          "Telemetry is simulated from app/config.py, not recorded from a real drone.",
          "Basement exit and main gate are closed until 08:00; the perimeter street is always open.",
      ),
      "limits": (
          "Detections come from an offline vision pass sampled at 2 fps; events shorter than a frame interval may be missed.",
          "Entity matching is per zone, so the same object seen in two zones stays two entities.",
          "Captions describe visible objects only; there is no audio, identity or plate recognition.",
          "The report is composed from the committed SQLite snapshot; no live drone feed or model is queried.",
          "All timestamps are UTC and taken from the committed rows.",
      ),
  }
  ```
  No other config value changes.

- **FR-2 Parameter normalization.** `app/reports.py` exposes:
  ```python
  TYPES = ("site", "zone", "incident")
  SEVERITIES = ("critical", "high", "medium", "low")
  TITLES = {"site": "Site patrol report", "zone": "Zone report", "incident": "Incident report"}

  def normalize_report_params(type="site", leg=None, zone=None, ts_from=None,
                              ts_to=None, severity=None, alert_ids=()):
      # returns a dict with: type, leg, zone, from, to, from_dt, to_dt,
      # severity, alert_ids (sorted unique tuple)
  ```
  Rules: `type` case-insensitive and must be in `TYPES`; `leg` case-insensitive and must be a `LEGS` key; `severity` must be in `SEVERITIES`; `from`/`to` must parse as ISO-8601 (a missing offset is UTC) and `from <= to`; `type=zone` requires `leg` or `zone`; if both are given, `LEGS[leg]["zone"] == zone`; `alert_ids` become ints, de-duplicated, sorted. Every violation raises `ValueError` with a short message; the router converts it to `HTTPException(422, detail)`.

- **FR-3 Selection.** `build_report(conn, params)` selects:
  - **Alerts:** `app.routers.alerts.alerts(conn=conn)` with optional `zone`/`severity` API filters, then Python filters for incident ids, incident zone/leg, and episode overlap with `[from, to]` (`ts <= to` and `(last_ts or ts) >= from`). Order is the serializer's `ts, id`.
  - **Events:** `app.routers.events.events(conn=conn)` then filter by `ts` range and, for zone/incident, by the report's zones. Order `ts, id`.
  - **Entities:** `app.routers.entities.entities(conn=conn)`. Site: all, filtered by `[first_seen, last_seen]` overlap. Zone: `features.zone == zone` plus overlap. Incident: ids referenced by the selected alerts (`entity_id` plus the parsed `entities` list), no time filter; missing ids are skipped. Order `first_seen, id`.
  - **Telemetry:** rows from `telemetry` for the scope legs (site: all; zone: legs mapped to the zone; incident: the selected alerts' `leg` values), filtered by `ts` range. Order `LEGS` order.
  - **Frames (for `data_as_of` only):** max `ts` per scope leg, filtered by the `to` bound.
  `data_as_of` is the maximum timestamp among the selected alerts' `last_ts`/`ts`, events' `ts`, entities' `last_seen`, telemetry `ts` and the scope frame maxima, normalized to `YYYY-MM-DDTHH:MM:SS.mmmZ`; `null` when there is no row.

- **FR-4 Header.** `header` keys are exactly `type, title, site, scope, zone, leg, data_as_of, time_range, severity, data_notes`.
  - `type` = the normalized type; `title` = `TITLES[type]`; `site` = `REPORTS["site_name"]`; `data_notes` = list(`REPORTS["data_notes"]`).
  - `scope`: site `"All patrol areas"`; zone the card label (`"Basement exit"`); incident `"{n} selected {alert|alerts}"` or `"No alerts selected"`.
  - `zone`/`leg`: site `null`; zone the resolved zone and the leg when supplied; incident the optional filters.
  - `time_range`: `{"from": <as supplied>, "to": <as supplied>}` when either is present, else `null`.
  - `severity`: the filter or `null`.
  - `data_as_of`: FR-3.

- **FR-5 Executive summary.** `summary` keys are exactly `headline, counts, zones`.
  - `counts` = the selected alerts by severity, plus `total`; all four severity keys always exist.
  - `zones` cards have exactly `zone, label, unassigned, window, status, counts, alert_count, summary` (no nested alert list). `counts` has the four severity keys; `status` is the first present severity in `critical, high, medium, low`, else `clear`; `window` is `{"start","end"}` or `null`.
  - Site: every configured card in `LEGS` order (even with zero selected alerts), then unassigned alert zones sorted by zone when they have selected alerts.
  - Zone: the configured/unassigned card, or `[]` when the zone has no configured window and no rows.
  - Incident: cards only for zones with selected alerts, in the same order.
  - `headline`: site uses `summary_zones(conn)["summary"]` when no time/severity/incident filter narrows the data, else `_site_sentence(cards_with_alerts, len(entities))`; zone uses the card's cached/template summary when unfiltered, else `_zone_sentence(...)`; incident uses:
    ```python
    f"{total} selected {_plural(total, 'alert')} "
    f"({c} critical, {h} high, {m} medium and {l} low) "
    f"{_times(first_hm, last_hm)} across {zones} "
    f"{_plural(zones, 'patrol area')}; {entities} "
    f"{_plural(entities, 'entity', 'entities')} referenced."
    ```
    with `"No alerts selected."` when `total == 0`. If the report has no cards, no alerts, no events, no entities and no telemetry, the headline is exactly `"Nothing in this scope."`.
  - An unfiltered zone card may use `zone_summaries.text` verbatim; a filtered or incident card always recomputes with `_zone_sentence` (or `_empty_zone_sentence` when there are no selected alerts and a window exists).

- **FR-6 Timeline.** `timeline` rows have exactly `id, ts, zone, leg, video_offset, kind, text, video_url`; ordering is `ts, id`. `video_url` is `"/video?leg=<leg>&t=<offset:.1f>"` when both are present, else `null`. Site = all events; zone = that zone; incident = events in the selected alerts' zones. Time range applies.

- **FR-7 Alert details.** `alerts` rows are the `/api/alerts` row keys (`id, rule, severity, zone, ts, first_ts, last_ts, duration_sec, frame_count, leg, video_offset, entity_id, frame_id, evidence_frame_id, message, action, evidence_thumb, evidence_url, entities`) plus `video_url` (FR-6 rule). Order is `ts, id`. Site/zone select their alerts; incident selects the ids and applies the optional zone/leg/time/severity filters. No alert is dropped for missing footage: `video_url` is `null` and `evidence_url` is whatever the serializer returned.

- **FR-8 Entity table.** `entities` rows have exactly `id, type, color, zone, labels, detection_count, first_seen, last_seen, visits, thumb_url`; order `first_seen, id`. Site = all entities (time overlap); zone = entities whose `features.zone` is the zone (time overlap); incident = entities referenced by the selected alerts (no time filter). `zone` comes from `features`, `unknown` when absent.

- **FR-9 Telemetry snapshot.** `telemetry` rows have exactly `leg, zone, kind, rows, start_ts, end_ts, battery_min, battery_max, altitude_min, altitude_max`; order `LEGS` order. One row per scope leg with at least one telemetry row; `rows` is the sample count; `start_ts`/`end_ts` are min/max `ts`; battery/altitude are min/max over non-null values, `null` when no value exists. With the committed DB: A battery 10.526–95.0, altitude 36.385–60.0, 25 rows; B battery 93.677–96.0, altitude 10.635–11.633, 17 rows; C battery 93.268–95.0, altitude 10.4–11.807, 12 rows.

- **FR-10 Assumptions and limits.** `assumptions` is `list(REPORTS["limits"])`. It always exists, including in an empty report. Data notes are only in the header.

- **FR-11 Determinism.** No `datetime.now`, `utcnow`, `time.time`, random, uuid, locale formatting or set-as-list. All dict insertion orders are fixed by the FRs; all lists have total ordering. `json.dumps(doc, sort_keys=False)`, `render_markdown(doc)` and `render_html(doc)` are byte-identical across repeated calls with the same connection contents and params. `data_as_of` is a data timestamp, never the current date.

- **FR-12 JSON endpoint.** `GET /api/reports` accepts `type`, `leg`, `zone`, `from`, `to`, `severity` and repeated `alert_ids` as query parameters and returns the `ReportDoc` as JSON. Defaults: `type=site`. Invalid params → `422` JSON; a missing DB keeps `503 {"detail": "database not initialized"}` from `get_conn`. No auth, body, writes or caching.

- **FR-13 Markdown download.** `GET /api/reports/markdown` takes the same params and returns `200` with `Content-Type: text/markdown; charset=utf-8` and `Content-Disposition: attachment; filename="<name>.md"`. `<name>` is `report-site`, `report-zone-<slug>`, or `report-incident` (zone slug lowercased, non-alphanumerics collapsed to `-`). The document is `render_markdown(doc)`:
  - `# <title>`, then a metadata block (Site, Scope, Data as of, Time range, Severity filter) and the data notes.
  - `## Executive summary` (headline, counts, one subsection per zone card), `## Event timeline` (table Time | Zone | Event | Footage), `## Alert details` (one `###` per alert with severity/rule/zone/time, episode meta, message, `Action:`, evidence image, footage link), `## Entity table` (Type | Colour | Zone | First seen | Last seen | Visits), `## Telemetry snapshot` (Leg | Zone | Samples | Battery | Altitude | Window), `## Assumptions and limits`.
  - Empty sections render `_Nothing in this scope._`.
  - Text escaping: `<`/`>` → `&lt;`/`&gt;`, `|` → `\|`, newlines → spaces.

- **FR-14 Printable HTML.** `GET /reports/view` takes the same params and returns `200 text/html` from `render_html(doc)`. The document links `/static/report.css`, loads the Inter/JetBrains Mono stylesheet, contains `<main class="report">`, a header (title, site, scope, data as of, time range, severity, notes), and one `<section class="report-section ...">` each for summary, timeline, alerts, entities, telemetry and assumptions, with ids `report-summary`, `report-timeline`, `report-alerts`, `report-entities`, `report-telemetry`, `report-assumptions`. Alert cards are `<article class="report-alert sev-<severity>">` with `<img class="report-thumb">`, message, action and footage link; entities are table rows; telemetry is a table. Empty sections contain `<p class="report-empty">Nothing in this scope.</p>`. Every DB string is `html.escape`-d. Invalid params → 422; missing DB → 503. There is no inline script and no nav.

- **FR-15 Print CSS.** `app/static/report.css` is a light-paper document style: white/very light surface, dark ink, darker severity accents (`critical #B91C1C`, `high #C2410C`, `medium #A16207`, `low #047857`), Inter for prose and JetBrains Mono for times/ids. It contains:
  ```css
  @page { size: A4; margin: 14mm 12mm; }
  @media print {
    .report-back { display: none; }
    .report-section--alerts { break-before: page; }
    .report-section--assumptions { break-before: page; }
    .report-alert, .report-entity, .report-zone-card { break-inside: avoid; }
  }
  ```
  The on-screen page and print preview are the same light document. At 360px the report has no horizontal page scroll; thumbnails stay inside the content width. `styles.css` keeps the dark dashboard tokens for `/reports`.

- **FR-16 Reports page markup.** `app/templates/pages/reports.html` replaces the placeholder with `#report-builder`, containing: `#report-form`; `#report-type` (site/zone/incident); `#report-zone`; `#report-severity`; `#report-from` and `#report-to` (UTC ISO text inputs); `#report-alert-picker` with `#report-alert-list`, `#report-alert-select-all`, `#report-alert-clear` (hidden outside incident mode); `#report-status`; `#report-count`; `#report-preview` (`<iframe title="Report preview">`); `#report-print`; `#report-markdown`; `#report-json`. The panel keeps the `Reports` eyebrow and gains a real count pill. No static placeholder copy remains.

- **FR-17 Reports page behaviour.** `reports.js` reads `?type=`, `?zone=`, `?from=`, `?to=`, `?severity=`, `?alert_ids=` on load and writes changes with `DSA.updateParams` (comma-separated ids; empty removes the key). It loads `/api/legs` for the zone select and `/api/alerts` for the checkbox list; a picker failure shows an inline Retry but does not break the form. On every change it debounces ~250 ms, fetches `/api/reports?<query>` for the status/count and to hold the JSON download, and sets `#report-preview.src = "/reports/view?<query>"`. The status shows `"<n> alerts · <z> patrol areas · data as of <clock>"`, or `"Nothing in this scope."`; failures use `DSA.showError` with Retry. The Print button calls `iframe.contentWindow.print()` (falling back to opening the view in a new tab); the JSON button downloads the fetched doc with `JSON.stringify(doc, null, 2)`; `#report-markdown` links to `/api/reports/markdown?<query>`. Controls are native `select`/`input`/`button`/`a`, keyboard-reachable, labelled, and the iframe has a title. No storage, cookies, eval or new library.

- **FR-18 Wiring.** `app/main.py` imports the reports module and adds `app.include_router(reports.router, prefix="/api")` plus `app.include_router(reports.view_router)`. `app/static/js/core.js` adds `reports: "/api/reports"` and `reportsMarkdown: "/api/reports/markdown"` to the frozen `API` map. `app/pages.py` changes the Reports description to `"Build and print site, zone and incident reports from the committed data."` and adds `scripts=("js/reports.js",)`. `app/static/styles.css` adds `.report-builder`, `.report-controls`, `.report-field`, `.report-alert-list`, `.report-preview` and the iframe styling using existing tokens.

- **FR-19 Empty and error handling.** An unknown zone and an incident with no ids return `200` with `"Nothing in this scope."`, zero counts, empty `zones/timeline/alerts/entities/telemetry`, and the configured assumptions. Invalid type/leg/severity/timestamp/inverted range/zone-only-without-scope return `422` JSON with a readable detail. A missing DB returns the existing 503. `/reports/view` mirrors the same outcomes. A failing preview fetch shows Retry; the form and iframe stay usable.

- **FR-20 No regressions.** `/api/summary`, `/api/summary/zones`, `/api/kpis`, `/api/legs`, `/api/alerts`, `/api/events`, `/api/entities`, `/api/telemetry`, `/api/scenarios`, `/api/experiments`, `/api/qa`, `/api/frames/search` and `/media` keep their contracts. Committed counts stay 106/550/54/20/206/12/29/2. `app/` stays read-only, keyless and free of offline/model imports. `/reports` is no longer a placeholder; no other page changes.

## Non-functional requirements

- **Performance.** One report runs a handful of small SELECTs over 106 frames, 12 alerts, 29 events, 20 entities and 54 telemetry rows plus one `zone_facts` pass. `/reports` makes one `/api/reports` request per control change (debounced) plus the iframe load; no polling and no N+1 per frame.
- **Reliability.** A missing `zone_summaries` row falls back to the template. A report section with no rows renders its empty copy, never a blank box. A failing API fetch in the builder shows Retry without destroying the controls. The printable view has no JavaScript dependency.
- **Accessibility.** The builder uses native form controls with labels, `fieldset`/`legend` for the alert list, a titled iframe, visible focus rings and keyboard-reachable actions. The report uses headings, tables with header cells, text plus colour for severity, and a "Back to reports" link that is hidden in print. Reduced motion is not needed because no animation is added.
- **Security.** Every DB-derived string is escaped in HTML/Markdown; no raw value reaches `innerHTML` in the builder (uses `DSA.esc`/`textContent`); no `eval`, `new Function`, storage, cookies, analytics or new outbound request. Query parameters only select committed rows and never reach SQL unbound. The report is read-only.
- **Maintainability.** One builder, one doc shape, two pure renderers, one reusable print CSS. Exact strings live in `app/reports.py`/`app/config.py`; zones/legs/schedules come from `app/config.py`. Feature 21 imports the builder and passes its connection.
- **Deployability.** No new runtime package, no Render setting, no build step, no generated data file. The committed DB is unchanged.

## Flow

1. `/reports` renders the builder. `reports.js` reads URL state, fetches `/api/legs` and `/api/alerts`, and renders the zone/severity controls and alert checkboxes.
2. A control change updates the URL, then fetches `/api/reports?type=...` and points `#report-preview` at `/reports/view?...`.
3. The API route normalizes params, calls `build_report`, and returns the `ReportDoc`. The view route calls the same builder and `render_html`; the Markdown route calls the same builder and `render_markdown`.
4. `build_report` reads alerts through the existing serializer, events, entities, telemetry and frames, applies the scope/time/severity/id filters, reuses feature 19's cards and sentences, and assembles the doc with `data_as_of` from the selected rows.
5. The browser preview shows the light A4 document; Print calls the iframe's `print()`; the JSON button downloads the fetched doc; the Markdown link downloads the same content.
6. No runtime model, network, ffmpeg, SQLite write or storage is involved.

## Edge cases and error handling

- **Unknown zone (`roof`) with no rows.** `200`; header scope `"Roof"`, `zone="roof"`, `data_as_of=null`, counts all zero, `zones=[]`, every section empty, headline `"Nothing in this scope."`.
- **Incident with no `alert_ids` or only nonexistent ids.** Same empty report; no 404/422.
- **Empty DB (all tables present, zero rows).** `site` returns `200`, zero counts, three configured cards with their windows, `data_as_of=null`, empty sections.
- **Missing DB.** `get_conn` raises the existing 503 on all three routes. The builder page shows the detail with Retry.
- **Alert with no footage.** Listed with `video_url=null`; not dropped; its evidence URL still renders.
- **Alert zone not in `LEGS`.** Appears as an `unassigned` card when it has selected alerts; its events/entities are included by zone, telemetry by any matching leg (none for an unknown zone).
- **`from`/`to` equal.** A zero-width range selects rows exactly at that timestamp via overlap; no division or ordering error.
- **`from > to`.** `422` with `"from must not be after to"`.
- **Time range excludes all alerts but includes events.** Headline `_site_sentence`/`_zone_sentence` says no alerts; timeline still renders the events; counts are zero.
- **Severity filter with no matches.** Zero counts, configured cards with empty summaries, timeline/entities/telemetry unchanged.
- **Two legs mapped to one zone.** One card; telemetry lists both legs; events/entities come from the zone.
- **Cached zone summary exists.** Used verbatim only for an unfiltered matching zone; a filtered/incident card recomputes. A bad cached text is not this feature's concern (feature 19 validated it).
- **`leg` and `zone` disagree.** 422 `"leg and zone do not match"`.
- **Repeated `alert_ids`.** De-duplicated and sorted; order of selection is still `ts, id`.
- **Very long text / 360px.** Tables wrap; report thumbnails max-width; no horizontal page scroll.

## Testing requirements

**`tests/test_reports.py` (new; TestClient + direct builder calls)**

- `test_site_report_committed`: `/api/reports?type=site` → keys exactly `{header,summary,timeline,alerts,entities,telemetry,assumptions}`; `header.site=="Flytbase site"`, `header.data_as_of=="2026-06-12T07:10:24.000Z"`; `summary.headline=="12 alerts across 3 patrol areas between 06:40 and 07:10: 3 critical, 7 high, 2 medium and 0 low; 20 entities tracked."`; counts `{critical:3,high:7,medium:2,low:0,total:12}`; zone cards in order `perimeter_street, basement_exit, main_gate` with statuses `high, critical, critical` and summaries exactly the feature-19 strings; alert ids `[1..12]` once each; timeline ids count 29; entity ids count 20; telemetry legs `A,B,C` with the FR-9 ranges; every alert's `evidence_url` starts `/media/thumbs/`.
- `test_zone_report_committed`: `type=zone&zone=basement_exit` → 6 alerts (2/2/2/0), 5 events, entities `[13,14,15,16]`, telemetry only B, headline `"6 alerts (2 critical, 2 high, 2 medium, 0 low) at 06:40; 2 people and 2 vehicles tracked."`; `type=zone&leg=C` resolves `main_gate` with 5 alerts and 6 events.
- `test_incident_report_committed`: `type=incident&alert_ids=1&alert_ids=3&alert_ids=7` → alert ids `[1,3,7]`, counts `{critical:1,high:2,medium:0,low:0,total:3}`, headline `"3 selected alerts (1 critical, 2 high, 0 medium and 0 low) from 06:40 to 06:50 across 2 patrol areas; 3 entities referenced."`, entities `[13,14,17]`, 11 timeline events, telemetry `B,C`.
- `test_filters`: `type=site&severity=critical` → alerts `[1,5,9]`, total 3, three configured cards; `type=site&from=2026-06-12T06:45:00Z&to=2026-06-12T07:11:00Z` selects alerts `[7..12]`, 24 events, 16 entities (A+C), telemetry A/C; `from > to` → 422.
- `test_empty_scope`: `type=zone&zone=roof` and `type=incident` → 200, headline `"Nothing in this scope."`, counts total 0, `zones/timeline/alerts/entities/telemetry == []`, `data_as_of is None`.
- `test_param_errors`: invalid type, unknown leg, zone type without scope, mismatched leg/zone, invalid severity, malformed timestamp, and a non-int `alert_ids` each → 422; missing DB → 503.
- `test_determinism`: `build_report(conn, params)` twice → identical `json.dumps(sort_keys=False)`; `render_markdown` and `render_html` identical; `app/reports.py` contains no `datetime.now`, `utcnow` or `time.time`; `data_as_of` is a committed timestamp, not today.
- `test_markdown_export`: `GET /api/reports/markdown?type=site` → 200, `content-type` starts `text/markdown`, `content-disposition` contains `report-site.md`; headings in order; evidence image and `Action:` present; deterministic body.
- `test_report_view`: `GET /reports/view?type=site` → 200 `text/html`, `href="/static/report.css"`, ids `report-summary/report-timeline/report-alerts/report-entities/report-telemetry/report-assumptions`, evidence `<img>` and action text; no inline `<script>`; empty scope contains `Nothing in this scope.`.
- `test_escaping`: a tmp DB alert message `"<script>alert(1)</script>"` renders as `&lt;script&gt;` in HTML and Markdown; `render_html` output contains no raw `<script>alert`.
- `test_report_css`: `/static/report.css` → 200 text/css; contains `@page`, `size: A4`, `break-before`, `break-inside`, and the light `background`.
- `test_schema_keys`: header/summary/zone-card/timeline/alert/entity/telemetry key sets match FR-4–FR-9 exactly.

**`tests/test_dashboard.py` (updated)**

- `PANEL_IDS["/reports"] = ("report-builder", "report-form", "report-type", "report-zone", "report-alert-list", "report-preview", "report-print")`; `reports-placeholder` is absent.
- `API_PATHS` adds `/api/reports` and `/api/reports/markdown`; `test_dashboard_references_every_used_endpoint` stays green.
- `test_placeholders_do_not_fetch` is replaced by `test_reports_page_is_a_working_builder`: no `Placeholder`/`static-lede`, the builder ids exist, scripts are exactly `core.js` + `reports.js`.
- `test_assets_served` adds `js/reports.js` and `report.css`.
- `test_deep_link_contract` asserts `reports.js` reads `type, zone, from, to, severity, alert_ids`, uses `DSA.updateParams`, points an `iframe` at `/reports/view`, and calls `contentWindow.print`.
- `test_states_preserved` still passes (`Loading`, `Retry`, `No alerts` exist in the JS).

**Regression**

- `pytest -q` green; no API/media/data test changes; committed counts unchanged; `requirements.txt` unchanged; `test_no_offline_imports` green.
- Manual acceptance on the committed DB: Print preview at A4 shows the header, summary, timeline and alert cards with thumbnails; a long alert list breaks pages without clipping a card; Markdown/JSON downloads match the preview counts.

## Implementation plan

1. **Core builder + JSON.** Add `REPORTS` to config and `app/reports.py` (params, selection, doc, feature-19 reuse); add `app/routers/reports.py` and mount it. Verify: `/api/reports?type=site|zone|incident` returns the exact committed counts; `tests/test_reports.py -k "committed or filters or empty or determinism"`.
2. **Exports.** Add `render_markdown` + `/api/reports/markdown`, `render_html` + `/reports/view`, and `app/static/report.css`. Verify: Markdown/HTML tests, escaping, CSS contract.
3. **Builder page.** Replace `reports.html`, add `reports.js`, update `pages.py`, `core.js` API map and `styles.css`. Verify: `/reports` ids, script order, deep-link source, alert checkboxes, preview, Print, downloads.
4. **Contract + regression.** Update `tests/test_dashboard.py`; run full `pytest -q`; run the manual print/URL checks at 1440px and 360px.

## Acceptance checklist

- [ ] `build_report(conn, params)` returns one `ReportDoc` for site, zone and incident reports and is reusable outside the API request path.
- [ ] `GET /api/reports` returns the JSON; `GET /api/reports/markdown` returns `text/markdown` with an attachment filename; both accept the same params.
- [ ] `GET /reports/view` renders the same document as light printable HTML with A4 print CSS and page breaks; Save as PDF works in the browser without a PDF library.
- [ ] Sections exist: header (site, data as of, scope, data notes), executive summary (zone-wise, feature 19), event timeline, alert details with evidence thumbnails and recommended actions, entity table (first/last seen, visits), telemetry snapshot (battery/altitude ranges), assumptions and limits.
- [ ] Counts match the dashboard: site 12 (3/7/2/0) and 20 entities; basement 6; main_gate 5; perimeter 1; every alert appears once in `ts,id` order.
- [ ] The empty scope (`zone=roof`, incident with no ids) returns a clear `"Nothing in this scope."` report, not an error.
- [ ] Identical params on the same DB produce byte-identical JSON, Markdown and HTML; no wall clock or model call.
- [ ] `/reports` has type/zone/time/severity scope filters, alert checkboxes, a live preview, Print, JSON and Markdown downloads, URL state and loading/empty/error states.
- [ ] All DB strings are escaped; no new runtime dependency, key or network call; `requirements.txt` and `data/droneops.db` unchanged.
- [ ] `pytest -q` is green, including new tests for all three types, the empty scope and determinism; dashboard tests updated; no regressed API/media contract.
- [ ] The committed counts remain 106 frames / 550 detections / 54 telemetry / 20 entities / 206 sightings / 12 alerts / 29 events / 2 cached answers.

## UI/UX

**`/reports` builder.** The dark dashboard panel keeps the `Reports` eyebrow and a count pill. A controls grid holds: report type (Site patrol / Zone / Incident), patrol area (configured zones), severity (All/Critical/High/Medium/Low), and From/To UTC ISO text inputs with a hint `e.g. 2026-06-12T06:40:00Z`. Incident mode reveals a bordered alert checklist (severity badge, clock, zone, rule, message) with Select all / Clear selection. Actions are Print (primary), Download Markdown (link/button) and Download JSON (button). The preview is a large light `iframe` with a thin border, labelled "Report preview"; its content is the printable document, so what is seen is what prints.

**States.** Initializing: `Loading report controls…` and skeleton rows in the alert picker. Picker failure: inline `Alerts unavailable.` + Retry; the form still works. Preview failure: `Report unavailable.` + Retry in `#report-status`; the last preview stays. Empty: the preview itself says `Nothing in this scope.`; the count pill reads `0 alerts`. The report document has no loading state (server-rendered).

**Responsive.** 360–1440px+, 16px gutter at phone width. Controls stack to one column below 720px; the alert list wraps long text; the preview keeps a readable height and scrolls internally; no horizontal page scroll. The printed document is A4; on screen it is max-width ~820px and centred on a light surface.

**Tone.** `/reports` is the existing dark mission-control UI with the CLAUDE.md tokens (`#0B1220`, `#121A2B`, `#24304A`, `#E6EDF7`, `#8CA0BF`, `#38BDF8`, severity colours). The printable document is intentionally light paper: white surface, `#111827` ink, `#4B5563` muted, darker severity accents, Inter + JetBrains Mono. No new font or brand.

## Backend / API contract

| Method | Route | Request | Response |
|---|---|---|---|
| GET | `/api/reports` | `type=site|zone|incident`, `leg`, `zone`, `from`, `to`, `severity`, repeated `alert_ids` | `200` JSON `ReportDoc`; `422` invalid params; `503` missing DB |
| GET | `/api/reports/markdown` | same | `200 text/markdown` with `Content-Disposition`; same errors |
| GET | `/reports/view` | same | `200 text/html` printable document; same errors |

```json
{
  "header": {
    "type": "incident",
    "title": "Incident report",
    "site": "Flytbase site",
    "scope": "3 selected alerts",
    "zone": null,
    "leg": null,
    "data_as_of": "2026-06-12T06:50:11.000Z",
    "time_range": null,
    "severity": null,
    "data_notes": [
      "Footage covers the daytime patrol window only (06:40–07:10 UTC).",
      "Telemetry is simulated from app/config.py, not recorded from a real drone.",
      "Basement exit and main gate are closed until 08:00; the perimeter street is always open."
    ]
  },
  "summary": {
    "headline": "3 selected alerts (1 critical, 2 high, 0 medium and 0 low) from 06:40 to 06:50 across 2 patrol areas; 3 entities referenced.",
    "counts": {"critical": 1, "high": 2, "medium": 0, "low": 0, "total": 3},
    "zones": [
      {
        "zone": "basement_exit",
        "label": "Basement exit",
        "unassigned": false,
        "window": {"start": "06:40:00", "end": "06:40:17"},
        "status": "critical",
        "counts": {"critical": 1, "high": 1, "medium": 0, "low": 0},
        "alert_count": 2,
        "summary": "2 alerts (1 critical, 1 high, 0 medium, 0 low) at 06:40; 2 people and 2 vehicles tracked."
      }
    ]
  },
  "timeline": [
    {
      "id": 1, "ts": "2026-06-12T06:40:00.000Z", "zone": "basement_exit",
      "leg": "B", "video_offset": 0.0, "kind": "first_seen",
      "text": "Black car exiting the basement, 06:40.",
      "video_url": "/video?leg=B&t=0.0"
    }
  ],
  "alerts": [
    {
      "id": 1, "rule": "after_hours_person", "severity": "critical",
      "zone": "basement_exit", "ts": "2026-06-12T06:40:00.000Z",
      "first_ts": "2026-06-12T06:40:00.000Z", "last_ts": "2026-06-12T06:40:02.000Z",
      "duration_sec": 2.0, "frame_count": 5, "leg": "B", "video_offset": 0.0,
      "entity_id": 13, "frame_id": 102, "evidence_frame_id": 102,
      "message": "Person at basement exit, 06:40.",
      "action": "Challenge the person at the zone and verify their authorization.",
      "evidence_thumb": "thumbnails/B/B_0098.jpg",
      "evidence_url": "/media/thumbs/B/B_0098.jpg", "entities": [],
      "video_url": "/video?leg=B&t=0.0"
    }
  ],
  "entities": [
    {
      "id": 13, "type": "person", "color": "black",
      "zone": "basement_exit", "labels": ["person"], "detection_count": 5,
      "first_seen": "2026-06-12T06:40:00.000Z", "last_seen": "2026-06-12T06:40:02.000Z",
      "visits": 1, "thumb_url": "/media/thumbs/B/B_0098.jpg"
    }
  ],
  "telemetry": [
    {
      "leg": "B", "zone": "basement_exit", "kind": "cctv", "rows": 17,
      "start_ts": "2026-06-12T06:40:00.000Z", "end_ts": "2026-06-12T06:40:16.000Z",
      "battery_min": 93.677, "battery_max": 96.0,
      "altitude_min": 10.635, "altitude_max": 11.633
    }
  ],
  "assumptions": [
    "Detections come from an offline vision pass sampled at 2 fps; events shorter than a frame interval may be missed.",
    "Entity matching is per zone, so the same object seen in two zones stays two entities.",
    "Captions describe visible objects only; there is no audio, identity or plate recognition.",
    "The report is composed from the committed SQLite snapshot; no live drone feed or model is queried.",
    "All timestamps are UTC and taken from the committed rows."
  ]
}
```

No auth, body, CORS, caching or new response codes. `/api/reports` is plain JSON and static-export friendly.

## Data model

Not applicable: no table, column, index or migration is added. The report reads the existing `alerts`, `events`, `entities`, `telemetry`, `frames` and feature-19 `zone_summaries` tables. The committed `data/droneops.db` is unchanged; `zone_summaries` may be empty and the report falls back to templates.

## Security considerations

- **XSS.** `render_html` uses `html.escape` for every DB string and URL attribute; `render_markdown` neutralises `<`/`>` and table pipes; `reports.js` inserts API strings with `DSA.esc`/`textContent`, never raw `innerHTML`. The preview is same-origin.
- **Injection.** Query parameters are validated against config values/ISO parsing and only select committed rows; there is no raw SQL from params. `alert_ids` are integers from FastAPI.
- **No secrets.** No key, `.env`, cookie, storage, analytics or model SDK is read. The deployed app remains keyless.
- **Read-only.** The only POST route is still `/api/qa`; reports add GET routes and no writes.
- **Third-party code.** No script CDN; `report.css` is local; Google Fonts is the only external style request and degrades to system fonts.
- **Print content.** No files are generated server-side; the browser prints the same DOM it displays. There is no path construction from user input beyond validated params.

## External services and cost/rate limits

None at runtime. No Gemini/OpenRouter, no network, no ffmpeg, no PDF service and no key. The only external browser request remains Google Fonts. Race/rate limits do not apply.
