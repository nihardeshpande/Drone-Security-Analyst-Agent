# 09 — dashboard-core

**Feature:** 9 · **Name:** dashboard-core · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Replace the feature-8 placeholder page with the single-page "mission control" dashboard that turns the committed SQLite data into the seven core must-haves: a header with an AI summary and KPI cards, a video player with a severity-marked timeline and synced captions, an alert feed with evidence and recommended actions, the assignment-format event log, a frame search (time range, object chips, FTS5 free text), entity cards, and a chat box with suggested-question chips.

**Problem.** Feature 8 exposes every dataset as plain JSON, but `GET /` still serves a 29-line placeholder. A reviewer cannot see the patrol, jump to an alert, read a caption at a moment, filter frames, or inspect an entity without calling endpoints by hand. The dashboard is also the delivery surface for features 10 (chat), 11 (deploy) and 12 (wow), so its shell, state handling and API wiring must be stable now.

**Expected outcome.** `uvicorn app.main:app`, then `http://127.0.0.1:8000/` renders all seven must-haves from the committed DB with no key, no build step and no backend change beyond a `/static` mount. Every async panel has loading, empty and error states; every control is keyboard-reachable; clicking an alert row or timeline marker switches to the alert's leg and seeks the video to its `video_offset`; the caption panel tracks `currentTime`; the frame search composes the leg, time-range, object-chip and FTS5 filters; the chat box posts to `/api/qa` and renders its `501` as a readable error until feature 10 lands.

## Scope

**Included**
- `app/static/index.html`: the full dashboard shell (replaces the placeholder), semantic landmarks, panel structure, stable ids, Google Fonts links, Tailwind CDN, inline SVG, `/static/styles.css` and `/static/app.js`.
- `app/static/styles.css`: the design-token layer (`#0B1220` bg, `#121A2B` panel, `#24304A` border, `#E6EDF7` text, `#8CA0BF` muted, `#38BDF8` accent, severity colours, Inter + JetBrains Mono, 10px radius) and every component/state style.
- `app/static/app.js`: vanilla JS (no framework, no build), the fetch layer, panel renderers, playback/timeline/caption sync, alert filtering and seeking, frame search, entity cards and chat.
- `app/main.py`: one additive change — mount `StaticFiles` at `/static`; `GET /` keeps serving `index.html`. No router, query, schema or data change.
- `tests/test_dashboard.py`: page shell, static-asset serving, endpoint-reference, panel-id and mount-precedence tests.

**Excluded**
- Any SQLite schema, query, router, response-shape or data change. The dashboard consumes the feature-8 contract verbatim.
- Real Q&A behaviour (feature 10, unbuilt): the chat panel is wired to `POST /api/qa` and renders the current `501 {"detail": …}` as an error bubble. Feature 10 changes the backend, not this panel's contract.
- Patrol map, telemetry charts, replay mode, detection boxes, simulated-scenario switch, Experiments/How-it-works tabs (feature 12) — no Chart.js, no map, no replay controls here.
- Static export / offline fallback (feature 14); no dumped JSON, no localStorage, no service worker.
- Authentication, CORS, pagination, routing, a frontend framework, a CSS build, a bundler, npm, TypeScript, tests that execute the DOM in CI.
- Loading Tailwind, Chart.js or any code beyond the dashboard assets; no analytics, no cookies, no external APIs.

**Constraints**
- The app remains read-only and keyless: the dashboard calls only the documented `GET /api/*`, `POST /api/qa` and `/media/*` routes.
- No build step: the three static files are hand-authored and served as-is; plain ES2020 JavaScript in one file; no modules, bundling or transpilation.
- All data-derived text is inserted with `textContent`/property assignment (or a single `escapeHtml` helper for interpolated templates); API strings never reach `innerHTML` unescaped.
- All data timestamps are UTC ISO-8601 strings from the API; the UI never fabricates a date. Clock labels are `HH:MM:SS`; offsets are `MM:SS.s`.
- The dashboard is deterministic for a given DB: no wall-clock display, no random ids, no locale-dependent date formatting.
- Viewport: usable from 360px to 1440px+ with no horizontal page scroll; panels scroll internally.
- Runtime dependencies stay `requirements.txt` only (feature 8 already provides FastAPI/uvicorn); the browser assets add no Python package.

**Dependencies on other features:** Feature 8 (`app/main.py`, all `/api` routers, `/media`) — implemented and merged on this feature's base branch `feature/08-rest-api` (feature 8 is not yet merged into `main`, so this branch is cut from `feature/08-rest-api`, not `main`). Features 4–6 supply the rows behind the endpoints and are merged. Feature 10 is an **unbuilt dependency** for chat answers only: the panel ships wired, showing the 501 error. Feature 12 is a later consumer of the shell.

