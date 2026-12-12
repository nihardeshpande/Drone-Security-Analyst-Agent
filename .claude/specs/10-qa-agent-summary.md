# 10 — qa-agent-summary

**Feature:** 10 · **Name:** qa-agent-summary · **Tier:** core · **Status:** implemented (2026-12-12)

## Overview

**Purpose.** Replace the feature-8 `POST /api/qa` stub with a read-only Q&A agent over the committed SQLite data: four local tools (`search_frames`, `get_entity`, `get_alerts`, `get_summary`), a deterministic keyword→tool intent router for free-form questions, and a `qa_cache` table holding answers for the two suggested questions so the dashboard's glyph chips answer instantly. An offline script may have Gemini rephrase the local answers once, rate-limited and with fallback, before the cache is committed.

**Problem.** The dashboard (feature 9) already ships the chat panel, suggestion chips and the full `{answer, tool_trace}` client, but the backend answers `501 {"detail": "QA agent is not implemented (feature 10)"}`. A reviewer clicking "What objects were in the video?" sees an error. There is no `qa_cache` table in `app/db.py`, no tool layer, and no way to answer a question from the committed DB without hand-written API calls.

**Expected outcome.** `POST /api/qa` answers both suggested questions from committed `qa_cache` rows with `tool_trace[0] == "cache:hit"` and no tool execution; free-form questions ("Show critical alerts", "What happened at 06:40?", "Which entities were at the basement?", "Show black car frames", "Summarize the patrol") are routed deterministically by pytest and answered from SQLite; the runtime never calls Gemini and `app/` gains no network/VLM import; `pytest -q` is green including the updated feature-8 QA contract test; the dashboard chat renders real answers with a trace line.

## Scope

**Included**
- `app/config.py`: one new `QA` block — suggested questions, Gemini model id, offline phrasing rate, timeout. It is the single source for the suggestion list and the cache build.
- `app/db.py`: `qa_cache(question TEXT PRIMARY KEY, answer TEXT NOT NULL, tool_trace TEXT NOT NULL)` added to `SCHEMA` (created by the existing `init_db`; no migration, no other table change).
- `app/qa.py` (new): the four tool functions, the deterministic intent router, answer templates, `normalize`, `answer_local` and `answer` (cache lookup + orchestration).
- `app/routers/qa.py`: replace the `501` handler with `200 {"answer", "tool_trace"}`; add blank/whitespace validation and the DB dependency.
- `scripts/build_qa_cache.py` (new): offline cache builder; computes local answers and, only when `GEMINI_API_KEY` is available and phrasing is enabled, has Gemini rephrase them with pacing and fallback; upserts `qa_cache` rows.
- `data/droneops.db`: `qa_cache` table plus two committed rows for the suggested questions (generated offline; the DB is a committed artifact).
- `app/static/app.js`: no behaviour change; only a consistency check that its `SUGGESTIONS` array matches `QA["suggested_questions"]` (tested).
- Tests: `tests/test_qa.py` (new) and an update to `tests/test_api.py::test_qa_contract`.

**Excluded**
- Runtime Gemini/LLM calls of any kind. Per `CLAUDE.md`, Gemini is called offline from the laptop only and results are cached. `POST /api/qa` reads SQLite and runs local Python only. The deployed app needs no key and makes no outbound request.
- A live phrasing call inside `app/`; no `google-genai`, `urllib.request`, `http.client`, `requests` or any network import under `app/`.
- Changes to the other seven routers, their response shapes, media serving, or the dashboard's chat UI/contract (already implemented in feature 9).
- A `summaries` table or LLM-written summary. `get_summary` reuses the deterministic `/api/summary` payload.
- Caching arbitrary free-form questions at runtime (the app is read-only; only the offline script writes `qa_cache`).
- Persisting chat history, streaming answers, multi-turn context, auth, pagination, or a general NLU/embedding model.
- Static-export port of the router (feature 14).

**Constraints**
- `app/` remains read-only over SQLite and keyless; every query is parameterized; free text reaches FTS5 only through `app/search.py`'s sanitizer.
- Runtime dependencies stay `requirements.txt` only (`fastapi`, `uvicorn`). The script uses dev-only `google-genai`; `sqlite3` and `json` are stdlib.
- The router's request contract stays `{"question": 1–500 chars}`; the success contract stays `{"answer": string, "tool_trace": [string]}` (feature 8 FR-14, dashboard FR-13).
- Answers are deterministic for a given DB: no wall-clock, randomness or locale formatting; timestamps render as `HH:MM` / `HH:MM:SS` and offsets as `MM:SS.s` from stored strings.
- Every answer is a plain JSON string the dashboard inserts with `textContent`/escaping; no HTML in answers.

