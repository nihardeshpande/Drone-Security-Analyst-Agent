import json
import sqlite3

import pytest

from app.config import FPS
from app.db import connect, init_db
from scripts.build_entities import (
    EntityBuildError,
    best_detection,
    bucket_color,
    build_entities,
    main,
    segment,
    ts_seconds,
)
from scripts.gen_telemetry import INSERT_SQL as INSERT_TELEMETRY, build_row
from scripts.ingest_frames import build_frame, upsert_frames


def _seed_leg(conn, leg_id, frame_count, detections):
    """Seed one leg's frames, telemetry and detections.

    detections: (index, kind, label, color, conf) — index maps to video_offset = index / FPS.
    """
    frames = [build_frame(leg_id, index) for index in range(frame_count)]
    upsert_frames(conn, frames)
    conn.executemany(
        INSERT_TELEMETRY,
        [build_row(leg_id, frame["ts"], frame["video_offset"]) for frame in frames],
    )
    conn.commit()
    for index, kind, label, color, conf in detections:
        conn.execute(
            "INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption) "
            "VALUES (?, ?, ?, ?, NULL, ?, 'caption')",
            (_frame_id(conn, leg_id, index), kind, label, color, conf),
        )
    conn.commit()


def _frame_id(conn, leg_id, index):
    return conn.execute(
        "SELECT id FROM frames WHERE leg = ? AND video_offset = ?",
        (leg_id, index / FPS),
    ).fetchone()["id"]


def _entities(conn, type_=None):
    if type_ is None:
        return conn.execute("SELECT * FROM entities ORDER BY id").fetchall()
    return conn.execute(
        "SELECT * FROM entities WHERE type = ? ORDER BY id", (type_,)
    ).fetchall()


def _sightings(conn, entity_id):
    return conn.execute(
        "SELECT * FROM entity_sightings WHERE entity_id = ? ORDER BY ts", (entity_id,)
    ).fetchall()


def _row_sets(conn):
    return (
        [dict(row) for row in conn.execute("SELECT * FROM entities ORDER BY id")],
        [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM entity_sightings ORDER BY entity_id, ts"
            )
        ],
    )


def _ts(leg_id, index):
    return build_frame(leg_id, index)["ts"]


def test_bucket_color():
    assert bucket_color(None) == "unknown"
    assert bucket_color("gray") == "grey"
    assert bucket_color("grey") == "grey"
    assert bucket_color("dark") == "dark"
    assert bucket_color("black") == "black"


def test_segmentation():
    def detections(*seconds):
        return [{"seconds": value, "frame_id": i, "detection_id": i + 1} for i, value in enumerate(seconds)]

    continuous = detections(0.0, 0.5, 1.0, 1.5)
    assert len(segment(continuous, 4.0, 2.0)) == 1
    assert segment(continuous, 4.0, 2.0)[0]["visits"] == 1

    same_entity_two_visits = detections(0.0, 0.5, 4.0)
    entities = segment(same_entity_two_visits, 4.0, 2.0)
    assert len(entities) == 1
    assert entities[0]["visits"] == 2

    exactly_at_threshold = segment(detections(0.0, 2.0), 4.0, 2.0)
    assert len(exactly_at_threshold) == 1
    assert exactly_at_threshold[0]["visits"] == 1

    split = segment(detections(0.0, 0.5, 5.0), 4.0, 2.0)
    assert len(split) == 2
    assert [len(entity["detections"]) for entity in split] == [2, 1]
    assert [entity["visits"] for entity in split] == [1, 1]


def test_best_frame():
    detections = [
        {"conf": 0.9, "seconds": 0.0, "detection_id": 1},
        {"conf": 1.0, "seconds": 2.0, "detection_id": 2},
        {"conf": 1.0, "seconds": 1.0, "detection_id": 3},
    ]
    assert best_detection(detections)["detection_id"] == 3

    full_ties = [
        {"conf": 1.0, "seconds": 1.0, "detection_id": 7},
        {"conf": 1.0, "seconds": 1.0, "detection_id": 4},
    ]
    assert best_detection(full_ties)["detection_id"] == 4


