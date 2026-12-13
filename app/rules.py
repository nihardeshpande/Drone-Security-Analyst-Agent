"""Deterministic security rules over entities and telemetry.

Pure Python: no DB, no network. Used offline by scripts/run_rules.py and
directly by scripted pytest scenarios (feature 7).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.config import EPISODE_GAP_S, LOW_BATTERY_PCT, RULES, ZONE_SCHEDULES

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
    first_ts: str | None = None
    last_ts: str | None = None
    duration_sec: float = 0.0
    frame_count: int = 1
    evidence_frame_id: int | None = None
    entities: tuple[int, ...] | None = None

    def __post_init__(self):
        if self.first_ts is None:
            object.__setattr__(self, "first_ts", self.ts)
        if self.last_ts is None:
            object.__setattr__(self, "last_ts", self.ts)
        if self.evidence_frame_id is None and self.frame_id is not None:
            object.__setattr__(self, "evidence_frame_id", self.frame_id)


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


def bbox_area(bbox):
    """Area of a stored bbox string, or 0 when it does not parse sensibly."""
    try:
        _, _, width, height = (float(part) for part in bbox.split(","))
    except (AttributeError, TypeError, ValueError):
        return 0.0
    return width * height if width > 0 and height > 0 else 0.0


def _evidence(sightings):
    """Best sighting: highest confidence, then largest box, then earliest."""
    return min(
        sightings,
        key=lambda sighting: (
            -float(sighting.get("conf") or 0.0),
            -bbox_area(sighting.get("bbox")),
            ts_seconds(sighting["ts"]),
            sighting.get("detection_id") or 0,
        ),
    )


def _episode(sightings):
    first, last = sightings[0], sightings[-1]
    frames = {sighting["frame_id"] for sighting in sightings}
    evidence = _evidence(sightings)
    return {
        "entity_id": first.get("entity_id"),
        "zone": first.get("zone"),
        "first_ts": first["ts"],
        "last_ts": last["ts"],
        "duration_sec": round(ts_seconds(last["ts"]) - ts_seconds(first["ts"]), 3),
        "frame_count": len(frames),
        "frames": tuple(sorted(frames)),
        "evidence_frame_id": evidence["frame_id"],
        "evidence_thumb": evidence.get("thumb_path") or "",
        "last_frame_id": last["frame_id"],
    }


def episodes_from_sightings(sightings, gap=EPISODE_GAP_S):
    """Split one entity's sightings into episodes separated by more than gap."""
    ordered = sorted(sightings, key=lambda s: (s["ts"], s["frame_id"]))
    episodes = []
    current = []
    last_seconds = None
    for sighting in ordered:
        moment = ts_seconds(sighting["ts"])
        if current and moment - last_seconds > gap:
            episodes.append(_episode(current))
            current = []
        current.append(sighting)
        last_seconds = moment
    if current:
        episodes.append(_episode(current))
    return episodes


def entity_episodes(entity):
    """Episodes for an entity; synthetic entities are one episode."""
    episodes = entity.get("episodes")
    if episodes:
        return episodes
    return [
        {
            "entity_id": entity.get("id"),
            "zone": entity.get("zone"),
            "first_ts": entity["first_seen"],
            "last_ts": entity["last_seen"],
            "duration_sec": round(
                ts_seconds(entity["last_seen"]) - ts_seconds(entity["first_seen"]), 3
            ),
            "frame_count": 1,
            "frames": (),
            "evidence_frame_id": entity.get("best_frame_id"),
            "evidence_thumb": entity.get("thumb_path") or "",
            "last_frame_id": entity.get("best_frame_id"),
        }
    ]


def _trigger(
    rule,
    zone,
    ts,
    message,
    *,
    first_ts=None,
    last_ts=None,
    duration_sec=0.0,
    frame_count=1,
    entity=None,
    frame_id=None,
    thumb_path=None,
    evidence_frame_id=None,
    entities=None,
):
    return Trigger(
        rule=rule,
        severity=RULES[rule]["severity"],
        zone=zone or "unknown",
        ts=ts,
        entity_id=entity["id"] if entity is not None else None,
        frame_id=evidence_frame_id if evidence_frame_id is not None else frame_id,
        evidence_thumb=thumb_path or "",
        message=message,
        first_ts=first_ts if first_ts is not None else ts,
        last_ts=last_ts if last_ts is not None else ts,
        duration_sec=duration_sec,
        frame_count=frame_count,
        evidence_frame_id=(
            evidence_frame_id if evidence_frame_id is not None else frame_id
        ),
        entities=entities,
    )


