# 16 — multipage-dashboard

**Feature:** 16 · **Name:** multipage-dashboard · **Tier:** core · **Status:** spec written 2026-12-13 (not implemented)

## Overview

**Purpose.** Split the single-page mission-control dashboard into FastAPI-served pages with real URLs (`/`, `/video`, `/alerts`, `/events`, `/search`, `/entities`, `/telemetry`, `/assistant`, `/reports`, plus `/experiments` and `/how-it-works`) behind one shared layout and one nav, with no build step. Deep links and refreshable filters move into query parameters.

**Problem.** Feature 9 built one `index.html` containing every panel, and feature 12 added three in-page tabs. A reviewer cannot send, bookmark or refresh a link to an alert, a filtered feed or a frame search; `/` serves a 429-line document; and the header/nav markup would be copied into every future page. The dashboard is also the delivery surface for features 18–21, so it needs a route and layout foundation now.

**Expected outcome.** `uvicorn app.main:app` serves every route as `text/html` from one server-composed layout. Each page fetches only the API data it renders, keeps its loading/empty/error states, and survives a refresh because its filters are in the URL. Alert, event and frame rows are links to `/video?leg=…&t=…`, and the video page seeks and captions the requested moment. The existing chat, telemetry charts/map, replay and Experiments/How-it-works content are preserved; `/telemetry` and `/reports` are honest static placeholders. No API, schema, database row or runtime Python dependency changes.

## Scope

**Included**
- `app/pages.py` (new): the page table (`key`, `path`, `title`, `description`, fragment, page scripts) and `register_pages(app)` returning `HTMLResponse` for each route.
- `app/templates/layout.html` (new): the single document skeleton — head, fonts, favicon, skip link, header/brand, primary nav, `<main id="main">`, toast region, script slots.
- `app/templates/pages/*.html` (new): one fragment per route, containing only that page's panels.
- `app/main.py`: remove the one-off `dashboard()` `FileResponse`; call `pages.register_pages(app)`. Routers, mounts and `/media` are untouched.
- `app/static/styles.css`: add nav/page/placeholder/overview styles; remove the retired view-tab styles; keep every existing component style and design token.
- `app/static/js/core.js` (new): shared API, formatting, escaping, state and URL helpers under one `DSA` namespace.
- `app/static/js/<page>.js` (new): `overview.js`, `video.js`, `alerts.js`, `events.js`, `search.js`, `entities.js`, `assistant.js`, `experiments.js`. Placeholder and static pages need no page script.
- `app/static/vendor/chart.umd.min.js` (new): pinned Chart.js 4.4.7 UMD, loaded only on `/video`.
- `app/static/favicon.svg` (new): small inline icon so no route logs a favicon 404.
- `app/static/app.js` and the three-view tablist are removed; their code is split and moved.
- `tests/test_dashboard.py`: rewritten for the route, layout, nav, asset and deep-link contract. No other test file should need a change.

**Excluded**
- Any SQLite schema, query, router, response-field or committed-data change. The pages consume the post-feature-15 API exactly as it stands: `summary`, `kpis`, `legs`, `alerts` (`severity`/`zone`/`leg`), `events` (`from`/`to`/`zone`), `frames/search`, `entities`, `telemetry`, `scenarios`, `experiments`, `POST /qa` and `/media`.
- Real telemetry-page, report-page or RAG-assistant content (features 18–21). `/telemetry` and `/reports` are placeholders; `/assistant` keeps the current feature-10 chat.
- A frontend framework, bundler, npm, TypeScript, ES modules, a CSS build, a service worker, `localStorage`/`sessionStorage`, cookies or analytics.
- A catch-all server route, hash routing, client-side pathname routing or per-page duplicated headers.
- Detection-box overlays, a new replay design, a visual redesign, or changes to the design tokens.
- The static-export script (feature 14). The composer is written so feature 14 can call `render_page(key)` and write one file per route; true `file://`/subpath link rewriting remains feature 14's job.
- Auth, CORS, pagination, new endpoints or any new Python package.

