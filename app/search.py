"""Indexed frame search over SQLite: time range, object chips, free text.

Query helpers over an open connection; consumed later by the REST API
(feature 8) and the QA agent (feature 10). Pure Python: no network,
no ffmpeg, no VLM SDK.
"""

from __future__ import annotations

import re

from app.config import COLOR_ALIASES, COLOR_WORDS, OBJECT_CHIPS

_TOKEN_RE = re.compile(r"[a-z0-9]+")

FRAME_COLUMNS = """
SELECT f.id, f.leg, f.ts, f.video_offset, f.image_path, f.thumb_path,
       v.caption, v.raw_caption, v.objects_json, t.zone
FROM frames f
LEFT JOIN telemetry t ON t.leg = f.leg AND t.ts = f.ts
LEFT JOIN vlm_cache v ON v.frame_id = f.id
"""


def sanitize_query(q):
    """Rebuild free text as quoted FTS5 tokens; None when nothing is left to match."""
    tokens = _TOKEN_RE.findall(str(q or "").lower())
    if not tokens:
        return None
    return " ".join(f'"{token}"' for token in tokens)


def parse_chip(chip):
    """Turn 'name[:color]' into (kind, labels, colors); None when unknown."""
    name, _, color = str(chip or "").partition(":")
    spec = OBJECT_CHIPS.get(name.strip().lower())
    if spec is None:
        return None
    colors = None
    color = color.strip().lower()
    if color:
        if color not in COLOR_WORDS:
            return None
        colors = COLOR_ALIASES.get(color, (color,))
    return spec["kind"], spec["labels"], colors


def _rows_for_ids(conn, ids):
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    return conn.execute(
        f"{FRAME_COLUMNS} WHERE f.id IN ({placeholders}) ORDER BY f.leg, f.ts",
        ids,
    ).fetchall()


def search_by_time(conn, leg=None, ts_from=None, ts_to=None):
    """Frames filtered by leg and/or ISO-8601 ts range, via idx_frames_leg_ts."""
    where, params = [], []
    if leg:
        where.append("f.leg = ?")
        params.append(leg)
    if ts_from:
        where.append("f.ts >= ?")
        params.append(ts_from)
    if ts_to:
        where.append("f.ts <= ?")
        params.append(ts_to)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    return conn.execute(
        f"{FRAME_COLUMNS}{clause} ORDER BY f.leg, f.ts", params
    ).fetchall()


def search_by_object(conn, chip):
    """Frames containing a detection matching the chip ('person', 'car:black')."""
    parsed = parse_chip(chip)
    if parsed is None:
        return []
    kind, labels, colors = parsed
    where = ["d.kind = ?"]
    params = [kind]
    if labels:
        where.append(f"d.label IN ({','.join('?' for _ in labels)})")
        params.extend(labels)
    if colors:
        where.append(f"d.color IN ({','.join('?' for _ in colors)})")
        params.extend(colors)
    ids = [
        row["frame_id"]
        for row in conn.execute(
            f"SELECT DISTINCT d.frame_id FROM detections d WHERE {' AND '.join(where)}",
            params,
        )
    ]
    return _rows_for_ids(conn, ids)


def search_free_text(conn, q):
    """Frames whose caption matches all sanitized query tokens (FTS5 implicit AND)."""
    match = sanitize_query(q)
    if match is None:
        return []
    ids = [
        row["ref_id"]
        for row in conn.execute(
            "SELECT ref_id FROM search_fts WHERE search_fts MATCH ? AND kind = 'frame'",
            (match,),
        )
    ]
    return _rows_for_ids(conn, ids)


def frame_at(conn, leg, seconds):
    """The latest frame on ``leg`` at or before ``seconds``; None when absent."""
    return conn.execute(
        f"{FRAME_COLUMNS} WHERE f.leg = ? AND f.video_offset <= ? "
        "ORDER BY f.video_offset DESC LIMIT 1",
        (leg, seconds),
    ).fetchone()


def search_frames(conn, leg=None, ts_from=None, ts_to=None, chip=None, q=None):
    """Compose the time, object and free-text paths with AND semantics."""
    rows = search_by_time(conn, leg=leg, ts_from=ts_from, ts_to=ts_to)
    for filtered in (
        search_by_object(conn, chip) if chip is not None else None,
        search_free_text(conn, q) if q is not None else None,
    ):
        if filtered is None:
            continue
        keep = {row["id"] for row in filtered}
        rows = [row for row in rows if row["id"] in keep]
    return rows
