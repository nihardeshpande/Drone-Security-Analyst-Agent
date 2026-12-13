# 12 — dashboard-wow

**Feature:** 12 · **Name:** dashboard-wow · **Tier:** wow · **Status:** draft (2026-12-13)

## Overview

**Purpose.** Turn the working feature-9 dashboard into the "wow" review surface: a patrol map with severity-lit zones and a drone marker on the telemetry path, altitude and battery charts with a playback cursor, a 1×/5×/10× patrol replay with alert toasts, a real-footage/simulated-scenario switch backed by the deterministic rule engine, and Experiments / How-it-works tabs. Everything runs on the deployed feature-11 URL from the committed `data/` with no key, no build step and no new runtime package.

**Problem.** The current dashboard is a dense but flat page: the video, alert feed and search panels prove the pipeline works, but nothing shows *where* the patrol was, *how* the flight behaved, or *why* the rules fired. The feature-7 simulated scenarios (midnight person, loitering, battery/altitude violations) exist only inside pytest — a reviewer cannot see the cases the real clips cannot trigger. Feature 13 (experiments) and the VLM bbox accuracy spike are not built, so detection boxes cannot be shown yet without inventing an accuracy claim.

**Expected outcome.** On `http://127.0.0.1:8000/` (and later the Render URL), Mission control gains two panels under the video: an inline-SVG site plan that lights `perimeter_street` / `basement_exit` / `main_gate` by the current leg's highest alert severity and moves a drone marker along leg A's telemetry path, and two Chart.js panels (altitude, battery) whose cursors track `currentTime`. A replay control plays A→B→C at 1×/5×/10× and raises a toast when each real alert is crossed, in order. An alert-source switch swaps the feed between the 14 real alerts and 7 scripted simulated alerts (one per rule) without mixing them. "Experiments" shows an honest not-run-yet shell for feature 13's results; "How it works" shows the offline→SQLite→API→dashboard pipeline. No SQLite schema, committed row, existing endpoint, or feature-9 panel regresses.

## Scope

**Included**
- `app/config.py`: one additive `SIMULATED_SCENARIOS` block (clock, entity scripts, telemetry values) for the simulated feed. No existing key changes.
- `app/scenarios.py` (new): deterministic builder that parses the scripted text with `app.perception.TextDetector`, runs the pure `app.rules` engine (`evaluate_entities`, `evaluate_telemetry`, `dedupe`), and returns alert-shaped dicts tagged `simulated: true`. No DB, network or VLM.
- `app/routers/scenarios.py` (new) + one `include_router` line in `app/main.py`: `GET /api/scenarios` returning plain JSON. Additive only.
- `app/static/index.html`: view tablist (`Mission control` / `Experiments` / `How it works`), the existing hero+layout wrapped in the Mission-control tab panel, a site-map panel, a telemetry-charts panel, replay controls in the video panel, an alert-source switch in the alert feed, and the two static tabs (Experiments shell, How-it-works pipeline diagram). Chart.js CDN script tag.
- `app/static/app.js`: view-tab controller, telemetry fetch/cache, map renderer/marker/zone lighting, Chart.js setup + cursor/threshold plugins, replay state machine + toast renderer, simulated-feed fetch/render, chart resize/teardown, and the small integration points with the existing leg/alert/player code.
- `app/static/styles.css`: map, chart, replay, toast, tab, simulated-row and state styles using the existing CLAUDE.md tokens only.
- `tests/test_dashboard.py`: update panel-id and script-allowlist tests; add source-level assertions for the new panels, endpoints, replay, map and switch.
- `tests/test_scenario_api.py` (new): contract tests for `GET /api/scenarios`.
- `README.md` (optional one-line addition): no; not required by this feature.

**Excluded**
- **Detection boxes.** Feature 13 (the accuracy spike that gates them) is unbuilt and has no spec; features.md says boxes ship "only if feature 13 proves they're accurate". No overlay, no bbox endpoint field, no accuracy claim is added here. See *Optional* below.
- **Experiment results.** Feature 13's numbers are not generated; the Experiments tab is a static shell with a clear "not run yet" state. No `/api/experiments` endpoint or fabricated table is added.
- Any SQLite schema, index, committed row or `data/` regeneration. Simulated rows are computed in-process and never persisted; the real-footage DB stays byte-identical (14 alerts, 22 events, 22 entities, 106 frames).
- Any change to the feature-8/9/10/11 contracts: `/api/alerts`, `/api/kpis`, `/api/frames/search`, `/api/entities`, `/api/telemetry`, `/api/qa`, `/media/*` keep their shapes and behaviour. No auth, CORS, query params or response fields added to them.
- New runtime Python packages, a frontend framework, a bundler, npm, TypeScript, service workers, localStorage/sessionStorage, URL routing/hash state, analytics, cookies.
- Map provider/SDK (Leaflet, Mapbox, Google Maps). The map is a hand-authored SVG site plan; the assignment site has no real geodata.
- Replaying raw video at *less* than real time, scrubbing audio, or per-frame detection overlays.
- A second trip to the VLM/LLM. No runtime Gemini/OpenRouter call is introduced; the offline-only stance stays.

**Constraints**
- Only the three existing static files are edited; no build step. Vanilla ES2020 in one `app.js`; Chart.js is the only new browser dependency.
- Chart.js is loaded from a pinned CDN URL (`https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js`, `defer`) so its runtime version cannot drift on the deployed URL. If it fails to load, the dashboard degrades without losing the rest of its panels.
- Map geometry and view coordinates live in `index.html` (presentation). Zone names, schedules, thresholds and telemetry values still come from `app/config.py` or the API — the map never invents zone semantics.
- All data-derived text is inserted with `textContent`/property assignment or the existing `esc()` helper; chart labels/tooltips receive no HTML. API strings never reach `innerHTML` unescaped.
- All timestamps remain UTC ISO-8601 from the API; the UI formats `HH:MM:SS` and `MM:SS.s` exactly as feature 9 does. Chart x-axes use `video_offset` seconds, never wall-clock.
- Viewport 360px–1440px+, no horizontal page scroll; charts and the map scale down, panels scroll internally.
- Deployed acceptance is completed after feature 11's deploy; the feature is fully verifiable locally from the committed DB before that.