**Dependencies on other features:** Feature 4 (`app/search.py`) supplies `search_frames`/`sanitize_query` — merged on this branch. Features 5 and 6 supply `entities`/`entity_sightings` and `alerts`/`events` — merged. Feature 8 supplies `app/routers/{overview,alerts,entities}.py` query functions, `get_conn`, `thumb_url` and the `POST /api/qa` route — implemented in `c3c4f29`'s parent chain. Feature 9 supplies the chat panel — implemented. All dependencies are built; none unbuilt.

**Base branch note:** feature 8 and 9 are committed on `feature/09-dashboard-core` but not merged into `main` (only feature 1 is on `main`). This feature branches from `feature/09-dashboard-core` at the dashboard finalize commit, not from `main`; merging must preserve 8 and 9.

## Assumptions and design decisions

- **Offline phrasing, chosen deliberately.** `features.md` offers an optional live Gemini phrasing, while `CLAUDE.md` says Gemini is called offline only and results are cached, and feature 8's isolation test forbids network imports in `app/`. Both can satisfy feature 10's acceptance: the offline script proves "without a key nothing calls Gemini" and "with a key and a rate-limit failure the local answer still comes back"; the runtime always returns the cached/deterministic answer. This also keeps the Render deploy keyless.
- **Tool layer reuses the feature-8 query functions.** `get_summary` calls `overview.summary(conn)`, `get_alerts` calls `alerts.alerts(...)`, and `get_entity` calls `entities.entities(...)`; `search_frames` calls `app.search.search_frames`. The tools then filter/aggregate in Python. This avoids a second copy of every SELECT and keeps the API and the agent consistent by construction. The search-frames inventory needs one small aggregate query over `detections`.
- **One intent per question.** The router returns exactly one tool and its parameters (features.md: "keywords → tool + params"). Precedence is fixed and documented so colliding keywords ("Show black car alerts") resolve predictably.
- **Zone implies leg for frame searches.** `LEGS` maps one zone per leg (A perimeter_street, B basement_exit, C main_gate), so "cars at the gate" filters frames to leg C rather than ignoring the zone. Alerts and entities filter by zone directly.
- **Cache key is the normalized question.** `normalize(q) = " ".join(q.lower().split())`; the script stores normalized keys and the router looks up the same form, so casing/extra whitespace don't miss the cache. `qa_cache` keeps the architecture's three columns; `tool_trace` is a JSON array encoded as text.
- **Cache hit is visible and provably tool-free.** The runtime prepends `"cache:hit"` to the stored trace and returns before routing, so tests can assert both the marker and that the tools were never called.
- **Answers are composed, not free text.** Each tool payload has one exact template (below). This makes pytest assertions exact and means Gemini's only job is optional rewording; if it fails, the composed answer is already valid.
- **The suggested question "Show all truck events" answers with frame evidence.** The event log contains no truck text and FTS indexes only frame captions; the honest, useful answer is the six truck/pickup frames on leg A. The trace names the tool so the source is clear.
- **Blank questions are rejected.** `question` is stripped and whitespace-only input is a `422`, matching the non-empty rule the dashboard enforces.
- **`qa_cache` is filled only offline.** The committed DB carries the two rows; a fresh DB gets an empty table from `init_db`, and the agent answers those questions through the router on a cache miss. No runtime write ever occurs.

## User stories

- **US-1 (dashboard chat, feature 9):** As the chat panel I post the suggestion chip text to `/api/qa` and render `answer` plus the joined `tool_trace`. *Acceptance:* both chips return `200 {"answer": <non-empty str>, "tool_trace": ["cache:hit", …]}` and the panel shows the answer bubble, not the old `501` error.
- **US-2 (reviewer asking free-form questions):** As a reviewer I can ask "Show critical alerts", "What happened at 06:40?", "Which entities were at the basement exit?", "Show black car frames" or "Summarize the patrol" and get a deterministic answer about the committed data. *Acceptance:* each question maps to one documented tool + params and returns an answer whose numbers match the same data the other panels show.
- **US-3 (reviewer inspecting provenance):** As a reviewer I can see which local tool produced an answer. *Acceptance:* `tool_trace` is a non-empty list of strings naming the tool and its parameters (`"tool:search_frames objects=truck"`); a cache hit starts with `"cache:hit"`.
- **US-4 (developer/reviewer of the offline pass):** As the developer I can rebuild the cache and prove no key means no model call, a successful call only rewrites wording, and a failed/rate-limited call falls back to the composed answer. *Acceptance:* script tests with an injected fake phraser pass; re-running without `--force` skips existing rows (zero calls).
- **US-5 (deployer, feature 11):** As the Render app I answer every QA request from the committed DB with no key and no network. *Acceptance:* `app/` imports no network/VLM module; the app boots from `requirements.txt`; both suggested questions answer with the key absent.
- **US-6 (developer):** As a developer I can prove the router, tools, templates and contract without a browser or the real DB. *Acceptance:* `pytest tests/test_qa.py` runs over a seeded tmp DB with no key and no network.

