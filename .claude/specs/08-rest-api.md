# 08 — rest-api

**Feature:** 8 · **Name:** rest-api · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Serve the committed `data/droneops.db` to the dashboard as plain JSON through one FastAPI application: overview endpoints (summary, KPIs, legs), the alert feed and event log, the FTS5 frame search, entity cards, telemetry series, a placeholder Q&A route, and Range-served video plus thumbnails under `/media/`.

**Problem.** Features 1–7 produced all the data — 106 frames, 550 detections, 106 telemetry rows, 22 entities/206 sightings, 14 alerts, 22 events and the `search_fts` index — but nothing exposes it over HTTP. The dashboard (feature 9), the QA agent's tool layer (feature 10), the Render deploy (feature 11) and the static export (feature 14) all need one stable, JSON-only contract. The deploy also needs video seeking to work over HTTP Range, because the browser player must jump to alert timestamps in a 5 MB MP4.

**Expected outcome.** `uvicorn app.main:app` serves every endpoint in `architecture.md` from the committed DB; `pytest` hits each route over a seeded tmp DB and asserts its schema and filters; `curl -H "Range: bytes=0-1024" /media/videos/legA_perimeter_street.mp4` returns `206` with `Content-Range: bytes 0-1024/5289259`; no endpoint needs an API key, the network, ffmpeg or a VLM; `app/` imports nothing from `scripts/`.

## Scope