def _episode_trigger(rule, entity, episode, ts, message):
    return _trigger(
        rule,
        entity.get("zone"),
        ts,
        message,
        first_ts=episode["first_ts"],
        last_ts=episode["last_ts"],
        duration_sec=episode["duration_sec"],
        frame_count=episode["frame_count"],
        frame_id=episode["evidence_frame_id"],
        thumb_path=episode.get("evidence_thumb") or entity.get("thumb_path"),
        evidence_frame_id=episode["evidence_frame_id"],
        entity=entity,
    )


def _first_episode(entity):
    return entity_episodes(entity)[0]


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
            by_zone[zone],
            key=lambda entity: (
                ts_seconds(_first_episode(entity)["first_ts"]),
                entity["id"],
            ),
        )
        ungrouped = list(vehicles)
        while ungrouped:
            start = _first_episode(ungrouped[0])
            start_seconds = ts_seconds(start["first_ts"])
            group = [
                vehicle
                for vehicle in ungrouped
                if ts_seconds(_first_episode(vehicle)["first_ts"]) - start_seconds
                <= window
            ]
            if len(group) < settings["min_vehicles"]:
                ungrouped = ungrouped[1:]
                continue

            confirming = group[settings["min_vehicles"] - 1]
            confirm_episode = _first_episode(confirming)
            frames = set()
            for vehicle in group:
                frames.update(_first_episode(vehicle)["frames"])
            triggers.append(
                _trigger(
                    "multi_vehicle_burst",
                    zone,
                    confirm_episode["first_ts"],
                    f"{len(group)} vehicles at {_zone_display(zone)} within "
                    f"{window:g} s, {_hhmm(confirm_episode['first_ts'])}.",
                    first_ts=start["first_ts"],
                    last_ts=confirm_episode["first_ts"],
                    duration_sec=round(
                        ts_seconds(confirm_episode["first_ts"])
                        - ts_seconds(start["first_ts"]),
                        3,
                    ),
                    frame_count=len(frames) or len(group),
                    frame_id=confirm_episode["evidence_frame_id"],
                    thumb_path=confirm_episode.get("evidence_thumb")
                    or confirming.get("thumb_path"),
                    evidence_frame_id=confirm_episode["evidence_frame_id"],
                    entities=tuple(sorted(vehicle["id"] for vehicle in group)),
                )
            )
            ids = {vehicle["id"] for vehicle in group}
            ungrouped = [vehicle for vehicle in ungrouped if vehicle["id"] not in ids]
    return triggers


def evaluate_entities(entities, schedules=ZONE_SCHEDULES):
    """Rule triggers for entity-based rules (after-hours, brief, burst, loitering)."""
    triggers = []
    vehicles_by_zone = {}
    brief = RULES["brief_person"]
    loitering = RULES["loitering"]

    for entity in entities:
        zone = entity.get("zone") or "unknown"
        labels = entity.get("labels") or []

        for episode in entity_episodes(entity):
            first_seen = episode["first_ts"]
            if entity["type"] in ("person", "vehicle") and not is_open(
                zone, first_seen, schedules
            ):
                rule = (
                    "after_hours_person"
                    if entity["type"] == "person"
                    else "after_hours_vehicle"
                )
                noun = "person" if entity["type"] == "person" else "vehicle"
                triggers.append(
                    _episode_trigger(
                        rule,
                        entity,
                        episode,
                        first_seen,
                        f"After-hours {noun} at {_zone_display(zone)}, "
                        f"{_hhmm(first_seen)}.",
                    )
                )

            if entity["type"] == "person":
                dwell = episode["duration_sec"]
                explained = set(labels) & set(brief["explained_labels"])
                if dwell < brief["max_duration_sec"] and not explained:
                    triggers.append(
                        _episode_trigger(
                            "brief_person",
                            entity,
                            episode,
                            first_seen,
                            f"Brief unexplained person at {_zone_display(zone)}, "
                            f"{_hhmm(first_seen)}.",
                        )
                    )
                if dwell >= loitering["min_dwell_sec"]:
                    triggers.append(
                        _episode_trigger(
                            "loitering",
                            entity,
                            episode,
                            episode["last_ts"],
                            f"Person loitering at {_zone_display(zone)} for "
                            f"{dwell:.0f} s, {_hhmm(episode['last_ts'])}.",
                        )
                    )

        if entity["type"] == "vehicle":
            vehicles_by_zone.setdefault(zone, []).append(entity)

    triggers.extend(_burst(vehicles_by_zone, schedules))
    return triggers


