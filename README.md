# Drone Security Analyst Agent

A keyless FastAPI + SQLite service that turns three patrol clips into a security console: AI-style
summary and KPI header, alert feed with evidence and recommended actions, assignment-format event log,
frame search (time range, object chips, FTS5 free text), entity cards, video playback with a
severity-marked timeline and synced captions, and a local Q&A agent.

Everything the site serves is generated **offline on a laptop** and committed under `data/`. The
deployed app only reads it.

- Runtime dependencies: `requirements.txt` — `fastapi`, `starlette`, `uvicorn`, pinned to the versions
  the HTTP Range tests were verified against. No build step, no Docker, no Node.
- Runtime keys: **none**. Gemini/OpenRouter are used only by offline scripts; the deployed Q&A agent
  answers from the committed `qa_cache`. See feature specs 2 and 10 in `.claude/specs/`.
- Python: 3.12.x.

## What is committed

| Path | Contents |
|---|---|
| `data/droneops.db` | SQLite database: 106 frames, 550 detections, 54 telemetry rows, 22 entities / 206 sightings, 14 alerts, 22 events, 2 cached Q&A answers, FTS5 index |
| `data/videos/legA_perimeter_street.mp4` | 5,289,259 bytes |
| `data/videos/legB_basement_exit.mp4` | 3,223,460 bytes |
| `data/videos/legC_main_gate.mp4` | 2,522,796 bytes |
| `data/frames/**/*.jpg` | Extracted frame images referenced by the DB |
| `data/thumbnails/**/*.jpg` | Thumbnails used by evidence, entity and search cards |

`clips/` is the untracked source footage and is **not** deployed. `data/*.db-wal` and
`data/*.db-shm` are ignored local SQLite sidecars and are never committed.

## Run locally

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    ·    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open <http://127.0.0.1:8000/>. On this Windows machine, use `.venv/Scripts/python.exe -m uvicorn`
because bare `python` resolves to the Microsoft Store stub.

To reproduce the Render start contract exactly, set `PORT` and use the same command:

```bash
# Git Bash
PORT=8765 uvicorn app.main:app --host 0.0.0.0 --port $PORT

# PowerShell
$env:PORT = "8765"; .venv/Scripts/python.exe -m uvicorn app.main:app --host 0.0.0.0 --port $env:PORT
```

## Deploy to Render (free tier)

### Prerequisite: merge features 8–10 first

`render.yaml` deploys **`main` only**. Features 8 (REST API), 9 (dashboard) and 10 (QA agent) must be
merged into `main` before the first deploy; `main` without them cannot serve the dashboard or `/api/qa`.

### Option A — Blueprint (recommended)

1. Push `main` to GitHub.
2. Render Dashboard → **New → Blueprint** → select this repository → **Apply**.
3. Render reads `render.yaml` and creates one service with these settings:

| Setting | Value |
|---|---|
| Type / runtime | Web · Python |
| Plan | Free |
| Region | Singapore |
| Branch | `main` (auto-deploy on push) |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check | `/api/kpis` |
| Environment | `PYTHON_VERSION=3.12.12` |

If Render does not list Python 3.12.12, set `PYTHON_VERSION` to the nearest supported 3.12.x in
`render.yaml` and note the value here.

### Option B — manual web service

1. Render Dashboard → **New → Web Service** → connect the repository.
2. Runtime **Python 3**, plan **Free**, region **Singapore**, branch **main**.
3. Build command `pip install -r requirements.txt`.
4. Start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
5. Health check path `/api/kpis`.
6. Add environment variable `PYTHON_VERSION=3.12.12`.

No other environment variable is needed. The app works with **no key**: every page, alert, report and
assistant answer still works, with the assistant falling back to extractive answers built from the
knowledge base and SQLite tools. Optionally set `GEMINI_API_KEY` to let the assistant write grounded
answers from retrieved passages; it is read from the environment, never committed, and skipped on
quota, timeout or the daily cap. Do **not** set `OPENROUTER_API_KEY` at runtime.

### Free-tier spin-down and cold start

- The instance **spins down after about 15 minutes without traffic**.
- The next request **cold-starts** the container, typically in 60–90 seconds. The dashboard's panels
  show their loading states until the API answers; every panel has an error + Retry state.
- The free plan has a monthly instance-hour allowance; when it is used up the service is suspended
  until the next cycle. HTTPS is included; the filesystem is ephemeral (the app only reads).
