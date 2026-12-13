# 18 — telemetry-charts-fix

**Feature:** 18 · **Name:** telemetry-charts-fix · **Tier:** core · **Status:** implemented 2026-12-13 (deployed-URL verification pending)

## Overview

**Purpose.** Make telemetry a first-class, trustworthy surface: every patrol leg carries a complete 1 Hz series (timestamp, zone, position, altitude, battery, speed); the `/telemetry` page shows altitude, battery and speed charts for the selected leg with alert markers and a link to the matching video moment; the patrol map is removed; and charts load from a vendored Chart.js so the page works fully offline.

**Problem.** Three stacked defects, confirmed against the code and committed DB on `origin/main`:

1. **Charts fail offline on the deployed URL.** The deployed Render instance was last built from the pre-multipage dashboard (`e0e45c6`), which loads `chart.js@4.4.7` from `cdn.jsdelivr.net` (feature-12 decision). With the CDN blocked the page hits `if (!window.Chart)` and renders "Charts unavailable — Chart.js did not load." Current `main` already vendors `app/static/vendor/chart.umd.min.js` (4.4.7 UMD, 205,889 bytes, committed in `41c24cd`) and serves it correctly — the deploy simply predates it. No integrity hash or script-order bug exists.
2. **"Telemetry view shows no data."** `/telemetry` is an honest placeholder (feature 16, `pages/telemetry.html`) that makes no fetch; and on `/video`, `video.js` hides charts for `leg.kind !== "drone"`, so legs B and C render "No flight telemetry for CCTV legs."
3. **Legs B and C have no flight series.** `gen_telemetry.py` writes `altitude=NULL, battery=NULL` for CCTV legs (feature-3 contract). The committed DB has A=49 rows, B=34, C=23, all B/C flight values NULL. Telemetry is also frame-tied at 2 fps, not the ~1 sample/s the acceptance wants.

The patrol map (feature 12) is an inline SVG site plan that is no longer wanted and is the only consumer of the telemetry `x/y` path drawing, so it goes with this fix.

**Expected outcome.** `pytest` asserts `/api/telemetry` returns a complete series for **every** leg at ~1 sample/s (A 25, B 17, C 12 rows from the committed frames). `/telemetry` renders three charts for any leg from the vendored Chart.js, with click-to-video links and markers at battery/altitude alerts; a table fallback replaces any chart that cannot render. `/video` keeps its playback-synced altitude/battery charts (now working for B/C) and has no map. No VLM/LLM call is made, and the redeployed service serves every page with no network and no console errors.

## Scope

**Included**
- `app/config.py`: complete `TELEMETRY` profiles for legs B and C (hover path, 10–12 m altitude, slow battery drain) and a site-scale constant for derived speed. Leg A's path/altitude/battery waypoints, including the scripted low-battery dip, are unchanged.
- `app/db.py`: `speed REAL` column on `telemetry` (in `SCHEMA` and via `_add_missing_columns` for the existing committed DB).
- `scripts/gen_telemetry.py`: 1 Hz sampling (whole-second `video_offset` subset of the frame grid), speed derivation, stale-row cleanup, updated count validation.
- `app/routers/telemetry.py`: additive `speed` field in the response.
- `scripts/run_rules.py`: telemetry rules evaluated only for drone-kind legs, so the B/C observation hover cannot fire `altitude_out_of_band`; `app/rules.py` stays generic (simulated scenarios unaffected).
- Map removal: `app/templates/pages/video.html`, `app/static/js/video.js`, `app/static/styles.css`, `app/pages.py` description.
- Chart loading: `app/pages.py` loads the vendored Chart.js on `/video` and `/telemetry`; no CDN script anywhere.
- `/telemetry` page: rewritten `app/templates/pages/telemetry.html`, new `app/static/js/telemetry.js`, page-registry entry with script(s), page title/description.
- `/video` chart gating changed from "drone leg only" to "leg has usable samples"; x-axis range fixed to the leg duration so the playback cursor stays visible across the whole clip.
- Regenerated `data/droneops.db` (offline: `gen_telemetry --force`, then `run_rules`), plus the README's telemetry-row count line.
- Tests: `test_gen_telemetry.py`, `test_api.py`, `test_dashboard.py`, `test_deploy.py`, new run-rules gating assertion.

**Excluded**
- Any VLM/OpenRouter call. Telemetry regeneration and rule re-run are pure local computation; every `(rule, zone)` action is already cached in `alerts`, so `run_rules` makes zero writer calls.
- Interactive chart zoom (no `chartjs-plugin-zoom` is vendored; see design decisions) and any new browser dependency.
- A second map anywhere, new alerts or rules, detection boxes, reports, the RAG assistant.
- Changing leg `kind` values (`A=drone`, `B/C=cctv`), clip→leg mapping, zones, schedules, thresholds, or frame ingestion. B/C remain CCTV source footage that now carries a hovering-observation telemetry model.
- Runtime writes, new endpoints, auth, storage, cookies, analytics, or any new Python package.

