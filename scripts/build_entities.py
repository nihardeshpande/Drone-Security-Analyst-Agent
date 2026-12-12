"""Merge detections into entities with visit counts and best-frame thumbnails.

Usage: python -m scripts.build_entities [--data-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from app.config import DATA_DIR, ENTITY_MERGE, LEGS
from app.db import connect, init_db

DETECTION_QUERY = """
SELECT d.id AS detection_id, d.frame_id, d.kind, d.label, d.color, d.conf,
       f.leg, f.ts, f.thumb_path, t.zone
FROM detections d
JOIN frames f ON f.id = d.frame_id
LEFT JOIN telemetry t ON t.leg = f.leg AND t.ts = f.ts
ORDER BY d.id
"""

INSERT_ENTITY_SQL = """
INSERT INTO entities
    (id, type, color, features, first_seen, last_seen, visits, best_frame_id, thumb_path)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

INSERT_SIGHTING_SQL = """
INSERT INTO entity_sightings (entity_id, frame_id, ts, zone) VALUES (?, ?, ?, ?)
"""

LEG_ORDER = list(LEGS)


class EntityBuildError(Exception):
    pass


def bucket_color(color):
    """Normalize a detection color for the merge key."""
    if color is None:
        return "unknown"
    return "grey" if color == "gray" else color


def ts_seconds(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def segment(detections, merge_gap_sec, visit_gap_sec):
    """Split time-ordered detections into entities, counting visits per entity.

    Each detection needs a numeric ``seconds`` key. Returns a list, in
    first-seen order, of ``{"detections": [...], "visits": int}``.
    """
    entities = []
    current = None
    last_seconds = None
    for detection in detections:
        gap = None if last_seconds is None else detection["seconds"] - last_seconds
        if current is None or gap > merge_gap_sec:
            current = {"detections": [], "visits": 1}
            entities.append(current)
        elif gap > visit_gap_sec:
            current["visits"] += 1
        current["detections"].append(detection)
        last_seconds = detection["seconds"]
    return entities


def best_detection(detections):
    """Highest-confidence detection, tie-broken by earliest ts then lowest id."""
    return min(
        detections,
        key=lambda detection: (-detection["conf"], detection["seconds"], detection["detection_id"]),
    )


def group_key(detection, cross_clip):
    color = bucket_color(detection["color"])
    if cross_clip:
        return (detection["kind"], color)
    return (detection["zone"] or "unknown", detection["kind"], color)


def build_entities(conn):
    """Full, idempotent rebuild of entities + entity_sightings.

    Returns ``(entity_count, {leg: entity_count})``.
    """
    rows = conn.execute(DETECTION_QUERY).fetchall()
    if not rows:
        raise EntityBuildError("no detections rows — run scripts.run_vlm first")

    settings = ENTITY_MERGE
    groups = defaultdict(list)
    for row in rows:
        detection = dict(row)
        detection["seconds"] = ts_seconds(detection["ts"])
        groups[group_key(detection, settings["cross_clip"])].append(detection)

    for detections in groups.values():
        detections.sort(
            key=lambda d: (d["seconds"], d["frame_id"], d["detection_id"])
        )

    def group_order(detections):
        first = detections[0]
        return (
            LEG_ORDER.index(first["leg"]),
            first["seconds"],
            first["frame_id"],
            first["detection_id"],
        )

    entity_rows = []
    sighting_rows = []
    per_leg = {leg: 0 for leg in LEG_ORDER}
    entity_id = 0

    for detections in sorted(groups.values(), key=group_order):
        entities = segment(
            detections, settings["merge_gap_sec"], settings["visit_gap_sec"]
        )
        for entity in entities:
            entity_id += 1
            members = entity["detections"]
            best = best_detection(members)

            frames = {}
            for detection in members:
                frames.setdefault(detection["frame_id"], detection)
            sightings = sorted(
                frames.values(), key=lambda d: (d["seconds"], d["frame_id"])
            )

            zone = members[0]["zone"]
            entity_rows.append(
                (
                    entity_id,
                    members[0]["kind"],
                    bucket_color(members[0]["color"]),
                    json.dumps(
                        {
                            "zone": zone if zone is not None else "unknown",
                            "labels": sorted({d["label"] for d in members}),
                            "detections": len(members),
                        }
                    ),
                    sightings[0]["ts"],
                    sightings[-1]["ts"],
                    entity["visits"],
                    best["frame_id"],
                    best["thumb_path"],
                )
            )
            sighting_rows.extend(
                (entity_id, sighting["frame_id"], sighting["ts"], sighting["zone"])
                for sighting in sightings
            )
            per_leg[members[0]["leg"]] += 1

    with conn:
        conn.execute("DELETE FROM entity_sightings")
        conn.execute("DELETE FROM entities")
        conn.executemany(INSERT_ENTITY_SQL, entity_rows)
        conn.executemany(INSERT_SIGHTING_SQL, sighting_rows)

    written = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
    written_sightings = conn.execute(
        "SELECT COUNT(*) FROM entity_sightings"
    ).fetchone()[0]
    if written != len(entity_rows) or written_sightings != len(sighting_rows):
        raise EntityBuildError(
            f"row count mismatch: expected {len(entity_rows)} entities / "
            f"{len(sighting_rows)} sightings, wrote {written} / {written_sightings}"
        )
    return written, per_leg


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Merge detections into entities with visit counts and thumbnails."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        total, per_leg = build_entities(conn)
    except EntityBuildError as exc:
        print(f"entities: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1
    counts = ", ".join(f"{leg} {per_leg[leg]}" for leg in LEG_ORDER)
    print(f"entities: {total} rows ({counts})")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
