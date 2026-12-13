# 11 — deploy-render

**Feature:** 11 · **Name:** deploy-render · **Tier:** core · **Status:** draft (2026-12-13)

## Overview

**Purpose.** Put the finished analysis product on a public URL: a Render free-tier Python web service that installs `requirements.txt`, starts `uvicorn app.main:app` on `$PORT`, and serves the committed SQLite DB, thumbnails and videos with no API key, no build step and no Docker. Ship the deployment as reproducibility artefacts (pinned runtime deps, a `render.yaml` blueprint) plus a README with the deploy and verification steps.

**Problem.** Everything through feature 10 runs locally only. There is no `README.md`, no `render.yaml`, no `PYTHON_VERSION` pin, and `requirements.txt` uses open ranges (`fastapi>=0.115,<1.0`, `uvicorn>=0.30,<1.0`), so a Render build resolves whatever is newest on build day. The feature-8 acceptance for HTTP Range (`206`, `accept-ranges: bytes`, `content-range: bytes 0-1023/<size>`) was verified against local FastAPI 0.168.0 / Starlette 1.10.0 / uvicorn 0.56.0; an unpinned rebuild is free to change the one behaviour the video player depends on. A reviewer cannot open the dashboard without cloning the repo, so features 12 and 14 have nothing to build on.

**Expected outcome.** A public Render URL serves `/` (the mission-control dashboard), every `/api/*` endpoint and `/media/*` from the committed `data/`, with the same numbers as local (14 alerts, 550 detections, 22 entities, 106 frames, 22 events, 3 legs); `curl -H "Range: bytes=0-1023"` on each deployed leg video returns `206` with the exact `content-range`; `POST /api/qa` answers the suggested questions from `qa_cache` with no key configured; the service survives a free-tier spin-down and answers the first request after idle; `pytest` gains deploy-contract tests and stays green; static export (feature 14) remains possible because no server-only behaviour is introduced.

## Scope

**Included**
- `requirements.txt`: pin the verified runtime triple — `fastapi==0.168.0`, `starlette==1.10.0`, `uvicorn==0.56.0`. Dev/offline packages stay in `requirements-dev.txt`.
- `render.yaml` (new, repo root): one free-tier Python web service on branch `main`, explicit build and start commands, Python version pin, health check `/api/kpis`, region.
- `README.md` (new, repo root): what the app is, the exact start command, Blueprint and manual deploy steps, free-tier spin-down/cold-start note, local parity check, deployed-URL verification checklist (including Range), and the "no key needed" statement.
- `tests/test_deploy.py` (new): assertions for dependency pins, blueprint fields, absence of Docker/build files, committed data artefacts with exact-case paths, DB integrity/counts, `.gitignore` secrets rules, and the README deploy contract.
- Verification of the deployed URL against the acceptance checklist (manual, one-time per deploy).

**Excluded**
- Any change to `app/` runtime code, routers, response shapes, dashboard markup/JS, schema, queries or the committed DB rows. Feature 11 changes configuration and documentation only.
- Auth, rate limiting, custom domain, TLS configuration (Render provides HTTPS), CORS, analytics, uptime monitoring, CI pipelines, Docker, `gunicorn`/multiple workers, persistent disks, cron jobs.
- Rebuilding the DB or regenerating media. `data/` is already tracked (216 files, ~24 MB); the deploy consumes it as-is.
- Calling Gemini/OpenRouter at runtime. The deployed app is keyless and offline from third-party LLMs by design (features 8 and 10).
- Static export itself (feature 14) and the wow features (12, 13).