**Dependencies on other features**
- **Feature 11 (deploy-render)** — implemented on `feature/11-deploy-render` (`1e22701`); its deployed URL is the acceptance surface. Feature 12 is cut from that branch tip. `main` still holds only feature 1 and is checked out in the separate worktree `D:/Flytbase-03`, so this branch is created from `feature/11-deploy-render` without touching `main`.
- **Feature 9 (dashboard-core)** — implemented (`c3c4f29`, `012cacf`); supplies the shell, state, fetch layer, player, timeline, caption and alert feed that this feature extends.
- **Feature 13 (experiments)** — **unbuilt, no spec.** It gates detection boxes and is the producer of the Experiments tab's results. This spec ships the tab shell and excludes boxes; a later change fills both when 13 lands. No other feature-12 capability depends on it.

**Optional (not in this build) — detection boxes after feature 13.** If 13's spike records an accuracy pass, a follow-up may add a `detections` field to a frame response (label, color, bbox in normalized x/y/w/h) and an absolutely positioned overlay inside `.player-stage` toggled from the video panel. `detections.bbox` is already stored in the committed DB in `"x,y,w,h"` normalized form. Not specified further here because the accuracy gate has not run.

## Assumptions and design decisions

- **Views, not routes.** Three views are switched in-page with a WAI-ARIA tablist; there is no URL hash or server route. This keeps feature 14's static export possible (the exported HTML behaves identically) and avoids inventing router semantics for a single page.
- **The map is a site plan, not a map provider.** `telemetry.x/y` are normalized 0–1 scene coordinates, not geodata; B and C are fixed CCTV cameras at `(0.5, 0.5)`. Drawing an SVG site plan with the same 0–100 coordinate space lets leg A's path and marker use telemetry directly, with zones placed where the site plan reads naturally. No tile service, key or network call is involved.
- **Zone lighting comes from data already fetched.** The timeline already fetches `/api/alerts?leg=X`; the map reuses that cache. The current leg's zone (`legs[].zone`) gets an "active" outline; zones with alerts get the highest severity colour; replay pulses the fired alert's zone. No new alerts endpoint.
- **Charts use the existing `/api/telemetry`.** The endpoint already returns `video_offset`, `x`, `y`, `altitude`, `battery`, `zone` for every leg (49 rows for A; 34/23 for B/C with null flight values). One fetch per leg is cached beside the caption cache.
- **Replay means the patrol, not one clip.** Starting replay always begins at leg A, then advances A→B→C on `ended`, applying the chosen `playbackRate`. This matches the "streaming cached events" wording and the acceptance "toasts in the right order" across the session.
- **Simulated rows are computed, not stored.** Feature 7 deliberately produced scripted scenarios only as pure tests (`tests/test_scenarios.py`), and the committed DB is the real-footage artefact. Adding a `simulated` column and rows would change the committed counts that features 10/11 and their tests treat as fixed. Instead `app/scenarios.py` runs the same pure rule engine at request time and `GET /api/scenarios` returns plain JSON. This is a deliberate, confined exception to the "endpoints read SQLite" convention: the route is read-only, deterministic, keyless, cache-free and static-export friendly. It is additive; every existing endpoint still reads SQLite.
- **Seven scenario rows, one per rule.** The scripted set covers every rule the real clips cannot fully demonstrate: after-hours person, brief person, after-hours vehicle, multi-vehicle burst, low battery, altitude out of band and loitering. It is a demo fixture, not analysis of the real footage, and the UI says so.
- **The switch swaps the feed only.** In simulated mode the alert feed shows the 7 scripted alerts with a "no footage to seek" note; the player, timeline, map, KPIs, events, entities and search keep showing real footage. This keeps the switch honest and avoids pretending a scripted midnight case has a video offset. Starting replay forces the feed back to Real.
- **Chart.js over hand-drawn SVG.** features.md names Chart.js; it is a single pinned CDN script and handles axes, scales and responsive resizing that would otherwise be hand-written. The two charts are static monitors (interaction disabled), so no tooltip/legend complexity leaks into the design.
- **Experiments is a shell.** Showing fabricated or zero-valued results would misrepresent work that has not run. The tab names the two planned experiments, their measures and columns, and states plainly that results are pending. Feature 13 replaces the body.
- **How-it-works is static.** It documents the pipeline already described in `architecture.md`; no endpoint or runtime introspection is involved.

## User stories

