"""Scripted text scenarios driven through TextDetector and the rule engine.

Feature 7: pure Python — no DB, no network, no VLM or API key. Each scenario
parses a scripted sentence with TextDetector, builds the same entity/telemetry
dicts the offline pipeline uses, and runs the identical pure rule functions.
Triggers are tagged ``simulated=True`` so the real-footage default view can
exclude them.
"""

from __future__ import annotations

from dataclasses import replace

from app.perception import TextDetector
from app.rules import dedupe, evaluate_entities, evaluate_telemetry

DETECTOR = TextDetector()

# Midnight: gated zones (main_gate, basement_exit) are closed 18:00-08:00.
MIDNIGHT = "2026-06-13T00:00:00.000Z"


def entity_from_text(
    text,
    *,
    zone,
    first_seen,
    last_seen,
    entity_id=1,
    frame_id=100,
    thumb_path="thumbnails/simulated/S_0001.jpg",
):
    """Parse one scripted sentence into an entity dict the rule engine accepts."""
    detections = DETECTOR.detect(text).detections
    assert detections, f"TextDetector parsed no detection from {text!r}"
    detection = detections[0]
    return {
        "id": entity_id,
        "type": detection.kind,
        "color": detection.color,
        "zone": zone,
        "first_seen": first_seen,
        "last_seen": last_seen,
        "labels": [detection.label],
        "visits": 1,
        "best_frame_id": frame_id,
        "thumb_path": thumb_path,
    }


def telemetry_from_values(
    *,
    battery=None,
    altitude=None,
    zone="perimeter_street",
    ts=MIDNIGHT,
    frame_id=900,
    frame_thumb="thumbnails/simulated/S_0900.jpg",
):
    return {
        "leg": "S",
        "ts": ts,
        "zone": zone,
        "battery": battery,
        "altitude": altitude,
        "frame_id": frame_id,
        "frame_thumb": frame_thumb,
    }


def simulated(triggers):
    """Tag triggers as scripted so the real-footage view can exclude them."""
    return [replace(trigger, simulated=True) for trigger in triggers]


def rule(triggers, name):
    return [trigger for trigger in triggers if trigger.rule == name]


def real_footage_view(triggers):
    """The dashboard default view: simulated rows are hidden."""
    return [trigger for trigger in triggers if not trigger.simulated]


def test_midnight_person():
    entity = entity_from_text(
        "Person walking near the gate at midnight",
        zone="main_gate",
        first_seen=MIDNIGHT,
        last_seen="2026-06-13T00:00:01.000Z",
    )
    triggers = simulated(evaluate_entities([entity]))
    after = rule(triggers, "after_hours_person")
    assert len(after) == 1
    assert after[0].severity == "critical"
    assert after[0].zone == "main_gate"
    assert after[0].message == "After-hours person at main gate, 00:00."
    assert after[0].simulated is True


def test_brief_person_no_worker():
    entity = entity_from_text(
        "Person quickly crossing the driveway",
        zone="basement_exit",
        first_seen=MIDNIGHT,
        last_seen="2026-06-13T00:00:00.500Z",
    )
    triggers = simulated(evaluate_entities([entity]))
    brief = rule(triggers, "brief_person")
    assert len(brief) == 1
    assert brief[0].severity == "medium"
    assert brief[0].message == "Brief unexplained person at basement exit, 00:00."


def test_brief_person_with_worker():
    entity = entity_from_text(
        "Worker walking through the basement exit",
        zone="basement_exit",
        first_seen=MIDNIGHT,
        last_seen="2026-06-13T00:00:00.500Z",
    )
    triggers = simulated(evaluate_entities([entity]))
    assert rule(triggers, "brief_person") == []


def test_after_hours_vehicle():
    entity = entity_from_text(
        "Blue Ford F150 spotted at garage, 12:00.",
        zone="main_gate",
        first_seen=MIDNIGHT,
        last_seen="2026-06-13T00:00:02.000Z",
    )
    triggers = simulated(evaluate_entities([entity]))
    vehicles = rule(triggers, "after_hours_vehicle")
    assert len(vehicles) == 1
    assert vehicles[0].severity == "high"
    assert vehicles[0].message == "After-hours vehicle at main gate, 00:00."