**Constraints**
- No CDN for charts: `app/static/vendor/chart.umd.min.js` (Chart.js **4.4.7** UMD) is the only chart script, loaded with `defer` before `core.js`/the page script. Google Fonts remains the only third-party request and degrades to system fonts offline.
- Sampling stays frame-joined: every telemetry row copies `ts` verbatim from a real `frames` row, so `(leg, ts)` is exact and `/api/telemetry` still resolves `video_offset` through the existing LEFT JOIN.
- Determinism: identical config + frames ⇒ identical rows; no wall-clock reads.
- `app/` imports no offline tooling (no `scripts/`, ffmpeg, OpenCV, network).
- Runtime remains read-only over committed `data/`; all endpoints stay plain GET JSON (static-export friendly).
- Viewport 360–1440px+, no horizontal page scroll; design tokens from CLAUDE.md only.

**Dependencies on other features**
- **Feature 3 (telemetry-sim)** — the telemetry table, generator and scenarios exist. This feature supersedes two of its decisions: *one row per frame* becomes *one row per whole second*, and *CCTV legs carry NULL flight values* becomes *every leg carries the full series*. Its interpolation/validation helpers and exact-join requirement are kept.
- **Feature 12 (dashboard-wow)** — implemented; supplies the video charts, cursor/threshold plugins, replay/toasts and the map this feature removes. `features.md`'s "playback-cursor/seek sync and axis/zoom scaling" is addressed by the cursor-range fix and data-driven axes; zoom is excluded.
- **Feature 16 (multipage-dashboard)** — implemented; supplies the layout, page registry and page scripts. The `/telemetry` placeholder is replaced.
- **Feature 11 (deploy-render)** — implemented; the Render service must be redeployed from the merged `main` (manual deploy step). No deploy config changes.

## Assumptions and design decisions

- **Root cause is a stale deploy, not a code defect.** Current code vendors Chart.js and loads it with correct order and no integrity attribute; verified locally (200, `text/javascript`, `window.Chart.version === "4.4.7"`, script order `vendor → core → video`). The fix includes the vendor already in place plus an explicit redeploy/verification step; no CDN fallback is re-added.
- **1 Hz is a whole-second subset of the existing 2 fps frame grid.** Every leg's frames start at 0 s and step 0.5 s, so whole-second offsets always exist (A 0–24, B 0–16, C 0–11). Taking those frames gives 25/17/12 rows — 1.01/0.99/1.05 samples per second over the leg durations — while keeping the exact `(leg, ts)` join and the existing API shape. This avoids storing `video_offset` in `telemetry` and avoids breaking "timestamps line up with frame ts."
- **Hover model for B/C.** The brief says model B/C as the drone hovering at an observation point. The leg `kind` stays `cctv` (that describes the source footage; the leg tabs and other pages read it), but the telemetry series is a full hover: a short drift path around `(0.50, 0.50)`, altitude 10–12 m, and a slow battery drain that never reaches 20 %. Charts show this on every leg.
- **Speed is derived, not hand-tuned.** `SITE_SPAN_M = 120.0` maps the normalized 0–1 x/y space to metres. Speed at a sample = `|Δposition| × SITE_SPAN_M / Δt` against the previous sample; sample 0 uses the first path segment's rate. A's cruise becomes ~4.9–5.2 m/s; B/C drift ~0.07–0.1 m/s. This keeps speed consistent with position by construction and needs no extra waypoints.
- **Leg A's dip is kept exactly.** Its waypoints are unchanged and 14.0 s is a whole second, so the `battery_low` episode keeps `first_ts 07:10:14.000Z` and `duration_sec 10.0`. Its `frame_count` becomes 11 (one per second) instead of 21, so `run_rules` is re-run to keep the committed alert consistent with the data.
- **Telemetry rules are gated at the run-rules call site.** `evaluate_telemetry` stays pure and generic because `app/scenarios.py` feeds it scripted rows with `leg: "S"`. `scripts/run_rules.py` filters rows to `LEGS[leg]["kind"] == "drone"` before evaluation, so the 30–120 m band applies to the patrol flight, not the 10–12 m observation hover. B/C batteries stay above 20 % regardless, so no real alert is suppressed.
- **Map removal is complete, not hidden.** The SVG, drone/camera markers, path polyline, zone lighting, readout/legend, map-only JS (`renderMapChrome`, `renderMapTelemetry`, `mapZones`, `showMapError`, `severityRank`, `highestSeverity`, `pulseZone` and calls), map CSS and map panel ids all go. Replay toasts and the alert/timeline behaviour are preserved; only the zone pulse (a map effect) is dropped.
- **Markers are DOM overlay buttons with pixel mapping.** A Chart.js plugin would need a second plugin; instead each plot wrapper holds an absolutely positioned marker layer. After each chart render/resize, marker `left` = `chart.scales.x.getPixelForValue(alert.video_offset)` px. Markers are real `<button>`s (keyboard reachable, severity class, accessible name), so alert moments are reachable without a mouse. `battery_low` markers go on the battery chart; `altitude_out_of_band` markers on the altitude chart.
- **Chart click = video moment.** `/telemetry` charts enable `events: ["click"]` and an `onClick` that maps the pixel through `chart.scales.x.getValueForPixel`, then navigates to `DSA.videoLink(leg, offset)` (`/video?leg=X&t=…`). The video page keeps `events: []` (no accidental navigation from the player page).
- **No blank panels ever.** If `window.Chart` is missing or chart construction throws, that chart's box swaps its canvas for a sample table (Time / Altitude / Battery / Speed) and shows a one-line explanation. If a leg has no rows, the note says why (the series is generated offline by `scripts.gen_telemetry`). Missing individual metrics render "No … samples" inside that box.
- **Axis scaling fix.** Both pages set the x-axis `max` to the leg duration (from `/api/legs`), so the playback cursor remains visible in the last fraction of the clip; altitude/speed axes are data-driven (`max = max(sampleMax × 1.25, floor)`), battery stays 0–100. Threshold lines draw only when inside the visible range.

