# Features — Drone Security Analyst Agent

Walking-skeleton order: one clip runs end to end first, then widen to all clips and richer UI.
Use as `/create-spec <n> <name>`. Each entry lists what the feature contains and its acceptance criteria; full specs are written per feature with `/create-spec`, not here.

Flagged assumptions:
- Clip → leg mapping (A/B/C) is unknown from the `Screen Recording *.mp4` filenames; the mapping lives in `app/config.py` and is pinned down during `frame-ingest`.
- No system ffmpeg on this machine → offline extraction uses `imageio-ffmpeg` (pip wheel); it is never imported in `app/`.
- Clip facts (from the assignment brief): A = drone, 24s, zone `perimeter_street`, clock 07:10, many white/grey cars; B = CCTV, 17s, zone `basement_exit`, clock 06:40, person on sidewalk, black car exits basement, second person top-left for 1–2s; C = CCTV, 11s, zone `main_gate`, clock 06:50, red car + 2 black cars enter, worker enters, person bottom-left for <1s.

## Core

1. **frame-ingest** [core]
   Extract frames from one clip at 2 fps (motion gating optional) into `data/`, write `frames` rows, copy clip to `data/videos/`, generate thumbnails.
   Consists of: `scripts/ingest_frames.py` using `imageio-ffmpeg` (scripts only, never `app/`); clip→leg map, fps, motion-gating threshold and clip metadata (duration, clock time) in `app/config.py`; frame images + small thumbnails under `data/`; clip copies under `data/videos/`; `frames` rows (leg, ts, video_offset, image_path, thumb_path).
   Deps: —.
   Acceptance: leg A yields ~48 frames + thumbnails (24s × 2 fps); counts per leg match config durations; local video seeking works; re-running is idempotent (no duplicate frames).

2. **vlm-captioning-cache** [core]
   Offline Gemini Flash pass over extracted frames → captions + structured detections cached in `detections`. Never call Gemini if a cached result exists.
   Consists of: `scripts/run_vlm.py` (vision pass per frame); one-sentence caption per frame + structured detections (kind person|vehicle, label, color, bbox, conf) written to `detections`; cache key = frame content hash; a Perception interface (TextDetector, VLMDetector) so scripted text scenarios can drive the same pipeline; batched, resumable requests to respect the free tier.
   Deps: 1.
   Acceptance: re-running the script makes zero new VLM calls; leg A detections include the white/grey cars; leg B detects the black car and both persons; leg C detects the red car and the worker; captions are single sentences.

3. **telemetry-sim** [core]
   Generate simulated telemetry (time, x/y or lat/lon, altitude, battery, zone) per leg, joined to frames by timestamp; telemetry supplies the zone name.
   Consists of: `scripts/gen_telemetry.py`; per-leg scenarios in `app/config.py` (drone leg A: path, altitude profile, battery drain incl. a scripted low-battery dip; CCTV legs B/C: fixed camera position, zone only); `telemetry` rows joined to `frames` by timestamp; telemetry is the only source of the zone name downstream.
   Deps: 1.
   Acceptance: every frame resolves to exactly one zone; legs A/B/C map to perimeter_street/basement_exit/main_gate; the battery profile crosses 20% at the scripted moment; timestamps line up with frame ts.

4. **sqlite-index-search** [core]
   FTS5 index over captions/events + indexes for time- and object-based frame queries.
   Consists of: FTS5 virtual table over frame captions + event text; indexes `frames(leg, ts)` and `detections(kind, label)`; query helpers for the three dashboard paths: time range, object chips (person, car by color, truck), free text; clean empty-result handling.
   Deps: 1, 2.
   Acceptance: search by time range, object chip and free text each return the expected frames for leg A; "black car" finds leg B basement-exit frames; an impossible query returns an empty list, not an error.