## Functional requirements

- **FR-1 Config block.** Add to `app/config.py` (after `VLM`):
  ```python
  QA = {
      "suggested_questions": [
          "What objects were in the video?",
          "Show all truck events",
      ],
      "gemini_model": VLM["models"]["gemini"],
      "requests_per_minute": VLM["requests_per_minute"],
      "timeout_sec": 60,
  }
  ```
  Suggested questions are exactly the two `SUGGESTIONS` strings in `app/static/app.js`. No other config keys.
- **FR-2 Schema.** Add to `SCHEMA` in `app/db.py`:
  ```sql
  CREATE TABLE IF NOT EXISTS qa_cache (
      question TEXT PRIMARY KEY,
      answer TEXT NOT NULL,
      tool_trace TEXT NOT NULL
  );
  ```
  `init_db` creates it in existing and fresh DBs; no migration script and no index beyond the primary key.
- **FR-3 Tool: `search_frames(conn, objects=None, q=None, leg=None)`.** Calls `app.search.search_frames(conn, leg=leg, chip=objects, q=q)`.
  - No filters → inventory payload from three aggregates:
    ```json
    {"mode": "inventory", "frame_count": 106, "legs": ["A", "B", "C"],
     "detection_count": 550, "detections_by_kind": {"person": 15, "vehicle": 535},
     "vehicle_colors": [["white", 305], ["black", 186], ["dark", 12], ["red", 11], [null, 8], ["silver", 6], ["grey", 5], ["gray", 2]],
     "person_colors": [["black", 9], ["orange", 6]]}
    ```
    Colours ordered by count `DESC`, then colour `ASC`; `null` renders as `"unclassified"`; both kind keys and both colour keys/lists are always present (empty list when none).
  - Filters → `{"mode": "frames", "frame_count": n, "legs": [...], "first": {"leg": "A", "video_offset": 3.0}, "last": {...}}`, rows in `search_frames` order `(leg, ts)`; `first`/`last` are `null` when `n == 0`. An unknown chip, operator-laden `q` or unknown leg yields `n == 0` (feature 4 behaviour), never an error.
- **FR-4 Tool: `get_alerts(conn, severity=None, zone=None, leg=None, at=None)`.** Calls `app/routers/alerts.py::alerts(severity=…, zone=…, leg=…, conn=conn)`; when `at="HH:MM"`, keeps rows whose `ts[11:16] == at`. Returns `{"mode": "alerts", "count": n, "by_severity": {"critical": c, "high": h, "medium": m, "low": l}, "latest": <last row or null>, "alerts": [<feature-8 alert objects>]}`. All four severity keys are always present.
- **FR-5 Tool: `get_entity(conn, kind=None, color=None, zone=None)`.** Calls `app/routers/entities.py::entities(conn=conn)`, then filters in Python on exact `type`, exact `color`, exact `zone`. Returns `{"mode": "entities", "count": n, "entities": [<feature-8 entity cards>]}` in API order (`first_seen`, `id`). Unknown filters → `count == 0`.
- **FR-6 Tool: `get_summary(conn)`.** Returns `{"mode": "summary", **overview.summary(conn)}` — the exact deterministic `/api/summary` payload, with `overall` and `per_leg`.
- **FR-7 Normalization and router.** `normalize(question) = " ".join(question.lower().split())`. `route(question) -> {"tool": name, "params": {...}}` applies, in this order, on the normalized text:
  1. **alerts** if it matches any of `alert|alerts|alarm|after[- ]hours|critical|high|medium|low|battery|burst|loitering` (word boundaries). Params: `severity` for the first severity word (`critical|high|medium|low`), `zone` from the zone aliases below, `leg` from `leg\s*([abc])`, `at` from a `HH:MM` regex; omit absent params.
  2. **get_entity** if it contains `entit`, `who`, `tracked`, or (`which` followed by an object noun — person/people/worker/guard/vehicle/car/truck/van/suv/sedan/pickup). Params: `kind` (`person` for person words, `vehicle` for vehicle words), `color` (first `COLOR_WORDS` match), `zone`.
  3. **search_frames** if it contains `object|objects|see|seen|frame|frames|video|footage|detection|show` or a chip is detected. Params: `objects` from the chip regex, `leg` from an explicit `leg X` or from a zone alias resolved through `LEGS`; omit absent params.
  4. **get_summary** otherwise.
  Zone aliases: `basement` → `basement_exit`; `main gate`/`gate` → `main_gate`; `perimeter`/`street` → `perimeter_street`. Chip regex: `\b(black|white|grey|gray|red|blue|green|silver|yellow|orange|brown)\s+(car|cars|truck|trucks|van|vans|suv|suvs|sedan|sedans|pickup|pickups|vehicle|vehicles|person|persons|people)\b`, mapping nouns to `person`, `truck` (truck/pickup) or `car` (car/van/suv/sedan/vehicle); without a colour the bare noun maps to `person`/`car`/`truck`. The router never raises on unknown text; it falls back to `get_summary`.
