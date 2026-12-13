"""Evaluate security rules and rebuild alerts/events offline.

Usage: python -m scripts.run_rules [--data-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

from app.config import DATA_DIR, EPISODE_GAP_S, LEGS, RULES, VLM
from app.db import connect, init_db
from app.rules import (
    bbox_area,
    dedup_key,
    dedupe,
    entity_episodes,
    episodes_from_sightings,
    evaluate_entities,
    evaluate_telemetry,
    event_left_text,
    event_text,
    ts_seconds,
)
from scripts.run_vlm import OPENROUTER_URL, load_api_key

ENTITY_QUERY = """
SELECT id, type, color, features, first_seen, last_seen, visits,
       best_frame_id, thumb_path
FROM entities
ORDER BY id
"""

SIGHTING_QUERY = """
SELECT s.entity_id, s.frame_id, s.ts, s.zone, f.leg, f.thumb_path
FROM entity_sightings s
JOIN frames f ON f.id = s.frame_id
ORDER BY s.entity_id, s.ts, s.frame_id
"""

DETECTION_QUERY = """
SELECT d.id, d.frame_id, d.kind, d.conf, d.bbox
FROM detections d
ORDER BY d.id
"""

TELEMETRY_QUERY = """
SELECT t.leg, t.ts, t.zone, t.battery, t.altitude,
       f.id AS frame_id, f.thumb_path AS frame_thumb
FROM telemetry t
JOIN frames f ON f.leg = t.leg AND f.ts = t.ts
ORDER BY t.leg, t.ts
"""

LEG_END_QUERY = "SELECT leg, MAX(ts) AS end_ts FROM frames GROUP BY leg"

INSERT_ALERT = """
INSERT INTO alerts
    (id, rule, severity, zone, ts, first_ts, last_ts, duration_sec, frame_count,
     entity_id, frame_id, evidence_frame_id, evidence_thumb, message, action,
     dedup_key, entities)
VALUES
    (:id, :rule, :severity, :zone, :ts, :first_ts, :last_ts, :duration_sec,
     :frame_count, :entity_id, :frame_id, :evidence_frame_id, :evidence_thumb,
     :message, :action, :dedup_key, :entities)