**Constraints**
- Runtime dependencies stay `requirements.txt` (FastAPI, Starlette, uvicorn). The template renderer uses stdlib string substitution, not Jinja2.
- No build step: HTML fragments and classic deferred JavaScript are served as authored. No module bundler and no runtime template package.
- All API-derived text is inserted with `textContent`/property assignment or the existing `esc()` helper. Query parameters never reach HTML unescaped.
- Timestamps stay UTC ISO-8601 strings from the API; the UI formats `HH:MM:SS` and `MM:SS.s` exactly as features 9/12 do.
- Links are same-origin root-relative (`/video`, `/alerts`, `/static/...`), matching the existing `/static`, `/media` and `/api` paths.
- Viewport 360px–1440px+ with no horizontal page scroll; nav and panels scroll internally.
- Base branch: `feature/16-multipage-dashboard`, cut from `origin/main` at `e0e45c6` (which includes PR #16 / feature 15). The local `main` ref is stale (feature 1 only) and is checked out in the separate worktree `D:/Flytbase-03`, so `origin/main` is the source of truth.

**Dependencies on other features**
- Feature 9 (dashboard-core) supplies every panel and helper this feature splits; feature 12 supplies the map, charts, replay, toasts, simulated switch and the Experiments/How-it-works views; feature 13 supplies `/api/experiments`; feature 15 supplies episode fields on alerts and `kind` on events. All are merged on the base branch.
- Feature 10 (QA agent) supplies the working `/api/qa` chat, preserved on `/assistant`.
- Features 18–21 are unbuilt: `/telemetry` and `/reports` must not call the absent `/api/reports` or `/api/summary/zones`; `/assistant` keeps the current chat contract.
- Feature 14 (export-static) is a future consumer: it can reuse `render_page` and the root-relative page paths. No export script is added here.

## Assumptions and design decisions

- **Server-composed layout, not a SPA shell.** One `layout.html` plus fragments gives real server pages, one nav source, no duplicated header markup and no pathname router. It also renders a usable nav without JavaScript. The alternative — one shell served for every path — leaves the HTML source a single page and complicates static export.
- **No Jinja2 dependency.** The renderer replaces five explicit tokens (`{{TITLE}}`, `{{DESCRIPTION}}`, `{{NAV}}`, `{{BODY}}`, `{{SCRIPTS}}`). The values are authored constants, not user input. A template package would be a new runtime dependency for no benefit.
- **One page table drives routes, nav and tests.** `PAGES` is the source of truth for path, title, fragment and scripts. `register_pages`, the nav and the route tests all read it, so a route cannot exist without its nav item or fragment.
- **Preserve every old feature by moving it to its natural page.** Chat → `/assistant`; player/timeline/captions/replay/map/charts/toasts → `/video`; alert feed/filters/switch → `/alerts`; event log → `/events`; frame search → `/search`; entity cards → `/entities`; Experiments → `/experiments`; How it works → `/how-it-works`. `/telemetry` and `/reports` are the only placeholders because no working feature is displaced: charts are playback-synced and belong on `/video`, while reports has no producer yet.
- **Two routes beyond architecture.md.** `/experiments` and `/how-it-works` are added to preserve the feature-12 tabs. Dropping them would violate "no feature from the old dashboard is lost"; the nine architecture routes remain unchanged.
- **URL is the only state.** Filters, selected leg and requested moment live in query parameters and are written with `history.replaceState` (no storage, no history spam). Each page reads its parameters on load, so refresh and external deep links behave identically.
- **Canonical leg ids with aliases.** Generated links use the API's `A`/`B`/`C`. The reader accepts `A`/`B`/`C`, `legA`/`legB`/`legC` and `leg1`/`leg2`/`leg3` (case-insensitive) so `/video?leg=leg2&t=12.5` works. Unknown values fall back to the first leg.
- **Rows are links, not click handlers.** An alert/event/frame with a leg and offset renders as an `<a href="/video?leg=…&t=…">`; a row without footage (simulated or telemetry alert) remains a non-interactive `<article>`. This improves keyboard, middle-click, static-export and refresh behaviour and removes the cross-panel `seekTo` coupling from `/alerts`, `/events`, `/search` and `/`.
- **Vendored Chart.js, no Tailwind.** Chart.js is copied from the pinned 4.4.7 UMD build into `app/static/vendor/` and loaded only on `/video`. Tailwind is removed because no utility class is used and its CDN logs a production warning. This matches CLAUDE.md's vendoring rule and removes the last script CDN.
- **Classic deferred scripts, one `DSA` namespace.** `core.js` exposes pure helpers; each page script owns its state and runs only on its page. No ES modules, so `file://`, static hosts and the current FastAPI `/static` mount all behave the same.
- **Charts stay on `/video`.** The altitude/battery cursors are driven by the video's `timeupdate`; moving them to `/telemetry` would break the cross-panel sync. `/telemetry` is a placeholder that links to `/video` and does not fetch.

## User stories

- **US-1 (reviewer):** As a reviewer I open `/video`, and a bookmarked `/video?leg=B&t=12.5` starts on basement exit at 12.5 s. *Acceptance:* the player source is leg B, `currentTime` is 12.5 (clamped to duration), the caption panel shows the caption at that moment, and refresh restores it.
- **US-2 (reviewer):** As a reviewer reading `/`, I see the summary, four KPI cards and the five latest alerts; clicking one opens `/video` at its episode evidence frame. *Acceptance:* each overview row has a `/video?leg=…&t=…` href built from the alert's `leg`/`video_offset`; an alert without footage is not a link.
- **US-3 (reviewer):** As a reviewer on `/alerts?zone=main_gate&severity=high`, only main-gate high alerts render, and refresh keeps both filters. *Acceptance:* the zone and severity chips read as pressed; `/api/alerts?zone=main_gate&severity=high` is the request; clearing either updates the URL and the rows.
- **US-4 (reviewer):** As a reviewer on `/search?leg=B&objects=car:black&q=basement`, the leg, chip, text and (when present) time window are applied on load and refresh. *Acceptance:* the result grid is the same filtered set as clicking the controls manually; Clear returns to `/search`.
- **US-5 (reviewer):** As a reviewer I can replay the patrol, see the map move, read synced captions and charts, and catch alert toasts — all on `/video`. *Acceptance:* every feature-12 behaviour still works; Chart.js loads only here; the toasts still fire in offset order.
- **US-6 (reviewer):** As a reviewer I can ask the existing chat question on `/assistant`, and read the Experiment results and the How-it-works pipeline on their own pages. *Acceptance:* `/api/qa` POST, suggested questions, error bubble and retry behave exactly as before; `/api/experiments` renders the same tables and decision line.
- **US-7 (reviewer):** As a reviewer visiting `/telemetry` or `/reports`, I see an honest placeholder and a link to the working surface, not a broken panel or a 404 API call. *Acceptance:* neither page calls an endpoint; both explain what arrives later.
- **US-8 (developer/deployer):** As the developer I can verify every route, the shared nav, active state, assets, script policy and URL contract with `pytest`, and confirm no console errors in a headless browser. *Acceptance:* `pytest -q` is green; no page requests a missing asset/endpoint; `/api` and `/media` are not shadowed.
- **US-9 (feature 14):** As the future static exporter, I can call `render_page(key)` for each entry in `PAGES` and write one HTML file per route. *Acceptance:* no page embeds API data in the rendered HTML; links are root-relative; `render_page` has no request or database dependency.

## Functional requirements

- **FR-1 Page table and routes.** `app/pages.py` defines `PAGES` in this order and with these paths:

  | key | path | title | fragment | page script |
  |---|---|---|---|---|
  | `overview` | `/` | `Overview · Drone Security Analyst` | `overview.html` | `js/overview.js` |
  | `video` | `/video` | `Patrol footage · Drone Security Analyst` | `video.html` | `js/video.js` |
  | `alerts` | `/alerts` | `Alerts · Drone Security Analyst` | `alerts.html` | `js/alerts.js` |
  | `events` | `/events` | `Event log · Drone Security Analyst` | `events.html` | `js/events.js` |
  | `search` | `/search` | `Frame search · Drone Security Analyst` | `search.html` | `js/search.js` |
  | `entities` | `/entities` | `Entities · Drone Security Analyst` | `entities.html` | `js/entities.js` |
  | `telemetry` | `/telemetry` | `Telemetry · Drone Security Analyst` | `telemetry.html` | — |
  | `assistant` | `/assistant` | `Assistant · Drone Security Analyst` | `assistant.html` | `js/assistant.js` |
  | `reports` | `/reports` | `Reports · Drone Security Analyst` | `reports.html` | — |
  | `experiments` | `/experiments` | `Experiments · Drone Security Analyst` | `experiments.html` | `js/experiments.js` |
  | `how-it-works` | `/how-it-works` | `How it works · Drone Security Analyst` | `how-it-works.html` | — |

  `register_pages(app)` registers each as a `GET` route with `include_in_schema=False`, returning `HTMLResponse(render_page(key))` with status `200` and `text/html`. There is no catch-all page route; an unknown path keeps FastAPI's JSON 404. `/api` routers and `/media` keep their current order and behaviour.

- **FR-2 Shared layout renderer.** `app/templates/layout.html` is the only document skeleton. It contains charset/viewport metas, `{{TITLE}}`, `{{DESCRIPTION}}`, preconnect + Google Fonts links for Inter and JetBrains Mono, `<link rel="icon" href="/static/favicon.svg">`, `<link rel="stylesheet" href="/static/styles.css">`, `{{SCRIPTS}}`, a skip link to `#main`, `<noscript>` copy, `<header class="topbar">` with the product mark and brand link to `/`, the `Patrol review` session chip and `/docs` link, `<nav class="primary-nav" aria-label="Primary">`, `<main id="main">` containing `{{BODY}}`, and the fixed `#toast-region`. `render_page(key)` reads layout + fragment and substitutes exactly those five tokens; it imports no request, database, model or network module. No Jinja2 or other template package is added.

- **FR-3 Navigation and active state.** The nav contains one `<a class="nav-link" href="{path}">{label}</a>` per page in `PAGES` order. Labels are `Overview`, `Video`, `Alerts`, `Events`, `Search`, `Entities`, `Telemetry`, `Assistant`, `Reports`, `Experiments`, `How it works`. The current page's link gets `aria-current="page"` and `.is-active`; no other link does. The nav is server-rendered on every route, so it works without JavaScript. It is a single horizontal strip that scrolls internally (`overflow-x: auto`, no page overflow) at narrow widths; it does not collapse into a hidden menu.

- **FR-4 Assets and script policy.** Every page loads `/static/styles.css`, `/static/js/core.js` and its own page script (if any), all with `defer` and in that order. `/video` also loads `/static/vendor/chart.umd.min.js` before `core.js`. No page loads Tailwind, a jsDelivr script or any other third-party script; Google Fonts remains the only third-party style request. The old `app/static/app.js` is removed. `favicon.svg` is a valid small SVG and is served with a 200. No route's HTML references a missing asset.

- **FR-5 Shared JS helpers.** `app/static/js/core.js` exposes a `window.DSA` object with `API` (the existing endpoint paths), `apiGet`, `apiPost`, `esc`, `clock`, `clockFromMs`, `offsetLabel`, `shortOffset`, `humanize`, `titleCase`, `severityLabel`, `ruleLabel`, `entityTitle`, `plural`, `colorHex`, `skeletonRows`, `skeletonCards`, `showError`, `showEmpty`, `focusPressed`, `prefersReducedMotion`, `readParams`, `updateParams`, `resolveLeg` and `videoLink`. It holds no page-specific state and performs no fetch on load. Every page script uses these helpers; no page duplicates an API, escape, clock or severity-label implementation. Across all JS: no `http://`, no `eval(`, no `new Function`, no `localStorage`/`sessionStorage`/`document.cookie`.

- **FR-6 Overview page.** Fragment ids: `summary-panel`, `summary-text`, `summary-status`, `kpi-grid`, `latest-alerts`, `latest-alert-count`, `latest-alert-list`. Load `/api/summary` and `/api/kpis`; render the overall sentence and the four existing KPI cards (Alerts with severity counts, Detections, Entities, Patrol legs). Load `/api/alerts`, sort by `ts` descending then `id` descending, take five, and render compact rows with severity badge, rule, zone, clock, message, episode `duration_sec`/`frame_count` when present. Each seekable row is an `<a class="alert-row" href="{videoLink(leg, offset)}">`; a row without leg/offset is an `<article>`. Count pill: `5 latest of N` or `N alerts` when N ≤ 5. Loading skeletons, empty `No alerts recorded.`, and per-panel error + Retry are preserved.

- **FR-7 Video page.** Fragment ids: `video-panel`, `leg-tabs`, `player`, `player-status`, `timeline`, `timeline-note`, `timeline-markers`, `timeline-progress`, `timeline-playhead`, `replay-controls`, `replay-start`, `replay-speed`, `replay-status`, `caption-panel`, `caption-clock`, `caption-zone`, `caption-text`, `leg-summary`, `map-panel`, `site-map`, `map-readout`, `map-status`, `map-legend`, `telemetry-panel`, `altitude-chart`, `battery-chart`, `telemetry-readout`, `telemetry-status`, `telemetry-note`. Load `/api/legs`, then per leg `/api/alerts?leg=`, `/api/frames/search?leg=` and `/api/telemetry?leg=`, caching as today. Move the feature-9/12 behaviour verbatim: leg tabs, source swap, timeline markers and track click, caption lookup, map path/marker/zone lighting, Chart.js altitude/battery charts with playback cursor and thresholds, replay A→B→C with toasts, player error/loading/empty states, leg summary. Chart.js absence still renders `Charts unavailable — Chart.js did not load.` and keeps the numeric readout.

- **FR-8 Video deep links.** On load read `?leg=` and `?t=` with `readParams()`. `resolveLeg` accepts `A|B|C`, `legA|legB|legC`, `leg1|leg2|leg3` and is case-insensitive; unknown/absent selects the first leg. `t` is seconds, parsed as a finite number and clamped to `[0, leg.duration_sec]`; absent/invalid/negative becomes `0`. The seek is applied after `loadedmetadata` (or immediately when ready) so a refresh restores the moment. Changing legs writes `leg` (and `t=0`); explicit seeks (timeline click, marker click, alert-link arrival is a fresh load) write `t` to one decimal. Continuous playback does not rewrite the URL. `updateParams` uses `history.replaceState` inside a try/catch; failure never breaks the page.

- **FR-9 Alerts page.** Fragment ids: `alert-feed`, `alert-count`, `alert-mode`, `mode-real`, `mode-simulated`, `alert-mode-note`, `alert-filters`, `alert-zone-filters`, `alert-list`. Load `/api/kpis` for severity counts and `/api/legs` for the three zone names; load `/api/alerts` for the feed. Severity chips are `All | Critical | High | Medium | Low` with counts; zone chips are `All zones` plus each unique leg zone. Selecting a chip re-fetches with `severity` / `zone` as today. The real/simulated switch and `/api/scenarios` rendering are preserved: simulated rows are non-interactive `<article>`s with the `Simulated` badge and the "no footage to seek" note; switching back to real restores thumbnails, links and filters. Episode meta (`duration_sec`, `frame_count`) and evidence/action rendering are preserved.

- **FR-10 Alerts URL state.** Read `?severity=`, `?zone=` and `?source=real|simulated` on load and apply them before the first feed render. Chip and switch changes write the parameters with `replaceState`; `All` removes that parameter. Refresh reproduces the same feed, pressed chips and source. In simulated mode severity/zone chips are hidden and the URL keeps `source=simulated`; the severity/zone parameters are ignored and may be cleared. Unknown filter values are still sent (the API returns `[]`) and render the empty state, never an error. The `alert-mode-note` is visible only in simulated mode.

- **FR-11 Alert rows are links.** A real alert with `leg` and `video_offset` renders as `<a class="alert-row sev-{severity}" href="{videoLink(leg, video_offset)}">`; a simulated or telemetry alert (no footage) renders as `<article class="alert-row …">`. Both contain the existing evidence thumbnail (real only), severity badge, rule, zone, clock, episode meta, message and `Action:` line. The link has an accessible label ending "Open the footage." and every interpolated value is escaped. There is no click handler that mutates another page's player.

- **FR-12 Events page.** Fragment ids: `event-log`, `event-count`, `event-list`. Load `/api/events` once and render the ordered `<ol>` with UTC clock, leg tag, zone and assignment-format text, preserving feature 15's `kind` rows (`first_seen`/`left`) as they render today. An event with `leg` and `video_offset` renders as `<li class="event-row"><a class="event-link" href="{videoLink(…)}">…</a></li>`; an event without footage renders as a plain `<li>`. Empty `No events recorded.` and error + Retry are preserved.

- **FR-13 Search page.** Fragment ids: `frame-search`, `search-form`, `search-legs`, `search-from`, `search-to`, `search-from-label`, `search-to-label`, `search-chips`, `search-q`, `search-clear`, `search-count`, `search-results`. Move the existing search panel: leg chips, time-range sliders derived from the initial unfiltered `/api/frames/search` response, object chips, free-text input, Clear, count and thumbnail grid. Preserve debounce (300 ms text, 150 ms controls) and `AbortController`. Each result is `<a class="frame-card" href="{videoLink(leg, video_offset)}">` with thumbnail, clock, leg, zone and caption; there is no in-page player. Loading skeletons, `No frames match these filters.` and error + Retry are preserved.

- **FR-14 Search URL state.** Read `?leg=`, `?from=`, `?to=` (UTC ISO-8601 strings, the API's format), `?objects=` and `?q=`. On load: fetch the unfiltered domain, configure the sliders, then apply the leg/chip/text values and convert valid `from`/`to` to slider offsets clamped to the domain (invalid values are ignored; `from > to` is clamped); run the filtered request. Control changes write the non-empty parameters with `replaceState` and remove empty ones. Clear resets the URL to `/search`. Refresh reproduces the filters and result set.

- **FR-15 Entities page.** Fragment ids: `entity-grid-section`, `entity-count`, `entity-grid`. Move the existing `/api/entities` cards (thumbnail, type badge, colour dot/name, zone, first/last seen, visits) with the same ordering, lazy images, empty state and error + Retry.

- **FR-16 Assistant page.** Fragment ids: `chat-panel`, `chat-log`, `chat-suggestions`, `chat-form`, `chat-input`, `chat-send`, `chat-status`. Move the existing feature-10 chat exactly: two suggestion chips, required input (`maxlength=500`), `POST /api/qa` `{question}`, immediate user bubble, `Thinking…`, disabled send in flight, assistant bubble with `answer` and muted `tool_trace`, error bubble + Retry, "Ask a question to start." empty state. No local storage; history is in-memory for the page lifetime.

- **FR-17 Experiments page.** Fragment ids: `experiments-count`, `experiments-status`, `experiments-fps`, `experiments-merge`, `experiments-decision`, `experiments-retry`. Move the feature-13 view: `/api/experiments`, both tables, the decision line, `Not run yet`, `No experiment results yet`, error copy and Retry. No other page fetches experiments.

- **FR-18 How-it-works page.** Move the static inline-SVG pipeline diagram and the offline/online/seven-rules copy. No fetch, no async states. The SVG keeps its title/desc and the severity list matches `app/config.py`.

- **FR-19 Telemetry placeholder.** `/telemetry` is a static panel explaining that a dedicated telemetry page is not part of this build and that playback-synced altitude/battery charts are on `/video`, with a link to `/video`. It makes no API call and defines no loading/empty/error states.

- **FR-20 Reports placeholder.** `/reports` is a static panel explaining that shift/incident reports arrive with feature 20 (`report-generation`) and linking to `/alerts` and `/events`. It does not call the absent `/api/reports` or `/api/summary/zones`.

- **FR-21 Page titles and headings.** Each route has the unique `<title>` in FR-1 and a one-sentence `<meta name="description">`. The brand `<h1>` remains the single page heading; panel headings stay `<h2>`. The nav is a `<nav>` landmark; the page content is inside `<main>`.

- **FR-22 States preserved.** Every async panel keeps its feature-9/12/13 loading, empty, error + Retry and success states. The strings `Loading`, `No alerts`, `No events`, `No frames match`, `No entities`, `Video unavailable`, `Retry`, `Thinking`, `Captions load`, `No flight telemetry`, `Charts unavailable`, `Replay stopped`, `Replay complete`, `No simulated scenarios`, `Loading experiment results`, `No experiment results yet`, `Results unavailable` remain somewhere in the JS, on the page that uses them. `aria-busy` is set on every async container.

- **FR-23 Keyboard and assistive support.** Every control is a native `<a>`, `<button>`, `<input>` or `<video>`. The skip link targets `#main`; the nav exposes `aria-current="page"`; chips/legs/modes keep `aria-pressed`; timeline markers keep accessible names; alert/event/frame links have descriptive names; images use `alt=""` with adjacent text; `:focus-visible` keeps the 2px accent ring; `prefers-reduced-motion` still disables non-essential transitions. Focus is never trapped and no link relies on JavaScript to navigate.

- **FR-24 Responsive layout.** The page shell works from 360px to 1440px+ with no horizontal page scroll. The nav scrolls internally; the topbar stacks at 720px as today. At ≥1100px `/video` uses a 12-column row for map (5) + telemetry (7) and spans 12 for the player; `/` uses full-width hero and latest-alerts panels; the other working pages use one full-width panel. At <1100px every panel spans 12 and the existing `frame-grid` / `kpi-grid` breakpoints apply. Panels keep internal scrolling; the page never grows a horizontal scrollbar.

- **FR-25 No API, schema or data change.** The pages use only the endpoints listed in the contract table; no route, field, filter, ordering, error shape or media behaviour changes. `app/` still imports no ffmpeg/OpenCV, writes nothing to SQLite at runtime, and adds no Python dependency. `/api/definitely-not-a-route` and `/media/definitely-not-a-file` still return JSON 404s.

- **FR-26 Tests.** Rewrite `tests/test_dashboard.py` for the multipage contract (see Testing requirements). `tests/test_api.py::test_root_and_json` keeps passing because `/` still contains `Drone Security Analyst`. `tests/test_deploy.py` and the rest of the suite stay green. No test needs a browser, a key, ffmpeg or a VLM; the live/headless checks are one-time acceptance steps.

- **FR-27 No console errors.** Every route references only existing assets, so no static 404 is logged. The favicon exists. Placeholder pages call no endpoint. Chart.js is guarded (`window.Chart`). `replaceState` is try/caught. Page scripts only run with their page's DOM. With the API and the deployed URLs reachable, no page logs a JavaScript error.

## Non-functional requirements

- **Performance.** Each page fetches only what it renders: `/` summary + KPIs + alerts; `/video` legs + per-leg alerts/frames/telemetry; `/alerts` KPIs + legs + alerts; `/events` events; `/search` frames; `/entities` entities; `/assistant` only on submit; `/experiments` experiments. No page loads Chart.js except `/video`, and no page loads Tailwind. The composer reads two small files per request and substitutes strings; it adds no measurable latency beside FastAPI's own response.
- **Reliability.** One panel's failure never blanks another page or the nav. Every error surfaces the API `detail` with Retry. The video, Chart.js and one endpoint being unavailable keep the rest of that page usable. A missing database (`503`) renders per-panel errors on every async page.
- **Accessibility.** Server-rendered nav without JS, one h1, skip link, landmarks, focus-visible, `aria-current`, `aria-pressed`, `aria-busy`, text+colour severity signals, descriptive link names and reduced-motion support.
- **Security.** All API-derived strings are escaped or property-assigned; no untrusted string reaches `innerHTML`; no `eval`/`new Function`; no cookies or storage; media URLs come from the API; URL parameters are parsed with `URLSearchParams` and only numeric/known values are used in attributes; no credentials or outbound calls other than the same-origin API and Google Fonts.
- **Maintainability.** One layout, one nav source, one page table, one shared helper file and one script per page. Endpoint paths appear once in `DSA.API`. Adding a page means adding one `PAGES` entry and one fragment, not editing every other page.
- **Deployability.** No build step, no Node, no environment variable, no new Python package, no Render setting. Chart.js is a committed vendored file; fonts are the only external request. Feature 14 can reuse the renderer.

## Flow

1. `GET /video` → FastAPI's `register_pages` route → `render_page("video")` reads `layout.html` and `pages/video.html`, substitutes title/description/nav/body/scripts and returns `text/html`. The nav marks Video active.
2. The browser loads Google Fonts, `styles.css`, the vendored Chart.js, `core.js` and `video.js` (all deferred, in order). No Tailwind or other CDN script.
3. `video.js` reads `?leg`/`?t`, fetches `/api/legs`, selects the resolved leg, sets the source and, after metadata, seeks to the clamped `t`.
4. Leg selection fetches that leg's alerts (timeline/map), frames (captions) and telemetry (map/charts), and caches them. `timeupdate` drives the timeline, captions, map marker, chart cursors and replay toasts as today.
5. `GET /alerts?severity=high&zone=main_gate` renders the alerts page; `alerts.js` reads the same parameters, presses the matching chips, fetches `/api/kpis`, `/api/legs` and the filtered `/api/alerts`, and writes parameter changes back to the URL.
6. `GET /search?leg=B&objects=car:black&q=basement` renders the search page; `search.js` fetches the unfiltered frame domain, applies the URL filters to the controls and runs the filtered `/api/frames/search` request. Each result links to `/video`.
7. `GET /` renders the overview; `overview.js` loads summary, KPIs and all alerts, sorts and slices the five latest, and links each seekable alert to `/video`.
8. `GET /assistant` renders the chat; `assistant.js` posts to `/api/qa` exactly as feature 10 did.
9. `GET /experiments` renders the feature-13 results; `GET /how-it-works`, `/telemetry` and `/reports` are static; the first two placeholders make no fetch.
10. Any refresh repeats the same route render and URL-derived state; no server state and no storage is involved.

## Edge cases and error handling

- **Unknown page path.** FastAPI's JSON 404 remains; no catch-all HTML page is added. `/api/*` and `/media/*` keep their JSON 404s.
- **Trailing slash.** FastAPI's default redirect serves the canonical no-slash path; generated links never add a trailing slash.
- **Invalid/absent `leg`.** `resolveLeg` falls back to the first leg; the page still loads and the URL is canonicalised on the next explicit change.
- **`t` before metadata or out of range.** Store it as pending, apply after `loadedmetadata`; clamp to duration; negative/NaN → 0.
- **Alert/event/frame without footage.** Rendered as a non-link (article/plain li); no `href` with `null`, no dead click.
- **Simulated alerts.** Never render as links, never seek, never enter the real feed, timeline, KPI, event, search or entity data.
- **Unknown `severity`/`zone`/`objects`/`q`.** The API returns its normal empty list; the page renders the empty state, not an error. The chip remains pressed if it is a known chip; an unknown zone from the URL is shown as a removable zone chip.
- **Malformed `from`/`to`.** Ignore the malformed bound (or reset that slider to the domain edge); never build an invalid ISO string.
- **`from` after `to`.** Clamp as today; the URL is rewritten to the effective values.
- **Empty tables.** Overview shows zero KPIs and `No alerts recorded.`; alerts/events/entities/search show their existing empty copy; video shows its no-legs/no-alerts/no-captions/no-telemetry states.
- **Missing database (`503`).** Each async page shows the `detail` with Retry; nav and static pages still work.
- **Chart.js missing.** `/video` shows `Charts unavailable — Chart.js did not load.` and keeps the numeric telemetry readout; no uncaught error.
- **Video load failure.** `player-status` shows `Video unavailable — {video_file}` with Retry; the rest of `/video` stays usable.
- **`history.replaceState` unavailable** (for example `file://`). The try/catch leaves the page working; filters still apply in memory.
- **Fonts or vendor script blocked.** System fonts fall back; `/video` takes its Chart.js fallback; no other page depends on a CDN.
- **Very long text.** The existing clamps/wraps and internal scrolling apply; no horizontal page scroll at 360px.
- **No JavaScript.** The server-rendered nav and page copy remain; the `<noscript>` notice points to the JSON API. Async panels do not render.
- **Replay and navigation.** Replay remains a `/video` feature; leaving the page unloads it. No other page starts or controls playback.

## Testing requirements

**Integration — rewritten `tests/test_dashboard.py` (TestClient, no browser)**
- `test_page_routes_served`: for every `PAGES` path, `GET` → `200`, `text/html`; body contains `Drone Security Analyst`, `id="main"`, the skip link, `<nav class="primary-nav"`, and no old placeholder sentence. Assert the route's unique panel ids are present, for example `/` has `summary-text`/`kpi-grid`/`latest-alert-list`; `/video` has `player`/`timeline`/`site-map`/`altitude-chart`; `/alerts` has `alert-list`/`alert-filters`; `/events` has `event-list`; `/search` has `search-results`; `/entities` has `entity-grid`; `/assistant` has `chat-form`; `/experiments` has `experiments-fps`; `/telemetry` has `telemetry-placeholder`; `/reports` has `reports-placeholder`; `/how-it-works` has `pipeline-diagram`.
- `test_pages_do_not_leak_each_others_panels`: `/` does not contain `id="player"`, `id="alert-list"`, `id="chat-form"` or `id="search-results"`; `/video` does not contain `id="chat-form"` or `id="entity-grid"`; `/alerts` does not contain `id="player"`. This proves the split is real.
- `test_nav_is_shared_and_active`: every route parses the same 11 nav hrefs in the same order (`/`, `/video`, `/alerts`, `/events`, `/search`, `/entities`, `/telemetry`, `/assistant`, `/reports`, `/experiments`, `/how-it-works`); exactly one link has `aria-current="page"` and it matches the requested path; labels match FR-3; the nav contains no `http://`.
- `test_page_titles`: every route's `<title>` equals the FR-1 title; every route has a `<meta name="description">`.
- `test_assets_served`: `/static/styles.css` → `200` `text/css` with `--critical`; `/static/js/core.js` and each page script → `200` JavaScript; `/static/vendor/chart.umd.min.js` → `200` JavaScript; `/static/favicon.svg` → `200`; `/static/nope.js` → `404`.
- `test_no_cdn_scripts`: parse every route's `<script src=…>`; the only allowed values are `/static/js/core.js`, the route's page script, and `/static/vendor/chart.umd.min.js` on `/video`; no `cdn.tailwindcss.com` and no `cdn.jsdelivr.net` appear in any rendered page. Google Fonts stylesheet remains allowed.
- `test_script_order`: `/video` lists the vendored Chart.js before `core.js` before `video.js`; every other page lists `core.js` before its page script; placeholder/static pages list only `core.js`.
- `test_shared_helpers_and_no_duplication`: read every JS file; `core.js` defines the `DSA` helpers and the endpoint map; every page script references `DSA`; across all JS there is no `http://`, `eval(`, `new Function`, `localStorage`, `sessionStorage` or `document.cookie`; no page script redefines `esc`, `clock`, `apiGet` or `severityLabel`.
- `test_dashboard_references_every_used_endpoint`: across all page scripts, the used paths appear: `/api/summary`, `/api/kpis`, `/api/legs`, `/api/alerts`, `/api/events`, `/api/frames/search`, `/api/entities`, `/api/telemetry`, `/api/scenarios`, `/api/experiments`, `/api/qa`; the rendered rows still use `video_url`, `evidence_url`, `thumb_url`.
- `test_deep_link_contract`: source-level assertions that the JS uses `URLSearchParams` and `history.replaceState`, defines `videoLink`/`resolveLeg`, accepts the `leg` aliases, and reads/writes `leg`, `t`, `severity`, `zone`, `source`, `from`, `to`, `objects`, `q`. Assert an alert/event/frame link builder produces a `/video?leg=` href, and there is no client-side `seekTo` outside `video.js`.
- `test_states_preserved`: the FR-22 copy strings all remain across the JS; `aria-busy`, `AbortController` and Retry remain.
- `test_placeholders_do_not_fetch`: the `/telemetry` and `/reports` HTML contain their placeholder copy and no `<script src="/static/js/...">` beyond `core.js`; their text mentions `/video`, `/alerts` or `/events` as links.
- `test_no_api_or_media_shadowing`: `/api/definitely-not-a-route` → `404` JSON; `/media/definitely-not-a-file` → `404` JSON; an unknown page path → `404` JSON.
- `test_keyboard_and_a11y_source`: each route has one skip link, one `<nav aria-label="Primary">`, one `aria-current="page"`, a single h1; `styles.css` still has `:focus-visible`, `prefers-reduced-motion` and the CLAUDE.md tokens.
- `test_root_and_json` (existing `tests/test_api.py`) still passes: `/` is `200` `text/html` and contains `Drone Security Analyst`.

**Live/headless acceptance (one-time, laptop, committed DB)**
- Start `uvicorn app.main:app --port 8000`; open each of the 11 routes and capture console messages. Assert no JS errors and no failed asset/API requests on any route. Confirm the nav is active on each and the page heading/title matches.
- Open `/video?leg=leg2&t=12.5`: leg B is selected, the player seeks to 12.5 s (clamped), the caption at that moment is shown, and refresh restores it.
- From `/`, click a latest alert: the browser lands on `/video?leg=…&t=…` and the player seeks to that evidence frame. Repeat from `/alerts`, `/events` and a `/search` result.
- Open `/alerts?zone=main_gate&severity=high`, refresh: both chips stay pressed and the same rows render; switch to simulated, refresh: the simulated feed and note remain; switch back.
- Open `/search?leg=B&objects=car:black&q=basement`, refresh: the same filters and result count render; Clear returns to `/search`; clicking a card opens `/video` at its frame.
- Confirm every feature-12 behaviour on `/video`: map path/marker and CCTV camera, altitude/battery charts with cursor and thresholds, 1×/5×/10× replay with one toast per alert in order, stop/complete copy, captions tracking playback, timeline markers A 1 / B 6 / C 5.
- Confirm `/assistant` answers the two suggested questions with the existing cached answers and renders a retryable error when the API is blocked; `/experiments` renders the feature-13 tables and decision line; `/how-it-works` renders the diagram; `/telemetry` and `/reports` render their placeholders with working links.
- Resize to 360, 390, 768, 1024 and 1440px: no horizontal page scroll; the nav scrolls internally; panels stack; the KPI and frame grids follow the existing breakpoints.
- Tab through every page: skip link first, nav links, panel controls, alert/event/frame links and chat form reachable and activatable; focus rings visible; no focus trap.

**Regression**
- `pytest -q` fully green, including the rewritten dashboard tests and the existing API, deploy, rule, QA and experiment suites.
- `requirements.txt` unchanged; no new Python package; `app/` imports no offline tooling; the committed DB is untouched.

## Implementation plan

1. **Page table + layout + routes.** Add `app/pages.py`, `app/templates/layout.html`, and one minimal fragment per route; replace `dashboard()` in `app/main.py` with `pages.register_pages(app)`; add the nav/page/placeholder CSS. Verify: every route `200 text/html`, nav links and active state, titles. `pytest tests/test_dashboard.py -k "route or nav or title"`.
2. **Shared assets.** Move helpers into `app/static/js/core.js`, split the old renderers into page scripts, add `favicon.svg`, vendor Chart.js 4.4.7, remove `app.js` and the Tailwind/Chart CDN tags. Verify: every route's scripts exist, `/video` includes the vendor file, no CDN, no 404 assets.
3. **Overview.** Implement summary, KPIs and the five latest alerts with links and states. Verify: DOM values and alert hrefs; empty/error states with the API blocked.
4. **Video.** Move player/legs/timeline/captions/replay/toasts/map/charts, implement `?leg`/`?t`, and update the URL on leg changes and explicit seeks. Verify: alert link and refresh seek; replay and toasts; chart fallback; console clean.
5. **Alerts.** Move the feed, severity/zone chips and real/simulated switch, implement `?severity`/`?zone`/`?source`, and make seekable rows links. Verify: filter refresh, simulated refresh, empty/error, href target.
6. **Events + search.** Move the event log with links; move the search panel with `?leg`/`?from`/`?to`/`?objects`/`?q`, frame-card links, debounce/abort. Verify: refresh persists both pages; impossible query shows empty.
7. **Entities + assistant + experiments + static pages.** Move the entity cards, chat, experiment results, how-it-works and the two placeholders. Verify: feature-10/13 behaviour and placeholder copy.
8. **Contract, accessibility, responsive, live audit.** Rewrite `tests/test_dashboard.py` (FR-26/Testing), run `pytest -q`, then the headless/console/live checklist at 360–1440px and the full acceptance checklist.

## Acceptance checklist

- [ ] `.claude/specs/16-multipage-dashboard.md` exists with every section above.
- [ ] All 11 routes return `200 text/html` from one server-composed layout; there is no catch-all page route.
- [ ] Every route has the same 11-item nav with exactly one `aria-current="page"` matching the path; the nav is server-rendered and responsive.
- [ ] `/video?leg=leg2&t=12.5` selects leg B, seeks to 12.5 s and survives refresh; invalid leg/`t` fall back safely.
- [ ] Alert, event and frame rows with footage are links to `/video?leg=…&t=…`; rows without footage are not links.
- [ ] `/alerts?zone=main_gate&severity=high` filters the feed and survives refresh; `source=simulated` survives refresh.
- [ ] `/search?leg=B&objects=car:black&q=…` filters the grid and survives refresh; Clear resets to `/search`.
- [ ] The overview shows the summary, four KPI cards and the five latest alerts, sorted `ts` descending.
- [ ] Every feature-9/12/13 surface is present: player/timeline/captions/replay, map, charts, toasts, alert feed/filters/switch, event log, search, entity cards, chat, Experiments, How-it-works.
- [ ] `/telemetry` and `/reports` are honest static placeholders that call no absent endpoint.
- [ ] Every async panel keeps its loading, empty and error + Retry state; no old copy is lost.
- [ ] All controls are keyboard-reachable with visible focus; skip link, nav landmark, one h1 and severity text+colour are preserved.
- [ ] No route loads Tailwind or a CDN script; Chart.js is vendored and loaded only on `/video`; the favicon exists; no console errors on any route.
- [ ] No API, schema, committed-row, media or `requirements.txt` change; `/api` and `/media` are not shadowed.
- [ ] `tests/test_dashboard.py` is rewritten and `pytest -q` is green.
- [ ] `render_page(key)` is reusable by feature 14 with no request or database dependency.

## UI/UX

**Route map (nav order):**

| Route | Screen | Content |
|---|---|---|
| `/` | Overview | AI summary, four KPI cards, five latest alerts as links |
| `/video` | Patrol footage | Leg tabs, player, timeline, captions, replay, map, altitude/battery charts |
| `/alerts` | Alerts | Count, severity/zone chips, real/simulated switch, full episode feed |
| `/events` | Event log | Ordered `first_seen`/`left` rows, seekable when footage exists |
| `/search` | Frame search | Leg chips, time range, object chips, text, thumbnail grid (cards link to `/video`) |
| `/entities` | Entities | Best-frame cards with type, colour, zone, first/last seen, visits |
| `/telemetry` | Telemetry | Static placeholder; links to Patrol footage |
| `/assistant` | Assistant | Existing suggestion chips + chat |
| `/reports` | Reports | Static placeholder for feature 20; links to Alerts/Events |
| `/experiments` | Experiments | Feature-13 tables, decision line, retry |
| `/how-it-works` | How it works | Static pipeline diagram, offline/online copy and rules |

**Shared shell:** topbar with brand (link to `/`), `Patrol review` chip and `/docs`; one horizontal primary nav with the active item accent-tinted and `aria-current="page"`; `<main id="main">`; skip link; footerless dark mission-control surface using the CLAUDE.md tokens. Page headings are `<h2>`; the brand is the only `<h1>`.

**States:** each async page keeps skeleton/loading panels, its specific empty copy and an inline error with Retry. Placeholder and How-it-works pages are static. `/video` additionally keeps the player, timeline, caption, map, chart and replay states.

**Responsive behaviour:** nav is a single internally scrolling strip at all widths; topbar stacks at 720px; every panel spans 12 below 1100px; `/video` becomes one column (player, map, charts); KPI 2×2 until 460px; frame grid 4→3→2→1 at 1200/720/460px; no horizontal page scroll at 360px.

**Tone:** same dark mission control as features 9/12; mono for timestamps, ids and data; severity colour never the only signal.

## Backend / API contract

No new API routes or response changes. The pages consume the existing contract exactly:

| Page | Calls |
|---|---|
| `/` | `GET /api/summary`, `/api/kpis`, `/api/alerts` |
| `/video` | `GET /api/legs`, `/api/alerts?leg=`, `/api/frames/search?leg=`, `/api/telemetry?leg=` |
| `/alerts` | `GET /api/kpis`, `/api/legs`, `/api/alerts?severity=&zone=&leg=`, `/api/scenarios` (simulated only) |
| `/events` | `GET /api/events` |
| `/search` | `GET /api/legs`, `/api/frames/search?leg=&from=&to=&objects=&q=` |
| `/entities` | `GET /api/entities` |
| `/assistant` | `POST /api/qa` on submit |
| `/experiments` | `GET /api/experiments` |
| `/telemetry`, `/reports`, `/how-it-works` | none |

Existing filters and ordering are used unchanged. Media URLs (`video_url`, `evidence_url`, `thumb_url`) are used as returned. No auth, CORS, request headers or response fields are added.

## Data model

Not applicable: no tables, columns, indexes or migrations. The feature is a read-only client of the committed `data/droneops.db` through the existing routers.

## Security considerations

- **XSS:** every API-derived value is inserted with `textContent`, property assignment or `esc()`; query parameters are only used in escaped attributes or encoded API query strings; no raw parameter reaches HTML.
- **No secret or stored state:** no key, `.env`, cookie, `localStorage`, `sessionStorage`, analytics or outbound service other than the same-origin API and Google Fonts.
- **Third-party code:** no script CDN remains; Chart.js is a committed vendored file. Fonts are the only external stylesheet. If fonts fail, system fallbacks keep the page legible.
- **Path safety:** links are authored root-relative page paths or API-provided media URLs; the client never constructs a media path from user input. Feature 8's containment checks remain the boundary.
- **Read-only:** no page writes; the only POST is `/api/qa`, whose contract is unchanged.

## External services and cost/rate limits

- **Google Fonts** (Inter, JetBrains Mono) is the only third-party browser request; it is free and keyless. Blocking it falls back to system fonts without breaking any page.
- **No VLM, LLM, ffmpeg or Render-specific service** is used by this feature. Chart.js is served from the repository. There is no new rate limit or cost.