**Constraints**
- Runtime deps are `requirements.txt` only; `pip install -r requirements.txt` must succeed on Render's Linux/Python 3.12 image with no compiler or system packages. Render's default build is `pip install -r requirements.txt`; no `npm`, no build step.
- Start command is exactly `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Render injects `$PORT`; the process must bind that port or the health check fails.
- Free plan: no persistent disk, ephemeral writable filesystem, spin-down after idle, monthly instance-hour allowance. The app is read-only, so this is acceptable; SQLite still creates empty `droneops.db-wal`/`-shm` sidecars on connect (already gitignored).
- Repo file sizes are within GitHub limits: largest video `legA_perimeter_street.mp4` is 5,289,259 bytes. No Git LFS.
- The committed DB is internally consistent and in WAL mode: `PRAGMA integrity_check` = `ok`; counts are frames 106, detections 550, telemetry 106, entities 22, entity_sightings 206, alerts 14, events 22, qa_cache 2. No `-wal`/`-shm` file is tracked.
- Python 3.12 line (local: 3.12.12). The exact patch must be in Render's supported list at deploy time; fall back to the nearest supported 3.12.x and record the value in the README.
- The deploy must not break static export: all data endpoints stay idempotent GETs returning plain JSON; media URLs stay root-absolute (`/media/...`, `/static/...`); no cookies, sessions or server-side state.

**Dependencies on other features:** Feature 8 (REST API + Range media) — built (`9c81f05`). Feature 9 (dashboard) — built (`c3c4f29`, `012cacf`). Feature 10 (QA agent + `qa_cache`) — built (`bb47b5c`). All three are in this branch's history; their specs (`08`, `09`, `10`) exist. None is unbuilt. Features 12 and 14 are consumers, not dependencies.

**Base branch note:** `main` contains only feature 1; `origin/main` reaches feature 7. Features 8–10 are unmerged feature-branch commits, so this branch is cut from `feature/10-qa-agent-summary` (the tip of the dependency chain), not from `main`. `main` is also checked out in a separate worktree (`D:/Flytbase-03`) on this machine, so the branch was created from the current tip without checking `main` out. Merging feature 11 must preserve 8, 9 and 10; `render.yaml` targets `main` and must not be deployed until that merge lands.

## Assumptions and design decisions

- **Blueprint plus README, not dashboard-only setup.** `render.yaml` makes the service reproducible and reviewable in the repo; the README keeps a manual "New → Web Service" path for anyone who cannot use Blueprints. Both encode the same build/start/health contract.
- **Pin the tested triple.** Range responses come from Starlette's `FileResponse`; the feature-8 test asserts `206`, `accept-ranges` and `content-range`. Pinning `fastapi==0.168.0`, `starlette==1.10.0`, `uvicorn==0.56.0` makes the deployed behaviour the one already tested. Transitive packages (`anyio`, `click`, `h11`, `idna`, `sniffio`, `typing-extensions`) may float; they do not affect Range.
- **`/api/kpis` is the health check.** It is a pure DB read and returns `200` only when the committed DB opens and answers. A missing DB already yields `503` from `get_conn`, so Render marks the deploy unhealthy instead of routing traffic to a broken app. `/` would also return `200` if only static files existed, which is a weaker signal.
- **Single uvicorn process, no gunicorn.** The free instance is 512 MB / 0.1 CPU; SQLite reads and file streaming are light. Multiple workers would not improve anything and cost memory.
- **Region `singapore`.** Closest to the author/assignment context; a one-line change in `render.yaml` if the reviewer prefers another free-tier region. Region does not affect correctness.
- **Service tracks `main`, `autoDeploy: true`.** Deploys are triggered by merges, matching the repo's feature-branch workflow. The initial deploy must wait until 08–10 are merged.
- **`qa_cache` makes the keyless QA acceptance possible.** The two suggested questions are already committed; `POST /api/qa` returns `cache:hit` answers with no env var. No Render environment variable other than `PYTHON_VERSION` is set.
- **No data rewrite.** The committed DB was verified against HEAD (`git hash-object data/droneops.db` equals `HEAD:data/droneops.db`, `8416bdca…`), so no checkpoint/recommit is needed. The spec keeps a checkpoint check as a guard in case future offline runs dirty the WAL before deployment.
- **`clips/` is not deployed.** Source footage is untracked local input; runtime media is the committed copies under `data/videos/`. The README says so explicitly so a deploy is not expected to include `clips/`.
- **Cold start is accepted, not hidden.** Free services spin down; the README states the behaviour and the dashboard's existing loading/Retry states cover the wait (the fetch layer has no client timeout). The acceptance check measures a real cold start rather than assuming one.

## User stories

- **US-1 (reviewer/grader):** As a reviewer I open one public HTTPS URL and see the mission-control dashboard with real data. *Acceptance:* `GET /` is `200 text/html` with title "Drone Security Analyst — Mission Control"; the page renders 14 alerts, 550 detections, 22 entities, 106 frames, 22 events and 3 legs without any local setup, key or build step.
- **US-2 (Render platform):** As Render I clone `main`, run `pip install -r requirements.txt`, start the declared command on the injected `$PORT`, and probe `/api/kpis`. *Acceptance:* build succeeds with the pinned deps and Python 3.12.x; the start log shows `Uvicorn running on http://0.0.0.0:<PORT>`; the health check returns `200` JSON.
- **US-3 (browser video player, feature 9):** As the player I request byte ranges so seeking an alert works on the deployed URL. *Acceptance:* a `Range: bytes=0-1023` request to each deployed `/media/videos/leg*.mp4` returns `206`, `accept-ranges: bytes`, and the exact `content-range` for that file; clicking an alert in the dashboard seeks the video to its `video_offset`.
- **US-4 (dashboard chat, features 9/10):** As the chat panel I post to `/api/qa` on the deployed URL with no key configured. *Acceptance:* both suggested questions return `200 {"answer": <non-empty>, "tool_trace": ["cache:hit", …]}` and the panel renders answer bubbles.
- **US-5 (developer/deployer):** As the developer I can prove the deploy contract before pushing. *Acceptance:* `pytest tests/test_deploy.py` passes locally; the same start command with `PORT` set serves `/api/kpis` and a `206` Range response on the laptop.
- **US-6 (future static exporter, feature 14):** As the exporter I find no server-only behaviour added by the deploy. *Acceptance:* every data endpoint is still a GET returning plain JSON with root-absolute media URLs; no cookies, sessions or runtime writes were introduced.