## Assumptions and design decisions

- **Vanilla JS, one file.** The dashboard is a small data-rendering app; a framework or Alpine.js would add a runtime/CDN and indirection without removing work. One `app.js` with small render functions is the simplest thing that satisfies all seven must-haves.
- **Tailwind CDN for shell layout, custom CSS for the design system.** CLAUDE.md names Tailwind CDN; the shell uses utility classes for grid/spacing. Every component, severity colour, timeline marker and state is styled in `styles.css`, so (a) dynamic classes created by JS never depend on Tailwind's JIT scan and (b) the page stays legible if the CDN is slow or blocked. Chart.js is not loaded because feature 9 has no charts.
- **The dashboard is a view, not a second API.** It performs no joins and no derived summaries beyond formatting. The only client-side join is the caption lookup: the leg's frames are fetched once from `/api/frames/search?leg=X` and the latest `video_offset <= currentTime` is shown.
- **Alert feed is global; the player is per-leg.** The feed shows all legs so the operator sees the whole session; clicking a row selects that row's leg, then seeks. The timeline shows only the current leg, because a single video element can only play one file.
- **Severity filtering is server-side.** The filter chips call `/api/alerts?severity=…`, exercising the feature-8 filter rather than duplicating it in JS.
- **Time-range slider bounds come from the data.** The search panel's initial unfiltered `/api/frames/search` response supplies the minimum and maximum frame `ts`; sliders are seconds from that minimum and convert back to exact ISO strings. No anchor date is hard-coded and no API field is added.
- **Search triggers are debounced.** Text input 300ms, range/chip changes 150ms; a request in flight is aborted (`AbortController`) so stale results never overwrite a newer query.
- **Chat is deliberately honest.** Until feature 10, the panel shows the API's `detail` as an error bubble and keeps the suggestion chips available. No local fake answers are invented.
- **Accessibility is structural, not decorative.** Native buttons/inputs, a skip link, landmarks, `aria-pressed` on chips/leg tabs, accessible marker labels, and a visible focus ring. Captions are a visual aid and are not announced on every `timeupdate` (avoids screen-reader chatter); the video keeps native controls.

## User stories

- **US-1 (security reviewer):** As a reviewer opening `/`, I see the AI summary, KPI counts and the patrol video without calling any endpoint by hand. *Acceptance:* the summary sentence and four KPI cards render from `/api/summary` and `/api/kpis`; a failure in either shows a retryable error, not a blank card.
- **US-2 (reviewer investigating an alert):** As a reviewer reading the alert feed, I click "After-hours person at basement exit" and the player switches to leg B and seeks to 00:01.5; the caption panel shows the caption at that moment. *Acceptance:* alert row and timeline marker both seek to the same offset; the marker is coloured critical.
- **US-3 (reviewer browsing footage):** As a reviewer playing leg C, the caption panel follows playback and the playhead moves on the timeline; no alert on a leg yields "No alerts on this leg", not an empty strip. *Acceptance:* caption changes at frame boundaries; the timeline marker count matches `/api/alerts?leg=C` (7).
- **US-4 (reviewer searching):** As a reviewer, I narrow to leg B, drag the time window around 06:40, select the "black car" chip and type "basement"; the grid shows only matching frames, and clicking a frame seeks the player. *Acceptance:* each control maps to `leg`/`from`/`to`/`objects`/`q`; an impossible combination shows the empty state, not an error.
- **US-5 (reviewer auditing entities):** As a reviewer, I see every tracked entity with its best-frame thumbnail, type/colour, first/last seen and visits. *Acceptance:* 22 cards from `/api/entities`, ordered by first seen, with lazy images.
- **US-6 (future QA agent, feature 10):** As the chat panel, I post `{question}` to `/api/qa` and render `{answer, tool_trace}` when the backend implements it; today I render its `501 detail`. *Acceptance:* the request/response shape in the JS is exactly feature 8's contract; suggestions are the two feature-10 questions.
- **US-7 (developer/deployer):** As the developer I can verify the page shell and asset serving with `pytest` and no browser, and verify the live data binding with a headless-browser DOM dump. *Acceptance:* `pytest tests/test_dashboard.py` passes; the headless DOM contains the seeded/committed KPI values and alert rows.

## Functional requirements

