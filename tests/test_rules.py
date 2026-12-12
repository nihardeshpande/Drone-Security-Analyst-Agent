import sqlite3

import pytest

from app.config import RULES
from app.db import connect, init_db
from app.rules import (
    Trigger,
    dedup_key,
    dedupe,
    evaluate_entities,
    evaluate_telemetry,
    event_text,
    is_open,
)


def _entity(
    entity_id=1,
    type_="person",
    color="black",
    zone="basement_exit",
    first_seen="2026-06-12T06:40:00.000Z",
    last_seen="2026-06-12T06:40:02.000Z",
    labels=("person",),
    visits=1,
    frame_id=101,
    thumb_path="thumbnails/B/B_0001.jpg",
):
    return {
        "id": entity_id,
        "type": type_,
        "color": color,
        "zone": zone,
        "first_seen": first_seen,
        "last_seen": last_seen,
        "labels": list(labels),
        "visits": visits,
        "best_frame_id": frame_id,
        "thumb_path": thumb_path,
    }


def _trigger(rule, ts, entity_id=None, zone="basement_exit"):
    return Trigger(
        rule=rule,
        severity=RULES[rule]["severity"],
        zone=zone,
        ts=ts,
        entity_id=entity_id,
        frame_id=1,
        evidence_thumb="thumbnails/x.jpg",
        message="message",
    )


def test_is_open():
    assert not is_open("basement_exit", "2026-06-12T06:40:00.000Z")
    assert is_open("basement_exit", "2026-06-12T08:00:00.000Z")
    assert is_open("basement_exit", "2026-06-12T17:59:00.000Z")
    assert not is_open("basement_exit", "2026-06-12T18:00:00.000Z")
    assert not is_open("basement_exit", "2026-06-12T00:00:00.000Z")
    assert is_open("perimeter_street", "2026-06-12T03:00:00.000Z")
    assert is_open("unknown", "2026-06-12T03:00:00.000Z")


def test_after_hours_triggers():
    person = _entity(last_seen="2026-06-12T06:40:05.000Z")
    after = [t for t in evaluate_entities([person]) if t.rule == "after_hours_person"]
    assert len(after) == 1
    assert after[0].severity == "critical"
    assert after[0].message == "After-hours person at basement exit, 06:40."
    assert after[0].entity_id == 1
    assert after[0].frame_id == 101
    assert after[0].evidence_thumb == "thumbnails/B/B_0001.jpg"

    open_person = _entity(
        zone="perimeter_street", last_seen="2026-06-12T06:40:05.000Z"
    )
    assert not [
        t
        for t in evaluate_entities([open_person])
        if t.rule == "after_hours_person"
    ]

    vehicle = _entity(
        type_="vehicle",
        zone="main_gate",
        first_seen="2026-06-12T06:50:00.000Z",
        last_seen="2026-06-12T06:50:01.000Z",
        labels=("car",),
    )
    after = [t for t in evaluate_entities([vehicle]) if t.rule == "after_hours_vehicle"]
    assert len(after) == 1
    assert after[0].severity == "high"
    assert after[0].message == "After-hours vehicle at main gate, 06:50."


def test_brief_person():
    def brief(last_seen, labels=("person",)):
        entity = _entity(last_seen=last_seen, labels=labels)
        return [
            t for t in evaluate_entities([entity]) if t.rule == "brief_person"
        ]

    assert len(brief("2026-06-12T06:40:00.500Z")) == 1
    assert brief("2026-06-12T06:40:00.500Z")[0].severity == "medium"
    assert brief("2026-06-12T06:40:00.500Z")[0].message == (
        "Brief unexplained person at basement exit, 06:40."
    )
    assert len(brief("2026-06-12T06:40:02.950Z")) == 1
    assert brief("2026-06-12T06:40:03.000Z") == []
    assert brief("2026-06-12T06:40:00.500Z", labels=("worker",)) == []


def test_burst():
    def vehicles(*seconds):
        return [
            _entity(
                entity_id=index + 1,
                type_="vehicle",
                zone="main_gate",
                first_seen=f"2026-06-12T06:50:{second:06.3f}Z",
                last_seen=f"2026-06-12T06:50:{second:06.3f}Z",
                labels=("car",),
            )
            for index, second in enumerate(seconds)
        ]

    triggers = [
        t for t in evaluate_entities(vehicles(0.5, 3.0, 8.5)) if t.rule == "multi_vehicle_burst"
    ]
    assert len(triggers) == 1
    assert triggers[0].ts == "2026-06-12T06:50:08.500Z"
    assert triggers[0].message == "3 vehicles at main gate within 10 s, 06:50."

    assert not [
        t
        for t in evaluate_entities(vehicles(0.5, 3.0))
        if t.rule == "multi_vehicle_burst"
    ]

    street = [
        _entity(
            entity_id=index + 1,
            type_="vehicle",
            zone="perimeter_street",
            first_seen=f"2026-06-12T07:10:{second:06.3f}Z",
            last_seen=f"2026-06-12T07:10:{second:06.3f}Z",
            labels=("car",),
        )
        for index, second in enumerate((0.5, 3.0, 8.5))
    ]
    assert not [
        t for t in evaluate_entities(street) if t.rule == "multi_vehicle_burst"
    ]

    original = RULES["multi_vehicle_burst"]["controlled_zones_only"]
    RULES["multi_vehicle_burst"]["controlled_zones_only"] = False
    try:
        assert len(
            [
                t
                for t in evaluate_entities(street)
                if t.rule == "multi_vehicle_burst"
            ]
        ) == 1
    finally:
        RULES["multi_vehicle_burst"]["controlled_zones_only"] = original