5. **entity-memory** [core]
   Merge detections into entities: same zone + time window unless a distinguishing feature matches; count visits by gap threshold; keep a best-frame thumbnail per entity.
   Consists of: `scripts/build_entities.py`; merge rule = same zone + time window unless type+color (distinguishing feature) matches; visits counted by a gap threshold in `app/config.py`; cross-clip merging off by default (same car in zones B and C stays two entities); `entity_sightings` rows; best-frame thumbnail = highest-confidence detection per entity.
   Deps: 2, 3.
   Acceptance: leg B yields one black-car entity + one sustained person entity + one brief person entity; leg C's red car and black cars are distinct entities; each entity has a thumbnail and correct first_seen/last_seen/visits; expected entity counts asserted in pytest.

6. **rule-engine-schedule** [core]
   Deterministic rules — after-hours person, brief unexplained person <3s, after-hours vehicle, multi-vehicle burst, battery <20%, altitude out of band, loitering — with severity and cooldown/dedup. Zone schedules live in `app/config.py`.
   Consists of: `app/rules.py` with the 7 rules, each with severity + cooldown + dedup key; per-zone schedules in `app/config.py` (main_gate + basement_exit closed until 08:00, perimeter_street always open) so the real clips' clocks (06:40–07:10) fire alerts; emits `alerts` + assignment-format `events` rows ("Black sedan exiting basement, 06:41."); recommended actions LLM-written offline and cached in the alert row.
   Deps: 2, 3, 5.
   Acceptance: leg B fires after-hours person + after-hours vehicle + brief-person alerts; leg C fires after-hours vehicle + multi-vehicle burst; a repeated trigger within cooldown is deduped (one alert); daytime street footage fires no after-hours alert.

7. **text-scenarios-pytest** [core]
   Scripted text scenarios ("Frame 1: blue truck at gate") for midnight and loitering cases, driven through the rule engine as pytest fixtures and shown under a "Simulated scenario" switch.
   Consists of: pytest fixtures feeding scripted frame text through TextDetector into the same rule engine; scenarios for midnight person at gate ("Blue Ford F150 spotted at garage, 12:00."), loitering worker, low battery and altitude-band violations; resulting rows flagged `simulated` and excluded from the real-footage default view; powers the dashboard's "Simulated scenario" switch.
   Deps: 6.
   Acceptance: pytest proves each of the 7 rules, including the ones the real clips can't trigger; simulated rows never leak into the real-footage default view; fixtures run without any VLM key.

8. **rest-api** [core]
   FastAPI app exposing all JSON endpoints the dashboard needs, plus Range-served video and thumbnails from `data/`.
   Consists of: `app/main.py` + routers per `architecture.md` (summary, kpis, legs, alerts, events, frames/search, entities, telemetry, qa); `/media/videos/{file}` with HTTP Range support; `/media/thumbs/{path}`; static serving of the single-page dashboard; no VLM or ffmpeg imports anywhere in `app/`.
   Deps: 4, 5, 6.
   Acceptance: pytest hits every endpoint and asserts the response schema; `curl -H "Range: bytes=0-1024"` on /media/videos returns 206 with correct Content-Range; every endpoint returns plain JSON (static-export friendly); filtering by severity/zone/leg works.

9. **dashboard-core** [core]
   Must-haves 1–7: header with KPIs and AI summary, video player + severity-marked timeline + synced captions, alert feed with evidence and actions, event log, frame search, entity cards, chat box with suggested-question chips. Loading/empty/error states, keyboard-friendly.
   Consists of: single-page app served by FastAPI (no build step — Alpine.js/vanilla JS, Tailwind CDN, Chart.js CDN, inline SVG; design tokens from CLAUDE.md). (1) Header: project name, one-sentence AI summary, KPI cards — alerts by severity, objects, entities, patrol legs. (2) Video player: timeline strip with alert markers colored by severity, click to seek, caption panel synced to currentTime. (3) Alert feed: severity badge, rule, zone, time, evidence thumbnail, recommended action; click jumps the video. (4) Event log in the assignment format. (5) Frame search: time-range slider, object chips, FTS5 box, thumbnail grid. (6) Entity cards: thumbnail, type/color, first seen, last seen, visits. (7) Chat box with suggested-question chips.
   Deps: 8.
   Acceptance: all 7 must-haves work against the local API in the browser; clicking an alert or marker seeks the video to the right moment; captions track playback; loading, empty and error states exist for every async panel; all controls keyboard-reachable.