**Included**
- `requirements.txt` (new): the runtime dependencies only — `fastapi`, `uvicorn`. `requirements-dev.txt` gains `httpx` for `TestClient`.
- `app/main.py`: the FastAPI app, router registration, `GET /` serving the dashboard shell, and exception/JSON conventions.
- `app/deps.py`: the per-request SQLite dependency, the missing-DB guard, and the media-URL helpers shared by routers.
- `app/routers/`: `overview.py` (`/api/summary`, `/api/kpis`, `/api/legs`), `alerts.py` (`/api/alerts`), `events.py` (`/api/events`), `frames.py` (`/api/frames/search`), `entities.py` (`/api/entities`, `/api/entities/{id}`), `telemetry.py` (`/api/telemetry`), `qa.py` (`POST /api/qa`), `media.py` (`/media/videos/{file}`, `/media/thumbs/{path}`).
- `app/db.py`: one-line change to `connect` — `check_same_thread=False`, because FastAPI executes sync dependencies and endpoints in its threadpool. No schema, DDL or data changes.
- `app/static/index.html`: a minimal placeholder page so `GET /` works before feature 9 ships (it will replace this file's contents).
- Tests: `tests/test_api.py` — route/schema/filter tests over a seeded tmp DB, Range/media tests over tmp media dirs, and a static check that `app/` imports no offline tooling.

**Excluded**
- Dashboard rendering (feature 9, unbuilt): this feature serves the placeholder page at `/`; feature 9 replaces `app/static/index.html`.
- Q&A behaviour (feature 10, unbuilt): `POST /api/qa` ships with its request/response contract but a `501` handler; feature 10 fills in the tool layer, cache and optional live rephrase.
- `summaries` and `qa_cache` tables from `architecture.md` (features 9/10): no feature populates them, so this feature computes the summary deterministically from SQL and defines no cache table.
- `?simulated=` filtering: no `simulated` column exists on `alerts`/`events` (feature 7 keeps that flag on the in-memory `Trigger` only and writes no rows). The feature-12 simulated switch needs a schema change first; this API exposes no such filter rather than silently ignoring it.
- Authentication, CORS, pagination, rate limiting, live reload, HTML templating, a build step, and writes of any kind to SQLite.
- Offline generation of any kind: no VLM, no ffmpeg, no `scripts/` import, no network call from `app/`.

**Constraints**
- Every `/api/*` response is `application/json`, status `200` even for empty results; all endpoints are `GET` except `POST /api/qa`.
- The app is read-only over SQLite: one connection per request, no `init_db` call, no DDL, no writes. `data/droneops.db` is committed and never mutated at runtime.
- All response field names are snake_case and stable; timestamps are the stored UTC ISO-8601 strings; severity values are `critical | high | medium | low`.
- All SQL is parameterized; user input never reaches `MATCH` raw (feature 4's `sanitize_query` owns free text).
- Media is served only from `data/videos/` and `data/thumbnails/`; a resolved path outside those roots is a `404`, never a file read.
- Runtime dependencies are `requirements.txt` only; feature 11 may not add any.
- Deterministic: identical DB contents ⇒ identical JSON (key order included), no wall-clock, no randomness.

**Dependencies on other features:** Feature 4 (`app/search.py`) — merged on `main`; supplies `search_frames` and the FTS5 index. Feature 5 — merged on `main`; supplies `entities`/`entity_sightings`. Feature 6 — merged on `main`; supplies `alerts`/`events` and the alert columns consumed here. Features 1–3 — merged on `main`; supply `frames`, `vlm_cache`, `detections`, `telemetry`, `thumb_path` and `video_file` naming. No dependency is unbuilt. Features 9, 10, 11 and 14 are consumers, not dependencies.

## Assumptions and design decisions

- **`/api/summary` is computed, not LLM-written.** `architecture.md` lists a `summaries` table, but no feature creates or fills it. Shipping an empty table would give feature 9's header nothing, so the router assembles one deterministic sentence set from SQL counts over the same rows every other endpoint reads. It stays keyless and static-export friendly. If feature 10 later caches LLM wording, only this router changes; the response shape already matches.
- **`/api/qa` is a contract stub.** `features.md` puts `qa` in this feature's router list, while the agent itself is feature 10 (which depends on this feature). The route exists now with a fixed request/response schema and a `501`, so feature 10 changes only the handler body and the dashboard can wire the panel against a stable URL.
- **Router grouping.** Routers are grouped by consumer surface (overview, alerts, events, frames, entities, telemetry, qa, media), not one file per endpoint: each file stays under ~80 lines and imports only what it needs.
- **Range via Starlette `FileResponse`.** Starlette ≥ 0.37 (pulled by `fastapi>=0.115`) implements single-range responses on `FileResponse`, including `Accept-Ranges`, `Content-Range` and `416` for unsatisfiable ranges. The spec's test is the contract; if the installed version fails it, add a small `range_response` helper rather than a new dependency.
- **Empty query values mean "absent".** `?severity=&objects=&q=` (what a dashboard sends when a control is cleared) is treated as no filter, not as "match empty". This is why `q=""` returns all frames rather than `[]`.
- **No severity validation.** An unknown `severity`, `zone` or `leg` simply matches nothing and returns `[]` — consistent with feature 4's empty-result philosophy. Only the QA request body is validated (non-empty question), and only media paths can produce `404`.

## User stories

- **US-1 (dashboard, feature 9):** As each dashboard panel I call one endpoint and render its JSON directly: header (summary + KPIs), video timeline (`legs`, `alerts` with `video_offset`), alert feed, event log, frame search, entity cards and telemetry cursor. *Acceptance:* every panel's data comes from one of the documented endpoints; alert and event rows carry `leg` + `video_offset`, so a click can seek the player without a second lookup.
- **US-2 (QA agent, feature 10):** As the chat panel's backend, `POST /api/qa` exists at a fixed URL with a stable body shape, ready for feature 10 to implement behind it. *Acceptance:* posting `{"question": "What objects were in the video?"}` returns JSON in every case (currently `501` with `detail`), never an HTML error.
- **US-3 (deploy, feature 11):** As the Render web service I install `requirements.txt`, run `uvicorn app.main:app`, and serve the committed DB and media with no key. *Acceptance:* the app boots with only those two dependencies; `curl -H "Range: bytes=0-1024"` on the deployed URL returns `206` with the correct `Content-Range`.
- **US-4 (static export, feature 14):** As the exporter I fetch every GET endpoint and write the JSON verbatim. *Acceptance:* no endpoint requires headers, POST or a database write to answer; unknown filters return `[]`, not an error.
- **US-5 (developer):** As a developer I can prove the whole contract without the real data or the network. *Acceptance:* `pytest tests/test_api.py` runs over a tmp DB and tmp media dirs, with no key and no VLM.

## Functional requirements

- **FR-1 Runtime dependencies.** Create `requirements.txt`:
  ```
  fastapi>=0.115,<1.0
  uvicorn>=0.30,<1.0
  ```
  Add `httpx>=0.27` to `requirements-dev.txt`. No other runtime package is added; `sqlite3` (with FTS5) is stdlib. The implementation environment has no `pip`; install with `uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt`.
- **FR-2 App wiring.** `app/main.py` defines `app = FastAPI(title="Drone Security Analyst Agent")`, includes the eight routers with prefixes `/api` (seven) and `/media` (media), and registers `GET /` last. `uvicorn app.main:app` must start with no startup hooks, no DB access and no network.
- **FR-3 DB dependency.** `app/deps.py` exposes `get_conn()` as a FastAPI generator dependency: if `DB_PATH` is not an existing file, raise `HTTPException(503, "database not initialized")`; otherwise yield `connect(DB_PATH)` (WAL, `sqlite3.Row`) and close it in `finally`. `app/db.py`'s `connect` gains `check_same_thread=False` (FR-2 rationale above). The app never calls `init_db`.
- **FR-4 URL helpers.** `app/deps.py` also exposes `thumb_url(path) -> "/media/thumbs/" + path without a leading "thumbnails/"` and `video_url(file) -> "/media/videos/" + file`. Routers add these derived fields to rows; stored paths are never rewritten.
- **FR-5 `GET /api/summary`.** Returns:
  ```json
  {
    "overall": "14 alerts (4 critical, 8 high, 2 medium, 0 low) across 3 patrol legs; 22 entities and 22 events over 106 frames.",
    "per_leg": {
      "A": "Leg A — drone over perimeter street, 07:10; 49 frames, 12 entities, 1 alert.",
      "B": "Leg B — cctv over basement exit, 06:40; 34 frames, 4 entities, 6 alerts.",
      "C": "Leg C — cctv over main gate, 06:50; 23 frames, 6 entities, 7 alerts."
    }
  }
  ```
  Counts: alerts by severity and total, `COUNT(*) FROM frames`, `COUNT(*) FROM entities`, `COUNT(*) FROM events`, `len(LEGS)`. `per_leg` covers the `LEGS` config order; each leg's counts come from `frames`, `entity_sightings` (distinct entity ids joined through frames) and `alerts` joined through `frame_id`. The leg clock is `clock_start[:5]`; zone display is underscores → spaces. A `_plural(n, singular, plural)` helper (count `1` → singular, including `entity` → `entities`) makes the sentences grammatical; the templates above are exact and asserted in tests.
- **FR-6 `GET /api/kpis`.** Returns exact-count JSON:
  ```json
  {
    "alert_count": 14,
    "alerts_by_severity": {"critical": 4, "high": 8, "medium": 2, "low": 0},
    "entity_count": 22,
    "entities_by_type": {"person": 4, "vehicle": 18},
    "detection_count": 550,
    "event_count": 22,
    "frame_count": 106,
    "leg_count": 3
  }
  ```
  All four severity keys and both type keys are always present (zero when absent). `detection_count` counts `detections` rows; `leg_count` is `len(LEGS)`.
- **FR-7 `GET /api/legs`.** Returns one object per `LEGS` entry, in config order (A, B, C):
  ```json
  {
    "leg": "A", "kind": "drone", "zone": "perimeter_street",
    "duration_sec": 24.704, "clock_start": "07:10:00",
    "video_file": "legA_perimeter_street.mp4",
    "video_url": "/media/videos/legA_perimeter_street.mp4",
    "frame_count": 49, "entity_count": 12, "alert_count": 1,
    "alerts_by_severity": {"critical": 0, "high": 1, "medium": 0, "low": 0}
  }
  ```
  Counts are per leg: frames by `leg`; distinct entities via `entity_sightings → frames.leg`; alerts via `alerts.frame_id → frames.leg`. All four severity keys always present. `kind`, `zone`, `duration_sec`, `clock_start` and `video_file` come from `app.config.LEGS`.
- **FR-8 `GET /api/alerts?severity=&zone=&leg=`.** Returns a JSON array ordered by `ts ASC, id ASC`, each row:
  ```json
  {
    "id": 1, "rule": "after_hours_person", "severity": "critical",
    "zone": "basement_exit", "ts": "2026-06-12T06:40:00.000Z",
    "leg": "B", "video_offset": 1.5,
    "entity_id": 13, "frame_id": 102,
    "message": "After-hours person at basement exit, 06:40.",
    "action": "Dispatch nearest officer …",
    "evidence_thumb": "thumbnails/B/B_0003.jpg",
    "evidence_url": "/media/thumbs/B/B_0003.jpg"
  }
  ```
  Source: `alerts LEFT JOIN frames f ON f.id = alerts.frame_id` (for `leg`, `video_offset`; `null` only if a future row lacks a frame). Filters are exact equality, combined with `AND`, and only applied when the query parameter is non-empty. Unknown values → `[]`; no parameters → all 14.
- **FR-9 `GET /api/events?from=&to=&zone=`.** Returns a JSON array ordered by `ts ASC, id ASC`, each row:
  ```json
  {
    "id": 1, "ts": "2026-06-12T07:10:00.000Z", "zone": "perimeter_street",
    "leg": "A", "video_offset": 6.0, "entity_id": 1, "frame_id": 13,
    "text": "White car on the perimeter street, 07:10."
  }
  ```
  `from`/`to` are inclusive string comparisons on `ts` (ISO-8601 UTC sorts lexicographically, as in features 1–6); `zone` is exact. Source joins `frames` for `leg`/`video_offset`. Empty values are absent; unknown zone / inverted range → `[]`.
- **FR-10 `GET /api/frames/search?leg=&from=&to=&objects=&q=`.** Calls `app.search.search_frames(conn, leg=…, ts_from=…, ts_to=…, chip=objects, q=q)` and returns its rows, ordered by `(leg, ts)`:
  ```json
  {
    "id": 1, "leg": "A", "ts": "2026-06-12T07:10:00.000Z", "video_offset": 0.0,
    "image_path": "frames/A/A_0000.jpg",
    "thumb_path": "thumbnails/A/A_0000.jpg",
    "thumb_url": "/media/thumbs/A/A_0000.jpg",
    "caption": "Several cars are parked along the street.",
    "zone": "perimeter_street"
  }
  ```
  Empty query values are passed as `None`, not as `""`/empty chip — `q=""` returns all frames. `objects` takes one chip (`person`, `car`, `car:black`, `truck`, …); an unknown chip, impossible combination, operator-laden `q` or inverted range returns `[]` (`app/search.py` already guarantees this).
- **FR-11 `GET /api/entities`.** Returns a JSON array ordered by `first_seen ASC, id ASC`. Each row parses `entities.features` JSON and flattens it:
  ```json
  {
    "id": 1, "type": "vehicle", "color": "white", "zone": "perimeter_street",
    "labels": ["car", "pickup", "sedan", "suv", "trailer", "truck", "van"],
    "detection_count": 236,
    "first_seen": "2026-06-12T07:10:00.000Z",
    "last_seen": "2026-06-12T07:10:24.000Z",
    "visits": 1, "best_frame_id": 13,
    "thumb_path": "thumbnails/A/A_0012.jpg",
    "thumb_url": "/media/thumbs/A/A_0012.jpg"
  }
  ```
  `zone` falls back to `"unknown"`, `labels` to `[]`, `detection_count` to `0` when a feature key is absent. No sightings are included in the list.
- **FR-12 `GET /api/entities/{entity_id}`.** Returns the FR-11 object plus a `sightings` array ordered by `ts ASC`:
  ```json
  "sightings": [
    {"frame_id": 1, "ts": "2026-06-12T07:10:00.000Z",
     "zone": "perimeter_street", "video_offset": 0.0,
     "thumb_url": "/media/thumbs/A/A_0000.jpg"}
  ]
  ```
  `entity_id` is an `int` path parameter (non-integer → FastAPI `422`); a missing entity → `404 {"detail": "entity not found"}`.
- **FR-13 `GET /api/telemetry?leg=`.** Returns rows ordered by `leg ASC, ts ASC`:
  ```json
  {
    "leg": "A", "ts": "2026-06-12T07:10:00.000Z", "video_offset": 0.0,
    "x": 0.08, "y": 0.82, "lat": null, "lon": null,
    "altitude": 45.0, "battery": 95.0, "zone": "perimeter_street"
  }
  ```
  `video_offset` comes from `frames` on `(leg, ts)` (`LEFT JOIN`; `null` if absent) so the dashboard's playback cursor can position itself without a second request. No `leg` → all rows; unknown leg → `[]`.
- **FR-14 `POST /api/qa` (contract stub).** Request body `{"question": "<1–500 chars>"}`, validated by a Pydantic v2 model (`question: str = Field(min_length=1, max_length=500)`), invalid → `422`. The handler returns `501 {"detail": "QA agent is not implemented (feature 10)"}`. The response contract that feature 10 implements behind this route is `200 {"answer": "<string>", "tool_trace": ["<string>", …]}`; no tool logic, cache or model call is added here.
- **FR-15 `GET /media/videos/{file}`.** Resolve `VIDEOS_DIR / file`, require the resolved path to be inside `VIDEOS_DIR` and to be a file, else `404 {"detail": "not found"}`. Serve with `FileResponse(path, media_type="video/mp4")`. Single-range requests (`bytes=0-1024`, `bytes=start-`, `bytes=-suffix`) return `206` with `Accept-Ranges: bytes`, `Content-Range: bytes <start>-<end>/<size>` and a body of exactly `end-start+1` bytes; an unsatisfiable range (`start >= size`) returns `416` with `Content-Range: bytes */<size>`; a malformed range header returns `400`, while a multi-range request is served as `206 multipart/byteranges` (Starlette's behaviour) and more than 8 ranges falls back to the full `200` body. A plain `GET` returns `200`, `Content-Type: video/mp4`, `Content-Length: <size>` and streams from disk (no full-file read into memory).
- **FR-16 `GET /media/thumbs/{path}`.** Resolve `THUMBS_DIR / path` (nested, e.g. `B/B_0003.jpg`), require containment and a file, else `404`. Serve `FileResponse(..., media_type="image/jpeg")`. Thumbnails are small; Range is not supported here.
- **FR-17 `GET /`.** Serves `app/static/index.html` (`Content-Type: text/html`) — a minimal placeholder naming the project and linking `/api/summary`, `/api/kpis` and `/docs`. Unknown paths under `/api` still return FastAPI's JSON `404` (no catch-all mount). No static mount is added until feature 9 needs one.
- **FR-18 JSON and error conventions.** Every `/api` success response is `application/json` with `200`; all rows are converted with `dict(sqlite3.Row)`; derived URL fields are added without removing stored fields. Errors are FastAPI's JSON shape: `422` for body/path validation, `404` for missing entity/media, `503` for a missing DB file, `501` for the QA stub. No `/api` endpoint returns HTML or plain text; media range errors come from Starlette (a malformed Range is a plain-text `400`).
- **FR-19 Runtime isolation.** `app/` imports no `scripts/` module and no `imageio`, `ffmpeg`, `google.genai`, `openai`/`openrouter`, `requests` or `urllib.request`. This is asserted by a source scan test. No router writes to SQLite.

## Non-functional requirements

- **Read-only and keyless.** One short-lived connection per request; no DDL, `init_db`, cache tables or API keys. The deployed app needs nothing beyond the committed `data/`.
- **Performance.** Over the 106-frame DB each endpoint answers in well under 50 ms locally (index lookups, one small join per endpoint); video is streamed, not buffered; Range responses allocate only the requested slice.
- **Reliability.** A missing DB file degrades to a JSON `503` without creating an empty database; empty tables return empty arrays/zero counts; no route raises a `500` for any well-formed filter.
- **Deployability (feature 11).** Boots from `requirements.txt` alone with `uvicorn app.main:app`; no build step; no filesystem writes; FTS5 is the only SQLite extension used and it is compiled into stock Python builds.
- **Maintainability.** Endpoint shape and SQL live next to each other in the router package; shared connection and URL logic lives once in `app/deps.py`; chips/tokens/legs stay in `app/config.py` and `app/search.py`. No duplicated query composition.
- **Static-export friendliness.** All data endpoints are idempotent GETs returning plain JSON; the same DB yields byte-identical JSON (computed summary included).

## Flow

1. `uvicorn app.main:app` starts; FastAPI registers the routers; no DB is opened at startup.
2. The browser loads `GET /` (placeholder now, dashboard in feature 9) and issues the overview calls: `/api/summary`, `/api/kpis`, `/api/legs`.
3. Panel calls follow: `/api/alerts` (feed + timeline), `/api/events` (log), `/api/frames/search` (grid), `/api/entities` and `/api/entities/{id}` (cards), `/api/telemetry?leg=A` (cursor).
4. Each request gets a fresh SQLite connection, runs parameterized SELECTs (or `app.search.search_frames`), converts rows to dicts, adds media URLs and closes the connection.
5. Playing a video requests `/media/videos/legA_perimeter_street.mp4`; the browser's seek sends `Range`, and the response is a `206` slice. Thumbnails request `/media/thumbs/B/B_0003.jpg`.
6. A chat request hits `POST /api/qa`, which answers `501` until feature 10 replaces the handler.

## Edge cases and error handling

- **Empty filter values** (`?severity=`, `?objects=`, `?q=`, `?from=`): treated as absent, so the result is the unfiltered set, never `[]`.
- **Unknown values** (`?severity=urgent`, `?zone=roof`, `?leg=Z`, `?objects=boat`): `200 []` — no validation error; only the entity path id and QA body produce `422`.
- **Inverted or impossible time range** (`from > to`): `[]`.
- **Free-text operators** (`q="black" AND *`, `NEAR(`, a lone quote): feature 4's sanitizer rebuilds quoted tokens; no `fts5 syntax error`; punctuation-only `q` is treated as absent here (it yields no tokens, so `[]` only if passed non-empty — tested through `search_frames`).
- **Frame without caption/telemetry**: time and object searches still return it with `caption`/`zone` `null`; free-text searches omit it (feature 4 behaviour).
- **Alert without a frame** (none today): `leg`/`video_offset` are `null`; the row is still returned.
- **Missing DB file**: every `/api` call returns `503 {"detail": "database not initialized"}` and no file is created. The committed DB makes this a misconfiguration path only.
- **Empty tables**: summary reads `0 alerts …`, KPIs are all zero, arrays are `[]`; no `500`.
- **Media path traversal** (`..`, `%2F`, `%5C`, absolute lookalikes): the resolved-path containment check returns `404` before any read, for both video and thumbnails.
- **Range beyond EOF** (`bytes=<size>-`): `416` with `Content-Range: bytes */<size>`; a start beyond EOF is unsatisfiable by definition.
- **Malformed / multi-range header**: malformed → `400`; a multi-range request (≤ Starlette's 8-range cap) → `206 multipart/byteranges`; more ranges than the cap → ignored, full `200`.
- **Missing media file**: `404 {"detail": "not found"}`.
- **`/api/qa` invalid body** (`{}`, empty question, >500 chars): `422`; valid body → `501` with the JSON detail.
- **Malformed `entities.features` JSON**: not expected — the row is written by feature 5 — so no defensive branch; a corrupt DB is a programming/ops error, not a query shape.
- **Concurrent requests**: separate connections; WAL allows concurrent readers.

## Testing requirements

**Integration — `tests/test_api.py` over a seeded tmp DB and tmp media dirs**

Fixture: `init_db` on `tmp_path/"droneops.db"`; seed 3 A-frames, 2 B-frames and 1 C-frame with distinct offsets/ts (reuse `scripts.ingest_frames.build_frame`/`upsert_frames` as `tests/test_search.py` does), captions via `vlm_cache`, detections, telemetry per frame, `search_fts` via `scripts.build_search_index.build_index`, 2 A-entities + 1 B-entity with `entity_sightings`, alerts 1 A (`high`) + 1 B (`critical`) and 2 events, each with `frame_id`, plus dummy media files (`videos/legX.mp4` with known bytes, `thumbnails/A/A_0000.jpg`). Override `app.dependency_overrides[get_conn]` with a connection to the tmp DB; monkeypatch `app.routers.media.VIDEOS_DIR`/`THUMBS_DIR`. No network, no key, no VLM.

- `test_summary`: keys `overall`/`per_leg`; exact strings for the seeded counts: `"2 alerts (1 critical, 1 high, 0 medium, 0 low) across 3 patrol legs; 3 entities and 2 events over 6 frames."`; Leg A `"Leg A — drone over perimeter street, 07:10; 3 frames, 2 entities, 1 alert."`; Leg C shows `"0 entities, 0 alerts"` (plural helper verified).
- `test_kpis`: exact FR-6 payload for the seed (all four severity and both type keys present).
- `test_legs`: three entries in config order; per-leg frame/entity/alert counts; `video_url` built; severity object always complete.
- `test_alerts_schema_and_order`: row key set equals FR-8; `leg`/`video_offset`/`evidence_url` correct; ordered by `ts`; `?severity=high` → 1, `?zone=…` → 1, `?leg=B` → 1, `?leg=B&severity=high` → `[]`, unknown → `[]`, `?severity=` → both.
- `test_events_filters`: all rows; `from`/`to` slice; `zone`; unknown zone `[]`; inverted range `[]`.
- `test_frames_search`: `leg=A` → 3; time slice → middle frames; `objects=person` → seeded person frame; `objects=car:black` → its frame; `q=black` → caption match; combined filters intersect; unknown chip `[]`; `q=""`/`objects=""` → unfiltered; `q="NEAR("` → `[]`, never `500`.
- `test_entities_list_and_detail`: list flattened fields (`zone`, `labels`, `detection_count`, `thumb_url`); detail adds ordered `sightings` with `video_offset`; `/api/entities/9999` → `404 {"detail": "entity not found"}`; `/api/entities/abc` → `422`.
- `test_telemetry`: `?leg=A` → the A rows with `video_offset`; no filter → all; unknown leg `[]`.
- `test_qa_contract`: valid body → `501` + JSON `detail`; `{}` → `422`; question of 501 chars → `422`.
- `test_video_range`: full GET → `200`, `video/mp4`, `Content-Length` == size, bytes equal; `Range: bytes=0-1023` → `206`, `Accept-Ranges: bytes`, `Content-Range: bytes 0-1023/<size>`, body == first 1024 bytes; `bytes=<size>-` → `416`, `Content-Range: bytes */<size>`; malformed header → `400`; traversal (`/media/videos/..%2F..%2Fsecret`) → `404`.
- `test_thumbs`: seeded thumb → `200 image/jpeg`; missing → `404`; traversal under `/media/thumbs/` → `404`.
- `test_root_and_json`: `GET /` → `200 text/html` containing the project name; every `/api` response has `content-type: application/json`; `/api/nope` → JSON `404`.
- `test_missing_db`: monkeypatch `app.deps.DB_PATH` to a nonexistent path → `/api/kpis` `503`, file still absent.
- `test_no_offline_imports`: scan `app/**/*.py` source for `imageio`, `ffmpeg`, `google.genai`, `openrouter`, `import requests`, `urllib.request`, `from scripts`, `import scripts` → none.

**Real-data acceptance (one-time, laptop — run `uvicorn app.main:app` and curl the committed DB)**

- `/api/kpis` → `14` alerts (`4/8/2/0`), `550` detections, `22` entities (`4` person / `18` vehicle), `106` frames, `22` events, `3` legs.
- `/api/legs` → A 49 frames/12 entities/1 alert; B 34/4/6; C 23/6/7; `video_url` for each.
- `/api/alerts` → 14 rows; `?severity=critical` 4, `?severity=high` 8, `?severity=medium` 2, `?severity=low` 0; `?zone=main_gate` 7, `?zone=basement_exit` 6, `?zone=perimeter_street` 1; `?leg=B` 6, `?leg=C` 7, `?leg=A` 1; `?leg=B&severity=critical` 2.
- `/api/events` → 22 rows; `?zone=basement_exit` 4; `?from=2026-06-12T06:45:00.000Z` excludes the four 06:40 events.
- `/api/frames/search?leg=A&from=2026-06-12T07:10:00.000Z&to=2026-06-12T07:10:10.000Z` → 21 frames; `?objects=car:black` → 79; `?objects=truck` → 6; `?objects=boat` → `[]`; `?leg=A&objects=person` → `[]`.
- `/api/entities` → 22; `/api/entities/16` → black car `06:40:00–06:40:16.5`, 34 sightings; `/api/entities/9999` → `404`.
- `/api/telemetry?leg=A` → 49 rows; `/api/telemetry` → 106.
- `curl -s -D - -H "Range: bytes=0-1024" http://127.0.0.1:8000/media/videos/legA_perimeter_street.mp4` → `206`, `Content-Range: bytes 0-1024/5289259`, body length 1025 bytes.
- `GET /` → `200 text/html`; `GET /api/qa` (default 405) is not used; `POST /api/qa` → `501`.

## Implementation plan

1. **Dependencies and skeleton.** `requirements.txt`, `httpx` in `requirements-dev.txt`, install via `uv`, `app/deps.py` (`get_conn`, URL helpers), `connect(..., check_same_thread=False)`, `app/main.py`, `app/static/index.html` placeholder. Verify: `uvicorn app.main:app` boots; `GET /` → 200; `/api/kpis` without a DB → 503; `pytest tests/test_api.py::test_missing_db` passes.
2. **Overview and activity routers.** `overview.py` (summary, kpis, legs), `alerts.py`, `events.py` with FR-5–FR-9 queries. Verify: `test_summary`, `test_kpis`, `test_legs`, `test_alerts_schema_and_order`, `test_events_filters` pass.
3. **Search, entities and telemetry routers.** `frames.py` calling `search_frames`, `entities.py` (list + detail), `telemetry.py` (FR-10–FR-13). Verify: the seeded integration tests for these routes pass, including empty/unknown filters and `404`.
4. **Media routers.** `media.py` with containment checks and `FileResponse` Range serving (FR-15/16). Verify: `test_video_range`, `test_thumbs`, including `206`/`416`/traversal.
5. **QA stub, isolation and full acceptance.** `qa.py` contract stub (FR-14), `test_no_offline_imports`, `test_root_and_json`, `pytest -q` green; then run the real-data curl checklist. No commit — implementation is a separate task.

## Acceptance checklist

- [x] `.claude/specs/08-rest-api.md` exists with every section above.
- [x] `requirements.txt` contains only `fastapi` and `uvicorn`; the app boots with `uvicorn app.main:app`.
- [x] `pytest -q` green (127 passed, 15 new API tests); every endpoint is exercised over a seeded tmp DB with no network, ffmpeg or API key.
- [x] `GET /api/summary`, `/api/kpis`, `/api/legs` return the real-data values in the Overview/FRs (14 alerts 4/8/2/0, 550 detections, 22 entities, 106 frames, 22 events).
- [x] `/api/alerts` filters by severity, zone and leg (and combinations) return the expected counts; unknown values return `[]`.
- [x] `/api/events` filters by `from`/`to`/`zone`; `/api/frames/search` composes time, chip and free text and returns `[]` for impossible queries.
- [x] `/api/entities` and `/api/entities/{id}` return flattened entity cards and ordered sightings; missing id → `404`.
- [x] `/api/telemetry?leg=` returns the 49 leg-A rows with `video_offset`.
- [x] `curl -H "Range: bytes=0-1024"` on `/media/videos/legA_perimeter_street.mp4` returns `206` with `Content-Range: bytes 0-1024/5289259`; `416` and traversal `404` are tested.
- [x] Every `/api` endpoint returns plain `application/json`; `GET /` serves the placeholder dashboard page.
- [x] `POST /api/qa` validates `{question}` and returns the `501` stub at the URL feature 10 will implement.
- [x] `app/` contains no `scripts/`, VLM, ffmpeg or network import, makes no DB writes, and does not call `init_db`.

## UI/UX

Minimal here: `GET /` serves `app/static/index.html`, a placeholder with the project name and links to `/api/summary`, `/api/kpis` and `/docs`. No styling, loading/empty/error states or responsive behaviour is designed in this feature — those belong to the dashboard (feature 9), which replaces this file. API errors are JSON, so the dashboard's error states read `detail`.

## Backend / API contract

| Method | Route | Filters / body | Success |
|---|---|---|---|
| GET | `/api/summary` | — | 200 object (FR-5) |
| GET | `/api/kpis` | — | 200 object (FR-6) |
| GET | `/api/legs` | — | 200 array (FR-7) |
| GET | `/api/alerts` | `severity`, `zone`, `leg` | 200 array (FR-8) |
| GET | `/api/events` | `from`, `to`, `zone` | 200 array (FR-9) |
| GET | `/api/frames/search` | `leg`, `from`, `to`, `objects`, `q` | 200 array (FR-10) |
| GET | `/api/entities` | — | 200 array (FR-11) |
| GET | `/api/entities/{id}` | int path | 200 object (FR-12), 404 |
| GET | `/api/telemetry` | `leg` | 200 array (FR-13) |
| POST | `/api/qa` | `{"question": str}` | 501 stub now, 200 `{answer, tool_trace}` in feature 10 |
| GET | `/media/videos/{file}` | `Range` header | 200 / 206 / 416 / 404 (FR-15) |
| GET | `/media/thumbs/{path}` | — | 200 / 404 (FR-16) |
| GET | `/` | — | 200 HTML (FR-17) |

No auth, no CORS (same-origin dashboard), no cookies. Every data response is plain JSON from SQLite; no response model transforms or renames stored values except the documented derived fields (`leg`, `video_offset`, `*_url`, flattened entity `features`).

## Data model

No new tables, columns, indexes or migrations. `app/db.py` changes only `connect`'s thread flag. Read tables: `frames`, `vlm_cache` (via `search_frames`), `detections` (via `search_frames`), `telemetry`, `entities`, `entity_sightings`, `alerts`, `events`, `search_fts` (via FTS5). The `summaries` and `qa_cache` tables in `architecture.md` do not exist in `app/db.py` and are not added here. Everything is read-only at runtime; the offline scripts remain the only writers.

## Security considerations

- **Path containment** on both media routes: resolve, then require `is_relative_to` the configured root and `is_file()`, else `404`. This blocks `..`, encoded separators and absolute paths.
- **SQL injection**: every filter is a bound parameter; free text reaches FTS5 only through feature 4's token sanitizer.
- **No secrets**: the app reads no `.env`, makes no outbound call and requires no key. Actions and captions are already committed in the DB.
- **Exposure**: read-only, public demo data; no auth is specified (the assignment's scope). There are no write endpoints except the validating QA stub, so no state can be changed through the API.
- **No directory listing or catch-all static mount**: only the two media roots and the single index page are served.

## External services and cost/rate limits

None. Runtime is local SQLite + local files; zero VLM/LLM calls, zero API keys, zero network egress, no Render-specific limits beyond the free-tier web service itself (feature 11). Media is served from the committed `data/videos` (about 11 MB total) and thumbnails, so bandwidth is the only deploy cost.
