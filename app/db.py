import sqlite3
from pathlib import Path

from app.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    leg TEXT NOT NULL,
    ts TEXT NOT NULL,
    video_offset REAL NOT NULL,
    image_path TEXT NOT NULL,
    thumb_path TEXT NOT NULL,
    UNIQUE (leg, video_offset)
);
CREATE INDEX IF NOT EXISTS idx_frames_leg_ts ON frames(leg, ts);

CREATE TABLE IF NOT EXISTS vlm_cache (
    content_hash TEXT PRIMARY KEY,
    frame_id INTEGER NOT NULL UNIQUE REFERENCES frames(id),
    caption TEXT NOT NULL,
    raw_caption TEXT,
    objects_json TEXT,
    model TEXT NOT NULL,
    response_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    kind TEXT NOT NULL CHECK (kind IN ('person','vehicle')),
    label TEXT NOT NULL,
    color TEXT,
    bbox TEXT,
    conf REAL NOT NULL,
    caption TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_detections_kind_label ON detections(kind, label);

CREATE TABLE IF NOT EXISTS telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    leg TEXT NOT NULL,
    ts TEXT NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    lat REAL,
    lon REAL,
    altitude REAL,
    battery REAL,
    speed REAL,
    zone TEXT NOT NULL,
    UNIQUE (leg, ts)
);
CREATE INDEX IF NOT EXISTS idx_telemetry_leg_ts ON telemetry(leg, ts);

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL CHECK (type IN ('person','vehicle')),
    color TEXT,
    features TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    visits INTEGER NOT NULL,
    best_frame_id INTEGER NOT NULL REFERENCES frames(id),
    thumb_path TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_sightings (
    entity_id INTEGER NOT NULL REFERENCES entities(id),
    frame_id INTEGER NOT NULL REFERENCES frames(id),
    ts TEXT NOT NULL,
    zone TEXT,
    UNIQUE (entity_id, frame_id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('critical','high','medium','low')),
    zone TEXT NOT NULL,
    ts TEXT NOT NULL,
    first_ts TEXT,
    last_ts TEXT,
    duration_sec REAL,
    frame_count INTEGER,
    entity_id INTEGER REFERENCES entities(id),
    frame_id INTEGER REFERENCES frames(id),
    evidence_frame_id INTEGER REFERENCES frames(id),
    evidence_thumb TEXT NOT NULL,
    message TEXT NOT NULL,
    action TEXT,
    dedup_key TEXT NOT NULL UNIQUE,
    entities TEXT
);

CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
CREATE INDEX IF NOT EXISTS idx_alerts_rule_zone_ts ON alerts(rule, zone, ts);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    zone TEXT NOT NULL,
    entity_id INTEGER REFERENCES entities(id),
    frame_id INTEGER REFERENCES frames(id),
    kind TEXT NOT NULL DEFAULT 'first_seen' CHECK (kind IN ('first_seen','left')),
    text TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS qa_cache (
    question TEXT PRIMARY KEY,
    answer TEXT NOT NULL,
    tool_trace TEXT NOT NULL,
    sources TEXT,
    mode TEXT
);

CREATE TABLE IF NOT EXISTS zone_summaries (
    zone TEXT PRIMARY KEY,
    text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_results (
    experiment TEXT PRIMARY KEY CHECK (experiment IN ('fps','merge')),
    result_json TEXT NOT NULL,
    generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_eval_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('doc','alert','event','entity','zone','telemetry')),
    text TEXT NOT NULL,
    zone TEXT,
    leg TEXT,
    ts_from TEXT,
    ts_to TEXT,
    severity TEXT,
    ref_type TEXT,
    ref_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_kind ON kb_chunks(kind);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_zone ON kb_chunks(zone);

CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    text,
    kind UNINDEXED,
    ref_id UNINDEXED
);
"""


def connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# Columns added after the initial schema; applied to existing committed DBs.
ALERT_COLUMNS = {
    "first_ts": "TEXT",
    "last_ts": "TEXT",
    "duration_sec": "REAL",
    "frame_count": "INTEGER",
    "evidence_frame_id": "INTEGER REFERENCES frames(id)",
    "entities": "TEXT",
}
EVENT_COLUMNS = {
    "kind": "TEXT NOT NULL DEFAULT 'first_seen' CHECK (kind IN ('first_seen','left'))",
}
TELEMETRY_COLUMNS = {"speed": "REAL"}
VLM_CACHE_COLUMNS = {
    "raw_caption": "TEXT",
    "objects_json": "TEXT",
}
QA_CACHE_COLUMNS = {
    "sources": "TEXT",
    "mode": "TEXT",
}


def _add_missing_columns(conn, table, columns) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, ddl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _add_missing_columns(conn, "alerts", ALERT_COLUMNS)
    _add_missing_columns(conn, "events", EVENT_COLUMNS)
    _add_missing_columns(conn, "telemetry", TELEMETRY_COLUMNS)
    _add_missing_columns(conn, "vlm_cache", VLM_CACHE_COLUMNS)
    _add_missing_columns(conn, "qa_cache", QA_CACHE_COLUMNS)
    conn.commit()