def _telemetry(battery=None, altitude=None, ts="2026-06-12T07:10:14.000Z"):
    return {
        "leg": "A",
        "ts": ts,
        "zone": "perimeter_street",
        "battery": battery,
        "altitude": altitude,
        "frame_id": 29,
        "frame_thumb": "thumbnails/A/A_0028.jpg",
    }


def test_battery():
    assert not [
        t for t in evaluate_telemetry([_telemetry(battery=23.0)]) if t.rule == "battery_low"
    ]
    triggers = [
        t for t in evaluate_telemetry([_telemetry(battery=18.0)]) if t.rule == "battery_low"
    ]
    assert len(triggers) == 1
    assert triggers[0].ts == "2026-06-12T07:10:14.000Z"
    assert triggers[0].message == "Drone battery at 18% on perimeter street, 07:10."
    assert triggers[0].frame_id == 29
    assert not [
        t for t in evaluate_telemetry([_telemetry(battery=None)]) if t.rule == "battery_low"
    ]


def test_altitude():
    def band(altitude):
        return [
            t
            for t in evaluate_telemetry([_telemetry(altitude=altitude)])
            if t.rule == "altitude_out_of_band"
        ]

    assert len(band(25.0)) == 1
    assert len(band(130.0)) == 1
    assert band(30.0) == []
    assert band(60.0) == []
    assert band(120.0) == []
    assert band(None) == []


def test_loitering():
    def dwell(last_seen):
        entity = _entity(last_seen=last_seen)
        return [t for t in evaluate_entities([entity]) if t.rule == "loitering"]

    triggers = dwell("2026-06-12T06:40:10.000Z")
    assert len(triggers) == 1
    assert triggers[0].ts == "2026-06-12T06:40:10.000Z"
    assert triggers[0].severity == "medium"
    assert triggers[0].message == "Person loitering at basement exit for 10 s, 06:40."
    assert dwell("2026-06-12T06:40:09.500Z") == []


def test_dedupe_cooldown():
    first = _trigger("after_hours_person", "2026-06-12T06:40:00.000Z", entity_id=13)
    near = _trigger("after_hours_person", "2026-06-12T06:44:59.000Z", entity_id=13)
    boundary = _trigger("after_hours_person", "2026-06-12T06:45:00.000Z", entity_id=13)
    other = _trigger("after_hours_person", "2026-06-12T06:40:00.000Z", entity_id=14)

    assert dedupe([first, near]) == [first]
    assert dedupe([first, boundary]) == [first, boundary]
    assert dedupe([first, other]) == [first, other]

    assert dedup_key(first) == "after_hours_person:e13:2026-06-12T06:40:00.000Z"
    battery = _trigger("battery_low", "2026-06-12T07:10:14.000Z")
    assert dedup_key(battery) == "battery_low:basement_exit:2026-06-12T07:10:14.000Z"


def test_event_text():
    entity = _entity(type_="vehicle", labels=("car", "sedan", "suv"))
    assert event_text(entity) == "Black car exiting the basement, 06:40."

    unknown = _entity(type_="vehicle", color=None, labels=("car",))
    assert event_text(unknown) == "Unidentified car exiting the basement, 06:40."


def test_schema_alerts_events(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"alerts", "events"} <= tables

    conn.execute(
        "INSERT INTO alerts (rule, severity, zone, ts, entity_id, frame_id, "
        "evidence_thumb, message, action, dedup_key) "
        "VALUES ('after_hours_person', 'critical', 'basement_exit', 't', NULL, NULL, "
        "'x.jpg', 'm', NULL, 'k')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO alerts (rule, severity, zone, ts, entity_id, frame_id, "
            "evidence_thumb, message, action, dedup_key) "
            "VALUES ('after_hours_person', 'urgent', 'basement_exit', 't', NULL, NULL, "
            "'x.jpg', 'm', NULL, 'k2')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO alerts (rule, severity, zone, ts, entity_id, frame_id, "
            "evidence_thumb, message, action, dedup_key) "
            "VALUES ('after_hours_person', 'critical', 'basement_exit', 't', NULL, NULL, "
            "'x.jpg', 'm', NULL, 'k')"
        )
    conn.close()