- **FR-8 Answer templates.**
  - `search_frames` inventory: `"Across {frame_count} frames the vision pass recorded {detection_count} detections — {p} person and {v} vehicle. Top vehicle colours: {list}. Person colours: {list}."` Each colour list is up to two entries formatted `"{colour} ({count})"` joined by `", "`, `null` → `"unclassified"`, empty → `"none"`. Real data: `"Across 106 frames the vision pass recorded 550 detections — 15 person and 535 vehicle. Top vehicle colours: white (305), black (186). Person colours: black (9), orange (6)."`
  - `search_frames` filtered, `n > 0`: `"{n} frame{s} match {what}: {where}."` where `what` joins up to three parts with `" + "` — `objects` → `"black car"` (colon → space, colour first), `q` → `“{q}”`, `leg` → `"leg B"`; `where` is `"all on leg A, from {first} to {last}"` for one leg, `"across legs A and B, from {first} to {last}"` for several, and the same prefix followed by `", at {first}"` when first == last. Real data for `objects=truck`: `"6 frames match truck: all on leg A, from 00:03.0 to 00:11.0."`
  - `search_frames` filtered, `n == 0`: `"No frames match {what}."`
  - `get_alerts`, `n == 0`: `"No alerts match that question."`; `n > 0`: `"{n} alert{s} match: {c} critical, {h} high, {m} medium, {l} low. Latest: “{message}” ({zone with underscores→spaces}, {ts[11:16]})."`
  - `get_entity`, `n == 0`: `"No entities match that question."`; `n > 0`: `"{n} {entity|entities} match: {p} {person|people} and {v} {vehicle|vehicles}. Most active: {type} {colour or "unclassified"} at {zone with underscores→spaces} — {visits} {visit|visits}, first seen {HH:MM:SS}."` Most active = highest `visits`, tie → lowest `id`; clock from `first_seen`.
  - `get_summary`: the `overall` string verbatim.
  - `_plural(n, one, many)` is a small local helper (accepts an irregular plural such as `person` → `people`).
- **FR-9 Trace strings.** `tool_trace` entries are `"tool:{name}"` with non-empty params appended as `" {k}={v}"`, comma-joined when several, in this fixed order: `search_frames` → objects, q, leg; `get_alerts` → severity, zone, leg, at; `get_entity` → kind, color, zone (e.g. `"tool:search_frames objects=truck, leg=A"`). A cache hit returns `["cache:hit", *stored_trace]`; the stored trace from the offline build ends with `"phrased:gemini"` or `"phrased:none"`.
- **FR-10 Orchestration.** `app/qa.py` exposes:
  - `cached_answer(conn, question) -> dict | None` — `SELECT answer, tool_trace FROM qa_cache WHERE question = ?` on the normalized question; parses `tool_trace` JSON; prepends `"cache:hit"`.
  - `answer_local(conn, question) -> {"answer", "tool_trace"}` — route → tool → template, no cache read and no write (used by the script).
  - `answer(conn, question) -> {"answer", "tool_trace"}` — `cached_answer` first, else `answer_local`.
  The handler imports only these functions.
- **FR-11 Route.** `app/routers/qa.py` keeps `QARequest` with `question: str = Field(min_length=1, max_length=500)` and adds a `field_validator` that strips the value and rejects blank input (`422`). The handler gains `conn=Depends(get_conn)` and returns `qa.answer(conn, request.question)` with status `200`. The `501` handler and its message are removed. A missing DB file still yields the shared `503 {"detail": "database not initialized"}`.
- **FR-12 Offline cache builder.** `scripts/build_qa_cache.py`:
  - CLI: `python -m scripts.build_qa_cache [--data-dir DIR] [--force] [--no-phrase]`.
  - Connects with `connect(data_dir / "droneops.db")`, `init_db(conn)`; iterates `QA["suggested_questions"]`; skips a question whose normalized key is already cached unless `--force` (so an unchanged build makes zero model calls).
  - For each built question: `answer_local` → trace `["tool:…"]`; if a phraser is active, call `phrase(answer)` at most once (sleep `60 / QA["requests_per_minute"]` before the second and later calls); on success replace the answer and append `"phrased:gemini"`; on any exception print `question: phrasing failed — {exc}; using local answer` to stderr and append `"phrased:none"`. Without a phraser append `"phrased:none"`.
  - Upsert (`ON CONFLICT(question) DO UPDATE`) `question=normalize(question)`, `answer`, `tool_trace=json.dumps(trace)`; commit; `PRAGMA wal_checkpoint(TRUNCATE)`; close. Print `qa_cache: N written, M phrased, K local`. Exit `0` when all questions were written (fallbacks included), `1` only on unexpected DB/IO errors.
