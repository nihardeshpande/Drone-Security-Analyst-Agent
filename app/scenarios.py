"""Scripted demo alerts for the dashboard's simulated-scenario switch.

Deterministic and in-process: the TextDetector and the pure rule engine from
feature 7 produce the same messages and severities without a DB, network, VLM
or ffmpeg. Rows are never persisted; /api/scenarios builds them per request.
"""

from datetime import datetime, timedelta

from app.config import RULES, SIMULATED_SCENARIOS
from app.perception import TextDetector
from app.rules import dedupe, evaluate_entities, evaluate_telemetry

_DETECTOR = TextDetector()
_BASE = datetime.fromisoformat(SIMULATED_SCENARIOS["clock"].replace("Z", "+00:00"))


def _ts(seconds):
    moment = _BASE + timedelta(seconds=seconds)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _entities():
    entities = []
    for index, script in enumerate(SIMULATED_SCENARIOS["entities"], start=1):
        detection = _DETECTOR.detect(script["text"]).detections[0]
        entities.append(
            {
                "id": index,
                "type": detection.kind,
                "color": detection.color,
                "zone": script["zone"],
                "first_seen": _ts(script["first_sec"]),
                "last_seen": _ts(script["last_sec"]),
                "labels": [detection.label],
                "visits": 1,
                "best_frame_id": None,
                "thumb_path": "",
            }
        )
    return entities


def _telemetry():
    return [
        {
            "leg": "S",
            "ts": SIMULATED_SCENARIOS["clock"],
            "zone": sample["zone"],
            "battery": sample["battery"],
            "altitude": sample["altitude"],
            "frame_id": None,
            "frame_thumb": "",
        }
        for sample in SIMULATED_SCENARIOS["telemetry"]
    ]


def scenario_alerts():
    """One deterministic alert-shaped row per rule, tagged simulated."""
    triggers = evaluate_entities(_entities()) + evaluate_telemetry(_telemetry())
    return [
        {
            "id": f"sim-{trigger.rule}",
            "rule": trigger.rule,
            "severity": trigger.severity,
            "zone": trigger.zone,
            "ts": trigger.ts,
            "leg": None,
            "video_offset": None,
            "entity_id": trigger.entity_id,
            "frame_id": trigger.frame_id,
            "message": trigger.message,
            "action": RULES[trigger.rule]["default_action"],
            "evidence_url": None,
            "simulated": True,
        }
        for trigger in dedupe(triggers)
    ]