- **FR-1 Static assets and mount.** Replace the contents of `app/static/index.html`; add `app/static/styles.css` and `app/static/app.js`. In `app/main.py`, add `from fastapi.staticfiles import StaticFiles` and `app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")` after the router includes and before the `GET /` route. `GET /` remains a `FileResponse` of `index.html` with `text/html`. No router, endpoint or DB code changes.
- **FR-2 Page shell.** `index.html` has `lang="en"`, a viewport meta, `<title>Drone Security Analyst — Mission Control</title>`, preconnect + Google Fonts links for Inter and JetBrains Mono, the Tailwind CDN script (`https://cdn.tailwindcss.com`), `<link rel="stylesheet" href="/static/styles.css">`, and `<script src="/static/app.js" defer></script>`. It contains a skip link to `#main`, a `<header>`, one `<main id="main">`, a `<noscript>` notice, and the panel ids listed in FR-4. No inline executable script beyond the Tailwind include; no inline data.
- **FR-3 API layer.** `app.js` defines `apiGet(path)` and `apiPost(path, body)` over `fetch`: `GET`/`POST` as appropriate, `Content-Type: application/json` on POST, parse JSON on every status, throw `new Error(payload.detail || "Request failed (status)")` on non-2xx. A shared `runPanel(key, task)` wrapper sets `aria-busy`, shows the panel's loading state, catches errors, and renders an error state with a Retry button that re-runs the same task. No jQuery, no axios, no polyfill.
- **FR-4 Panel inventory.** The page exposes these stable ids and renders each panel independently: `summary-panel` (header summary), `kpi-grid`, `video-panel` (`leg-tabs`, `player`, `player-status`, `timeline`, `timeline-markers`, `timeline-progress`, `timeline-playhead`, `caption-panel`, `caption-clock`, `caption-zone`, `caption-text`, `leg-summary`), `alert-feed` (`alert-filters`, `alert-count`, `alert-list`), `event-log` (`event-list`), `frame-search` (`search-legs`, `search-from`, `search-to`, `search-from-label`, `search-to-label`, `search-chips`, `search-q`, `search-clear`, `search-count`, `search-results`), `entity-grid-section` (`entity-grid`, `entity-count`) and `chat-panel` (`chat-log`, `chat-suggestions`, `chat-form`, `chat-input`, `chat-send`, `chat-status`). A failure in one panel never blocks another.
- **FR-5 Header and KPIs.** On load, call `/api/summary` and `/api/kpis`. Render `summary.overall` as the AI-summary sentence. Render four KPI cards: **Alerts** (total, with critical/high/medium/low counts from `alerts_by_severity`, each in its severity colour), **Detections** (`detection_count`, sub-label "across {frame_count} frames"), **Entities** (`entity_count`, sub-label "{person} person · {vehicle} vehicle"), **Patrol legs** (`leg_count`, sub-label "{frame_count} frames reviewed"). Loading: skeleton cards/sentence. Empty: `0` counts still render (never a blank card). Error: per-card error text and a Retry that re-fetches both endpoints (a summary failure does not blank the KPI cards and vice versa).
- **FR-6 Video player and leg tabs.** Call `/api/legs`; render one button per leg in config order, labelled `A · drone · perimeter street · 07:10` (clock from `clock_start[:5]`, zone with underscores replaced by spaces). Select leg A on load. Set `player.src` from the leg's `video_url` and `player.poster` to nothing (the video frame is the poster). Changing legs swaps the source, resets the playhead, refreshes the timeline and loads that leg's captions. `video` uses `controls`, `preload="metadata"`, `playsinline`. A `video.error` or a failed `/api/legs` renders `player-status` ("Video unavailable — {video_file}") with Retry; an empty `legs` array renders "No patrol legs available." in the same slot.
- **FR-7 Timeline.** For the current leg, call `/api/alerts?leg=X` and render one marker per alert at `left = clamp(video_offset / duration_sec, 0, 1) * 100%`, coloured by severity, with `aria-label` "{Severity} alert at {MM:SS.s}: {message}" and a `title` with the message. Markers are `<button>`s inside `timeline-markers`; activating one calls `seekTo(leg, offset)`. `timeline-progress` width and `timeline-playhead` position follow `player.currentTime / leg.duration_sec` on `timeupdate`. Clicking the timeline track seeks to the proportional offset (mouse enhancement; markers and the native video controls cover keyboard). No alerts → the strip stays visible with the text "No alerts on this leg"; duration `0` → no division, all markers at 0.
- **FR-8 Synced captions.** On leg selection, call `/api/frames/search?leg=X` once and cache the rows. On `timeupdate`, pick the row with the greatest `video_offset <= currentTime + 0.25` (0.25s tolerance for frame rounding) and render its `caption`, `ts` clock, `zone` and `video_offset` in the caption panel. If no row qualifies, render "No caption for this moment." While the leg loads or the video is not ready, render "Captions load with the video." An empty row set renders "No captions for this leg." A failed request renders an inline error with Retry; playback continues. The caption panel is `aria-live="off"` (it updates every 500ms).
- **FR-9 Alert feed and seeking.** On load, call `/api/alerts` and render rows ordered by the API (`ts ASC`). Each row is a `<button class="alert-row">` showing: severity badge (Critical/High/Medium/Low), humanized rule (`brief_person` → "Brief person"), zone (underscores → spaces), clock from `ts`, message, recommended action (prefixed "Action:"), and the evidence thumbnail from `evidence_url` with `alt=""` and `loading="lazy"`. The filter row has All/Critical/High/Medium/Low buttons with `aria-pressed`; choosing one re-fetches `/api/alerts?severity=X` (All omits the parameter). Show "{n} alerts" in `alert-count`. Empty: "No {severity} alerts." / "No alerts recorded." Error: inline error + Retry. Clicking a row calls `seekTo(row.leg, row.video_offset)`; the row also receives a visible selected style while focused/hovered.
- **FR-10 Event log.** Call `/api/events`; render an ordered `<ol>` with, per event, the UTC clock from `ts`, a leg tag, the zone (underscores → spaces), and the assignment-format `text`. The list is independently scrollable (max-height), keeps API order (`ts ASC`), and shows "No events recorded." when empty and an inline error with Retry on failure.
- **FR-11 Frame search.** Controls: leg chips `All/A/B/C` (single-select, each fetches with `leg`), a time-range pair (`search-from`, `search-to`) over the initial unfiltered frame `ts` range (step 0.5s, labels `HH:MM:SS`, enforced `from <= to` by clamping the other handle), object chips `Person`, `Car`, `Black car`, `White car`, `Red car`, `Truck` (values `person`, `car`, `car:black`, `car:white`, `car:red`, `truck`; single-select, re-click clears), a free-text `<input type="search" id="search-q" maxlength="100">`, and Clear. Every change re-fetches `/api/frames/search` with only the non-empty parameters (`leg`, `from`, `to`, `objects`, `q`); text waits 300ms, the others 150ms; a newer request aborts the older one. Render "{n} frames" and a responsive thumbnail grid of `<button class="frame-card">` (thumb from `thumb_url`, clock, leg tag, zone, caption, `loading="lazy"`); activating a card calls `seekTo(leg, video_offset)`. Initial state is the unfiltered 106 frames. Empty: "No frames match these filters." Error: inline error + Retry. If the initial frame request yields no rows, the sliders are disabled and the empty state is shown.
- **FR-12 Entity cards.** Call `/api/entities`; render one `<article class="entity-card">` per entity ordered by the API (`first_seen ASC`), with the best-frame thumbnail (`thumb_url`, `loading="lazy"`, `alt=""`), a type badge (Person/Vehicle), a colour swatch + colour name (`black`, `white`, …; missing → "unknown"), zone (underscores → spaces), first seen and last seen (`HH:MM:SS` UTC, `<time datetime>`), and "Visits: {visits}". Show "{n} entities". Empty: "No entities tracked." Error: inline error + Retry.
- **FR-13 Chat panel.** Render two suggestion buttons: "What objects were in the video?" and "Show all truck events". `chat-form` contains a required text input (`maxlength="500"`, placeholder "Ask about objects, entities or alerts…") and an Ask button. Submitting (click or Enter) posts `{"question": …}` to `/api/qa`, appends the user bubble immediately, shows "Thinking…" in `chat-status`, disables the send while in flight, and on success appends an assistant bubble with `answer` (and a muted trace line from `tool_trace` when present). On `501`/4xx/5xx, append an error bubble with the API `detail` and a "Retry" action that re-sends the same question. Empty state: "Ask a question to start." plus the chips. Input is cleared after sending; history is in-memory only (no localStorage).
- **FR-14 Keyboard and assistive support.** Every interactive element is a native `<button>`, `<a>`, `<input>` or `<video>`; the skip link targets `#main`; the page has a single `<h1>`; each panel is a `<section aria-labelledby>` with a heading; chip/tab pressed state is exposed with `aria-pressed`; markers and alert/frame rows have accessible names; focus is never trapped; `:focus-visible` renders a 2px accent ring on every control; colour is never the only signal (severity badges carry text; the colour swatch carries the colour name).
- **FR-15 Visual system and responsiveness.** Use the CLAUDE.md tokens exactly (`#0B1220`, `#121A2B`, `#24304A`, `#E6EDF7`, `#8CA0BF`, `#38BDF8`; severity `#F43F5E`/`#FB923C`/`#FACC15`/`#34D399`; Inter UI, JetBrains Mono for timestamps/ids/data; 10px radius). Layout: 12-column grid at ≥1100px (video 8 / alerts 4, search 8 / events 4, entities 7 / chat 5); single column at <1100px; 16px page gutters; no horizontal page scroll at 360px. Panels scroll internally (alert list, event list, chat log) rather than stretching the page. Respect `prefers-reduced-motion` (no non-essential transitions).
- **FR-16 Formatting and determinism.** Helpers: `clock(ts)` → `HH:MM:SS` UTC; `offset(sec)` → `MM:SS.s`; `label(text)` → underscores to spaces; `titleCase(rule)`; `severityCounts`. No `toLocaleString`/`Intl` date formatting, no `Date.now()` in rendered text, no random ids. The same DB always yields the same DOM data.
- **FR-17 No regression.** All feature-8 endpoints and tests keep passing; `/media` behaviour is unchanged; `/api/*` is not shadowed by the `/static` mount; the app still imports no offline tooling and writes nothing to SQLite.