def test_burst_three_vehicles():
    def car(index, second):
        return entity_from_text(
            "Black car at the gate",
            zone="main_gate",
            first_seen=f"2026-06-13T00:00:{second:06.3f}Z",
            last_seen=f"2026-06-13T00:00:{second:06.3f}Z",
            entity_id=index,
        )

    triggers = simulated(evaluate_entities([car(1, 0.5), car(2, 3.0), car(3, 8.5)]))
    bursts = rule(triggers, "multi_vehicle_burst")
    assert len(bursts) == 1
    assert bursts[0].severity == "high"
    assert bursts[0].ts == "2026-06-13T00:00:08.500Z"
    assert bursts[0].message == "3 vehicles at main gate within 10 s, 00:00."


def test_battery_low():
    triggers = simulated(
        evaluate_telemetry([telemetry_from_values(battery=18.0, altitude=60.0)])
    )
    low = rule(triggers, "battery_low")
    assert len(low) == 1
    assert low[0].severity == "high"
    assert low[0].message == "Drone battery at 18% on perimeter street, 00:00."
    assert low[0].simulated is True


def test_altitude_out_of_band():
    triggers = simulated(
        evaluate_telemetry(
            [
                telemetry_from_values(battery=90.0, altitude=130.0),
                telemetry_from_values(battery=90.0, altitude=25.0),
            ]
        )
    )
    out = rule(triggers, "altitude_out_of_band")
    assert len(out) == 2
    assert {trigger.severity for trigger in out} == {"high"}
    assert out[0].message == (
        "Drone altitude 130 m outside 30-120 m at perimeter street, 00:00."
    )


def test_loitering_10s():
    worker = entity_from_text(
        "Worker standing on the perimeter street",
        zone="perimeter_street",
        first_seen="2026-06-13T12:00:00.000Z",
        last_seen="2026-06-13T12:00:12.000Z",
    )
    triggers = simulated(evaluate_entities([worker]))
    loiter = rule(triggers, "loitering")
    assert len(loiter) == 1
    assert loiter[0].severity == "medium"
    assert loiter[0].ts == "2026-06-13T12:00:12.000Z"
    assert loiter[0].message == "Person loitering at perimeter street for 12 s, 12:00."


def test_dedupe_same_rule_subject():
    def car(ts):
        return entity_from_text(
            "Black car at the gate",
            zone="main_gate",
            first_seen=ts,
            last_seen=ts,
            entity_id=7,
        )

    near = simulated(
        dedupe(
            evaluate_entities(
                [car(MIDNIGHT), car("2026-06-13T00:04:59.000Z")]
            )
        )
    )
    assert len(rule(near, "after_hours_vehicle")) == 1

    boundary = simulated(
        dedupe(
            evaluate_entities(
                [car(MIDNIGHT), car("2026-06-13T00:05:00.000Z")]
            )
        )
    )
    assert len(rule(boundary, "after_hours_vehicle")) == 2


def test_all_scenario_triggers_are_simulated():
    entity = entity_from_text(
        "Person at the main gate",
        zone="main_gate",
        first_seen=MIDNIGHT,
        last_seen="2026-06-13T00:00:01.000Z",
    )
    triggers = simulated(evaluate_entities([entity]))
    assert triggers
    assert all(trigger.simulated for trigger in triggers)


def test_simulated_rows_excluded_from_real_view():
    real = evaluate_entities(
        [
            entity_from_text(
                "Person at the main gate",
                zone="main_gate",
                first_seen=MIDNIGHT,
                last_seen="2026-06-13T00:00:01.000Z",
                entity_id=1,
            )
        ]
    )
    scripted = simulated(
        evaluate_entities(
            [
                entity_from_text(
                    "Person at the main gate",
                    zone="main_gate",
                    first_seen=MIDNIGHT,
                    last_seen="2026-06-13T00:00:01.000Z",
                    entity_id=2,
                )
            ]
        )
    )
    view = real_footage_view(real + scripted)
    assert len(view) == len(real)
    assert all(not trigger.simulated for trigger in view)