- Render installs nothing at runtime beyond `requirements.txt`; there is no build step and no disk.

## Verify the deploy

Replace `<URL>` with the service URL (for example `https://drone-security-analyst.onrender.com`).

```bash
# 1. Dashboard and KPIs
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' <URL>/
curl -sS <URL>/api/kpis

# 2. Summary sentence
curl -sS <URL>/api/summary

# 3. HTTP Range — must be 206 with the exact Content-Range
curl -sS -o /dev/null -D - -H "Range: bytes=0-1023" \
  <URL>/media/videos/legA_perimeter_street.mp4
# expect: HTTP/2 206, accept-ranges: bytes, content-range: bytes 0-1023/5289259

curl -sS -o /dev/null -D - -H "Range: bytes=0-1023" \
  <URL>/media/videos/legB_basement_exit.mp4
# expect: content-range: bytes 0-1023/3223460

curl -sS -o /dev/null -D - -H "Range: bytes=0-1023" \
  <URL>/media/videos/legC_main_gate.mp4
# expect: content-range: bytes 0-1023/2522796

# 4. Thumbnail
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' <URL>/media/thumbs/B/B_0003.jpg

# 5. Assistant (works with no key) and legacy Q&A cache
curl -sS -X POST <URL>/api/assistant -H "Content-Type: application/json" \
  -d '{"question":"How many critical alerts were at the main gate?"}'
curl -sS -X POST <URL>/api/assistant -H "Content-Type: application/json" \
  -d '{"question":"Generate a report for the main gate"}'
curl -sS <URL>/kb/loitering
curl -sS -X POST <URL>/api/qa -H "Content-Type: application/json" \
  -d '{"question":"What objects were in the video?"}'

# 6. Cold start (after the service has been idle)
curl -sS --max-time 120 -o /dev/null -w '%{http_code}\n' <URL>/api/kpis
```

Expected results:

- `/` → `200 text/html`; the dashboard renders **14 alerts, 550 detections, 22 entities, 106 frames,
  22 events and 3 legs**.
- `/api/kpis` → `200` with `"alert_count": 14`, `"detection_count": 550`, `"entity_count": 22`,
  `"frame_count": 106`, `"event_count": 22`, `"leg_count": 3`.
- Each Range request → `206`, `accept-ranges: bytes`, and the `content-range` shown above.
- Thumbnail → `200 image/jpeg`.
- The site assistant call → `200` with an `answer`, at least one `source`, and
  `mode: "extractive"` (or `"generated"` when a key is set).
- The report call → `200` with `report.url` starting `/reports/view?type=zone`; opening it returns
  printable HTML.
- `/kb/loitering` → `200 text/html` with the knowledge-base document.
- The legacy Q&A call → `200` with a non-empty `answer` and `tool_trace[0]` equal to `"cache:hit"`.
- Cold start → `200` within 120 seconds; the next call is fast.
- In a browser, clicking an alert seeks the player to that moment (DevTools shows `206` video
  responses), and captions track playback.

The deployment is done only when every line above passes.

## API

All data endpoints are idempotent GETs returning plain JSON, which keeps the static-export path
(feature 14) viable. Interactive docs: `<URL>/docs`.

| Route | Purpose |
|---|---|
| `GET /api/summary` · `GET /api/kpis` · `GET /api/legs` | Header summary, KPI counts, patrol legs |
| `GET /api/alerts?severity=&zone=&leg=` | Alert feed with evidence URLs and recommended actions |
| `GET /api/events?from=&to=&zone=` | Assignment-format event log |
| `GET /api/frames/search?leg=&from=&to=&objects=&q=` | Time, object-chip and FTS5 frame search |
| `GET /api/entities` · `GET /api/entities/{id}` | Entity cards and sightings |
| `GET /api/telemetry?leg=` | Telemetry series |
| `POST /api/assistant` | RAG security assistant (`{"question": "...", "history": [...]}`) |
| `GET /kb/{slug}` | Knowledge-base document cited by the assistant |
| `POST /api/qa` | Legacy local Q&A agent (`{"question": "..."}`) |
| `GET /media/videos/{file}` · `GET /media/thumbs/{path}` | Range-served video and thumbnails |

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

`tests/test_deploy.py` asserts the deployment contract: pinned runtime dependencies, the blueprint
fields, the exact start command, committed artefacts and their exact-case paths, DB integrity and
counts, the absence of Docker/build files and secrets, and this README's verification checklist.