- **US-1 (reviewer, situational awareness):** As a reviewer I can see where the patrol is while the video plays. *Acceptance:* with leg A selected, the map shows the dashed flight path and a drone marker at the telemetry sample matching `currentTime`; seeking to 12s moves the marker to `(45, 50)`; selecting leg B/C hides the path and shows a fixed CCTV camera at `(50, 50)`.
- **US-2 (reviewer, alert context):** As a reviewer reading the alert feed I can see which zones are affected without leaving the page. *Acceptance:* selecting leg B lights `basement_exit` with critical, shows the zone alert count, and leaves the other zones at their base style; leg C lights `main_gate`.
- **US-3 (reviewer, flight behaviour):** As a reviewer I can correlate altitude and battery with the video. *Acceptance:* leg A shows two charts over 0–24.7s with a vertical cursor at `currentTime`; the battery line turns critical below 20%; the readout changes from 45 m/95% at 0s toward 35 m/10% at the end; leg B/C show "No flight telemetry for CCTV legs."
- **US-4 (reviewer, replay):** As a reviewer I can replay the whole patrol quickly and catch every alert. *Acceptance:* starting a 10× replay from leg A advances to B then C; each fireable alert raises one toast in ascending offset order; no toast repeats on the same run; the map pulses the alert's zone; the run ends with "Replay complete."
- **US-5 (reviewer, simulated cases):** As a reviewer I can see the midnight/loitering/battery cases the daytime clips cannot show. *Acceptance:* switching the alert feed to "Simulated scenario" shows exactly 7 rows, one per rule, each badged "Simulated" with no thumbnail and no seek; switching back restores the 14 real alerts with severity filtering intact.
- **US-6 (reviewer, methodology):** As a reviewer I can read how the system works and what is still being measured. *Acceptance:* "How it works" shows the offline→SQLite→API→dashboard diagram and the seven rules; "Experiments" shows the two planned experiment cards in a not-run-yet state without fabricated numbers.
- **US-7 (developer/deployer):** As the developer I can prove the new surface without a browser in CI and with one live check. *Acceptance:* `pytest` asserts the endpoint contract, panel ids, CDN allowlist and source-level guards; a local/headless run confirms marker, cursor, toast order, switch isolation and tab keyboard behaviour; the same page works on the deployed URL.

## Functional requirements