## Non-functional requirements

- **Performance.** Initial load issues seven GETs (summary, kpis, legs, alerts, events, entities, frames/search) plus the video metadata; the committed DB answers each in milliseconds. 106 frame cards and 22 entity cards render in one pass with lazy images; search is debounced and aborts stale requests. No polling, no background timers beyond video events.
- **Reliability.** Each panel fails independently with a retry; the video or one endpoint being unavailable never blanks the rest. API error `detail` is surfaced, never swallowed. A 501 from `/api/qa` is a rendered state, not an unhandled rejection.
- **Accessibility.** Keyboard-only operation of all controls, visible focus, semantic landmarks, text+colour severity, and a skip link. No automated axe run is added (no new dependency); the structural requirements are asserted by source/HTML tests and manual review.
- **Security.** All API-derived strings are escaped/property-assigned; no `innerHTML` with untrusted values, no `eval`, no dynamic `Function`, no third-party script beyond Tailwind CDN, no cookies/localStorage, no credentials. Media URLs are used as returned by the API (same-origin paths).
- **Maintainability.** One JS file with named sections (api, format, state, header, player, timeline, captions, alerts, events, search, entities, chat) and one CSS file ordered tokens → base → layout → components → states → responsive. Endpoint paths appear once in a `API` constant map. No duplicated fetch logic.
- **Deployability (feature 11).** Static assets are served by FastAPI; no build step, no Node, no environment variable, no additional Python package. The page works on Render's free tier from the committed `data/`.