10. **qa-agent-summary** [core]
    Q&A agent with local tools (search_frames, get_entity, get_alerts, get_summary) over SQLite; cached answers for suggested questions; deterministic intent router for free-form. Optional live Gemini phrasing only when an env key is set, rate-limited, with fallback to the local answer.
    Consists of: tool functions reading SQLite; `qa_cache` rows for the suggested questions ("What objects were in the video?", "Show all truck events"); deterministic intent router (keywords → tool + params) for free-form questions; optional live Gemini call that only rephrases the local answer when GEMINI_API_KEY is set, rate-limited, with automatic fallback; chat panel wired to `POST /api/qa`.
    Deps: 4, 5, 6, 8.
    Acceptance: suggested questions answer from cache (no tool run, no VLM call); the router answers free-form questions deterministically in pytest; without an env key nothing ever calls Gemini; with the key set and rate limit hit, the local answer still comes back.

11. **deploy-render** [core]
    Render free tier deploy: requirements.txt-only runtime, committed `data/`, start command reads `$PORT`. Static-export fallback stays possible (see 14).
    Consists of: Render free-tier web service (Python runtime, no Docker); start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`; `requirements.txt` as the only runtime deps; committed `data/` (DB, thumbnails, videos); README with deploy steps and a free-tier spin-down note.
    Deps: 8, 9, 10.
    Acceptance: deployed URL serves the dashboard with real data; video seeking verified on the deployed URL via HTTP Range; no build step or key needed on Render; cold start after spin-down still works.

## Wow (only after core is deployed)

12. **dashboard-wow** [wow]
    Patrol map (SVG site plan, zones light on alerts, drone marker on telemetry path), synced telemetry charts with playback cursor, 1x/5x/10x replay mode with alert toasts, detection boxes (if the spike shows they're accurate), simulated-scenario switch, Experiments tab, How-it-works tab.
    Consists of: inline-SVG site plan with zones that light on alerts and a drone marker moving along the telemetry path; altitude + battery charts (Chart.js) with a playback cursor synced to the video; replay mode at 1x/5x/10x streaming cached events with alert toasts; detection boxes over the video (only if feature 13 proves they're accurate); real-footage vs simulated-scenario switch; Experiments tab (feature 13 results); How-it-works tab with pipeline diagram.
    Deps: 11, 13 (boxes only).
    Acceptance: each wow feature works on the deployed URL, not just locally; map marker matches telemetry ts; replay at 10x fires toasts in the right order; the simulated switch cleanly filters rows.

13. **experiments** [wow]
    Spike comparing 1/2/4 fps on catching the sub-second person (recall vs cost) and stateless vs stateful entity merging; results surfaced in the Experiments tab.
    Consists of: fps spike re-running legs B/C at 1/2/4 fps, measuring whether the sub-second person is caught vs frames processed and VLM calls; stateless vs stateful entity-merge comparison on visit counts; results table rendered in the Experiments tab; sampling decision recorded in `app/config.py`.
    Deps: 2, 5.
    Acceptance: numbers reported (fps, frames, VLM calls, caught/not per leg); the 2 fps default is confirmed or changed based on the data; merge-comparison table shows a concrete difference on leg B's person.

14. **export-static** [wow]
    Script dumping every JSON endpoint to files so the dashboard runs on a free static host, with the Q&A intent router ported to JS.
    Consists of: `scripts/export_static.py` dumping every JSON endpoint to files under `data/export/`; the Q&A intent router ported to JS reading dumped answers; dashboard falls back to dumped JSON when no backend is reachable.
    Deps: 8, 10.
    Acceptance: exported site opened from the file system or a free static host answers suggested questions with no backend running; every dashboard-core panel renders from dumped JSON.