- **FR-13 Gemini phraser (offline only).** `build_phraser(api_key: str | None)` returns `None` when the key is falsey. Otherwise it returns a `GeminiPhraser` that lazily imports `google.genai` inside the class (script only) and sends one text-only request: system `"You are a security operations assistant. Rewrite the analyst answer in at most two sentences. Preserve every number, time, zone, colour and severity exactly. Return only the rewritten answer."`, user = the local answer only (never the raw question), `temperature=0`, timeout `QA["timeout_sec"] * 1000`. It raises on empty output or SDK/HTTP errors (including `429`), so the caller falls back. The key is loaded with `scripts.run_vlm.load_api_key("gemini")` (env, then `.env`); it is never printed or embedded in the answer. `--no-phrase` forces `None` even when a key is present.
- **FR-14 No runtime network / read-only.** `app/qa.py` imports only stdlib (`json`, `re`, `sqlite3` types not required), `app.config`, `app.search`, and the three feature-8 router modules. `app/` contains no `google`, `genai`, `urllib`, `http.client`, `requests`, `socket`, `scripts` import. `POST /api/qa` executes SELECTs only; no INSERT/UPDATE/DELETE/DDL exists in `app/`.
- **FR-15 Dashboard consistency.** `app/static/app.js` keeps exactly `["What objects were in the video?", "Show all truck events"]` in `SUGGESTIONS`; no JS change is required. The chat already renders `answer`, joins `tool_trace` into the trace line, and keeps error+Retry for unexpected failures. A test asserts every configured suggested question appears in `app.js`.
- **FR-16 Tests.** Add `tests/test_qa.py`; update `tests/test_api.py::test_qa_contract` from the `501` assertion to the new `200` contract. All prior tests keep passing.

## Non-functional requirements