## Functional requirements

- **FR-1 Runtime dependency lock.** `requirements.txt` contains exactly the three pinned runtime packages, one per line: `fastapi==0.168.0`, `starlette==1.10.0`, `uvicorn==0.56.0`. No ranges, extras, VCS URLs, `-r` includes or dev/offline packages (`pytest`, `imageio-ffmpeg`, `google-genai`, `httpx`). `pip install -r requirements.txt` completes on Python 3.12/Linux and `pip check` reports no broken requirements. `requirements-dev.txt` is unchanged and is never installed by Render.
- **FR-2 Python runtime pin.** `render.yaml` sets `PYTHON_VERSION` to `3.12.12` (or the nearest supported 3.12.x if the exact patch is unavailable; the chosen value is recorded in the README). No `runtime.txt` and no `.python-version` file are added — one mechanism only.
- **FR-3 Render blueprint.** `render.yaml` at the repo root declares one service:
  ```yaml
  services:
    - type: web
      name: drone-security-analyst
      runtime: python
      plan: free
      region: singapore
      branch: main
      autoDeploy: true
      buildCommand: pip install -r requirements.txt
      startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
      healthCheckPath: /api/kpis
      envVars:
        - key: PYTHON_VERSION
          value: 3.12.12
  ```
  No `dockerfilePath`, no `disk`, no `preDeployCommand`, no build step beyond `pip install`.
