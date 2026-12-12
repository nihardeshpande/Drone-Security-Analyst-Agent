"""Evaluate security rules and rebuild alerts/events offline.

Usage: python -m scripts.run_rules [--data-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

from app.config import DATA_DIR, RULES, VLM
from app.db import connect, init_db
from app.rules import (
    dedup_key,
    dedupe,
    evaluate_entities,
    evaluate_telemetry,
    event_text,
)
from scripts.run_vlm import OPENROUTER_URL, load_api_key

ENTITY_QUERY = """
SELECT id, type, color, features, first_seen, last_seen, visits,
       best_frame_id, thumb_path
FROM entities
ORDER BY id
"""

TELEMETRY_QUERY = """
SELECT t.leg, t.ts, t.zone, t.battery, t.altitude,
       f.id AS frame_id, f.thumb_path AS frame_thumb
FROM telemetry t
JOIN frames f ON f.leg = t.leg AND f.ts = t.ts
ORDER BY t.leg, t.ts
"""

INSERT_ALERT = """
INSERT INTO alerts
    (id, rule, severity, zone, ts, entity_id, frame_id, evidence_thumb,
     message, action, dedup_key)
VALUES
    (:id, :rule, :severity, :zone, :ts, :entity_id, :frame_id, :evidence_thumb,
     :message, :action, :dedup_key)
"""

INSERT_EVENT = """
INSERT INTO events (id, ts, zone, entity_id, frame_id, text)
VALUES (:id, :ts, :zone, :entity_id, :frame_id, :text)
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
            }
        )
    return entities


def _read_prior_actions(conn):
    actions = {}
    for row in conn.execute("SELECT dedup_key, action FROM alerts"):
        if row["action"] is not None:
            actions[row["dedup_key"]] = row["action"]
    return actions


def run_rules(conn, writer=None, sleep=time.sleep):
    """Evaluate rules and rebuild alerts/events. Returns summary stats."""
    entities = _read_entities(conn)
    if not entities:
        raise RuleRunError("no entities rows — run scripts.build_entities first")

    telemetry = [dict(row) for row in conn.execute(TELEMETRY_QUERY)]
    if not telemetry:
        raise RuleRunError("no telemetry rows — run scripts.gen_telemetry first")

    triggers = dedupe(
        evaluate_entities(entities) + evaluate_telemetry(telemetry)
    )
    entities_by_id = {entity["id"]: entity for entity in entities}
    prior = _read_prior_actions(conn)

    missing = [trigger for trigger in triggers if dedup_key(trigger) not in prior]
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
        key = dedup_key(trigger)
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
            "entity_id": trigger.entity_id,
            "frame_id": trigger.frame_id,
            "evidence_thumb": trigger.evidence_thumb,
            "message": trigger.message,
            "action": actions[dedup_key(trigger)],
            "dedup_key": dedup_key(trigger),
        }
        for index, trigger in enumerate(triggers, start=1)
    ]
    event_rows = [
        {
            "id": entity["id"],
            "ts": entity["first_seen"],
            "zone": entity["zone"],
            "entity_id": entity["id"],
            "frame_id": entity["best_frame_id"],
            "text": event_text(entity),
        }
        for entity in entities
    ]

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