- **Determinism.** Same DB ⇒ same answer and trace for every question. Templates use stored ISO strings (`ts[11:16]`, `ts[11:19]`), `video_offset` from frames, and counts; no `datetime.now`, no locale, no random ids.
- **Performance.** A cache hit is one primary-key lookup. Tools read 106 frames / 550 detections / 22 entities / 14 alerts at most; each answer is well under 50 ms locally, with no N+1 loop beyond one aggregate per tool.
- **Read-only and keyless.** One request-scoped connection from `get_conn`; no writes, no `.env` read, no network, no model. The committed DB is enough for every answer.
- **Reliability.** Unknown questions fall back to `get_summary`; empty results have dedicated copy; a missing cache row falls back to the deterministic agent; a missing DB is a JSON `503`. A malformed `tool_trace` in the DB is not defended against: rows are written only by the script with `json.dumps`, so a corrupt value is an ops error (same policy as feature 8's `entities.features`).
- **Cost.** Zero runtime cost. Offline: at most two Gemini text calls per full `--force` rebuild (paced at 10 rpm, ~6 s apart); re-running without `--force` makes zero calls. The free tier is never touched at runtime.
- **Security.** Parameterized SQL; FTS input only through the feature-4 sanitizer; the phraser sees only the composed answer (not user text), so a malicious question cannot inject instructions into the model; answers are plain text rendered escaped by the dashboard; no secrets are logged or returned.
- **Maintainability.** One agent module, one script, one route file; tool wrappers stay under ~25 lines each; all user-visible phrasing lives in FR-8 templates; the suggestion list lives once in config (with the JS copy asserted).

## Flow

1. Dashboard sends `POST /api/qa {"question": "What objects were in the video?"}`.
2. FastAPI validates the body (non-empty after strip, ≤500 chars) and supplies a read-only connection.
3. `answer()` computes `normalize(question)` and looks up `qa_cache` by primary key.
4. **Hit:** parse the stored trace, prepend `"cache:hit"`, return `200 {"answer", "tool_trace"}`. No tool runs.
5. **Miss:** `route()` picks one tool and params; the tool queries the feature-8 functions or `app.search`; FR-8 composes the answer; return `200` with `["tool:…"]`.
6. The dashboard appends an assistant bubble with the answer and a muted trace line.
7. Offline, `scripts/build_qa_cache.py` repeats step 5 for each suggested question, optionally has Gemini rephrase the composed answer, and stores normalized question, answer and trace in `qa_cache`; the DB is committed.

## Edge cases and error handling

- **Blank/whitespace question** (`"   "`): `422` from the field validator; `""` and `{}` stay `422`; 501 chars stay `422`.
- **Cache row missing** (fresh DB or new suggestion): agent fallback answers it; trace lists the tool; no error.
- **Cache row with an empty answer** (should not occur): returned as-is; the dashboard shows an empty bubble. No defensive branch.
- **Unknown intent** ("Hello", punctuation-only): `get_summary`; `200`, never `400`/`500`.
- **Unknown chip/filter in a routed question** ("Show boat frames"): no chip detected → `search_frames` inventory or a leg/zone-only filter; if a chip-like unknown token is not in `OBJECT_CHIPS`, the router does not emit it. An emitted unknown chip (only possible via direct tool use) returns zero rows → `"No frames match …"`.
- **FTS operators in free-form text**: the router never passes raw text to `q`; it only uses explicit chips/leg/zone, so no FTS syntax can be produced by a question. Direct `search_frames(q=…)` callers are covered by feature 4's sanitizer.
- **Inverted/empty time range**: the router does not parse ranges; unanswered time phrasing falls through to another tool or the summary.
- **No alerts / entities / frames match**: dedicated copy with count `0`, status `200`.
- **Entity with a null colour**: rendered `unclassified`; null zone falls back to `"unknown"` (feature-8 card behaviour).
- **Alert with a null frame/leg**: the card still appears in the payload; templates use zone/ts only.
- **Missing DB file**: `503` JSON before any query.
- **`qa_cache` absent in an older DB**: `SELECT` raises `sqlite3.OperationalError` → FastAPI `500`. This is an ops error (the committed DB and `init_db` both include the table) and is not defended against; the cache script/`init_db` fixes it.
- **Gemini key absent** (`--no-phrase` or no key): `build_phraser` returns `None`; no client is constructed, no import executed.
- **Gemini timeout/429/empty output**: caught per question; local answer stored with `phrased:none`; script continues and exits `0`.
- **Gemini rephrases away a number**: prompt forbids it; no programmatic enforcement (the trace labels the phrasing). Suggestions are deterministic once cached.
- **Re-running the script**: existing keys are skipped unless `--force`; no duplicate rows (primary key upsert).

## Testing requirements

**Unit/integration — `tests/test_qa.py` over a seeded tmp DB** (reuse the `test_api.py` fixture style: `init_db`, 6 frames A×3/B×2/C×1, captions, detections — including a white truck on A at offset 1.0 and a black sedan on A, a black car on B, a person on A — telemetry, 3 entities with sightings, 2 alerts at 07:10:00 (high) and 06:40:00 (critical), 2 events, `search_fts` via `build_index`).

- `test_normalize`: `"  Show   ALL\n truck events "` → `"show all truck events"`.
- `test_route_intents` (parametrized): `"Show all truck events"` → `search_frames {"objects": "truck"}`; `"What objects were in the video?"` → `search_frames {}`; `"Show critical alerts"` → `get_alerts {"severity": "critical"}`; `"What happened at 06:40?"` → `get_alerts {"at": "06:40"}`; `"Which entities were at the basement exit?"` → `get_entity {"zone": "basement_exit"}`; `"Show black car frames"` → `search_frames {"objects": "car:black"}`; `"Summarize the patrol"` → `get_summary {}`; `"Hello there"` → `get_summary {}`.
- `test_search_frames_inventory_answer`: exact string over the seed (6 frames, 2 person? adjust to the seeded counts, e.g. `"Across 6 frames the vision pass recorded 4 detections — 1 person and 3 vehicle. Top vehicle colours: black (2), white (1). Person colours: black (1)."`); assert colour ordering and `unclassified` handling.
- `test_search_frames_chip_answer`: `objects="truck"` → `"1 frame matches truck: all on leg A, at 00:01.0."`; unknown chip → `"No frames match …."`.
- `test_get_alerts_answer`: `severity="critical"` → exact `"1 alert matches: 1 critical, 0 high, 0 medium, 0 low. Latest: “Person at basement exit, 06:40.” (basement exit, 06:40)."`; `at="06:40"` returns only the 06:40 row; unknown zone → `"No alerts match that question."`.
- `test_get_entity_answer`: `zone="basement_exit"` → the seeded B entity, `"Most active: vehicle black at basement exit — 1 visit, first seen 06:40:00."`; `kind`/`color` filters; no match copy.
- `test_get_summary_answer`: equals `overview.summary(conn)["overall"]`.
- `test_cache_hit_returns_stored_answer`: insert `qa_cache` row (normalized question, `"cached answer"`, `["tool:get_summary", "phrased:none"]`); monkeypatch `app.qa.run_tool` to raise; `answer()` returns the stored answer with trace `["cache:hit", "tool:get_summary", "phrased:none"]`.
- `test_qa_endpoint_contract` (TestClient): valid free-form → `200`, keys `{"answer", "tool_trace"}`, `answer` non-empty `str`, `tool_trace` non-empty `list[str]`; suggested question with a seeded cache row → `tool_trace[0] == "cache:hit"`; `{}`/`""`/`"   "`/501 chars → `422`; missing DB → `503`.
- `test_build_cache_local`: `build_cache(conn, phraser=None)` writes 2 normalized rows; each answer equals `answer_local`; trace ends `"phrased:none"`; a second call writes 0 rows; `force=True` rewrites.
- `test_build_cache_gemini_rephrase`: fake phraser returns `"Rephrased answer."`; rows store it with `"phrased:gemini"`; `sleep` is called once (pacing) between the two calls, with `60 / QA["requests_per_minute"]`.
- `test_build_cache_rate_limit_fallback`: fake phraser raises `Exception("429 Too Many Requests")`; stored answer equals the local answer; trace ends `"phrased:none"`.
- `test_no_phraser_without_key`: `build_phraser(None) is None`; `build_phraser("") is None`.
- `test_dashboard_suggestions_match_config`: read `app/static/app.js`; every `QA["suggested_questions"]` string appears verbatim.

**Updated — `tests/test_api.py::test_qa_contract`**
- Valid body → `200`, `set(response.json()) == {"answer", "tool_trace"}`, `isinstance(answer, str)` and `trace` a list of strings; the three invalid cases stay `422`.

**Regression**
- `pytest -q` green; no other endpoint changes; `test_no_offline_imports` still passes unchanged (no new forbidden import under `app/`).

**Real-data acceptance (one-time, laptop, committed DB)**
- Run `python -m scripts.build_qa_cache --no-phrase` (no external call) → `qa_cache: 2 written`; both rows present with `phrased:none`.
- `POST /api/qa {"question": "What objects were in the video?"}` → answer starts `"Across 106 frames the vision pass recorded 550 detections — 15 person and 535 vehicle."`; trace `["cache:hit", "tool:search_frames", "phrased:none"]`.
- `POST /api/qa {"question": "Show all truck events"}` → `"6 frames match truck: all on leg A, from 00:03.0 to 00:11.0."`; trace starts `"cache:hit"`.
- Free-form: `"Show critical alerts"` → 4 critical of 14; `"What happened at 06:40?"` → 6 alerts; `"Which entities were at the basement exit?"` → 4 entities; `"Summarize the patrol"` → the exact `/api/summary` sentence.
- Open the dashboard: both suggestion chips render answer bubbles with trace lines; no `501` error; a deliberate 500 (stopping the server) still shows the existing error bubble with Retry.

**Verified 2026-12-12 (committed DB, headless Edge via CDP):** 163 tests pass (29 new in `tests/test_qa.py`, the feature-8 QA contract updated). `qa_cache: 2 written, 0 phrased, 2 local` with `--no-phrase`. Both suggestion chips render `cache:hit` traces in the chat DOM (`6 frames match truck: all on leg A, from 00:03.0 to 00:11.0.` and the 550-detection inventory). Free-form checks match: 4 critical alerts; 6 alerts at 06:40; 4 entities at the basement exit; the exact `/api/summary` sentence.

## Implementation plan

1. **Config and schema.** Add `QA` to `app/config.py`; add `qa_cache` to `app/db.py`. Verify: `pytest tests/test_search.py` still passes; a fresh `init_db` shows the table (`sqlite_master`).
2. **Agent tools, router and templates.** `app/qa.py` with FR-3–FR-10; `tests/test_qa.py` unit tests for route/intents/templates/cache/`answer_local` over the seeded DB. Verify: the new unit tests pass.
3. **Route wiring.** Replace the `501` in `app/routers/qa.py`; update `tests/test_api.py::test_qa_contract`. Verify: endpoint contract tests pass; missing DB → 503.
4. **Offline cache script.** `scripts/build_qa_cache.py` with local build, pacing, `GeminiPhraser`, `--force`/`--no-phrase`; fake-phraser tests. Verify: the four build/phraser tests pass; no network in tests.
5. **Seed the committed cache and acceptance.** Run `python -m scripts.build_qa_cache --no-phrase` against `data/droneops.db`; inspect the two rows; run the real-data `POST /api/qa` checks and a headless dashboard chat check. Verify: exact answers above; both chips work.
6. **Full regression and commit.** `pytest -q`; `app/` isolation scan; commit the code, tests, spec and committed DB.

## Acceptance checklist

- [x] `.claude/specs/10-qa-agent-summary.md` exists with every section above.
- [x] `app/config.py` has the `QA` block; `app/static/app.js`'s suggestion list matches it.
- [x] `app/db.py::SCHEMA` defines `qa_cache`; `data/droneops.db` contains the table and exactly two rows for the suggested questions.
- [x] Both suggested questions return `200` with `tool_trace[0] == "cache:hit"` and no tool execution (proven by a monkeypatched-tools test).
- [x] The deterministic router returns the documented tool + params for every question in the parametrized test.
- [x] Free-form answers match the real-data numbers above and the `/api/summary` sentence for summary questions.
- [x] `POST /api/qa` returns `{"answer": str, "tool_trace": [str]}`; blank/empty/overlong bodies → `422`; missing DB → `503`; no `501` path remains.
- [x] Without `GEMINI_API_KEY` (or with `--no-phrase`) the script constructs no client and makes no request.
- [x] With a fake phraser raising a rate-limit error, the local answer is stored and returned (`phrased:none`).
- [x] `app/` imports no network/VLM module (`test_no_offline_imports` unchanged and green) and performs no SQLite write.
- [x] `pytest -q` is green, including `tests/test_qa.py` and the updated feature-8 QA contract test.
- [x] The dashboard chat renders both cached answers and free-form answers with a trace line; the error+Retry path still works.
- [x] No other endpoint, media response or dashboard panel regressed.

## UI/UX

Not applicable as new work: the chat panel, suggestion chips, "Thinking…" status, assistant/user bubbles, trace line, and error bubble with Retry already exist in `app/static` (feature 9). This feature changes only the response behind `POST /api/qa`: the `501` error bubble becomes an answer bubble with e.g. `cache:hit · tool:search_frames · phrased:none`. Loading/empty/error handling remains feature 9's; no markup, CSS or JavaScript change is planned. One optional copy consequence: "No frames match truck." / "No alerts match that question." render inside the assistant bubble, which is already styled for long text.

## Backend / API contract

| Method | Route | Request | Success | Errors |
|---|---|---|---|---|
| POST | `/api/qa` | `{"question": "<1–500 chars, non-blank>"}` | `200 {"answer": "<string>", "tool_trace": ["<string>", …]}` | `422` invalid body; `503` missing DB |

- Cache hit: `tool_trace == ["cache:hit", …stored]`; cache miss: `["tool:<name>[ <params>]"]`.
- No other route, field or response changes. No auth, CORS or cookies (same-origin dashboard). The app still answers GET endpoints identically.

## Data model

- New table (created by `init_db`, committed after the offline build):
  ```sql
  CREATE TABLE IF NOT EXISTS qa_cache (
      question TEXT PRIMARY KEY,   -- normalize(question)
      answer   TEXT NOT NULL,
      tool_trace TEXT NOT NULL     -- JSON array of strings
  );
  ```
- Read tables via the reused query functions: `frames`, `detections`, `vlm_cache`/`search_fts` (through `search_frames`), `telemetry` (through the alert/frame joins), `entities`, `entity_sightings`, `alerts`, `events` (through `/api/summary` counts).
- No column, index or table change elsewhere. The committed DB gains two `qa_cache` rows; runtime does not write.

## Security considerations

- **Injection:** all inventory SQL is parameterless or bound; free-form questions never reach raw FTS — the router emits only parsed chips/legs/zones, and `app.search.sanitize_query` remains the only FTS entry point.
- **No secrets at runtime:** the app reads no `.env`, has no key handling and makes no outbound call. The script loads the key via the existing `load_api_key("gemini")` helper and never logs it.
- **Prompt surface:** the offline phraser receives only the composed answer, not the raw question, so user input cannot steer the model; output is treated as plain text.
- **XSS:** answers contain no markup and are rendered with `textContent`/escaping by the dashboard; the API returns `application/json`.
- **Read-only:** no write endpoint exists; `qa_cache` is written only by the offline script.
- **Exposure:** the same public demo data as the other endpoints; no new data leaves the machine at runtime.

## External services and cost/rate limits

- **Gemini text (offline script only, optional).** At most two calls per full cache rebuild, paced by `60 / QA["requests_per_minute"]` (10 rpm → ~6 s between calls), 60 s timeout, `temperature=0`. Any `429`, timeout, empty or malformed response falls back to the local answer. Re-running without `--force` skips cached rows and makes zero calls. The free tier is not used by the deployed app.
- **No other external service.** The runtime is local SQLite + Python; the dashboard's existing Tailwind/Fonts CDNs are unchanged feature-9 concerns.
