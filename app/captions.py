"""Deterministic display captions built from canonical detections and zone.

Raw VLM captions are preserved separately (``vlm_cache.raw_caption``). This
module is pure: it imports only config/stdlib so scripts, tests and any future
consumer get byte-identical output with no network, database or VLM import.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass

from app.config import CAPTION, ZONE_SCHEDULES

_COUNT_WORDS = {1: "one", 2: "two", 3: "several"}
_PLURALS = {
    "car": "cars",
    "van": "vans",
    "truck": "trucks",
    "vehicle": "vehicles",
    "person": "people",
    "worker": "workers",
}
_KINDS = ("vehicle", "person")


@dataclass(frozen=True)
class CaptionObject:
    kind: str
    label: str
    color: str | None
    count: int
    text: str


@dataclass(frozen=True)
class Caption:
    text: str
    objects: tuple[CaptionObject, ...]


def _normalize_label(label) -> str:
    return str(label or "").strip().lower()


def _canonical_color(color) -> str | None:
    if color is None:
        return None
    value = str(color).strip().lower()
    if not value or value in ("null", "none"):
        return None
    value = CAPTION["color_aliases"].get(value, value)
    return value if value in CAPTION["color_order"] else None


def _vehicle_class(label: str) -> str:
    for class_name, labels in CAPTION["vehicle_classes"].items():
        if label in labels:
            return class_name
    return "vehicle"


def _person_class(label: str) -> str:
    return "worker" if label in CAPTION["worker_labels"] else "person"


def _bucket(count: int) -> int:
    return 1 if count == 1 else 2 if count == 2 else 3


def _chip_text(kind: str, label: str, color: str | None) -> str:
    if kind == "vehicle" and color:
        return f"{color} {label}"
    return label


def _phrase(obj: CaptionObject) -> str:
    number = _COUNT_WORDS[obj.count]
    noun = obj.label if obj.count == 1 else _PLURALS[obj.label]
    color = f"{obj.color} " if obj.kind == "vehicle" and obj.color else ""
    return f"{number} {color}{noun}"


def _join(parts: list[str]) -> str:
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _zone_phrase(zone) -> str:
    return ZONE_SCHEDULES.get(zone, {}).get(
        "caption_phrase", CAPTION["zone_fallback"]
    )


def _render(
    vehicles: list[CaptionObject], persons: list[CaptionObject], zone_phrase: str
) -> str:
    vehicle_parts = [_phrase(obj) for obj in vehicles]
    person_parts = [_phrase(obj) for obj in persons]

    if not vehicle_parts and not person_parts:
        text = f"No clearly visible objects {zone_phrase}."
    elif vehicle_parts and person_parts:
        text = f"{_join(vehicle_parts)} {zone_phrase}; {_join(person_parts)}."
    elif vehicle_parts:
        text = f"{_join(vehicle_parts)} {zone_phrase}."
    else:
        text = f"{_join(person_parts)} {zone_phrase}."

    return text[:1].upper() + text[1:]


def build_caption(detections, zone) -> Caption:
    """Build one display caption from ``(kind, label, color)`` detections.

    Grouping is order-independent: the result depends only on the canonical
    detection multiset and the zone, so identical sets always match.
    """
    groups = Counter()
    for detection in detections:
        kind, label, color = detection
        kind = str(kind or "").strip().lower()
        if kind not in _KINDS:
            continue
        label = _normalize_label(label)
        if kind == "person":
            groups[("person", _person_class(label), None)] += 1
        else:
            groups[("vehicle", _vehicle_class(label), _canonical_color(color))] += 1

    vehicles: list[CaptionObject] = []
    persons: list[CaptionObject] = []
    for (kind, label, color), raw_count in groups.items():
        obj = CaptionObject(
            kind=kind,
            label=label,
            color=color if kind == "vehicle" else None,
            count=_bucket(raw_count),
            text=_chip_text(kind, label, color),
        )
        (vehicles if kind == "vehicle" else persons).append(obj)

    class_order = CAPTION["vehicle_class_order"]
    color_order = CAPTION["color_order"]
    person_order = CAPTION["person_class_order"]
    vehicles.sort(
        key=lambda obj: (
            class_order.index(obj.label),
            color_order.index(obj.color) if obj.color else len(color_order),
        )
    )
    persons.sort(key=lambda obj: person_order.index(obj.label))

    zone_phrase = _zone_phrase(zone)
    text = _render(vehicles, persons, zone_phrase)
    while len(text.split()) > CAPTION["max_words"] and (vehicles or persons):
        if vehicles:
            vehicles.pop()
        else:
            persons.pop()
        text = _render(vehicles, persons, zone_phrase)

    return Caption(text=text, objects=tuple(vehicles) + tuple(persons))


def objects_json(caption: Caption) -> str:
    """Compact, key-sorted JSON for ``vlm_cache.objects_json``."""
    return json.dumps(
        [asdict(obj) for obj in caption.objects],
        sort_keys=True,
        separators=(",", ":"),
    )