## Flow

1. `GET /` returns `index.html`. The browser loads `styles.css`, `app.js` (deferred), the Google Fonts CSS and Tailwind CDN.
2. `app.js` runs `init()`: it renders every panel's loading state, then fires the seven GETs in parallel (`summary`, `kpis`, `legs`, `alerts`, `events`, `entities`, `frames/search`).
3. Header renders the summary sentence and four KPI cards. The player selects leg A, sets the video source, and requests `/api/frames/search?leg=A` for captions plus `/api/alerts?leg=A` for the timeline (leg B/C captions are fetched on first selection and cached).
4. The alert feed renders all 14 alerts. A severity chip re-fetches with `?severity=…`.
5. Clicking an alert row or timeline marker calls `seekTo(leg, offset)`: select the leg if needed, set `player.currentTime`, and let `timeupdate` update the playhead, progress and caption.
6. The event log renders the 22 events; entity cards render the 22 entities; the search grid renders the 106 frames.
7. Search controls rebuild `/api/frames/search` query strings; a newer request aborts the older one; the grid and count update.
8. Chat submits `POST /api/qa`; today the `501` detail becomes an assistant error bubble; feature 10 changes only the response.
9. `timeupdate` on the video drives the playhead, progress bar and caption lookup; `ended`/`pause` need no special handling.

## Edge cases and error handling

- **Missing DB (`503`).** Summary, KPIs, legs, alerts, events, entities and search each render the `detail` ("database not initialized") in their own panel with Retry; the page shell and navigation still work.
- **Empty tables.** KPI cards show `0`; the alert feed, event log, entity grid and search grid show their empty copy; no division by zero in the timeline (duration `0` guard); no `NaN` percentage.
- **A leg with no frames.** Captions show "No captions for this leg."; the timeline still renders with its alerts (or the no-alerts copy); the player still loads the MP4.
- **A leg with no alerts.** The timeline shows the track and "No alerts on this leg"; the playhead still moves.
- **A frame with a null caption or zone.** The caption panel shows "No caption for this moment." or a muted "zone unknown"; the frame card still renders.
- **Alert with a null leg/video_offset** (no frame). The row renders, but `seekTo` ignores it and leaves the player unchanged; no `null` is interpolated into a label.
- **Unknown/empty filter values.** Clearing a chip or the text box omits the parameter (never sends `?q=`); re-clicking a selected chip clears it; `from > to` is prevented by clamping.
- **Impossible search.** The API's `[]` becomes "No frames match these filters.", never an error.
- **FTS5 operators / punctuation.** The API sanitizes them; the UI just displays the resulting list or its empty state. No client-side query parsing.
- **Malformed/unknown API JSON.** `apiGet` throws on non-2xx and on JSON parse failure; the panel shows its error state with the message and Retry. No unhandled promise rejection (every call is awaited inside `runPanel`).
- **Video load failure / unsupported codec.** `player-status` shows "Video unavailable — {video_file}" with Retry; the rest of the dashboard stays usable.
- **Seeking before metadata.** `seekTo` stores a pending offset and applies it on `loadedmetadata`; if the leg does not change, it seeks immediately when `readyState >= 1`.
- **Very long caption/action/message.** CSS clamps/wraps text; panels scroll; no horizontal overflow at 360px.
- **Repeated clicks / slow network.** Debounce and `AbortController` prevent stale responses; the chat send button is disabled in flight; a second chat submit is ignored until the first settles.
- **No JavaScript.** `<noscript>` states that the dashboard needs JavaScript; the API links remain reachable.
- **401/403/404/422/500 from any API.** The `detail` (or a status fallback) is shown per panel; no HTML error page is injected.
- **Tailwind CDN or fonts unavailable.** Custom CSS keeps the layout readable and system fonts fall back; no panel depends on a Tailwind class created at runtime.