## User stories

- **US-1 (reviewer, every leg):** As a reviewer I open `/telemetry` and see altitude, battery and speed for the selected leg, whichever leg it is. *Acceptance:* leg A shows ~25 points on each chart; legs B and C show their hover series (10–12 m, slow drain, near-zero drift speed); the summary line names the leg, zone and sample rate.
- **US-2 (reviewer, leg selection and links):** As a reviewer I can switch legs and share the view. *Acceptance:* leg chips update the charts and write `?leg=` with `history.replaceState`; `/telemetry?leg=B` opens on basement exit; aliases `leg2`/`B` resolve as on `/video`.
- **US-3 (reviewer, alert context):** As a reviewer I can see where battery/altitude alerts fired. *Acceptance:* the battery chart shows one critical marker at 00:14 on leg A (the scripted dip); clicking it opens `/video?leg=A&t=14.0`; a leg with no telemetry alerts shows no markers, not an error.
- **US-4 (reviewer, jump to footage):** As a reviewer I can get from any chart moment to the video. *Acceptance:* clicking anywhere in a chart opens `/video` for that leg at the clicked offset; the page header link opens the leg at 00:00; marker buttons are Tab-reachable.
- **US-5 (reviewer, offline):** As a reviewer on a laptop with no network I still get charts. *Acceptance:* with no network, all scripts load from `/static`, charts render, no JavaScript error appears; only the font stylesheet request fails and typography falls back.
- **US-6 (reviewer, video page):** As a reviewer the `/video` page no longer shows a site map, and its charts work on every leg. *Acceptance:* no `#map-panel`/`#site-map` markup, no map code or CSS; leg B/C charts show the hover series with a working cursor; threshold lines and the readout remain.
- **US-7 (developer):** As the developer I can prove the contract with `pytest` and one live check. *Acceptance:* tests assert per-leg `/api/telemetry` completeness and ~1 sample/s, no map ids, vendored-only chart scripts, the `/telemetry` panels and fallback code; `pytest -q` is green; the redeployed URL renders offline-capable charts and Range seeking still works.

## Functional requirements

