"""Deterministic security rules over entities and telemetry.

Pure Python: no DB, no network. Used offline by scripts/run_rules.py and
directly by scripted pytest scenarios (feature 7).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.config import LOW_BATTERY_PCT, RULES, ZONE_SCHEDULES

ENTITY_RULES = frozenset(
    {"after_hours_person", "brief_person", "after_hours_vehicle", "loitering"}
)


@dataclass(frozen=True)
class Trigger:
    rule: str
    severity: str
    zone: str
    ts: str
    entity_id: int | None
    frame_id: int | None
    evidence_thumb: str
    message: str
    simulated: bool = False


def ts_seconds(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def _hhmm(ts):
    return ts[11:16]


def _zone_display(zone):
    return (zone or "unknown").replace("_", " ")


def _minutes(value):
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def is_open(zone, ts, schedules=ZONE_SCHEDULES):
    """True when the zone is open at the ts time-of-day; missing/None = always open."""
    schedule = schedules.get(zone)
    if schedule is None or schedule.get("open_hours") is None:
        return True
    start, end = schedule["open_hours"]
    now = _minutes(_hhmm(ts))
    return _minutes(start) <= now < _minutes(end)


def _trigger(rule, zone, ts, message, entity=None, frame_id=None, thumb_path=None):
    return Trigger(
        rule=rule,
        severity=RULES[rule]["severity"],
        zone=zone or "unknown",
        ts=ts,
        entity_id=entity["id"] if entity is not None else None,
        frame_id=frame_id if entity is None else entity["best_frame_id"],
        evidence_thumb=thumb_path if entity is None else entity["thumb_path"],
        message=message,
    )


def _entity_trigger(rule, entity, ts, message):
    return _trigger(rule, entity.get("zone"), ts, message, entity=entity)


def _burst(by_zone, schedules):
    settings = RULES["multi_vehicle_burst"]
    if settings["controlled_zones_only"]:
        zones = [zone for zone in by_zone if (schedules.get(zone) or {}).get("open_hours")]
    else:
        zones = list(by_zone)

    triggers = []
    window = settings["window_sec"]
    for zone in sorted(zones):
        vehicles = sorted(
            by_zone[zone], key=lambda entity: (ts_seconds(entity["first_seen"]), entity["id"])
        )
        candidates = []
        for vehicle in vehicles:
            moment = ts_seconds(vehicle["first_seen"])
            candidates = [
                candidate
                for candidate in candidates
                if moment - ts_seconds(candidate["first_seen"]) <= window
            ]
            candidates.append(vehicle)
            if len(candidates) >= settings["min_vehicles"]:
                triggers.append(
                    _entity_trigger(
                        "multi_vehicle_burst",
                        vehicle,
                        vehicle["first_seen"],
                        f"{settings['min_vehicles']} vehicles at {_zone_display(zone)} "
                        f"within {window:g} s, {_hhmm(vehicle['first_seen'])}.",
                    )
                )
                candidates = []
    return triggers


def evaluate_entities(entities, schedules=ZONE_SCHEDULES):
    """Rule triggers for entity-based rules (after-hours, brief, burst, loitering)."""
    triggers = []
    vehicles_by_zone = {}
    brief = RULES["brief_person"]
    loitering = RULES["loitering"]

    for entity in entities:
        zone = entity.get("zone") or "unknown"
        first_seen = entity["first_seen"]
        labels = entity.get("labels") or []

        if entity["type"] in ("person", "vehicle") and not is_open(zone, first_seen, schedules):
            rule = "after_hours_person" if entity["type"] == "person" else "after_hours_vehicle"
            noun = "person" if entity["type"] == "person" else "vehicle"
            triggers.append(
                _entity_trigger(
                    rule,
                    entity,
                    first_seen,
                    f"After-hours {noun} at {_zone_display(zone)}, {_hhmm(first_seen)}.",
                )
            )

        if entity["type"] == "person":
            dwell = ts_seconds(entity["last_seen"]) - ts_seconds(first_seen)
            explained = set(labels) & set(brief["explained_labels"])
            if dwell < brief["max_duration_sec"] and not explained:
                triggers.append(
                    _entity_trigger(
                        "brief_person",
                        entity,
                        first_seen,
                        f"Brief unexplained person at {_zone_display(zone)}, {_hhmm(first_seen)}.",
                    )
                )
            if dwell >= loitering["min_dwell_sec"]:
                triggers.append(
                    _entity_trigger(
                        "loitering",
                        entity,
                        entity["last_seen"],
                        f"Person loitering at {_zone_display(zone)} for {dwell:.0f} s, "
                        f"{_hhmm(entity['last_seen'])}.",
                    )
                )

        if entity["type"] == "vehicle":
            vehicles_by_zone.setdefault(entity.get("zone") or "unknown", []).append(entity)

    triggers.extend(_burst(vehicles_by_zone, schedules))
    return triggers


def evaluate_telemetry(rows):
    """Rule triggers for telemetry-based rules (battery, altitude)."""
    triggers = []
    band = RULES["altitude_out_of_band"]
    low, high = band["min_altitude_m"], band["max_altitude_m"]

    for row in rows:
        zone = row.get("zone") or "unknown"
        ts = row["ts"]
        battery = row.get("battery")
        if battery is not None and battery < LOW_BATTERY_PCT:
            triggers.append(
                _trigger(
                    "battery_low",
                    zone,
                    ts,
                    f"Drone battery at {battery:.0f}% on {_zone_display(zone)}, {_hhmm(ts)}.",
                    frame_id=row["frame_id"],
                    thumb_path=row["frame_thumb"],
                )
            )
        altitude = row.get("altitude")
        if altitude is not None and (altitude < low or altitude > high):
            triggers.append(
                _trigger(
                    "altitude_out_of_band",
                    zone,
                    ts,
                    f"Drone altitude {altitude:g} m outside {low:g}-{high:g} m at "
                    f"{_zone_display(zone)}, {_hhmm(ts)}.",
                    frame_id=row["frame_id"],
                    thumb_path=row["frame_thumb"],
                )
            )
    return triggers


def subject(trigger):
    """Dedup subject: the entity for entity rules, the zone for telemetry/burst."""
    if trigger.rule in ENTITY_RULES and trigger.entity_id is not None:
        return f"e{trigger.entity_id}"
    return trigger.zone


def dedup_key(trigger):
    return f"{trigger.rule}:{subject(trigger)}:{trigger.ts}"


def dedupe(triggers, rules=RULES):
    """Sort deterministically and suppress repeats of a subject within cooldown."""
    order = {rule: index for index, rule in enumerate(rules)}
    ordered = sorted(
        triggers,
        key=lambda trigger: (
            trigger.ts,
            order[trigger.rule],
            trigger.entity_id or 0,
            trigger.zone,
        ),
    )
    last_emitted = {}
    emitted = []
    for trigger in ordered:
        key = (trigger.rule, subject(trigger))
        previous = last_emitted.get(key)
        if previous is not None:
            gap = ts_seconds(trigger.ts) - ts_seconds(previous)
            if gap < rules[trigger.rule]["cooldown_sec"]:
                continue
        last_emitted[key] = trigger.ts
        emitted.append(trigger)
    return emitted


def event_text(entity):
    """Assignment-format log line, e.g. "Black car exiting the basement, 06:40."."""
    zone = entity.get("zone") or "unknown"
    labels = entity.get("labels") or []
    label = sorted(labels)[0] if labels else entity["type"]
    color = entity.get("color") or "unknown"
    display = "Unidentified" if color == "unknown" else color.capitalize()
    phrase = (ZONE_SCHEDULES.get(zone) or {}).get("event_phrase") or f"at {_zone_display(zone)}"
    return f"{display} {label} {phrase}, {_hhmm(entity['first_seen'])}."
