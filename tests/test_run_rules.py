import json
import re
import sqlite3

import pytest

from app.config import FPS, RULES
from app.db import connect, init_db
from scripts.build_entities import build_entities
from scripts.gen_telemetry import INSERT_SQL as INSERT_TELEMETRY, build_row
from scripts.ingest_frames import build_frame, upsert_frames
from scripts.run_rules import main


class FakeWriter:
    def __init__(self):
        self.calls = []

    def write(self, payload):
        self.calls.append(payload)
        return f"Recommended action {len(self.calls)}."


class RaisingWriter:
    def write(self, payload):
        raise RuntimeError("boom")


def _frame_id(conn, leg_id, index):
    return conn.execute(
        "SELECT id FROM frames WHERE leg = ? AND video_offset = ?",
        (leg_id, index / FPS),
    ).fetchone()["id"]


def _seed_leg(conn, leg_id, frame_count, detections):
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


def _leg_b(conn):
    detections = [(index, "vehicle", "car", "black", 0.9) for index in range(34)]
    detections += [(index, "vehicle", "car", "white", 0.9) for index in range(34)]
    detections += [(index, "person", "person", "black", 0.8) for index in range(5)]
    detections += [(index, "person", "person", "black", 0.9) for index in (32, 33)]
    _seed_leg(conn, "B", 34, detections)
    build_entities(conn)


def _leg_c(conn):
    detections = [
        (1, "vehicle", "car", "red", 1.0),
        (2, "vehicle", "sedan", "red", 0.99),
        (6, "vehicle", "sedan", "black", 0.95),
        (7, "vehicle", "sedan", "black", 0.96),
        (8, "vehicle", "sedan", "black", 0.95),
        (9, "vehicle", "sedan", "black", 0.9),
        (17, "vehicle", "suv", "white", 0.95),
        (18, "vehicle", "suv", "black", 0.95),
        (19, "vehicle", "car", "black", 0.95),
        (10, "person", "person", "black", 0.9),
        (17, "person", "person", "black", 0.9),
    ]
    detections += [(index, "person", "worker", "orange", 0.9) for index in range(11, 17)]
    _seed_leg(conn, "C", 23, detections)
    build_entities(conn)


def _leg_a(conn):
    _seed_leg(conn, "A", 30, [(0, "vehicle", "car", "black", 0.9)])
    build_entities(conn)


def _data_dir(tmp_path):
    return tmp_path / "data"


def _connect(tmp_path):
    conn = connect(_data_dir(tmp_path) / "droneops.db")
    init_db(conn)
    return conn


def _rows(conn, table):
    return [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]


def _run(tmp_path, writer=None, sleep=lambda _: None):
    return main(["--data-dir", str(_data_dir(tmp_path))], writer=writer, sleep=sleep)


def test_leg_b_alerts(tmp_path):
    conn = _connect(tmp_path)
    _leg_b(conn)
    writer = FakeWriter()
    assert _run(tmp_path, writer=writer) == 0

    alerts = _rows(conn, "alerts")
    assert [(row["rule"], row["ts"]) for row in alerts] == [
        ("after_hours_person", "2026-06-12T06:40:00.000Z"),
        ("brief_person", "2026-06-12T06:40:00.000Z"),
        ("after_hours_vehicle", "2026-06-12T06:40:00.000Z"),
        ("after_hours_vehicle", "2026-06-12T06:40:00.000Z"),
        ("after_hours_person", "2026-06-12T06:40:16.000Z"),
        ("brief_person", "2026-06-12T06:40:16.000Z"),
    ]
    assert {(row["severity"], row["zone"]) for row in alerts} == {
        ("critical", "basement_exit"),
        ("medium", "basement_exit"),
        ("high", "basement_exit"),
    }
    assert all(row["rule"] != "multi_vehicle_burst" for row in alerts)
    conn.close()


def test_leg_c_alerts(tmp_path):
    conn = _connect(tmp_path)
    _leg_c(conn)
    writer = FakeWriter()
    assert _run(tmp_path, writer=writer) == 0

    alerts = _rows(conn, "alerts")
    assert [(row["rule"], row["ts"]) for row in alerts] == [
        ("after_hours_vehicle", "2026-06-12T06:50:00.500Z"),
        ("after_hours_vehicle", "2026-06-12T06:50:03.000Z"),
        ("after_hours_person", "2026-06-12T06:50:05.000Z"),
        ("after_hours_vehicle", "2026-06-12T06:50:08.500Z"),
        ("multi_vehicle_burst", "2026-06-12T06:50:08.500Z"),
    ]
    burst = [row for row in alerts if row["rule"] == "multi_vehicle_burst"]
    assert len(burst) == 1
    assert burst[0]["message"] == "3 vehicles at main gate within 10 s, 06:50."
    assert json.loads(burst[0]["entities"]) == [1, 2, 4]
    assert all(row["rule"] != "brief_person" for row in alerts)

    # One alert per rule per entity: the fragmented worker is one entity.
    persons = [row for row in alerts if row["rule"] == "after_hours_person"]
    assert len(persons) == 1
    assert persons[0]["first_ts"] == "2026-06-12T06:50:05.000Z"
    assert persons[0]["last_ts"] == "2026-06-12T06:50:08.500Z"
    assert persons[0]["frame_count"] == 8
    conn.close()