- **FR-1 Vendored Chart.js only.** `app/static/vendor/chart.umd.min.js` (pinned Chart.js 4.4.7 UMD) is the sole chart script. `app/pages.py::_scripts` loads it with `defer` for both `video` and `telemetry` pages, before `js/core.js` and the page script. No page HTML references `cdn.jsdelivr.net`, `cdn.tailwindcss.com` or any other script host. `tests/test_dashboard.py` asserts this exact policy and order.
- **FR-2 Data model and API.** `app/db.py` adds `speed REAL` to the `telemetry` DDL and to the additive-column migration (`_add_missing_columns(conn, "telemetry", {"speed": "REAL"})`). `GET /api/telemetry[?leg=]` adds `speed` to its SELECT and response; all existing fields (`leg, ts, video_offset, x, y, lat, lon, altitude, battery, zone`) keep their names and shapes. `video_offset` still comes from the exact `(leg, ts)` frame join.
- **FR-3 1 Hz generation.** `scripts/gen_telemetry.py` builds telemetry only for frames whose `video_offset` is a whole second (tolerance 0.01 s), preserving the frame's `ts` verbatim. It upserts rows and, in the same transaction, deletes rows for that leg whose `ts` is not in the new set (so re-running converges from the old 2 fps data). The post-write count check compares against the sampled frame count. `lat`/`lon` stay NULL; all values round to 3 decimals.
- **FR-4 Per-leg scenarios.** `TELEMETRY` gains full profiles for B and C (paths, altitude, battery) with the values in *Backend / API contract* below; A is unchanged. Every leg's rows carry non-NULL `x, y, altitude, battery, speed, zone`; B/C altitude stays within 10–12 m and battery above 20 %.
- **FR-5 Speed derivation.** `SITE_SPAN_M = 120.0` in `app/config.py`. `speed(sample n) = round(hypot(Δx, Δy) × SITE_SPAN_M / Δt, 3)`; `Δt` is the difference between consecutive sample `video_offset`s (1.0 s on this grid); sample 0 uses the first path segment's rate over its full segment length. The computation is a pure function of the leg scenario and the sample offsets.
- **FR-6 Rules gating.** `scripts/run_rules.py` passes only drone-kind legs' telemetry rows to `evaluate_telemetry`. `app/rules.py` is unchanged. Re-running rules produces the same 12 alerts and 29 events; only `battery_low.frame_count` changes to 11; no `battery_low`/`altitude_out_of_band` alert exists for `basement_exit` or `main_gate`.
- **FR-7 Map removal.** `video.html` has no `#map-panel`, `#site-map`, `#map-readout`, `#map-status`, `#map-legend`, `#telemetry-path`, `#drone-marker` or `#camera-marker`. `video.js` has no map section and no calls to it; `showTelemetryError` replaces the map/telemetry dual error path; `fireDueAlerts` keeps toasts and drops `pulseZone`. `styles.css` has no `.map-*`, `.site-*` or map-id selectors; the telemetry panel spans 12 columns below the player. `app/pages.py`'s video description no longer mentions a site map. Replay, timeline, captions, leg tabs and the telemetry charts keep working.
- **FR-8 Video-page charts.** `renderChartsForLeg` renders for any leg with finite `video_offset` and non-NULL `altitude`/`battery`, regardless of `kind`; a leg with no usable samples shows "No telemetry samples for this leg." The x-axis `max` is the leg's `duration_sec`; altitude/speed-style y-ranges are data-driven (battery fixed 0–100); the playback cursor, threshold lines and readout are preserved. Missing `window.Chart` keeps the note plus numeric readout (not blank).
- **FR-9 `/telemetry` markup.** The page contains `#telemetry-page`, `#telemetry-legs` (chips), `#telemetry-summary`, three chart boxes each with a plot wrapper, canvas and marker layer (`#telemetry-altitude-chart`, `#telemetry-battery-chart`, `#telemetry-speed-chart` and `…-markers`), `#telemetry-note`, `#telemetry-status`, and `#telemetry-video-link`. Canvases carry `role="img"` with leg-specific `aria-label`s. The registry entry uses page script `js/telemetry.js`.
- **FR-10 `/telemetry` behaviour.** On load read `?leg=` (via `DSA.resolveLeg` after `/api/legs`), fetch `/api/telemetry?leg=X` and `/api/alerts?leg=X`, and render three line charts over `[0, duration_sec]` seconds with token colours (altitude `#38BDF8`, battery `#34D399` with red segments below 20, speed accent), mono ticks, no tooltips/legend. `battery_low` alerts with finite `video_offset` place marker buttons on the battery chart; `altitude_out_of_band` on the altitude chart (pixel-mapped via the chart's x scale, repositioned on resize). Marker click and chart click navigate to `DSA.videoLink(leg, offset)`; `#telemetry-video-link` navigates to the leg at 0. Leg changes destroy/recreate charts, update `?leg=` and refetch. `#telemetry-summary` reads e.g. `Leg A · Perimeter street · 25 samples · 1.01 Hz`.
- **FR-11 Fallback rendering.** If `window.Chart` is absent or constructing any chart throws, that chart box hides the canvas and renders a `<table>` of samples (Time, Altitude, Battery, Speed — formatted via `DSA.shortOffset` and rounded values) with a visible "Chart unavailable — showing samples." line. Individual missing metrics render "No altitude samples" / "No battery samples" / "No speed samples" inside the box. No state leaves a panel blank, and one chart failing never removes the other two.
- **FR-12 States.** Loading: `#telemetry-status` "Loading telemetry…" with `aria-busy`. Empty: `#telemetry-note` "No telemetry rows for leg X. Rebuild the series offline with `python -m scripts.gen_telemetry`." API error: `#telemetry-status` shows the API `detail` with Retry; charts are replaced by the note/table, not a crash. Alert-fetch error: charts still render; markers are omitted and the status says alert markers are unavailable. All API-derived text is escaped/property-assigned.
- **FR-13 Keyboard and accessibility.** Leg chips and markers are native buttons with `aria-pressed`/accessible names; `#telemetry-video-link` is a normal link; charts have text alternatives and the table fallback; `:focus-visible` rings and reduced-motion behaviour come from the existing token layer; focus is never trapped.
- **FR-14 Tests.** `pytest` asserts, over the committed DB, that every leg has telemetry and `rows / duration_sec ∈ [0.8, 1.2]`, with non-NULL `timestamp/zone/x/y/altitude/battery/speed`; generator tests assert 1 Hz counts, stale-row removal, B/C profiles and the retained dip; API tests assert the added `speed` key; dashboard tests assert no map ids/code/CSS, the vendored script policy/order, the `/telemetry` panels, fallback source and state copy; run-rules tests assert no B/C telemetry alerts.
- **FR-15 No regressions.** Other endpoints, media Range behaviour, static-export compatibility, runtime read-only/no-key/no-ffmpeg stance and committed frame/detection/entity/event/alert counts are unchanged. `data/droneops.db` is regenerated offline and committed as part of implementation (not this spec task).
- **FR-16 Deployed parity.** After merge, redeploy Render from `main` and verify on the URL: `/telemetry` and `/video` load Chart.js from `/static/vendor/…` only (no CDN request), every leg shows data, no console errors offline, and Range seeking still returns 206.

## Non-functional requirements

- **Performance.** `/api/telemetry` shrinks from 106 to 54 rows; charts hold at most 25 points; rendering is one fetch per leg plus one alerts fetch, no polling, no timers. Marker repositioning happens only on chart resize/leg change.
- **Reliability.** Telemetry, alerts, Chart.js and each chart fail independently with a visible state; the rest of the page keeps working. One malformed row is skipped by the sample filter, not fatal.
- **Accessibility.** Native controls, text alternatives for every canvas, a keyboard path to each alert moment and to the video, status live regions, colour never the sole signal (severity classes plus text/aria labels).
- **Security.** No CDN script; all dynamic text escaped/property-assigned; `?leg` is resolved against known leg ids; no `eval`/`new Function`; no storage, cookies, analytics or new network surface.
- **Maintainability.** Scenario numbers live in `app/config.py`; chart construction and the marker overlay are one small set of functions per page; the generator stays pure and unit-testable; no duplicated clock/escape helpers (uses `DSA`).
- **Deployability.** No build step, no new Python or browser dependency, no Render setting; the vendor file is committed; Google Fonts remains the only external request and degrades gracefully.

## Flow

1. **Offline rebuild (developer, once):** `python -m scripts.gen_telemetry --force` → writes 25/17/12 whole-second rows with speed, deletes stale half-second rows; `python -m scripts.run_rules` → 12 alerts/29 events rebuilt with cached actions (zero LLM calls), `battery_low.frame_count = 11`; commit `data/droneops.db`.
2. `GET /telemetry?leg=B` → `render_page("telemetry")` serves the new fragment with `vendor/chart.umd.min.js`, `core.js`, `telemetry.js` (deferred, in order).
3. `telemetry.js` fetches `/api/legs`, resolves `B`, fetches `/api/telemetry?leg=B` and `/api/alerts?leg=B`, renders the summary, three charts and any markers, and wires click-to-video navigation.
4. Switching legs destroys the charts, refetches that leg, updates `?leg=` and repositions markers.
5. `GET /video` renders without the map; selecting a leg fetches its telemetry and renders the altitude/battery charts with a cursor driven by `timeupdate` for A, B and C.
6. No network beyond the same-origin API and Google Fonts; no runtime LLM, ffmpeg or SQLite write.

## Edge cases and error handling

- **Old 2 fps telemetry rows still in the DB.** Re-running the generator deletes that leg's off-grid rows in the same transaction; a test seeds a half-second row and asserts removal.
- **Non-2 fps frame grid (future ingest change).** Whole-second selection is by offset tolerance, not index parity; a leg with no whole-second frames fails the leg with a clear message instead of writing zero rows.
- **Telemetry row with a NULL/NaN metric.** That metric's chart filters it out; if none remain for a metric, the box shows "No … samples"; the sample table lists all rows it can format.
- **Alert without `leg`/`video_offset` (telemetry alerts lack footage offsets by design).** No marker is drawn for it; no error.
- **Several alerts at one offset.** Each marker renders; duplicate left positions are allowed (severity classes differ).
- **`window.Chart` missing or a chart throws.** Per-chart try/catch shows the sample table; the readout and other charts stay.
- **`/api/telemetry` empty or failing.** Empty → explanatory note naming the offline generator; failure → error + Retry; neither blanks the page.
- **Unknown/absent `?leg`.** Falls back to the first leg; canonicalised on the next chip click.
- **Chart hidden or 0×0 on first render.** Charts are created after the panel is laid out; on resize the marker positions are recomputed; `maintainAspectRatio: false` with a fixed plot height.
- **Leg A's battery dip.** The cursor at the very end of playback stays on-chart because the x-axis max is the leg duration (24.704 s), not the last sample (24.0 s).
- **Offline laptop.** Fonts fail over to system stacks; scripts are same-origin; no JS error and every chart renders.
- **Stale Render deploy.** The redeploy step is mandatory; verification checks the Network panel shows `/static/vendor/chart.umd.min.js` and no jsDelivr request.

## Testing requirements

**`tests/test_gen_telemetry.py` (updated + new)**
- `test_interp` / `test_interp_path` / malformed-waypoint tests: unchanged.
- `test_battery_crossing`: whole-second offsets 0…24; first offset below 20 is still 14.0.
- `test_row_build_drone`: A at 12.0 → x 0.45, y 0.50, altitude 60.0, battery 41.5, speed ≈ 4.891, zone/None fields unchanged.
- `test_row_build_cctv`: B at 0.0 → x 0.50, y 0.50, altitude 11.2, battery 96.0, speed ≈ 0.071, zone `basement_exit`.
- `test_full_generation`: seeded 10/8/6 frames → 5/4/3 rows (whole seconds), every row joins exactly one frame, every leg has non-NULL altitude/battery/speed, `lat/lon` NULL.
- `test_sample_rate`: for each seeded leg, `count / duration` within 0.8–1.2.
- `test_stale_rows_removed`: insert a 0.5 s telemetry row, re-run, it is gone; ids of surviving rows are stable.
- `test_rerun_idempotent`, `test_leg_filter`, `test_new_frame_added`, `test_no_frames`, `test_invalid_leg`: adjusted counts, same guarantees.
- `test_schema_and_upsert`: `speed` column present via `init_db` and via `_add_missing_columns` on a telemetry table created without it.

**`tests/test_api.py` (updated)**
- `TELEMETRY_KEYS` gains `speed`; the seeded `_add_telemetry` writes altitude/battery/speed for every leg.
- `test_telemetry`: every returned row has the full key set; `?leg=B` rows carry non-NULL altitude/battery/speed; unknown leg → `[]`; ordering by `ts` preserved.

**`tests/test_dashboard.py` (updated)**
- `PANEL_IDS`: `/video` = `player`, `timeline`, `altitude-chart`, `battery-chart` (no `site-map`); `/telemetry` = `telemetry-page`, `telemetry-legs`, `telemetry-altitude-chart`, `telemetry-battery-chart`, `telemetry-speed-chart`, `telemetry-status`, `telemetry-note`.
- No map: `/video` HTML contains none of the map ids; `video.js`/`styles.css` contain no map symbols; `pulseZone` absent.
- Script policy: `/telemetry` sources are exactly `[/static/vendor/chart.umd.min.js, /static/js/core.js, /static/js/telemetry.js]`; no CDN script on any page; vendor file served 200 as JavaScript.
- States: the new copy ("No telemetry rows", "No … samples", "Chart unavailable") plus the retained "Charts unavailable"; `aria-busy` present on the telemetry page.
- Deep links: `telemetry.js` reads `params.get("leg")` and uses `updateParams`; only `video.js` seeks a player (unchanged guard).
- Placeholders: `/report` still placeholder; `/telemetry` is no longer a placeholder and no longer asserted as static.

**`tests/test_deploy.py` (updated)**
- `EXPECTED_COUNTS["telemetry"] = 54`.
- New `test_committed_telemetry_is_complete`: opens `data/droneops.db`; per leg asserts A=25, B=17, C=12 (or `count / LEGS[leg]["duration_sec"]` in 0.8–1.2), non-NULL `ts/zone/x/y/altitude/battery/speed`, and exactly one matching frame per row.

**`tests/test_run_rules.py` (extended)**
- Seed leg B (or C) telemetry at 10–12 m/96 % plus entities; run rules; assert no `battery_low`/`altitude_out_of_band` alerts for that zone while entity alerts still fire.
- Existing tests keep passing; the action cache still means zero writer calls.

**Manual acceptance (local, then deployed)**
- `pytest -q` green; run the two offline commands; `/api/telemetry` shows 25/17/12 rows with speed.
- Browser, network throttled to Offline after load (or DevTools offline): `/telemetry` renders three charts per leg, markers at 00:14 on A, chart click opens `/video?leg=A&t=…`, fallback table appears when the vendor script is blocked (simulate by renaming the response), no JS errors.
- `/video` has no map; B/C charts show the hover series; the cursor reaches the end of the clip.
- Redeploy `main`; on the deployed URL confirm the vendor script (no jsDelivr), all three `/telemetry` legs, and `Range: bytes=0-1023` → 206.

## Implementation plan

1. **Schema + config + generator.** Add `speed` to the DDL/migration; extend `TELEMETRY` for B/C and add `SITE_SPAN_M`; change sampling to whole seconds, derive speed, clean stale rows. Verify: `pytest tests/test_gen_telemetry.py -q`.
2. **Regenerate data + rules.** Run `gen_telemetry --force` then `run_rules`; verify 54 telemetry rows, 12 alerts/29 events, `battery_low.frame_count=11`, no B/C telemetry alerts; update `test_deploy.py` counts. Verify: committed-DB tests.
3. **API speed field.** Add `speed` to the router SELECT; update `test_api.py`. Verify: `pytest tests/test_api.py -q`.
4. **Map removal.** Delete the map markup, JS section/calls, CSS and description; update `test_dashboard.py` to assert absence. Verify: `pytest tests/test_dashboard.py -q`; manual `/video` check.
5. **Video charts for all legs + axis fix.** Change the gate, x-axis max and y scaling; keep cursor/thresholds/readout. Verify: A/B/C charts in the browser and the retained state copy.
6. **`/telemetry` page.** Add the fragment, registry entry/script loading, `telemetry.js` (fetch, leg chips, three charts, markers, click-to-video, summary), fallback tables and states; update dashboard tests. Verify: `pytest -q`, local browser checks per leg, offline/fallback simulation.
7. **Acceptance and deploy.** Full `pytest -q`; run the manual checklist; merge and redeploy Render from `main`; verify the deployed URL (vendor script, all legs, no console errors, Range 206). Update the README telemetry-row count (106 → 54).

## Acceptance checklist

- [ ] `GET /api/telemetry` returns rows for **every** leg, each with timestamp, zone, x/y, altitude, battery and speed; per-leg counts are 25/17/12 (≈1 sample/s within 0.8–1.2).
- [ ] Legs B and C model a hover: altitude stays in 10–12 m, battery drains slowly above 20 %, position drifts slightly around `(0.5, 0.5)`.
- [ ] Leg A keeps its scripted low-battery dip (first below 20 % at 14.0 s) and the committed `battery_low` alert remains one episode with `frame_count = 11`.
- [ ] `/telemetry` shows altitude, battery and speed charts for the selected leg, a leg selector, and a summary with leg, zone and sample rate.
- [ ] Battery alerts mark the battery chart and altitude alerts the altitude chart; clicking a marker or a chart opens `/video` at that leg and offset; the header link opens the leg at 00:00.
- [ ] If Chart.js fails or a chart throws, a sample table (Time/Altitude/Battery/Speed) renders in that panel — never a blank panel.
- [ ] A leg with no rows shows an empty state that says telemetry is generated offline by `scripts.gen_telemetry`.
- [ ] The patrol map is completely gone: no SVG/panel/markers/readout/legend, no map JS or CSS, and `/video` still plays, seeks, captions, replays and toasts.
- [ ] `/video` charts render for all three legs; the playback cursor stays visible to the end of the clip.
- [ ] Chart.js loads only from `app/static/vendor/chart.umd.min.js` on both pages; no page loads a CDN script; the page works with no network and no JavaScript console error.
- [ ] `pytest -q` is green, including updated telemetry, API, dashboard, deploy and run-rules tests.
- [ ] `app/` still imports no offline tooling; runtime stays read-only, keyless and free of VLM/ffmpeg calls; all endpoints remain GET/JSON.
- [ ] The merged `main` is redeployed; the deployed URL serves the vendored script, all legs' charts, and HTTP Range video seeking (206).

## UI/UX

**`/telemetry` page.** A full-width mission-control panel: header row with the "Flight" eyebrow, `Telemetry` heading, and leg chips (`A · Drone · Perimeter street`, `B · CCTV · Basement exit`, `C · CCTV · Main gate`); a mono summary line (`Leg A · Perimeter street · 25 samples · 1.01 Hz`); three stacked chart boxes, each with a small mono label (`Altitude · m`, `Battery · %`, `Speed · m/s`), a plot (fixed ~132 px height, dark grid `#24304A`, muted mono ticks), and the alert marker layer; a muted note line; and an "Open this leg in the video" link. Markers use severity colours and are small vertical ticks/buttons with tooltips (`Low battery · 00:14`). Chart click target is the whole plot; the pointer becomes `crosshair`.

**States.** Loading (status line + reserved chart height), empty (explanatory note), per-metric empty, chart-unavailable table fallback, API error + Retry, alert-error note. No state shows an empty bordered box with no content.

**`/video` page.** The map column is gone; the player panel spans the row and the telemetry charts follow full width. Nothing else moves. Charts on B/C show the hover series; the cursor is visible throughout playback.

**Responsive.** 360–1440px+, no horizontal page scroll; chart boxes and marker layers size with their container (markers reposition on resize); leg chips wrap; charts stay readable at 360px (short offset ticks, 10 px mono labels).

**Tone.** Dark mission control, existing tokens only: bg `#0B1220`, panel `#121A2B`, border `#24304A`, text `#E6EDF7`, muted `#8CA0BF`, accent `#38BDF8`; severity colours for markers; mono for timestamps, offsets and readouts. No new colours or fonts.

## Backend / API contract

**`GET /api/telemetry` (existing route, additive field).**

| Method | Route | Request | Response |
|---|---|---|---|
| GET | `/api/telemetry` | optional `?leg=A\|B\|C` | `200` JSON array, ordered by `leg, ts` |

```json
[
  {
    "leg": "A",
    "ts": "2026-06-12T07:10:00.000Z",
    "video_offset": 0.0,
    "x": 0.08, "y": 0.82,
    "lat": null, "lon": null,
    "altitude": 45.0, "battery": 95.0,
    "speed": 4.891,
    "zone": "perimeter_street"
  }
]
```

- Unknown leg → `[]`; database unavailability keeps the existing router-level JSON error; no auth, writes or new query parameters.
- Other endpoints (`/api/legs`, `/api/alerts`, `/api/kpis`, frames, entities, events, QA, media) are unchanged.

**Scenario values (new/changed config).**

```python
SITE_SPAN_M = 120.0

TELEMETRY = {
    "A": {  # unchanged: path, altitude 45→60→35, battery 95→…→dip 18 at 14 s→10
        "path": [(0.0, 0.08, 0.82), (12.0, 0.45, 0.50), (24.704, 0.90, 0.18)],
        "altitude": [(0.0, 45.0), (12.0, 60.0), (24.704, 35.0)],
        "battery": [(0.0, 95.0), (10.0, 65.0), (14.0, 18.0), (24.704, 10.0)],
    },
    "B": {  # hover: small drift, 10–12 m, slow drain
        "path": [(0.0, 0.500, 0.500), (8.5, 0.504, 0.497), (17.216, 0.501, 0.503)],
        "altitude": [(0.0, 11.2), (8.5, 10.6), (17.216, 11.8)],
        "battery": [(0.0, 96.0), (17.216, 93.5)],
    },
    "C": {
        "path": [(0.0, 0.500, 0.500), (5.5, 0.497, 0.503), (11.433, 0.503, 0.498)],
        "altitude": [(0.0, 10.4), (5.5, 11.9), (11.433, 10.8)],
        "battery": [(0.0, 95.0), (11.433, 93.2)],
    },
}
```

## Data model

- `telemetry` gains `speed REAL` (nullable for compatibility; every regenerated row is non-NULL). Same key `UNIQUE (leg, ts)`, same index `idx_telemetry_leg_ts`.
- Row counts change from 106 to **54** (A 25, B 17, C 12), all at whole-second `video_offset`s. Existing rows for half-second offsets are deleted by the generator.
- `alerts`: 12 rows remain; `battery_low.frame_count` changes 21 → 11; `first_ts`/`last_ts`/`duration_sec` are unchanged. `events` unchanged (29).
- No other table, index or migration changes. The committed `data/droneops.db` is regenerated offline and committed; the runtime never writes.

## Security considerations

- **XSS:** every API-derived string (zone, messages, marker labels, status text) is escaped with `DSA.esc` or assigned via `textContent`; the fallback table is built with text nodes; no `innerHTML` receives API data; no `javascript:` URLs; links are `DSA.videoLink` output with a resolved leg and numeric offset.
- **Third-party code:** Chart.js 4.4.7 is vendored and same-origin; no CDN script; no SRI needed for a committed file; Google Fonts is CSS-only and degrades.
- **Input handling:** `?leg` is resolved against known ids (`resolveLeg`), never used directly in a URL or query string; all filters remain server-side bind parameters.
- **Read-only:** no writes, uploads, storage, cookies, analytics, credentials or new outbound calls; the Render service stays keyless.

## External services and cost/rate limits

- **None added.** No VLM/LLM call this feature; telemetry regeneration is local arithmetic and `run_rules` uses cached actions (zero writer calls). Chart.js is vendored, so offline use works; the only external request left is Google Fonts, which falls back to system fonts.
- **Render free tier:** unchanged service, no new setting or package; the redeploy is a normal deploy of the merged `main`.