- **FR-1 Scenario data and endpoint.** Add `SIMULATED_SCENARIOS` to `app/config.py` with a fixed clock (`2026-06-13T00:00:00.000Z`), entity scripts (text, zone, first/last second) and telemetry samples (zone, battery, altitude). `app/scenarios.py` builds entity dicts with `TextDetector`, runs `evaluate_entities` + `evaluate_telemetry` + `dedupe`, and returns a list of dicts with keys `id` (stable string, e.g. `sim-after-hours-person`), `rule`, `severity`, `zone`, `ts`, `leg: null`, `video_offset: null`, `entity_id`, `frame_id`, `message`, `action` (from `RULES[rule]["default_action"]`), `evidence_url: null`, `simulated: true`. It imports no DB, network, VLM or ffmpeg module. Add `app/routers/scenarios.py` with `GET /scenarios` and include it under `/api` in `app/main.py`. The result is deterministic (two calls are byte-identical) and contains exactly 7 rows covering all seven rules.
- **FR-2 View tabs.** Add `#view-tabs` (`role="tablist"`, `aria-label="Dashboard view"`) with `#tab-console`, `#tab-experiments`, `#tab-how` (`role="tab"`, `aria-controls`, `aria-selected`, roving `tabindex`). Wrap the existing hero and `.layout` in `#view-console` (`role="tabpanel"`, `aria-labelledby="tab-console"`); add sibling panels `#view-experiments` and `#view-how` with their own `role="tabpanel"` and `tabindex="0"`, hidden by default via `hidden`. Mission control is selected on load. Clicking a tab or pressing Enter/Space activates it; ArrowLeft/ArrowRight/Home/End move focus and activate. Activating a tab toggles `hidden`, updates `aria-selected`/`tabindex`, moves focus to the panel only for non-pointer activation, and calls `chart.resize()` on hidden/shown charts. Leaving Mission control pauses the player and stops replay.
- **FR-3 Site-map panel.** Add `#map-panel` to `.layout` (desktop span 5). It contains `#site-map` (`<svg viewBox="0 0 100 100" role="img" aria-labelledby>` with `<title>`/`<desc>`), `#map-readout`, `#map-legend` and `#map-status`. The SVG draws a site boundary, three decorative blocks, and three zone groups with `data-zone` values `perimeter_street`, `basement_exit`, `main_gate` (ids `zone-perimeter-street`, `zone-basement-exit`, `zone-main-gate`), each with a shape and a visible label. Use these coordinates: perimeter street corridor polygon `4,84 16,84 82,20 96,20 96,10 72,10 8,78 4,78`; basement exit `x=30,y=62,w=18,h=14`; main gate `x=62,y=8,w=22,h=12`. Include `<polyline id="telemetry-path">`, `<g id="drone-marker">` with an inline drone glyph, and `<g id="camera-marker">` with a camera glyph (initially hidden).
- **FR-4 Map behaviour.** On leg selection, fetch `/api/telemetry?leg=X` once and cache it (alongside the caption cache). For a drone leg (A): draw `telemetry-path` from `(x*100, y*100)` for each sample with a finite `video_offset`, show `drone-marker`, and on every `timeupdate` place the marker at the latest sample whose `video_offset <= currentTime` (clamp to the last sample). For a CCTV leg (B/C): hide path and drone, show `camera-marker` at `(50, 50)` and a "CCTV · static camera" label. Zone styling: the current leg's zone gets `.is-active`; each zone with alerts on the current leg gets `.is-alert-{severity}` for the highest severity and a `<title>` "`{zone} · {n} alerts · highest {severity}`"; zones without alerts keep the base style. `#map-readout` shows `Leg {X} · {zone} · {n} alerts · highest {severity}` or "No alerts on this leg."; when telemetry is missing it shows "No telemetry for this leg." while the zones remain. Loading and error states use `#map-status` with Retry. The map is not interactive and creates no focusable elements.
- **FR-5 Replay controls.** Add `#replay-controls` in the video panel containing `#replay-start` ("Replay patrol"), `#replay-speed` (chips `1×`, `5×`, `10×` with `aria-pressed`, default `1×`) and `#replay-status` (`role="status"`). Choosing a speed while idle only selects the next run's speed (manual playback stays at 1×). Starting replay: forces the alert feed to Real mode, selects leg A, seeks to 0, sets `player.playbackRate` to the chosen speed, and plays; the button label becomes "Stop replay" and the status reads "Replay running · {speed}× · leg {X}". On `timeupdate`, every real alert on the active leg with `video_offset <= currentTime + 0.05` that has not fired in this run raises exactly one toast, ordered by `video_offset` then alert `id`. On `ended`, replay advances to the next leg in `LEGS` order (seek 0, same speed, play), or stops with "Replay complete." Stopping (button, manual leg selection, leaving Mission control, or choosing the simulated feed) pauses the player, resets `playbackRate` to 1 and shows "Replay stopped". If a leg video errors, replay stops and shows the error; if no legs/alerts are available, start is disabled with an explanatory status. A user seek during replay is allowed and never refires an alert; only a new run clears the fired set.
- **FR-6 Alert toasts.** Add `#toast-region` (`role="status"`, `aria-live="polite"`, `aria-atomic="false"`) fixed bottom-right. A toast shows a severity badge, the UTC clock from the alert `ts`, the humanized rule, the message, the zone, and a dismiss button. At most 3 toasts are visible; the oldest is removed first; each auto-dismisses after 4s; dismissal removes the node. Toasts are inserted with `textContent`/`esc()`. A fired alert also adds `.is-pulse` to its zone group for 1.5s (no animation under `prefers-reduced-motion`). No toast fires when replay is not running.
- **FR-7 Telemetry charts.** Load Chart.js from `https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js` with `defer` before `/static/app.js`. Add `#telemetry-panel` (desktop span 7) with `#altitude-chart` and `#battery-chart` canvases, a `#telemetry-readout`, `#telemetry-status` and `#telemetry-note`. For a drone leg render two line charts over `video_offset` seconds with a shared vertical playback cursor (an inline Chart.js plugin drawing a 1px accent dashed line at the nearest sample to `currentTime`): altitude in metres (accent `#38BDF8`) with dashed threshold lines at 30 m and 120 m; battery in percent (`#34D399`) with dashed 20% threshold and segments coloured `#F43F5E` below 20. Axes: x ticks `MM:SS`, y with units; grid/border `#24304A`; ticks `#8CA0BF`; `animation: false`, `maintainAspectRatio: false`, fixed 132px chart height, no tooltips/legend interactions (`events: []`). Update `#telemetry-readout` with `Altitude {rounded} m · Battery {rounded}%` from the nearest sample at `currentTime`. For CCTV legs hide both canvases and show "No flight telemetry for CCTV legs." Charts are destroyed and rebuilt on leg change; the cursor is updated with `chart.update("none")` on `timeupdate`. If `window.Chart` is missing, show "Charts unavailable — Chart.js did not load." and keep the numeric readout working. Fetch errors show an inline error + Retry; loading and empty telemetry have their own states. On tab show, call `chart.resize()`.
- **FR-8 Simulated-scenario switch.** Add `#alert-mode` (`role="group"`, `aria-label="Alert source"`) with `#mode-real` ("Real footage") and `#mode-simulated` ("Simulated scenario"), `aria-pressed`, Real default. In simulated mode fetch `GET /api/scenarios` once (cache; Retry on error), hide/disable the severity filter chips, reset the filter to All, and render the rows in `#alert-list` as non-interactive `<article class="alert-row is-simulated sev-{severity}">`: severity badge, a "Simulated" badge, rule label, zone, `HH:MM:SS` clock, message, "Action: …", and a decorative placeholder (no `img`, no link). `#alert-mode-note` shows "Scripted midnight cases from the deterministic rule engine. No footage to seek." and the count pill shows "{n} simulated alerts". No row is a button and no seek occurs. Switching back to Real resets to All, re-fetches `/api/alerts` (or re-renders the cached real list if a fetch is in flight) and restores the severity chips, count, thumbnails and row behaviour. A simulated-feed error shows an inline error + Retry inside the feed and does not disturb the real feed. Simulated rows never enter `/api/alerts`, timeline markers, replay, KPIs, events, search or entities.
- **FR-9 Experiments tab.** `#view-experiments` contains a heading, a one-sentence purpose, and two static cards: **"Sampling rate vs. the sub-second person"** (compare 1/2/4 fps: frames processed, VLM calls, whether leg B/C persons are caught) and **"Stateless vs. stateful entity merging"** (visit counts for leg B's person). Each card shows "Not run yet" and its planned columns. A note states that results are recorded by the experiments spike and appear here when it runs. No fetch, no numbers, no placeholder data rows.
- **FR-10 How-it-works tab.** `#view-how` contains a static inline-SVG pipeline diagram with labelled stages (clips → frame ingest → VLM captioning → telemetry → entity memory → rule engine → committed SQLite → FastAPI JSON → dashboard), a marked offline/online boundary, and a short `<dl>`/list of the seven rules with severities plus three facts: VLM results are content-hash cached, no LLM/ffmpeg runs at request time, and every endpoint is a plain GET for static export. No fetch.
- **FR-11 Integration with existing panels.** The map and charts follow `selectLeg` and `seekTo`; `timeupdate` keeps driving the timeline, progress, captions, map marker, chart cursors and telemetry readout in the same handler. The alert feed's real mode remains the feature-9 feed. Timeline markers and alert-row click behaviour are unchanged. `state.alertsByLeg` continues to serve the timeline and now also replay and map lighting. No existing panel's data contract or copy changes.
- **FR-12 Accessibility.** Tablist keyboard behaviour per FR-2; speed and mode chips are native buttons with `aria-pressed`; `#replay-status`, `#map-readout`, `#telemetry-readout` and `#toast-region` are live/polite where appropriate (the map readout updates only on leg/alert changes, not on `timeupdate`); `#site-map` has title/desc text alternatives; canvases carry `role="img"` and an updated `aria-label`; the toast dismiss button is reachable; `:focus-visible` rings come from the existing token layer; `prefers-reduced-motion` disables toast/pulse transitions and CSS animations.
- **FR-13 Responsive layout.** At ≥1100px the map spans 5 and the telemetry panel 7 columns in the existing `.layout` grid; below 1100px each spans 12 and stacks map → charts. Replay controls wrap below 720px; the toast region caps at `calc(100vw - 32px)`. No horizontal page scroll at 360px; panels keep internal scrolling.
- **FR-14 Security and injection.** All API-derived strings (alert messages, actions, zones, scenario text) pass through `esc()` or `textContent`; chart labels and toast nodes are property/text assigned; no `innerHTML` with unescaped data; no `eval`/`new Function`; no new `http://`; the only new external script is the pinned Chart.js URL. No secrets, storage, cookies or analytics.
- **FR-15 No regressions and static-export compatibility.** Existing routers, response shapes, DB rows and `/media` Range behaviour are untouched. `app/` still imports no offline tooling (the new modules import only `app.config`, `app.perception`, `app.rules`). All reads remain idempotent GETs returning plain JSON with root-absolute URLs; no server state, writes or POST-only behaviour is added, so feature 14 remains possible.
- **FR-16 Deployed parity.** The same three static files and the additive `/api/scenarios` route run on the feature-11 Render service with no key and no build step. Chart.js and fonts load client-side; if a CDN is blocked, the page still functions with the documented fallbacks/tokens. The deployed acceptance checklist is run after feature 11's deploy.

## Non-functional requirements

- **Performance.** At most one extra per-leg fetch (telemetry) and one scenario fetch; `/api/telemetry` answers in milliseconds from 106 indexed rows. Charts hold 49 points on leg A and update with `update("none")` at the video's `timeupdate` rate (~4 Hz). Map updates are an SVG `transform` attribute. Replay uses the existing `timeupdate` event, not a new timer. No polling and no background work beyond playback.
- **Reliability.** Every new async surface (telemetry, scenarios, Chart.js) fails independently with a visible state; the rest of the dashboard, including video playback and captions, keeps working. Replay has explicit start/advance/stop/error transitions and cannot fire the same alert twice in a run.
- **Accessibility.** Keyboard operations for tabs, speed and source chips; live regions only for status/toasts; text alternatives for map and charts; colour is never the only signal (severity badges, labels, numeric readouts).
- **Security.** Pinned third-party script; escaped dynamic text; no data writes; no credentials; the map/charts never consume raw HTML. The new route exposes only deterministic demo data already derivable from `app/config.py` and `app/rules.py`.
- **Maintainability.** New JS is grouped into named sections (`maps`, `telemetry charts`, `replay`, `scenario feed`, `view tabs`) and reuses the existing `apiGet`, `esc`, `clock`, `offsetLabel`, `humanize`, `severityLabel` helpers. Chart configuration lives in one `makeChart` function; the scenarios endpoint is a thin router over one pure module.
- **Deployability.** No runtime package, build, environment variable or Render setting is added. Browser payload grows by the pinned Chart.js (~70 KB gzip) plus the hand-authored assets.

## Flow

1. `GET /` returns the extended `index.html`; the browser loads `styles.css`, pinned Chart.js and `app.js` (both deferred, in that order). Mission control is the visible tab.
2. `init()` runs the feature-9 loaders (summary, KPIs, legs, alerts, events, entities, search) plus the new view-tab, map, chart, replay and mode initialisers. Leg A is selected as before.
3. Leg selection fetches `/api/telemetry?leg=A` (cached) and `/api/alerts?leg=A` (already cached for the timeline). The map draws the flight path and active zone; the charts render altitude and battery series with cursors at 0.
4. `timeupdate` updates the timeline/progress/captions and now also moves the drone marker, advances both chart cursors, refreshes the numeric telemetry readout, and (only during replay) fires pending alert toasts.
5. Clicking "Replay patrol" at 10× starts leg A at 0 and plays; alerts at 0s fire immediately, later alerts fire as their offsets are crossed; on `ended` the player moves to leg B, then C; the last `ended` stops with "Replay complete."
6. Clicking "Simulated scenario" fetches `/api/scenarios` (7 rows), pauses no playback, hides the severity chips and renders the scripted feed with the no-footage note. The timeline/map/player keep reflecting real footage. Switching to "Real footage" restores the 14-alert feed, chips and counts.
7. "Experiments" and "How it works" switch the visible tab panel; no fetch occurs. Chart resize is applied when returning to Mission control. Leaving Mission control pauses playback and stops replay.
8. All new states render from committed data; no runtime LLM, ffmpeg or write occurs.

## Edge cases and error handling

- **Telemetry has null altitude/battery (CCTV legs).** Charts hide with "No flight telemetry for CCTV legs."; the map uses the fixed camera; replay still works over the leg's video.
- **Telemetry has a null/NaN x/y or route.** Skip that sample for the path/marker; if no usable sample remains, hide the marker and show "No telemetry for this leg."; zones and readout still render.
- **`/api/telemetry` fails.** Map keeps zones/leg highlight and its status shows the error with Retry; charts show the same error with Retry; captions/playback continue.
- **Chart.js CDN blocked or slow.** `window.Chart` is absent after load: charts show "Charts unavailable — Chart.js did not load." while the numeric readout (computed from telemetry rows) and the map keep working. No unhandled error appears.
- **No telemetry rows for a leg.** Empty state in both map status and charts; no division by zero in the cursor (guard on an empty x-scale).
- **Alert with null `leg`/`video_offset` in replay.** Skipped; counted as non-fireable, not an error. All committed real alerts have a frame/offset; the guard is defensive.
- **Multiple alerts in one 10× tick.** All pending alerts fire in ascending `video_offset`, then alert `id`; the toast stack caps at 3 but every alert still pulses its zone once.
- **User seeks during replay.** The marker/cursor jump; already-fired alerts do not repeat; alerts skipped by the seek are fired on the next replay run only.
- **User pauses during replay.** The video stays paused; replay remains armed and the Stop button/status stay visible; resuming continues firing from `currentTime`.
- **Replay start with no legs/real alerts.** Start is disabled with "Replay needs patrol footage and alerts."; no timer or toast.
- **Video error during a replay leg.** Replay stops, `playbackRate` resets to 1 and the player status shows the existing "Video unavailable" state.
- **Leaving Mission control or choosing simulated mode while replaying.** Replay stops cleanly (pause, speed reset, status), so audio/state never continues on a hidden tab.
- **Speed change while idle.** Only the next replay uses it; manual playback is unaffected, avoiding surprise speed changes.
- **Simulated endpoint fails.** The feed shows the error with Retry; switching back to Real restores the real feed immediately. No partial simulated rows are mixed in.
- **Switching modes repeatedly.** One cached scenario response is reused; the real feed re-fetches or re-renders; severity chips reset to All so a hidden filter never leaks across modes.
- **Empty scenarios response.** "No simulated scenarios available." in the feed; Real remains functional.
- **Very long scenario/alert text.** Existing clamps/wrapping apply; the toast wraps and remains dismissible; no horizontal overflow at 360px.
- **Tabs, reduced motion and keyboard.** Arrow/Home/End move and activate tabs; Escape is not needed (no popups); pulse/toast animations are omitted under reduced motion; focus rings remain visible.
- **Chart resize after a hidden tab.** Returning to Mission control calls `chart.resize()`; charts created while hidden are initialized only once the panel is visible or immediately resized on show, so canvases are never 0×0.
- **Deployed free-tier cold start.** Existing loading/Retry states cover the wait; Chart.js loading from the CDN is independent of the Render instance.

## Testing requirements

**Unit/contract — `tests/test_scenario_api.py` (new; TestClient, no browser)**
- `test_scenarios_contract`: `GET /api/scenarios` → `200`, JSON list, exactly 7 rows; every row has `{id, rule, severity, zone, ts, leg, video_offset, entity_id, frame_id, message, action, evidence_url, simulated}`, `simulated is True`, `leg is None`, `video_offset is None`, `evidence_url is None`, non-empty `message`/`action`, `severity` in `{critical, high, medium, low}`.
- `test_scenarios_cover_every_rule`: the rule set equals `{"after_hours_person","brief_person","after_hours_vehicle","multi_vehicle_burst","battery_low","altitude_out_of_band","loitering"}` and ids are unique.
- `test_scenarios_are_deterministic`: two calls return identical JSON; the order is stable (ts, then rule order).
- `test_scenarios_do_not_touch_real_data`: with the same app, `GET /api/alerts` contains no `simulated` field/rows and `/api/kpis` counts are unchanged (use the existing seeded fixture and assert the 2 alerts/keys before and after).
- `test_scenarios_work_without_db`: the route succeeds with the DB dependency path unavailable, because it uses no `get_conn` (assert it is not a `503` on an empty/missing DB fixture).
- `test_scenario_messages_are_rule_engine_output`: at least the after-hours person (`critical`, `main_gate`, "After-hours person at main gate, 00:00."), loitering (`medium`, 12s), battery low (`high`, 18%) and altitude (`high`, 130 m) rows match the rule engine's message prefixes.

**Source/contract — `tests/test_dashboard.py` (updated)**
- Extend `PANEL_IDS` with `view-tabs`, `tab-console`, `tab-experiments`, `tab-how`, `view-console`, `view-experiments`, `view-how`, `map-panel`, `site-map`, `map-readout`, `map-status`, `telemetry-panel`, `altitude-chart`, `battery-chart`, `telemetry-readout`, `telemetry-status`, `replay-controls`, `replay-start`, `replay-speed`, `replay-status`, `toast-region`, `alert-mode`, `mode-real`, `mode-simulated`, `alert-mode-note`.
- Extend `API_PATHS` with `/api/telemetry`, `/api/scenarios`; assert `app.js` contains `playbackRate`, `Chart`, `playbackCursor`, `requestAnimationFrame` is *not* required but `timeupdate` remains; assert no `http://`, `eval(`, `new Function`, `localStorage`, `sessionStorage`, `document.cookie`.
- Update `test_dashboard_script_allowlist`: allow exactly `https://cdn.tailwindcss.com`, `https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js` and `/static/app.js`; Chart.js and app.js both carry `defer`; Google Fonts remains the only stylesheet host.
- `test_dashboard_panels_have_states`: add the new state copy (`No flight telemetry`, `Charts unavailable`, `Replay stopped`, `Replay complete`, `No simulated scenarios`, `Not run yet`).
- `test_dashboard_views_and_map`: parse `index.html`; assert exactly one `role="tablist"`, three `role="tab"` buttons, three `role="tabpanel"` panels, default `aria-selected="true"` only on Mission control, the three `data-zone` groups, `telemetry-path`, `drone-marker`, `camera-marker`, and an SVG `role="img"` with title/desc.
- Keep `test_static_mount_does_not_shadow_api`, `test_dashboard_page_served`, `test_dashboard_assets_served`, `test_dashboard_is_self_contained` green with the new ids/scripts.

**Regression**
- `pytest -q` stays green. No existing API test changes; the committed DB is not modified; `app/main.py` only gains the scenarios router import/include. Feature-11 deploy tests still pass (no new runtime package, no build file, counts unchanged).
- Confirm `/api/scenarios` is additive: `GET /api/kpis` still reports 14 alerts / 550 detections / 22 entities / 106 frames / 22 events / 3 legs from the committed DB.

**Live acceptance (local, then deployed URL; headless or manual)**
- Open `/`: the console shows 3 view tabs, 3 map zones, 2 canvases, replay controls and the source switch; the DOM contains 14 real alerts and no console errors.
- Leg A at 0s → drone marker near `(8, 82)` and readout "Altitude 45 m · Battery 95%"; seek to 12s → marker near `(45, 50)`, readout 60 m/65%; play to ~20s → battery line is critical-red and the readout is below 20%.
- Leg B → no flight charts ("No flight telemetry for CCTV legs."), camera marker at center, `basement_exit` lit critical with 6 alerts; leg C → `main_gate` lit with 7 markers/alerts.
- Replay at 10× from A → toasts appear in ascending offset order across A, then B, then C; each toast once; the map pulses the right zone; the run ends with "Replay complete." Set 1× then 5× and confirm the player rate applies only to replay.
- Switch to "Simulated scenario" → exactly 7 rows, one per rule, all badged Simulated, no images, no seek; severity chips hidden; switch back → 14 real alerts and working severity filters.
- "Experiments" → two not-run-yet cards; "How it works" → pipeline diagram and rule list; Arrow keys/Home/End operate the tablist; leaving Mission control pauses playback/stops replay.
- Resize to 360px → no horizontal scroll; map and charts stack; toasts fit; keyboard reaches tabs, speed chips, mode chips, replay and toasts.
- Deployed URL (after feature 11): repeat the checks; DevTools shows Chart.js from the pinned URL and `/api/scenarios` returning 7 rows; Range-seeking still works.

## Implementation plan

1. **Scenario endpoint.** Add `SIMULATED_SCENARIOS` to `app/config.py`, implement `app/scenarios.py` and `app/routers/scenarios.py`, include it in `app/main.py`, and add `tests/test_scenario_api.py`. Verify: `pytest tests/test_scenario_api.py -q`; `curl /api/scenarios` shows 7 rows; `pytest -q` stays green.
2. **Views, shells and static panels.** Add the tablist/panels to `index.html`, the Experiments and How-it-works content, the static SVG site plan, replay/mode/toast markup, and the token-based CSS. Add the view-tab controller. Verify: `pytest tests/test_dashboard.py -q`; the page renders, tabs switch, no horizontal overflow at 360px.
3. **Map wiring.** Add the telemetry fetch/cache, leg selection hooks, path/marker rendering, zone lighting, readout and states. Verify: leg A marker at 0s/12s/end; leg B/C camera and correct lit zones; telemetry-failure state.
4. **Telemetry charts.** Add the pinned Chart.js tag, chart factory, cursor/threshold plugins, readout, CCTV/empty/error/no-Chart states, resize-on-show and teardown. Verify: both charts on A, cursor tracks playback, CCTV message on B, blocked-CDN fallback.
5. **Replay.** Add the replay state machine, speed chips, leg advance, alert crossing, toasts, zone pulse and stop conditions. Verify: 10× run fires toasts in order across A→B→C; no duplicates; stop/pause/seek/error paths.
6. **Simulated switch.** Add the source chips, scenario fetch/cache, simulated row renderer, note/count, severity-chip hiding and mode restoration. Verify: 7 rows ↔ 14 rows, no mixing, error + Retry, replay forces Real.
7. **Accessibility, responsive and acceptance.** Keyboard tablist/chips/toasts, reduced motion, 360/768/1440 layouts, full `pytest -q`, local acceptance checklist, then the deployed-URL checklist once feature 11 is live.

## Acceptance checklist

- [ ] `GET /api/scenarios` returns exactly 7 deterministic rows, one per rule, all `simulated: true`, no leg/offset/evidence URL; existing endpoints and DB counts are unchanged.
- [ ] Mission control, Experiments and How-it-works are real WAI-ARIA tabs with Arrow/Home/End keyboard support and only one visible panel.
- [ ] The site map renders all three zones and lights the current leg's zone and alert zones by highest severity; leg A shows the telemetry path and a marker that matches the telemetry sample at `currentTime`; B/C show a fixed CCTV camera.
- [ ] Altitude and battery charts render for leg A with a playback cursor, threshold lines and a numeric readout that track playback; CCTV legs show the no-flight-telemetry state; a blocked Chart.js CDN degrades with the readout intact.
- [ ] Replay at 1×/5×/10× advances A→B→C, fires each real alert exactly once in offset order with a toast and zone pulse, and stops cleanly with "Replay complete."/ "Replay stopped".
- [ ] The simulated switch shows exactly the 7 scripted rows with no seek/thumbnails and restores the 14 real alerts and severity filtering on switch-back; starting replay forces Real.
- [ ] Experiments shows two honest not-run-yet cards and no fabricated numbers; How-it-works shows the pipeline diagram, offline/online boundary and rule list.
- [ ] Every new async surface has loading, empty and error states with Retry; no new surface blanks or breaks an existing panel.
- [ ] All new controls are keyboard-reachable with visible focus, live regions are used only for status/toasts, map/charts have text alternatives, and reduced motion is respected.
- [ ] No horizontal page scroll from 360px to 1440px; map/charts/toasts reflow correctly.
- [ ] `pytest -q` is green, including the updated dashboard tests and the new scenario API tests; no feature-8/9/10/11 endpoint, test or committed row regressed.
- [ ] `app/` still imports no offline tooling and writes nothing to SQLite; all data endpoints remain GET/JSON with root-absolute URLs (feature 14 preserved).
- [ ] The same page works on the deployed feature-11 URL with no key or build step, and video Range seeking still works.
- [ ] Detection boxes remain absent (feature 13 unbuilt) and no accuracy is claimed.

## UI/UX

**Views.** A slim tab bar sits at the top of `<main>`: **Mission control** (default), **Experiments**, **How it works**. Mission control keeps the feature-9 top-to-bottom flow and adds one row after the playback pair:

1. **Top bar** — unchanged brand, "Patrol review" chip, API docs link.
2. **Header** — unchanged AI summary + four KPI cards.
3. **Playback (8/12) + Alert feed (4/12)** — the video panel gains a replay row under the timeline: `[Replay patrol] [1×|5×|10×] status`. The alert feed gains an `[Real footage | Simulated scenario]` segmented control above the severity chips and a one-line note in simulated mode.
4. **Site map (5/12) + Telemetry (7/12)** — map on the left (dark site plan, boundary, three labelled zones, dashed flight path, drone glyph or CCTV glyph, readout and legend); on the right, two compact charts stacked with a readout line above them.
5. **Frame search (8/12) + Event log (4/12)** — unchanged.
6. **Entities (7/12) + Chat (5/12)** — unchanged.
7. **Toasts** — fixed bottom-right, severity-badged, dismissible, max 3.

**Experiments tab.** A centred column of two cards, each with an experiment title, a two-line method summary, planned columns (fps/frames/VLM calls/caught; stateless/stateful visits) and a muted "Not run yet" pill. A footnote explains results are recorded by the experiment spike.

**How it works tab.** A two-column desktop layout: the inline-SVG pipeline (offline block on the left, online block on the right) and a text column with the seven-rule list (name, severity dot, one-line trigger), the caching note and the "no runtime LLM/ffmpeg" note.

**States.** Map: loading skeleton/status, no-telemetry, error + Retry. Charts: loading, no-flight-telemetry (CCTV), no data, Chart.js-missing, error + Retry. Replay: idle, running, stopped, complete, unavailable/error. Simulated feed: loading, 7 rows, empty, error + Retry. Every state uses the existing `.state`/`.skeleton` visual language.

**Responsive.** ≥1100px: map 5 / charts 7, all other panels as in feature 9; ≤1100px: every panel spans 12 and stacks (hero, playback, alerts, map, charts, search, events, entities, chat); ≥720px replay controls sit inline under the timeline, below 720px the button and speed chips wrap. Toasts cap at viewport width minus 32px.

**Tone.** Dark mission control; the map uses muted site-plan lines with severity only on alert zones and the accent only for the active zone/cursor; charts use the token palette; mono for clocks, offsets and numeric readouts; severity is always backed by a text label.

## Backend / API contract

**New route (additive):**

| Method | Route | Request | Response |
|---|---|---|---|
| GET | `/api/scenarios` | none | `200` JSON array of 7 objects |

Row shape (exactly the alert shape plus `simulated`, with null media/position):

```json
{
  "id": "sim-after_hours_person",
  "rule": "after_hours_person",
  "severity": "critical",
  "zone": "main_gate",
  "ts": "2026-06-13T00:00:00.000Z",
  "leg": null,
  "video_offset": null,
  "entity_id": null,
  "frame_id": null,
  "message": "After-hours person at main gate, 00:00.",
  "action": "Challenge the person at the zone and verify their authorization.",
  "evidence_url": null,
  "simulated": true
}
```

- No query parameters, auth, cookies or writes. No DB connection dependency; the route is deterministic and keyless.
- Errors: a Python-level failure would surface as FastAPI's `500` JSON; the UI renders any non-2xx `detail` with Retry. There is no 503-from-missing-DB path because the route does not read the DB.

**Existing routes consumed (unchanged):** `GET /api/legs` (zone/kind), `GET /api/alerts?leg=X` (timeline, replay, map lighting), `GET /api/telemetry?leg=X` (map path/marker, charts), `GET /api/alerts` (real feed), plus the feature-9 endpoints already in use. Media and Range behaviour are unchanged.

## Data model

Not applicable: no tables, columns, indexes or migrations. `/api/scenarios` computes its rows in-process from `app/config.py` through the pure rule engine and stores nothing; the committed `data/droneops.db` is not modified.

## Security considerations

- **XSS:** all scenario/alert text is escaped by `esc()` or assigned via `textContent`; chart labels/ticks are plain strings; map zone titles are static or built from config/API zone names with escaping; no `innerHTML` receives raw data; no `javascript:` URLs. `evidence_url` is omitted for simulated rows.
- **Third-party code:** one new pinned script, Chart.js 4.4.7 from jsDelivr, plus the existing Tailwind and Google Fonts CDNs. No SRI is added (the pinned exact version is the integrity control); a CDN failure degrades only charts. The source test keeps the allowlist exact.
- **Data exposure:** `GET /api/scenarios` exposes only the scripted demo cases already encoded in `app/config.py`/`app/rules.py`; no secrets, keys, filesystem paths or DB contents. The Render service stays keyless.
- **Read-only:** no new writes, uploads, shell, cookies, storage or analytics. The only POST remains feature 10's `/api/qa`.
- **Path/media safety:** unchanged; the map/charts never construct `/media` paths, and replay only uses the `video_url` returned by `/api/legs`.

## External services and cost/rate limits

- **Chart.js CDN** (`cdn.jsdelivr.net`, pinned `chart.js@4.4.7`, ~70 KB gzip) is the only new browser dependency. Free, keyless, cacheable; no server-side call. If unavailable, charts show a clear fallback and the rest of the dashboard works.
- **Existing CDNs** (Tailwind, Google Fonts) and the Render free-tier service are unchanged; the new UI adds no server work, no LLM call, no map API, no storage and no secrets. The scenarios route is CPU-trivial and stateless, so it does not affect Render's free-tier limits beyond normal request count.
- **No VLM/LLM/map-provider spend:** detection boxes are deferred until feature 13 proves accuracy; the Experiments tab shows no results until feature 13 runs.