- **FR-4 Start-command parity.** The start command is byte-identical to `CLAUDE.md` and to the README. Running it with `PORT` exported (Git Bash `PORT=8765 uvicorn … --port $PORT`, PowerShell `$env:PORT=8765; uvicorn … --port $env:PORT`) binds `0.0.0.0:8765` and serves `/api/kpis` with `200`. The app itself does not read `PORT`; uvicorn receives it from the command line.
- **FR-5 Committed deployment artefacts.** `data/droneops.db`, all three `data/videos/leg*.mp4`, every `data/frames/**/*.jpg` and `data/thumbnails/**/*.jpg` referenced by the DB are tracked in git (no LFS), no `*.db-wal`/`*.db-shm` file is tracked, and the committed DB passes `PRAGMA integrity_check` = `ok` with the counts in Constraints. `clips/` is not required at runtime.
- **FR-6 Health check.** `GET /api/kpis` returns `200` with the existing JSON shape when `data/droneops.db` is present and readable, and `503` when it is missing (unchanged `get_conn` behaviour). `render.yaml` uses this path as its health check.
- **FR-7 Range serving on the deployed URL.** `GET /media/videos/{file}` on the deployed host supports a single byte range: `206`, `accept-ranges: bytes`, `content-range: bytes 0-1023/<exact size>`, `content-length: 1024`; an unsatisfiable range is `416`; a malformed range is `400`. Expected sizes: leg A `5,289,259`, leg B `3,223,460`, leg C `2,522,796`. Thumbnails continue to be served as full `image/jpeg` files.
- **FR-8 Keyless runtime.** The Render service has no `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or any secret in its environment; `.env` stays gitignored and untracked; `app/` still imports no network/VLM module (feature-8 test). `POST /api/qa` answers from the committed `qa_cache`.
- **FR-9 README deploy runbook.** `README.md` states the project purpose and stack; the exact build and start commands; Blueprint and manual Render steps; the branch/merge prerequisite (features 8–10 must be on `main`); the free-tier spin-down/cold-start behaviour and monthly-hour limit; "no key, no build step, no Docker"; what is committed under `data/` versus untracked `clips/`; and a copy-paste verification checklist: `/`, `/api/kpis`, `/api/summary`, one thumbnail, `Range` on all three videos, `POST /api/qa`, and the cold-start probe. It also gives the local parity command and expected Range response.
- **FR-10 Deploy-contract tests.** `tests/test_deploy.py` asserts FR-1, FR-3, FR-4, FR-5, FR-8's file-level parts and FR-9's presence, plus the absences in the Excluded list (no `Dockerfile`, no `docker-compose.yml`, no `package.json`/`npm` in the build path). It reads the committed DB read-only (`file:…?mode=ro`) so the test suite never creates WAL sidecars in `data/`.
- **FR-11 Static-export preservation.** No change adds authentication, cookies, CORS, redirects, POST-only data access, relative media URLs, background work or filesystem writes. Every data endpoint remains a `GET` returning plain JSON. `app/static` and `app/main.py` are untouched.
- **FR-12 Cold-start acceptance.** After at least 15 minutes of no traffic (or a manual spin-down), the first request to `/api/kpis` and `/` returns `200` within 120 seconds with no 5xx, and subsequent requests are warm. This is verified on the deployed URL, not assumed.

## Non-functional requirements

- **Performance:** warm `/api/kpis` and `/api/summary` respond in well under 1 s from the free instance; video seeks are Range-served and do not download the full file. Cold start (container boot + uvicorn) is expected to take up to ~60–90 s on the free plan; the dashboard already renders loading states while panels wait.
- **Reliability:** the service restarts cleanly with no local state. Every byte it serves comes from the repo. A missing DB fails the health check rather than silently serving empty panels. The app never writes business data; SQLite's empty `-wal`/`-shm` sidecars are recreated on boot and are not committed.
- **Cost:** $0 on the Render free plan, within its monthly instance-hour allowance. No LLM, mapping or storage service is used. Egress is a few MB per reviewer session (one leg video is 2.5–5.3 MB; thumbnails are ~320 px JPEGs).
- **Security:** HTTPS is terminated by Render; the URL is public by design (assignment demo data). No secrets exist in the repo or the service environment; `.env` is ignored. No auth is added, so the README calls the URL a public demo and notes `/docs` is exposed.
- **Maintainability:** deployment is one 20-line YAML file plus pinned deps; the README is the single runbook. No Render-specific code leaks into `app/`, so the same binary runs locally and in any other PaaS.
- **Portability:** the app remains runnable with `uvicorn app.main:app` and remains static-export friendly for feature 14.

## Flow

1. **Pre-merge:** features 8, 9 and 10 are merged into `main`; feature 11's branch carries only the pins, `render.yaml`, `README.md` and `tests/test_deploy.py`.
2. **Deploy:** Render connects to the GitHub repo, reads `render.yaml`, clones `main`, installs the pinned runtime deps on Python 3.12.x, starts `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and probes `GET /api/kpis`.
3. **Health:** the probe opens `data/droneops.db` through `get_conn`, runs the KPI SELECTs, and returns `200`; Render promotes the deploy and the public URL serves traffic.
4. **First load:** the browser requests `/` → `FileResponse(index.html)`; `/static/styles.css`, `/static/app.js` and the CDN assets load; `app.js` fetches `/api/summary`, `/api/kpis`, `/api/legs`, `/api/alerts`, `/api/events`, `/api/frames/search` and `/api/entities`; the selected leg's video loads from `/media/videos/…` and seeking issues Range requests.
5. **Interaction:** clicking an alert or timeline marker seeks the player; the caption panel follows `currentTime`; frame search composes the same filters as local; the chat posts to `/api/qa` and reads cached answers.
6. **Idle and wake:** after the free-tier idle window the instance spins down; the next request cold-starts the container, and the same URL answers again with the same data.
7. **Redeploy:** merging to `main` triggers `autoDeploy`; Render rebuilds from the pinned requirements and replaces the instance with no data migration.