def _telemetry_episodes(rows, rule, key, violation, message):
    episodes = []
    current = []
    for row in rows:
        if violation(row.get(key)):
            gap = (
                ts_seconds(row["ts"]) - ts_seconds(current[-1]["ts"])
                if current
                else 0
            )
            if current and (
                row.get("leg") != current[-1].get("leg")
                or row.get("zone") != current[-1].get("zone")
                or gap <= 0
                or gap > EPISODE_GAP_S
            ):
                episodes.append(current)
                current = []
            current.append(row)
        elif current:
            episodes.append(current)
            current = []
    if current:
        episodes.append(current)

    triggers = []
    for episode in episodes:
        first, last = episode[0], episode[-1]
        triggers.append(
            _trigger(
                rule,
                first.get("zone"),
                first["ts"],
                message(first),
                first_ts=first["ts"],
                last_ts=last["ts"],
                duration_sec=round(
                    ts_seconds(last["ts"]) - ts_seconds(first["ts"]), 3
                ),
                frame_count=len(episode),
                frame_id=first.get("frame_id"),
                thumb_path=first.get("frame_thumb"),
                evidence_frame_id=first.get("frame_id"),
            )
        )
    return triggers


def evaluate_telemetry(rows):
    """Rule triggers for telemetry-based rules (battery, altitude)."""
    band = RULES["altitude_out_of_band"]
    low, high = band["min_altitude_m"], band["max_altitude_m"]

    return _telemetry_episodes(
        rows,
        "battery_low",
        "battery",
        lambda value: value is not None and value < LOW_BATTERY_PCT,
        lambda row: f"Drone battery at {row['battery']:.0f}% on "
        f"{_zone_display(row['zone'])}, {_hhmm(row['ts'])}.",
    ) + _telemetry_episodes(
        rows,
        "altitude_out_of_band",
        "altitude",
        lambda value: value is not None and (value < low or value > high),
        lambda row: f"Drone altitude {row['altitude']:g} m outside "
        f"{low:g}-{high:g} m at {_zone_display(row['zone'])}, {_hhmm(row['ts'])}.",
    )


def subject(trigger):
    """Dedup subject: the entity for entity rules, the zone for telemetry/burst."""
    if trigger.rule in ENTITY_RULES and trigger.entity_id is not None:
        return f"e{trigger.entity_id}"
    return trigger.zone


def dedup_key(trigger):
    return f"{trigger.rule}:{subject(trigger)}:{trigger.first_ts}"


def dedupe(triggers, rules=RULES):
    """Sort deterministically and drop exact duplicate episode keys."""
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
    seen = set()
    emitted = []
    for trigger in ordered:
        key = dedup_key(trigger)
        if key in seen:
            continue
        seen.add(key)
        emitted.append(trigger)
    return emitted


def event_text(entity, ts=None):
    """Assignment-format log line, e.g. "Black car exiting the basement, 06:40."."""
    zone = entity.get("zone") or "unknown"
    labels = entity.get("labels") or []
    label = sorted(labels)[0] if labels else entity["type"]
    color = entity.get("color") or "unknown"
    display = "Unidentified" if color == "unknown" else color.capitalize()
    phrase = (ZONE_SCHEDULES.get(zone) or {}).get("event_phrase") or f"at {_zone_display(zone)}"
    return f"{display} {label} {phrase}, {_hhmm(ts or entity['first_seen'])}."


def event_left_text(entity, ts=None):
    """Assignment-format departure line, e.g. "Black car left basement exit, 06:40."."""
    zone = entity.get("zone") or "unknown"
    labels = entity.get("labels") or []
    label = sorted(labels)[0] if labels else entity["type"]
    color = entity.get("color") or "unknown"
    display = "Unidentified" if color == "unknown" else color.capitalize()
    return (
        f"{display} {label} left {_zone_display(zone)}, "
        f"{_hhmm(ts or entity['last_seen'])}."
    )
