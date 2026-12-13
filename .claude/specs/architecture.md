# Architecture — Drone Security Analyst Agent

## Pipeline

```
OFFLINE (laptop; heavy work done once, results committed to data/)
  clips/*.mp4
    → scripts/ingest_frames.py    imageio-ffmpeg: 2 fps sampling + motion gating → frames + thumbnails → SQLite
    → scripts/run_vlm.py          Gemini Flash: caption + detections (person/vehicle, label, color, bbox) → SQLite cache
    → scripts/gen_telemetry.py    simulated telemetry (time, x/y or lat/lon, altitude, battery, zone) joined to frames by timestamp
    → scripts/build_entities.py   entity memory merge, visit counting, best-frame thumbnails
    → scripts/run_rules.py        deterministic rules × zone schedules → alerts + events + cached recommended actions
    → commit data/ (droneops.db, thumbnails/, videos/)

ONLINE (Render free tier; no VLM calls, no ffmpeg)
  FastAPI app/ reads SQLite only → JSON endpoints → multi-page dashboard
```

## SQLite tables (data/droneops.db)

- `frames(id, leg, ts, video_offset, image_path, thumb_path)` — index `(leg, ts)`
- `detections(id, frame_id, kind person|vehicle, label, color, bbox, conf, caption)` — index `(kind, label)`
- `entities(id, type, color, features, first_seen, last_seen, visits, best_frame_id, thumb_path)`
- `entity_sightings(entity_id, frame_id, ts, zone)` — ties entities to frames
- `events(id, ts, zone, entity_id, frame_id, text)` — assignment-format log ("Blue Ford F150 spotted at garage, 12:00.")
- `alerts(id, rule, severity, zone, entity_id, first_ts, last_ts, frame_count, evidence_frame_id, message, action, dedup_key)` — episode-level: one row per entity + rule occurrence
- `telemetry(id, leg, ts, x, y, lat, lon, altitude, battery, zone)`
- `summaries(key, text)` — overall + per-leg one-sentence summaries
- `zone_summaries(zone, text)` — per-zone summaries
- `kb_chunks(id, source, title, kind, text, zone, leg, ts_from, ts_to, severity, ref_type, ref_id)` — security knowledge base documents + generated site chunks
- `qa_cache(question, answer, tool_trace, sources, mode)` — offline-seeded answers; read-only at runtime
- `qa_eval_results(id, run_at, result_json)` — assistant evaluation runs
- FTS5 virtual table over frame captions + event text + kb_chunks text (`kind` discriminates)

## REST endpoints (JSON only)

- `GET /api/summary` · `GET /api/kpis` · `GET /api/legs`
- `GET /api/alerts?severity=&zone=&leg=`
- `GET /api/events?from=&to=&zone=`
- `GET /api/frames/search?leg=&from=&to=&objects=&q=` (q = FTS5 free text)
- `GET /api/entities` · `GET /api/entities/{id}`
- `GET /api/telemetry?leg=`
- `GET /api/summary/zones` · `GET /api/reports`
- `POST /api/assistant` `{question, history?}` · `GET /kb/{slug}`
- `GET /media/videos/{file}` (HTTP Range support) · `GET /media/thumbs/{path}`

## Pages

`/` · `/video` · `/alerts` · `/events` · `/search` · `/entities` · `/telemetry` · `/assistant` · `/reports`

## Query paths

- By time: `frames (leg, ts)` index → join `telemetry` on ts to get the zone → events/alerts within range.
- By object: `detections (kind, label, color)` → frame ids → frames + captions; FTS5 for free text.

## Scaling notes

- Ingest via a queue with stateless workers; per-site state keeps tenants isolated.
- Motion gating + tiered models (cheap motion filter first, then Flash) cut VLM cost.
- Postgres + pgvector replace SQLite/FTS5 for captions and embeddings at multi-site scale.
- Object storage (S3-class) for frames/thumbnails/videos; SQLite only for metadata.
- Retention + privacy policies: face/plate blurring before storage, per-zone retention windows.