## Edge cases and error handling

- **`main` lacks features 8–10:** a deploy would serve a placeholder or fail routes. The runbook makes the merge order explicit and `render.yaml` targets `main` only; the feature branch itself is not deployed as the production service.
- **Unsupported Python patch:** Render may not offer 3.12.12. The build fails loudly on the version pin; the README says to choose the nearest supported 3.12.x and update `render.yaml` in the same change.
- **Start command mis-quoted:** if `$PORT` is not expanded (e.g. a literal single-quoted value), uvicorn falls back to port 8000 and Render's probe fails. The blueprint value is unquoted and FR-4 verifies expansion locally.
- **Missing or stale DB:** a deleted DB gives `503` on `/api/kpis`, so the health check fails; a stale DB (rows stranded in an uncommitted `-wal`) would serve old counts. The deploy test reads the DB read-only, runs `integrity_check`, asserts the artefact counts and exact-case file existence, and the runbook includes an offline `wal_checkpoint(TRUNCATE)` step if offline tooling was re-run before deploying.
- **Case-sensitive filesystem:** local Windows checks are case-insensitive, Render's Linux filesystem is not. The test asserts every `frames.image_path`, `frames.thumb_path`, `entities.thumb_path`, `alerts.evidence_thumb` and configured `video_file` matches a real directory entry with exact case, component by component.
- **WAL sidecar writes:** connecting opens `data/droneops.db-wal`/`-shm` on the ephemeral filesystem. This is harmless and gitignored; a read-only filesystem would fail, so the runbook records the requirement that the working directory stays writable (Render's default).
- **Free-tier limits:** exhausted monthly instance hours suspend the service; spin-down adds a cold-start delay. The README documents both and the verification includes a cold-start probe. No retry/uptime tooling is added.
- **Cold start during a browser session:** the dashboard's fetch layer has no client timeout; panels show their loading states until responses arrive, then render. A truly failed boot surfaces the existing per-panel error + Retry.
- **CDN outage:** Tailwind and Google Fonts are client-side CDNs; the dashboard degrades visually but its data still loads. This is pre-existing and out of scope.
- **Large video requests:** `FileResponse` streams the file and honours ranges; no full-file buffering in the 512 MB instance. A client without Range support receives the full file with `200`.
- **Unknown paths:** remain `404`, including traversal attempts blocked by `_safe_path`. Render's health check only touches `/api/kpis`.
- **Preview/branch deploys:** not configured. Only `main` deploys, so unmerged feature branches never become the public URL.

## Testing requirements

**Unit/contract — `tests/test_deploy.py` (new; stdlib only, no Render network calls)**
- `test_requirements_are_pinned_runtime_only`: parse non-comment lines; assert the exact set `{fastapi==0.168.0, starlette==1.10.0, uvicorn==0.56.0}`; assert no `pytest`, `imageio-ffmpeg`, `google-genai`, `httpx`, `-e`, or `-r`.
- `test_render_blueprint_contract`: read `render.yaml` as text; assert `type: web`, `runtime: python`, `plan: free`, `branch: main`, `buildCommand: pip install -r requirements.txt`, the exact `startCommand`, `healthCheckPath: /api/kpis`, `PYTHON_VERSION`, and the absence of `dockerfilePath`, `disk`, `preDeployCommand`, `npm`.
- `test_no_container_or_node_build`: assert `Dockerfile`, `docker-compose.yml`, `Procfile`, `runtime.txt` and `.python-version` are absent at the repo root.
- `test_committed_deployment_artifacts`: connect with `sqlite3.connect("file:data/droneops.db?mode=ro", uri=True)`; assert `PRAGMA integrity_check` = `ok`; assert counts 106/550/106/22/206/14/22/2; for every frame `image_path`, frame `thumb_path`, entity `thumb_path` and alert `evidence_thumb`, assert the file exists under `data/` with exact-case components; for every `LEGS[*]["video_file"]`, assert the file exists and `len(...)` equals 5,289,259 / 3,223,460 / 2,522,796 as applicable.
- `test_no_committed_wal_or_secrets`: assert no tracked `*.db-wal`/`*.db-shm`; assert `.gitignore` contains `.env`, `data/*.db-wal`, `data/*.db-shm`; assert `.env` is not tracked (use `git ls-files` only if available, else assert the file is absent from the tree listing).
- `test_readme_deploy_contract`: assert `README.md` exists and contains the exact start command, the words "spin down"/"cold start", `Range: bytes=0-1023`, the three expected `content-range` sizes, the `/api/qa` suggestion question, the "no key" statement and the merge prerequisite.
- `test_start_command_parity`: assert the start command string in `render.yaml`, `README.md` and `CLAUDE.md` are identical.

**Integration — existing suite plus a local port smoke (manual or marked `integration`)**
- `pytest -q` (the feature-10 baseline was 163 tests) stays green, including `tests/test_api.py::test_video_range`, which already asserts `206`, `accept-ranges`, exact `content-range`, `416` and `400` against `TestClient`.
- Local parity run: export `PORT=8765`, run the exact start command, then `curl -sS http://127.0.0.1:8765/api/kpis` → `200` JSON with `"alert_count": 14`; `curl -sS -o /dev/null -D - -H "Range: bytes=0-1023" http://127.0.0.1:8765/media/videos/legA_perimeter_street.mp4` → `206`, `content-range: bytes 0-1023/5289259`.

**Deployed-URL acceptance (one-time per deploy, recorded in the README or PR)**
- `<URL>/` → `200 text/html`, dashboard renders the committed numbers.
- `<URL>/api/kpis` → `200`, `alert_count: 14`, `detection_count: 550`, `entity_count: 22`, `frame_count: 106`, `event_count: 22`, `leg_count: 3`.
- `<URL>/api/summary` → `200`, sentence starts "14 alerts (… critical, … high, … medium, … low) across 3 patrol legs".
- `<URL>/media/videos/legA_perimeter_street.mp4` with `Range: bytes=0-1023` → `206`, `accept-ranges: bytes`, `content-range: bytes 0-1023/5289259`; repeat for legs B and C (3,223,460 / 2,522,796).
- `<URL>/media/thumbs/B/B_0003.jpg` → `200 image/jpeg`.
- `POST <URL>/api/qa` with `{"question": "What objects were in the video?"}` and `{"question": "Show all truck events"}` → `200`, non-empty `answer`, `tool_trace[0] == "cache:hit"`.
- Browser: click an alert → the player seeks to its `video_offset`; DevTools shows `206` responses for the video; captions track playback.
- Cold start: leave the URL idle ≥15 min, then `curl --max-time 120 <URL>/api/kpis` → `200`; the first request may take ~60–90 s, the second is fast.

**Regression:** `pytest -q` green; no change to API schemas, dashboard assets, DB rows or media; feature-8 isolation test still passes; static-export assumptions (GET + plain JSON + root-absolute URLs) unchanged.

## Implementation plan

1. **Pin runtime deps.** Rewrite `requirements.txt` with the three exact pins; leave `requirements-dev.txt` alone. *Verify:* `pip install -r requirements.txt` succeeds in the local venv (or a fresh temp venv), `pip check` clean, `pytest -q` green, and the app still boots.
2. **Prove the start contract locally.** Export `PORT=8765`, run the exact command, hit `/api/kpis`, `/` and the Range request on leg A; confirm `206` and the exact `content-range`. *Verify:* the curl outputs above.
3. **Add `render.yaml`.** Write the blueprint exactly as FR-3 with `PYTHON_VERSION=3.12.12`, `branch: main`, `autoDeploy: true`. *Verify:* the blueprint contract test; Render's Blueprint editor validates the file without errors.
4. **Add `tests/test_deploy.py`.** Implement the contract tests above, including exact-case artefact paths and the read-only DB connection. *Verify:* `pytest tests/test_deploy.py -q` passes; `pytest -q` stays green.
5. **Write `README.md`.** Purpose/stack, committed-data layout, local run, build/start, Blueprint and manual deploy steps, branch/merge prerequisite, free-tier spin-down note, keyless statement, verification checklist with expected numbers, cold-start probe, and the note that `clips/` is not deployed. *Verify:* README contract test; a reviewer can follow it top to bottom.
6. **Merge dependency branches, then deploy.** Confirm 8–10 are on `main`, merge feature 11, let Render build and pass `/api/kpis`. *Verify:* build log shows the pinned install and Python 3.12.x; the service is live.
7. **Run the deployed-URL acceptance checklist.** Record the responses (status, headers, bodies) for `/`, `/api/kpis`, `/api/summary`, Range on three videos, a thumbnail, both QA questions, a browser seek, and one cold start. *Verify:* every checklist item passes; fix and redeploy on any failure.

## Acceptance checklist

- [ ] `requirements.txt` contains only `fastapi==0.168.0`, `starlette==1.10.0`, `uvicorn==0.56.0`; Render installs them on Python 3.12.x with no build step.
- [ ] `render.yaml` declares one free Python web service on `main`, with the exact start command, `/api/kpis` health check and Python pin; no Docker, disk or pre-deploy command.
- [ ] `tests/test_deploy.py` passes and the full suite (`pytest -q`) is green.
- [ ] `data/droneops.db` (integrity `ok`; 106/550/106/22/206/14/22/2), three leg videos, frames and thumbnails are tracked with exact-case paths; no `-wal`/`-shm` or `.env` is tracked.
- [ ] The deployed URL serves `/` with the dashboard rendering 14 alerts, 550 detections, 22 entities, 106 frames, 22 events and 3 legs.
- [ ] Deployed `/api/kpis` returns `200` with those counts; the Render health check passes.
- [ ] Deployed Range requests on all three leg videos return `206`, `accept-ranges: bytes` and the exact `content-range` (0-1023/5289259, /3223460, /2522796); a browser alert click seeks the video.
- [ ] Deployed `POST /api/qa` answers both suggested questions with `cache:hit`, with no Gemini/OpenRouter key configured in Render.
- [ ] After ≥15 minutes idle, the first request returns `200` within 120 s; the second is warm.
- [ ] `README.md` documents purpose, build/start, Blueprint and manual steps, the merge prerequisite, free-tier spin-down/hours, the keyless stance, committed-vs-untracked data, and the full verification checklist.
- [ ] Static-export compatibility is intact: all data endpoints remain GET/JSON, media URLs remain root-absolute, and no auth/session/state was added.

## UI/UX

No new or changed UI. The deployed dashboard is byte-identical to feature 9; the only deploy-specific user-visible behaviour is the free-tier cold start, which the existing per-panel loading states and Retry cover. No layout, responsive, colour or keyboard changes.

## Backend / API contract

No route, schema or response change. The deploy relies on existing contracts:

| Method | Route | Deploy use | Expected on the deployed URL |
|---|---|---|---|
| GET | `/` | Dashboard entry | `200 text/html`, title "Drone Security Analyst — Mission Control" |
| GET | `/api/kpis` | Render health check and numeric verification | `200` JSON: `alert_count 14`, `detection_count 550`, `entity_count 22`, `frame_count 106`, `event_count 22`, `leg_count 3` |
| GET | `/api/summary` | Reviewer sanity check | `200` JSON with `overall` and three `per_leg` sentences |
| GET | `/media/videos/{file}` | Video playback and seeking | `200` full file; `206` with `Range`; `accept-ranges: bytes`; `content-range: bytes 0-1023/<size>`; `416`/`400` for bad ranges |
| GET | `/media/thumbs/{path}` | Evidence and entity imagery | `200 image/jpeg` |
| POST | `/api/qa` | Chat panel | `200 {"answer", "tool_trace"}`; `cache:hit` for the two suggested questions |

No auth, cookies, CORS headers or redirects are added. `/docs` remains available for manual probing.

## Data model

No schema or row change. The deploy ships the committed artefacts exactly as built by features 1–10:

| Artefact | Contents / size |
|---|---|
| `data/droneops.db` | 442,368 bytes; WAL mode; integrity `ok`; frames 106, detections 550, telemetry 106, entities 22, entity_sightings 206, alerts 14, events 22, qa_cache 2, plus `search_fts` |
| `data/videos/legA_perimeter_street.mp4` | 5,289,259 bytes |
| `data/videos/legB_basement_exit.mp4` | 3,223,460 bytes |
| `data/videos/legC_main_gate.mp4` | 2,522,796 bytes |
| `data/frames/**/*.jpg` | 106 frame images (~11 MB) |
| `data/thumbnails/**/*.jpg` | thumbnails referenced by frames/entities/alerts (~1.5 MB) |

`data/*.db-wal` and `data/*.db-shm` are gitignored and must never be committed. `clips/` is untracked local input and is not part of the deploy.

## Security considerations

- **No secrets in the deploy.** Render receives only `PYTHON_VERSION`. `.env` stays gitignored and untracked; the app reads no environment variables (verified in feature 8/10). Offline scripts that need `GEMINI_API_KEY`/OpenRouter keys are never run by Render.
- **Public by design.** The service URL is unauthenticated; it serves the assignment's demo footage and derived data. The README states this and does not present the URL as private.
- **Transport.** Render terminates TLS (HTTPS) in front of the app; no mixed-content assets are introduced (the only external assets are HTTPS CDNs already used by feature 9).
- **Injection and traversal.** Unchanged: parameterized SQL, FTS sanitizer, `_safe_path` containment for media. Pinning dependencies also freezes these behaviours.
- **Runtime write surface.** Only SQLite's empty WAL sidecars on the ephemeral filesystem. No upload, write endpoint, shell or log of secrets.

## External services and cost/rate limits

- **Render free web service (only service in scope).** Python runtime, 512 MB RAM / 0.1 CPU class, no persistent disk, no Docker, HTTPS included. The instance spins down after the free plan's idle window (~15 minutes) and cold-starts on the next request (~60–90 s). The free plan has a monthly instance-hour allowance; when exhausted the service is suspended until the next cycle. Cost at the checked usage: **$0**. No credit card, LLM key or other Render add-on is required.
- **GitHub.** The repo is the deploy source (`main` branch, `autoDeploy`). About 24 MB of committed data is cloned per build; no LFS, no release artefacts.
- **Client-side CDNs.** Tailwind (`cdn.tailwindcss.com`) and Google Fonts remain browser-side; they are not called by the server and their failure degrades styling only.
- **No VLM/LLM calls, no maps, no external storage at runtime.** Gemini/OpenRouter are offline-only (features 2 and 10); the deployed QA answers come from `qa_cache`.