def test_schema_entities(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"entities", "entity_sightings"} <= tables

    conn.execute(
        "INSERT INTO frames (leg, ts, video_offset, image_path, thumb_path) "
        "VALUES ('B', '2026-06-12T06:40:00.000Z', 0.0, 'f.jpg', 't.jpg')"
    )
    conn.execute(
        "INSERT INTO entities (id, type, color, features, first_seen, last_seen, "
        "visits, best_frame_id, thumb_path) "
        "VALUES (1, 'vehicle', 'black', '{}', 'a', 'b', 1, 1, 't.jpg')"
    )
    conn.execute(
        "INSERT INTO entity_sightings (entity_id, frame_id, ts, zone) "
        "VALUES (1, 1, '2026-06-12T06:40:00.000Z', 'basement_exit')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO entity_sightings (entity_id, frame_id, ts, zone) "
            "VALUES (1, 1, '2026-06-12T06:40:00.000Z', 'basement_exit')"
        )
    conn.close()


def test_leg_b_scenario(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    detections = [
        (index, "vehicle", "car", "black", 0.9) for index in range(34)
    ]
    detections += [(index, "person", "person", "black", 0.8) for index in range(5)]
    detections += [(index, "person", "person", "black", 0.9) for index in (32, 33)]
    _seed_leg(conn, "B", 34, detections)

    assert build_entities(conn) == (3, {"A": 0, "B": 3, "C": 0})

    vehicles = _entities(conn, "vehicle")
    assert len(vehicles) == 1
    car = vehicles[0]
    assert car["color"] == "black"
    assert car["first_seen"] == _ts("B", 0)
    assert car["last_seen"] == _ts("B", 33)
    assert car["visits"] == 1
    assert len(_sightings(conn, car["id"])) == 34

    persons = _entities(conn, "person")
    assert len(persons) == 2
    sustained, brief = persons
    assert sustained["first_seen"] == _ts("B", 0)
    assert sustained["last_seen"] == _ts("B", 4)
    assert sustained["visits"] == 1
    assert len(_sightings(conn, sustained["id"])) == 5
    assert brief["first_seen"] == _ts("B", 32)
    assert brief["last_seen"] == _ts("B", 33)
    assert brief["visits"] == 1
    assert len(_sightings(conn, brief["id"])) == 2
    conn.close()


def test_leg_c_scenario(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    detections = [
        (1, "vehicle", "car", "red", 1.0),
        (2, "vehicle", "sedan", "red", 0.99),
        (6, "vehicle", "sedan", "black", 0.95),
        (7, "vehicle", "sedan", "black", 0.96),
        (8, "vehicle", "sedan", "black", 0.95),
        (9, "vehicle", "sedan", "black", 0.9),
        (18, "vehicle", "suv", "black", 0.95),
        (19, "vehicle", "car", "black", 0.95),
    ]
    _seed_leg(conn, "C", 22, detections)

    assert build_entities(conn) == (3, {"A": 0, "B": 0, "C": 3})

    vehicles = _entities(conn, "vehicle")
    red = [entity for entity in vehicles if entity["color"] == "red"]
    black = [entity for entity in vehicles if entity["color"] == "black"]
    assert len(red) == 1
    assert len(black) == 2
    assert black[0]["id"] != black[1]["id"]
    assert red[0]["first_seen"] == _ts("C", 1)
    assert red[0]["last_seen"] == _ts("C", 2)
    assert black[0]["first_seen"] == _ts("C", 6)
    assert black[0]["last_seen"] == _ts("C", 9)
    assert black[1]["first_seen"] == _ts("C", 18)
    assert black[1]["last_seen"] == _ts("C", 19)
    conn.close()


def test_fragment_merge_contiguous(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    detections = [
        (0, "person", "person", "black", 0.9),
        (1, "person", "person", "black", 0.9),
    ]
    detections += [
        (index, "person", "worker", "orange", 0.9) for index in range(2, 6)
    ]
    _seed_leg(conn, "C", 6, detections)

    assert build_entities(conn) == (1, {"A": 0, "B": 0, "C": 1})
    entity = _entities(conn)[0]
    assert entity["color"] == "orange"  # majority of the merged detections
    assert entity["first_seen"] == _ts("C", 0)
    assert entity["last_seen"] == _ts("C", 5)
    assert entity["visits"] == 1
    features = json.loads(entity["features"])
    assert features["labels"] == ["person", "worker"]
    assert features["detections"] == 6
    conn.close()


def test_fragment_no_merge_overlap(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    detections = [
        (0, "person", "person", "black", 0.9),
        (1, "person", "person", "black", 0.9),
        (2, "person", "person", "black", 0.9),
        (2, "person", "worker", "orange", 0.9),
        (3, "person", "worker", "orange", 0.9),
        (4, "person", "worker", "orange", 0.9),
    ]
    _seed_leg(conn, "C", 5, detections)

    assert build_entities(conn)[0] == 2
    conn.close()


def test_fragment_no_merge_gap(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    detections = [
        (0, "person", "person", "black", 0.9),
        (1, "person", "person", "black", 0.9),
        (5, "person", "worker", "orange", 0.9),
        (6, "person", "worker", "orange", 0.9),
    ]
    _seed_leg(conn, "C", 7, detections)

    assert build_entities(conn)[0] == 2
    conn.close()


def test_fragment_no_merge_other_zone(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    _seed_leg(
        conn,
        "B",
        2,
        [
            (0, "person", "person", "black", 0.9),
            (1, "person", "person", "black", 0.9),
        ],
    )
    _seed_leg(
        conn,
        "C",
        2,
        [
            (0, "person", "worker", "orange", 0.9),
            (1, "person", "worker", "orange", 0.9),
        ],
    )

    assert build_entities(conn)[0] == 2
    conn.close()


def test_fragment_merge_idempotent(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    detections = [
        (0, "person", "person", "black", 0.9),
        (1, "person", "person", "black", 0.9),
    ]
    detections += [
        (index, "person", "worker", "orange", 0.9) for index in range(2, 6)
    ]
    _seed_leg(conn, "C", 6, detections)

    build_entities(conn)
    first = _row_sets(conn)
    build_entities(conn)
    assert _row_sets(conn) == first
    conn.close()


def test_duplicate_same_frame(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    _seed_leg(
        conn,
        "C",
        3,
        [
            (1, "vehicle", "car", "black", 0.9),
            (1, "vehicle", "sedan", "black", 0.95),
        ],
    )
    build_entities(conn)
    entities = _entities(conn)
    assert len(entities) == 1
    assert len(_sightings(conn, entities[0]["id"])) == 1
    conn.close()


def test_best_frame_thumb(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    _seed_leg(
        conn,
        "B",
        12,
        [
            (0, "vehicle", "car", "black", 0.9),
            (5, "vehicle", "car", "black", 0.8),
            (11, "vehicle", "car", "black", 0.99),
        ],
    )
    build_entities(conn)
    entity = _entities(conn)[0]
    expected = build_frame("B", 11)
    assert entity["best_frame_id"] == _frame_id(conn, "B", 11)
    assert entity["thumb_path"] == expected["thumb_path"]
    conn.close()


def test_cross_leg_no_merge(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    _seed_leg(conn, "B", 1, [(0, "vehicle", "car", "black", 0.9)])
    _seed_leg(conn, "C", 1, [(0, "vehicle", "car", "black", 0.9)])
    build_entities(conn)
    assert len(_entities(conn)) == 2
    conn.close()


def test_no_telemetry_zone(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    upsert_frames(conn, [build_frame("C", 0)])
    conn.execute(
        "INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption) "
        "VALUES (?, 'vehicle', 'car', 'black', NULL, 0.9, 'caption')",
        (_frame_id(conn, "C", 0),),
    )
    conn.commit()
    build_entities(conn)
    entity = _entities(conn)[0]
    assert entity["features"] == '{"zone": "unknown", "labels": ["car"], "detections": 1}'
    sighting = _sightings(conn, entity["id"])[0]
    assert sighting["zone"] is None
    conn.close()


def test_rebuild_idempotent(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    _seed_leg(
        conn,
        "B",
        34,
        [(index, "vehicle", "car", "black", 0.9) for index in range(34)]
        + [(index, "person", "person", "black", 0.8) for index in range(5)],
    )
    build_entities(conn)
    first = _row_sets(conn)
    build_entities(conn)
    assert _row_sets(conn) == first
    conn.close()


def test_empty_db(tmp_path, capsys):
    result = main(["--data-dir", str(tmp_path / "data")])
    assert result == 1
    assert "scripts.run_vlm" in capsys.readouterr().err

    conn = connect(tmp_path / "data" / "droneops.db")
    with pytest.raises(EntityBuildError):
        build_entities(conn)
    assert _entities(conn) == []
    conn.close()


def test_ts_seconds():
    assert ts_seconds("2026-06-12T06:40:00.000Z") == ts_seconds("2026-06-12T06:40:00Z")
    assert round(ts_seconds("2026-06-12T06:40:01.500Z") - ts_seconds("2026-06-12T06:40:00.000Z"), 3) == 1.5
