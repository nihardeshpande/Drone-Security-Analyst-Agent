## Behavioral guidelinesx

1. Think Before Coding

Don't assume. Don't hide confusion. Surface tradeoffs.

Before implementing:

State your assumptions explicitly. If uncertain, ask.

If multiple interpretations exist, present them - don't pick silently.

If a simpler approach exists, say so. Push back when warranted.

If something is unclear, stop. Name what's confusing. Ask.

2. Simplicity First

Minimum code that solves the problem. Nothing speculative.

No features beyond what was asked.

No abstractions for single-use code.

No "flexibility" or "configurability" that wasn't requested.

No error handling for impossible scenarios.

If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

3. Surgical Changes

Touch only what you must. Clean up only your own mess.

When editing existing code:

Don't "improve" adjacent code, comments, or formatting.

Don't refactor things that aren't broken.

Match existing style, even if you'd do it differently.

If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:

Remove imports/variables/functions that YOUR changes made unused.

Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

4. Goal-Driven Execution

Define success criteria. Loop until verified.

Transform tasks into verifiable goals:

"Add validation" → "Write tests for invalid inputs, then make them pass"

"Fix the bug" → "Write a test that reproduces it, then make it pass"

"Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:

1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]

## Project: Drone Security Analyst Agent (FlytBase assignment)

### Stack
- Python 3.11+, FastAPI, SQLite (WAL + FTS5), Pydantic v2. Runtime deps = requirements.txt only.
- VLM: Gemini Flash (vision + text), called OFFLINE from the laptop only; results cached in SQLite. Never call Gemini if a cached result exists.
- Dashboard: multi-page app served by FastAPI, NO build step — vanilla JS, one local CSS file, Chart.js, inline SVG. No Tailwind CDN.
- Chart.js and other JS libs are vendored under `app/static/vendor/`, never loaded from a CDN.
- Deploy: Render free tier, Python runtime, no Docker. Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (read `$PORT`).

### Layout
- `app/` — runtime code (FastAPI app, routers, db, QA agent). NO ffmpeg or OpenCV imports in the app runtime path.
- `scripts/` — offline tooling (frame extraction, VLM calls, static export). May use `imageio-ffmpeg` (no system ffmpeg on this machine).
- `data/` — committed generated artifacts: `droneops.db`, `thumbnails/`, `videos/`.
- `clips/` — source footage (3 real daytime clips = patrol legs A/B/C).
- `tests/` — pytest.

### Conventions
- All zones, schedules, thresholds, clip→leg mapping and telemetry scenarios live in one config file: `app/config.py`.
- Run `pytest` after each task. Commit after each task.
- Every API endpoint returns plain JSON from SQLite (static-export friendly).
- Timestamps stored as UTC ISO-8601 strings; severity levels: critical | high | medium | low.
- `GEMINI_API_KEY` lives in `.env` (gitignored); the deployed app needs no key.
- `GEMINI_API_KEY` is read from the environment (never committed). With it, the assistant writes grounded answers. Without it, or when the quota is hit, the app falls back to extractive answers from retrieved passages and must not crash or show a blank reply. Everything except the assistant's generated text (dashboard, alerts, reports, search) works with no key.

### Deploy checklist
- The deployed app runs from requirements.txt only; generated DB, thumbnails and videos are committed under `data/`.
- Verify video seeking (HTTP Range requests) on the deployed URL before calling a deploy done.

### Dashboard design tokens (dark "mission control", dashboard-redesign)
Documented in `app/static/styles.css`. These replace the older feature-9 palette.
- Backgrounds: page `#0b0f17` · panel `#111827` · card `#161e2e` · border `#243044`.
- Text: primary `#e6edf7` · secondary `#8b9bb4`. Single accent: indigo `#6366f1` (active nav, primary buttons, focus rings).
- Severity (tinted background + solid text + a label, never colour alone): critical `#f43f5e` · high `#fb923c` · medium `#facc15` · low `#60a5fa` · normal `#34d399`.
- Fonts: Inter (UI), JetBrains Mono (timestamps, ids, data). Cards 12px radius; 150ms hover transitions.
- Shell: slim left rail (bottom tab bar on mobile), top bar with global search, `zone`/`leg` filter chips in the URL query, Real footage / Simulated scenario switch, status pill “Replaying patrol data”, footer “About this demo”. Keyboard: `/` search, `g` then `a` alerts, `?` shortcuts.