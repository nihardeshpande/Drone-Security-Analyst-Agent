# Features — Drone Security Analyst Agent

Walking-skeleton order: one clip runs end to end first, then widen to all clips and richer UI.
Use as `/create-spec <n> <name>`.

Flagged assumptions:
- Clip → leg mapping (A/B/C) is unknown from the `Screen Recording *.mp4` filenames; the mapping lives in `app/config.py` and is pinned down during `frame-ingest`.
- No system ffmpeg on this machine → offline extraction uses `imageio-ffmpeg` (pip wheel).

## Core

1. **frame-ingest** [core]
   Extract frames from one clip at 2 fps (motion gating optional) into `data/`, write `frames` rows, copy clip to `data/videos/`, generate thumbnails.
   Deps: —. Verify: `pytest` finds N frames + thumbnails for leg A; seeking works locally.

2. **vlm-captioning-cache** [core]
   Offline Gemini Flash pass over extracted frames → captions + structured detections cached in `detections`. Never call Gemini if a cached result exists.
   Deps: 1. Verify: re-run ingest script makes zero new VLM calls.

3. **telemetry-sim** [core]
   Generate simulated telemetry (time, x/y or lat/lon, altitude, battery, zone) per leg, joined to frames by timestamp; telemetry supplies the zone name.
   Deps: 1. Verify: every frame resolves to a zone.

4. **sqlite-index-search** [core]
   FTS5 index over captions/events + indexes for time- and object-based frame queries.
   Deps: 1, 2. Verify: search by time range, object chip and free text returns correct frames.

5. **entity-memory** [core]
   Merge detections into entities: same zone + time window unless a distinguishing feature matches; count visits by gap threshold; keep a best-frame thumbnail per entity.
   Deps: 2, 3. Verify: the 3 clips' cars/persons produce the expected entity count.

6. **rule-engine-schedule** [core]
   Deterministic rules — after-hours person, brief unexplained person <3s, after-hours vehicle, multi-vehicle burst, battery <20%, altitude out of band, loitering — with severity and cooldown/dedup. Zone schedules live in `app/config.py`.
   Deps: 2, 3. Verify: real clips fire the expected after-hours alerts.

7. **text-scenarios-pytest** [core]
   Scripted text scenarios ("Frame 1: blue truck at gate") for midnight and loitering cases, driven through the rule engine as pytest fixtures and shown under a "Simulated scenario" switch.
   Deps: 6. Verify: pytest proves each rule, including ones the real clips can't trigger.

8. **rest-api** [core]
   FastAPI app exposing all JSON endpoints the dashboard needs, plus Range-served video and thumbnails from `data/`.
   Deps: 4, 5, 6. Verify: pytest hits every endpoint; `curl -H "Range: bytes=0-1024"` returns 206.

9. **dashboard-core** [core]
   Must-haves 1–7: header with KPIs and AI summary, video player + severity-marked timeline + synced captions, alert feed with evidence and actions, event log, frame search, entity cards, chat box with suggested-question chips. Loading/empty/error states, keyboard-friendly.
   Deps: 8. Verify: all 7 must-haves work against local API in the browser.

10. **qa-agent-summary** [core]
    Q&A agent with local tools (search_frames, get_entity, get_alerts, get_summary) over SQLite; cached answers for suggested questions; deterministic intent router for free-form. Optional live Gemini phrasing only when an env key is set, rate-limited, with fallback to the local answer.
    Deps: 4, 5, 6. Verify: suggested questions answer from cache; free-form routes correctly.

11. **deploy-render** [core]
    Render free tier deploy: requirements.txt-only runtime, committed `data/`, start command reads `$PORT`. Static-export fallback stays possible (see 14).
    Deps: 8, 9, 10. Verify: deployed URL serves the dashboard; video seeking verified on the deployed URL.

## Wow (only after core is deployed)

12. **dashboard-wow** [wow]
    Patrol map (SVG site plan, zones light on alerts, drone marker on telemetry path), synced telemetry charts with playback cursor, 1x/5x/10x replay mode with alert toasts, detection boxes (if the spike shows they're accurate), simulated-scenario switch, Experiments tab, How-it-works tab.
    Deps: 11. Verify: each wow feature works on the deployed URL.

13. **experiments** [wow]
    Spike comparing 1/2/4 fps on catching the sub-second person (recall vs cost) and stateless vs stateful entity merging; results surfaced in the Experiments tab.
    Deps: 6. Verify: numbers reported; sampling default confirmed or changed.

14. **export-static** [wow]
    Script dumping every JSON endpoint to files so the dashboard runs on a free static host, with the Q&A intent router ported to JS.
    Deps: 8. Verify: exported site answers suggested questions with no backend.