"""

INSERT_EVENT = """
INSERT INTO events (id, ts, zone, entity_id, frame_id, kind, text)
VALUES (:id, :ts, :zone, :entity_id, :frame_id, :kind, :text)
"""

ACTION_PROMPT = (
    "You are a security operations assistant. Given one drone-security alert, "
    "reply with one imperative recommended action in at most 25 words, no preamble."
)

ACTION_SCHEMA = {
    "type": "object",
    "properties": {"action": {"type": "string"}},
    "required": ["action"],
    "additionalProperties": False,
}

SEVERITIES = ("critical", "high", "medium", "low")


class RuleRunError(Exception):
    pass


class RuleActionError(Exception):
    pass


def _strip_fences(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    return text.strip()


class OpenRouterActionWriter:
    """Text-only OpenRouter call returning the recommended action. Offline only."""

    def __init__(self, api_key, model=VLM["models"]["openrouter"]):
        self._api_key = api_key
        self._model = model

    def write(self, payload):
        body = {
            "model": self._model,
            "temperature": 0,
            "max_tokens": 300,
            "messages": [
                {"role": "system", "content": ACTION_PROMPT},
                {"role": "user", "content": payload},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "alert_action",
                    "strict": True,
                    "schema": ACTION_SCHEMA,
                },
            },
        }
        request = urllib.request.Request(
            OPENROUTER_URL,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(
            request, timeout=VLM["request_timeout_sec"]
        ) as response:
            data = json.loads(response.read())
        text = data["choices"][0]["message"]["content"] or ""
        action = " ".join(str(json.loads(_strip_fences(text)).get("action", "")).split())
        if not action:
            raise RuleActionError("empty action in model response")
        return action


def _call_writer(writer, payload, sleep):
    last_error = None
    for attempt in range(VLM["max_retries"] + 1):
        try:
            return writer.write(payload)
        except Exception as exc:  # network, rate limit or unparseable response
            last_error = exc
            if attempt < VLM["max_retries"]:
                sleep(VLM["retry_backoff_sec"])
    raise RuleActionError(f"action call failed: {last_error}")


def action_payload(trigger, entities_by_id):
    lines = [
        f"Alert: {trigger.message}",
        f"Rule: {trigger.rule}",
        f"Severity: {trigger.severity}",
        f"Zone: {trigger.zone}",
        f"Time: {trigger.ts}",
        f"Episode: {trigger.first_ts} to {trigger.last_ts}, "
        f"{trigger.duration_sec:g} s over {trigger.frame_count} frames",
    ]
    entity = entities_by_id.get(trigger.entity_id) if trigger.entity_id else None
    if entity is not None:
        labels = ", ".join(entity["labels"]) or entity["type"]
        lines.append(
            f"Entity: {entity['type']} ({entity['color'] or 'unknown'}), "
            f"labels: {labels}, first seen: {entity['first_seen']}, "
            f"last seen: {entity['last_seen']}, visits: {entity['visits']}"
        )
    return "\n".join(lines)


def _read_entities(conn):
    entities = []
    for row in conn.execute(ENTITY_QUERY):
        features = json.loads(row["features"])
        entities.append(
            {
                "id": row["id"],
                "type": row["type"],
                "color": row["color"],
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "visits": row["visits"],
                "zone": features.get("zone") or "unknown",
                "labels": features.get("labels") or [],
                "best_frame_id": row["best_frame_id"],
                "thumb_path": row["thumb_path"],
                "leg": None,
                "episodes": [],
            }
        )
    return entities


def _read_sightings(conn):
    sightings = defaultdict(list)
    for row in conn.execute(SIGHTING_QUERY):
        sightings[row["entity_id"]].append(dict(row))
    return sightings


def _detection_key(detection):
    return (-detection["conf"], -bbox_area(detection["bbox"]), detection["id"])


def _best_detection_by_frame(conn):
    """Best detection of each kind in every frame, for episode evidence."""
    best = {}
    for row in conn.execute(DETECTION_QUERY):
        detection = dict(row)
        key = (detection["kind"], detection["frame_id"])
        current = best.get(key)
        if current is None or _detection_key(detection) < _detection_key(current):
            best[key] = detection
    return best


def _attach_episodes(entities, sightings, best_by_frame):
    for entity in entities:
        rows = sightings.get(entity["id"], [])
        for row in rows:
            detection = best_by_frame.get((entity["type"], row["frame_id"]))
            row["conf"] = detection["conf"] if detection else 0.0
            row["bbox"] = detection["bbox"] if detection else None
            row["detection_id"] = detection["id"] if detection else 0
        entity["leg"] = rows[0]["leg"] if rows else None
        entity["episodes"] = episodes_from_sightings(rows) if rows else []


def _read_prior_actions(conn):
    actions = {}
    for row in conn.execute(
        "SELECT rule, zone, action FROM alerts "
        "WHERE action IS NOT NULL ORDER BY ts, id"
    ):
        actions.setdefault((row["rule"], row["zone"]), row["action"])
    return actions


def _event_rows(entities, leg_end):
    rows = []
    for entity in entities:
        for episode in entity_episodes(entity):
            rows.append(
                {
                    "ts": episode["first_ts"],
                    "zone": entity["zone"],
                    "entity_id": entity["id"],
                    "frame_id": episode["evidence_frame_id"],
                    "kind": "first_seen",
                    "text": event_text(entity, episode["first_ts"]),
                }
            )
            end_ts = leg_end.get(entity.get("leg"))
            if (
                end_ts is not None
                and ts_seconds(end_ts) - ts_seconds(episode["last_ts"])
                > EPISODE_GAP_S
            ):
                rows.append(
                    {
                        "ts": episode["last_ts"],
                        "zone": entity["zone"],
                        "entity_id": entity["id"],
                        "frame_id": episode["last_frame_id"],
                        "kind": "left",
                        "text": event_left_text(entity, episode["last_ts"]),
                    }
                )
    rows.sort(
        key=lambda row: (
            row["ts"],
            0 if row["kind"] == "first_seen" else 1,
            row["zone"],
            row["entity_id"] or 0,
        )
    )
    return [{"id": index, **row} for index, row in enumerate(rows, start=1)]


def run_rules(conn, writer=None, sleep=time.sleep):
    """Evaluate rules and rebuild alerts/events. Returns summary stats."""
    entities = _read_entities(conn)
    if not entities:
        raise RuleRunError("no entities rows — run scripts.build_entities first")

    telemetry = [dict(row) for row in conn.execute(TELEMETRY_QUERY)]
    if not telemetry:
        raise RuleRunError("no telemetry rows — run scripts.gen_telemetry first")

    # Battery/altitude rules describe the patrol flight band. B/C telemetry
    # models an observation hover (10-12 m), so only drone legs are evaluated.
    telemetry = [
        row for row in telemetry if LEGS[row["leg"]]["kind"] == "drone"
    ]

    _attach_episodes(
        entities, _read_sightings(conn), _best_detection_by_frame(conn)
    )
    leg_end = {row["leg"]: row["end_ts"] for row in conn.execute(LEG_END_QUERY)}

    triggers = dedupe(
        evaluate_entities(entities) + evaluate_telemetry(telemetry)
    )
    entities_by_id = {entity["id"]: entity for entity in entities}
    prior = _read_prior_actions(conn)

    missing = [
        trigger for trigger in triggers if (trigger.rule, trigger.zone) not in prior
    ]
    if missing and writer is None:
        api_key = load_api_key("openrouter")
        if not api_key:
            raise RuleRunError(
                "OPENROUTER_API_KEY not set — create .env (see README)"
            )
        writer = OpenRouterActionWriter(api_key)

    actions = {}
    new_actions = 0
    cached_actions = 0
    failures = 0
    for trigger in triggers:
        key = (trigger.rule, trigger.zone)
        if key in actions:
            cached_actions += 1
            continue
        if key in prior:
            actions[key] = prior[key]
            cached_actions += 1
            continue
        if new_actions:
            sleep(60 / VLM["requests_per_minute"])
        try:
            action = _call_writer(
                writer, action_payload(trigger, entities_by_id), sleep
            )
        except RuleActionError as exc:
            action = RULES[trigger.rule]["default_action"]
            failures += 1
            print(f"action failed for {key}: {exc}; using default", file=sys.stderr)
        actions[key] = action
        new_actions += 1

    alert_rows = [
        {
            "id": index,
            "rule": trigger.rule,
            "severity": trigger.severity,
            "zone": trigger.zone,
            "ts": trigger.ts,
            "first_ts": trigger.first_ts,
            "last_ts": trigger.last_ts,
            "duration_sec": trigger.duration_sec,
            "frame_count": trigger.frame_count,
            "entity_id": trigger.entity_id,
            "frame_id": trigger.evidence_frame_id,
            "evidence_frame_id": trigger.evidence_frame_id,
            "evidence_thumb": trigger.evidence_thumb,
            "message": trigger.message,
            "action": actions[(trigger.rule, trigger.zone)],
            "dedup_key": dedup_key(trigger),
            "entities": (
                json.dumps(list(trigger.entities)) if trigger.entities else None
            ),
        }
        for index, trigger in enumerate(triggers, start=1)
    ]
    event_rows = _event_rows(entities, leg_end)

    with conn:
        conn.execute("DELETE FROM alerts")
        conn.execute("DELETE FROM events")
        conn.executemany(INSERT_ALERT, alert_rows)
        conn.executemany(INSERT_EVENT, event_rows)
        written_alerts = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        written_events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        if written_alerts != len(alert_rows) or written_events != len(event_rows):
            raise RuleRunError(
                f"row count mismatch: expected {len(alert_rows)} alerts / "
                f"{len(event_rows)} events, wrote {written_alerts} / {written_events}"
            )

    return {
        "alerts": len(alert_rows),
        "events": len(event_rows),
        "severity_counts": {
            severity: sum(1 for row in alert_rows if row["severity"] == severity)
            for severity in SEVERITIES
        },
        "new_actions": new_actions,
        "cached_actions": cached_actions,
        "failures": failures,
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Evaluate security rules and rebuild alerts and events."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    return parser.parse_args(argv)


def main(argv=None, writer=None, sleep=time.sleep):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        stats = run_rules(conn, writer=writer, sleep=sleep)
    except RuleRunError as exc:
        print(f"alerts: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1

    counts = ", ".join(
        f"{severity} {stats['severity_counts'][severity]}" for severity in SEVERITIES
    )
    print(
        f"alerts: {stats['alerts']} rows ({counts}), events: {stats['events']} rows, "
        f"actions: {stats['new_actions']} new / {stats['cached_actions']} cached"
    )
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 1 if stats["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