def test_leg_a_battery_only(tmp_path):
    conn = _connect(tmp_path)
    _leg_a(conn)
    writer = FakeWriter()
    assert _run(tmp_path, writer=writer) == 0

    alerts = _rows(conn, "alerts")
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["rule"] == "battery_low"
    assert alert["severity"] == "high"
    assert alert["zone"] == "perimeter_street"
    assert alert["ts"] == "2026-06-12T07:10:14.000Z"
    assert alert["first_ts"] == "2026-06-12T07:10:14.000Z"
    assert alert["last_ts"] == build_frame("A", 29)["ts"]
    assert alert["duration_sec"] == 0.5
    assert alert["frame_count"] == 2
    assert alert["evidence_thumb"] == build_frame("A", 28)["thumb_path"]
    assert alert["evidence_frame_id"] == _frame_id(conn, "A", 28)
    assert alert["message"] == "Drone battery at 18% on perimeter street, 07:10."
    conn.close()


def test_battery_repetition_deduped(tmp_path):
    conn = _connect(tmp_path)
    _leg_a(conn)
    assert _run(tmp_path, writer=FakeWriter()) == 0
    rows = conn.execute(
        "SELECT COUNT(*) FROM alerts WHERE rule = 'battery_low'"
    ).fetchone()[0]
    assert rows == 1
    conn.close()


def test_events_first_seen_and_left(tmp_path):
    conn = _connect(tmp_path)
    _leg_b(conn)
    assert _run(tmp_path, writer=FakeWriter()) == 0

    entities = _rows(conn, "entities")
    events = _rows(conn, "events")
    assert len(entities) == 4
    assert len(events) == 5  # four first_seen + one left
    assert [event["id"] for event in events] == [1, 2, 3, 4, 5]
    assert [event["kind"] for event in events] == [
        "first_seen",
        "first_seen",
        "first_seen",
        "left",
        "first_seen",
    ]
    assert all(
        re.match(r"^[A-Z][a-z]+ .+, \d{2}:\d{2}\.$", event["text"])
        for event in events
    )
    assert events[0]["text"] == "Black car exiting the basement, 06:40."
    assert events[3]["text"] == "Black person left basement exit, 06:40."
    conn.close()


def test_actions_cached_rerun(tmp_path):
    conn = _connect(tmp_path)
    _leg_b(conn)

    first_writer = FakeWriter()
    assert _run(tmp_path, writer=first_writer) == 0
    # One call per (rule, zone): after-hours person, brief person, vehicle.
    assert len(first_writer.calls) == 3
    assert len({row["action"] for row in _rows(conn, "alerts")}) == 3
    assert all(row["action"] for row in _rows(conn, "alerts"))
    alerts_first = _rows(conn, "alerts")
    events_first = _rows(conn, "events")

    second_writer = FakeWriter()
    assert _run(tmp_path, writer=second_writer) == 0
    assert second_writer.calls == []
    assert _rows(conn, "alerts") == alerts_first
    assert _rows(conn, "events") == events_first
    conn.close()


def test_action_fallback(tmp_path):
    conn = _connect(tmp_path)
    _leg_b(conn)

    assert _run(tmp_path, writer=RaisingWriter()) == 1
    alerts = _rows(conn, "alerts")
    assert alerts
    assert all(row["action"] == RULES[row["rule"]]["default_action"] for row in alerts)
    conn.close()


def test_missing_key(tmp_path, monkeypatch, capsys):
    conn = _connect(tmp_path)
    _leg_b(conn)

    monkeypatch.setattr("scripts.run_rules.load_api_key", lambda *args, **kwargs: None)
    assert _run(tmp_path) == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().err
    assert _rows(conn, "alerts") == []

    assert _run(tmp_path, writer=FakeWriter()) == 0
    assert _rows(conn, "alerts")

    assert _run(tmp_path) == 0
    assert "actions: 0 new / 6 cached" in capsys.readouterr().out
    conn.close()


def test_cctv_hover_does_not_fire_flight_rules(tmp_path):
    conn = _connect(tmp_path)
    _leg_b(conn)
    assert _run(tmp_path, writer=FakeWriter()) == 0

    alerts = _rows(conn, "alerts")
    assert alerts
    assert all(
        row["rule"] not in ("battery_low", "altitude_out_of_band")
        for row in alerts
    )
    low, high, battery = conn.execute(
        "SELECT MIN(altitude), MAX(altitude), MIN(battery) "
        "FROM telemetry WHERE leg = 'B'"
    ).fetchone()
    assert 10.0 <= low and high <= 12.0
    assert battery > 20.0
    conn.close()


def test_no_entities(tmp_path, capsys):
    assert _run(tmp_path) == 1
    assert "scripts.build_entities" in capsys.readouterr().err


def test_no_telemetry(tmp_path, capsys):
    conn = _connect(tmp_path)
    frame = build_frame("B", 0)
    upsert_frames(conn, [frame])
    conn.execute(
        "INSERT INTO entities (id, type, color, features, first_seen, last_seen, "
        "visits, best_frame_id, thumb_path) "
        "VALUES (1, 'person', 'black', ?, ?, ?, 1, 1, ?)",
        (
            '{"zone": "basement_exit", "labels": ["person"], "detections": 1}',
            frame["ts"],
            frame["ts"],
            frame["thumb_path"],
        ),
    )
    conn.commit()

    assert _run(tmp_path) == 1
    assert "scripts.gen_telemetry" in capsys.readouterr().err
    conn.close()


def test_cli_invalid_flag():
    with pytest.raises(SystemExit) as excinfo:
        main(["--bogus"])
    assert excinfo.value.code == 2