## Testing requirements

**Integration — `tests/test_dashboard.py` (no browser, no DB needed for the shell)**
- `test_dashboard_page_served`: `GET /` → `200`, `text/html`; body contains `Drone Security Analyst`, the `<main id="main">` landmark, the `<video id="player" controls` element, and every panel id in FR-4; body does **not** contain the old placeholder sentence ("The mission-control dashboard arrives in feature 9").
- `test_dashboard_assets_served`: `GET /static/styles.css` → `200`, `text/css`; `GET /static/app.js` → `200`, a JavaScript content type; `GET /static/nope.js` → `404`.
- `test_dashboard_references_every_endpoint`: read `app/static/app.js` and assert it contains `/api/summary`, `/api/kpis`, `/api/legs`, `/api/alerts`, `/api/events`, `/api/frames/search`, `/api/entities`, `/api/qa`; assert it contains `video_url`, `evidence_url`, `thumb_url`; assert it contains no `http://` and no `eval(`/`new Function`.
- `test_dashboard_script_allowlist`: read `index.html`; assert every `<script src="http…">` is `https://cdn.tailwindcss.com`; assert only Google Fonts stylesheet hosts appear; assert `/static/app.js` is loaded with `defer`.
- `test_dashboard_panels_have_states`: read `app.js`; assert the strings for every loading/empty/error state exist (`Loading`, `No alerts`, `No events`, `No frames match`, `No entities`, `Video unavailable`, `Retry`, `Thinking`); assert `API` accepts `aria-busy` and `AbortController` is used. (Source-level assertions are deliberately coarse; the live states are verified in the headless check below.)
- `test_static_mount_does_not_shadow_api`: `GET /api/definitely-not-a-route` → `404` with a JSON content type (FastAPI's JSON 404), not the static HTML; `GET /media/definitely-not-a-file` → `404` JSON.
- `test_dashboard_is_self_contained`: assert `index.html` links only `/static/styles.css`, `index.html` loads `/static/app.js`, and no `localStorage`/`sessionStorage` token appears in `app.js`.

**Live acceptance (one-time, laptop, committed DB)**
- Start `uvicorn app.main:app --port 8000`; load `http://127.0.0.1:8000/` in a browser (or headless Edge `--headless=new --dump-dom --virtual-time-budget=8000`). Assert the DOM contains `14` alerts, `550` detections, `22` entities, `3` patrol legs and the leg-A/B/C tabs; the alert feed contains `After-hours person at basement exit`; the entity grid contains a black vehicle; the search count is `106 frames`.
- Click the critical alert "After-hours person at basement exit" → the player switches to leg B, `currentTime` is `1.5`, and the caption panel shows the B_0003 caption; the timeline marker is critical-coloured.
- Play leg C → the playhead moves and the caption changes; the timeline shows 7 markers.
- Search: leg B → 34 frames; adding `car:black` → 34; `q=black` → 25; `q=basement` → 0 with "No frames match these filters."; `objects=boat` → the empty state; `q="NEAR("` → the empty state, never a 500.
- Chat: click "What objects were in the video?" → the `501` detail appears as an error bubble; the input and chips remain usable.
- Resize to 360px → no horizontal page scroll; every panel stacks.
- Keyboard: Tab through the page; the skip link appears first; markers, alert rows, chips, frame cards and the chat form are reachable and activatable with Enter/Space; focus rings are visible.

**Verified 2026-12-12 (headless Edge via CDP, committed DB):** 134 tests pass; the DOM renders 14 alerts / 550 detections / 22 entities / 106 frames / 22 events / 3 legs; the first alert click selects leg B at 1.5s with the B_0003 caption and 6 markers; a leg-C marker click seeks to 8.5s with the 06:50:08 caption and 7 markers; the critical filter returns 4 and low returns the empty state; the search returns 34 / 34 / 25 / 0 for the leg-B cases above; the chat shows the 501 detail as an error bubble with Retry; blocking `/api/*` produces a retryable error state that recovers to 4 rows; 360–1440px show no horizontal overflow; Tab reaches the skip link first and Enter/Space activate a leg tab while focus stays on it.

**Regression**
- `pytest -q` remains green (127 prior tests + the new dashboard tests); `tests/test_api.py::test_root_and_json` still finds the project name on `/`; the `/static` mount does not change any `/api` or `/media` response.

## Implementation plan

1. **Shell and static serving.** Replace `index.html`; add `styles.css` (tokens, base, layout, panel/state classes) and an empty `app.js` with `init()`; mount `/static` in `app/main.py`. Verify: `pytest tests/test_dashboard.py::test_dashboard_page_served test_dashboard_assets_served test_static_mount_does_not_shadow_api`; `uvicorn` + `GET /` and assets.
2. **API, formatting and state layer.** `API` constants, `apiGet`/`apiPost`, `runPanel`, `escapeHtml`, clock/offset/label/severity helpers, skeleton/empty/error renderers. Verify: header tests and a first browser/headless load showing the shell and loading states with no console errors.
3. **Header and player.** Summary, KPI cards, `/api/legs` tabs, video source swap, player error state. Verify: DOM/headless shows the summary, 4 KPI cards with real values, 3 leg tabs; switching legs swaps the source.
4. **Timeline, captions, alert feed.** `/api/alerts?leg=` markers, playhead/progress, `timeupdate` caption sync, global alert feed + severity filter, `seekTo` across legs, evidence thumbnails and actions. Verify: headless click assertions for an alert → leg B/offset 1.5/caption; marker counts 1/6/7; empty filter (low) copy.
5. **Event log, frame search, entity cards.** `/api/events`, `/api/frames/search` with leg/time/chip/text + debounce/abort, frame grid + count + seek, `/api/entities` cards. Verify: search count 106 initially; a filter combination returns a subset; per-panel empty/error copy; entity count 22.
6. **Chat, responsiveness and a11y audit.** `/api/qa` submit, suggestions, 501 error bubble/retry, skip link/focus/labels, 360px and 1440px layouts, reduced motion. Verify: headless chat assertion; keyboard tab order; full `pytest -q`; real-data acceptance checklist below.

## Acceptance checklist

- [x] `.claude/specs/09-dashboard-core.md` exists with every section above.
- [x] `GET /` serves the dashboard (not the placeholder), and `/static/styles.css` + `/static/app.js` are served by FastAPI with no build step.
- [x] The header renders the `/api/summary` sentence and four `/api/kpis` cards with the committed values (14 alerts 4/8/2/0, 550 detections, 22 entities, 3 legs).
- [x] The video player loads each leg's MP4 from `/api/legs`, and the leg tabs switch sources.
- [x] The timeline shows severity-coloured markers at `video_offset / duration_sec` (A 1, B 6, C 7); clicking a marker seeks.
- [x] Clicking the critical basement-exit alert switches to leg B, seeks to 1.5s, and the caption panel shows that frame's caption.
- [x] The caption panel follows `currentTime` and shows the "No caption for this moment" state where no frame qualifies.
- [x] The alert feed shows severity, rule, zone, time, evidence thumbnail and action; severity filtering calls `/api/alerts?severity=`.
- [x] The event log renders the assignment-format texts in API order.
- [x] Frame search composes leg, time range, object chips and FTS5 text; the grid shows thumbnails and counts; impossible queries show the empty state.
- [x] Entity cards show thumbnail, type/colour, first/last seen and visits (22 cards).
- [x] The chat box posts to `/api/qa`, shows suggested chips and renders the current `501 detail` as a readable error with retry.
- [x] Every async panel has loading, empty and error states; errors offer Retry and never blank unrelated panels.
- [x] All controls are keyboard-reachable with visible focus; the page has a skip link and semantic landmarks.
- [x] The layout works at 360px and 1440px without horizontal page scroll; design tokens match CLAUDE.md.
- [x] `pytest -q` is green including `tests/test_dashboard.py`; no feature-8 endpoint or test regressed; `/api` is not shadowed by `/static`.
- [x] `app/` still imports no offline tooling and writes nothing to SQLite.

## UI/UX

**Screens and sections (one page, top to bottom):**
1. **Top bar** — product mark, "Drone Security Analyst", a "Patrol review" session chip, and a small `/docs` link. No login, no navigation.
2. **Header** — an "AI summary" panel with `summary.overall` in large text, and a four-card KPI row (Alerts with severity counts, Detections, Entities, Patrol legs).
3. **Playback** (8/12) — panel title "Patrol footage", A/B/C leg tabs, a 16:9 `<video>` on a near-black stage, the timeline strip with severity markers and playhead, `MM:SS.s` scale labels, a caption panel (clock · zone · caption), and the per-leg summary sentence underneath.
4. **Alert feed** (4/12) — title + count, All/Critical/High/Medium/Low chips, scrollable rows (badge, rule, zone · clock, message, "Action:", 96×54 evidence thumbnail). Selected/focused row gets an accent left border.
5. **Frame search** (8/12) — title + count, leg chips, From/To sliders with clock readouts, object chips, search field, Clear; a 4-column thumbnail grid at desktop (2 at 700px, 1 at 420px), each card with image, clock, leg, zone and a two-line caption clamp.
6. **Event log** (4/12) — title + count, scrollable ordered list, mono clock + leg tag + zone + text.
7. **Entities** (7/12) — title + count, a 2–3-column card grid with a 16:9 thumbnail, type badge + colour dot/name, zone, first/last seen, visits.
8. **Chat** (5/12) — title, scrollable message log, suggestion chips, input + Ask; user bubbles accent-tinted, assistant bubbles panel-tinted, errors rose-tinted with Retry.

**States:** every async panel renders a skeleton/loading state (shimmer blocks or "Loading …"), an empty state (specific copy per panel), and an error state (message + Retry). The chat adds "Thinking…" and an error bubble. The video adds a "Video unavailable" stage.

**Responsive behaviour:** at ≥1100px the 12-column grid above applies; at ≤1100px every panel spans all 12 columns. The KPI row is 2×2 until 460px, then one column. The frame grid steps 4 → 3 → 2 → 1 columns at 1200 / 720 / 460px; search controls and the video panel head stack at 720px. Panels have internal max-height scroll; the page has no horizontal scroll (verified at 360, 390, 768, 1024 and 1440px).

**Tone:** dark mission control; dense but calm; mono for timestamps/ids; accent used only for focus, links and the summary rule; severity colour never the only signal.

## Backend / API contract

No new API routes, fields, filters or response shapes. The dashboard consumes feature 8 exactly:

| Dashboard call | Endpoint | Used for |
|---|---|---|
| Summary | `GET /api/summary` | header sentence, per-leg sentence |
| KPIs | `GET /api/kpis` | four KPI cards, alert filter counts |
| Legs | `GET /api/legs` | leg tabs, video URLs, durations |
| Alerts | `GET /api/alerts`, `GET /api/alerts?leg=X`, `GET /api/alerts?severity=X` | feed, timeline markers |
| Events | `GET /api/events` | event log |
| Frames | `GET /api/frames/search?leg=&from=&to=&objects=&q=` | captions per leg, search grid |
| Entities | `GET /api/entities` | entity cards |
| Chat | `POST /api/qa` | chat panel (currently `501`) |
| Media | `video_url`, `evidence_url`, `thumb_url` from the API | video, thumbnails |

The only app change is `app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")`; `GET /` stays a `FileResponse`. No auth, CORS or headers are added.

## Data model

Not applicable: no tables, columns, indexes or migrations. The dashboard is a read-only client of the committed `data/droneops.db` through feature 8.

## Security considerations

- **XSS:** every API-sourced string is inserted with `textContent` or escaped by `escapeHtml`; no `innerHTML` receives raw data; no `eval`/`new Function`; no `javascript:` URLs (media URLs come from the API and are used with `src`).
- **No secrets or state:** no key, no `.env`, no cookies, no `localStorage`/`sessionStorage`, no analytics, no outbound calls except the same-origin API and the two CDNs (Tailwind, Google Fonts).
- **Third-party code:** only Tailwind CDN (per CLAUDE.md) and Google Fonts; no other script. If the CDN is unavailable, custom CSS still renders the page.
- **Path safety:** the dashboard only uses `/media/...` URLs returned by the API; it never constructs a media path from user input. Feature 8's containment checks remain the boundary.
- **Read-only:** no endpoint writes; the chat is the only POST and it is feature 10's contract.

## External services and cost/rate limits

- **Tailwind CDN** (`https://cdn.tailwindcss.com`) and **Google Fonts** (Inter, JetBrains Mono) are the only third-party browser requests. Both are free and keyless; no build step, no account, no rate limit relevant to a single-page demo. If either is blocked, the page still works with custom CSS and system font fallbacks.
- **No VLM, no LLM, no ffmpeg, no Render-specific service** is used by this feature. The chat's live Gemini phrasing belongs to feature 10 and stays offline/cached there.
