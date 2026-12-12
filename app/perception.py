"""Perception interface: per-frame captions and structured detections.

Shared by the offline VLM pass (scripts/run_vlm.py) and scripted text
scenarios (pytest fixtures). Pure Python: no network, no VLM SDK import.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol

from app.config import COLOR_WORDS, PERSON_WORDS, VEHICLE_WORDS

KINDS = ("person", "vehicle")

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Detection:
    kind: str
    label: str
    color: str | None
    bbox: tuple[float, float, float, float] | None
    conf: float


@dataclass(frozen=True)
class PerceptionResult:
    caption: str
    detections: tuple[Detection, ...]


class Perception(Protocol):
    def detect(self, source: str) -> PerceptionResult: ...


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def bbox_to_text(bbox):
    if bbox is None:
        return None
    return ",".join(f"{value:.3f}" for value in bbox)


def _normalize_bbox(raw_bbox):
    """Normalize to (x, y, w, h) in 0-1.

    Accepts the requested normalized form and Gemini's native
    [ymin, xmin, ymax, xmax] 0-1000 form, which it sometimes returns instead.
    """
    values = [float(value) for value in raw_bbox]
    if max(values) <= 2.0:
        # Requested 0-1 form, allowing a value or two to overshoot before clamping.
        x, y, w, h = values
        if (x + w > 1.02 or y + h > 1.02) and w > x and h > y:
            # 0-1 [x1, y1, x2, y2] variant: coordinates overflow as x,y,w,h
            x, y, w, h = x, y, w - x, h - y
    elif values[0] + values[2] <= 1000 and values[1] + values[3] <= 1000:
        x, y, w, h = (value / 1000 for value in values)
    else:
        ymin, xmin, ymax, xmax = values
        x, y = xmin / 1000, ymin / 1000
        w, h = (xmax - xmin) / 1000, (ymax - ymin) / 1000
    if w <= 0 or h <= 0:
        return None
    return tuple(_clamp(value) for value in (x, y, w, h))


def validate_detection(raw):
    """Turn one raw VLM detection dict into a Detection; None when unusable."""
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind", "")).strip().lower()
    if kind not in KINDS:
        return None
    label = str(raw.get("label", "")).strip().lower()
    if not label:
        return None

    color = raw.get("color")
    if color is not None:
        color = str(color).strip().lower() or None
        if color in ("null", "none"):
            color = None

    bbox = None
    raw_bbox = raw.get("bbox")
    if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
        try:
            bbox = _normalize_bbox(raw_bbox)
        except (TypeError, ValueError):
            bbox = None

    try:
        conf = _clamp(float(raw.get("conf", 0.0)))
    except (TypeError, ValueError):
        conf = 0.0

    return Detection(kind=kind, label=label, color=color, bbox=bbox, conf=conf)


def parse_vlm_response(text):
    """Parse a Gemini JSON response; raises ValueError/json.JSONDecodeError when unusable."""
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("response is not a JSON object")
    caption = " ".join(str(payload.get("caption", "")).split())
    if not caption:
        raise ValueError("response has no caption")

    raw_detections = payload.get("detections")
    if not isinstance(raw_detections, list):
        raw_detections = []
    detections = tuple(
        detection
        for detection in (validate_detection(item) for item in raw_detections)
        if detection is not None
    )
    return PerceptionResult(caption=caption, detections=detections)


class TextDetector:
    """Deterministic offline detector for scripted sentences ("Blue truck at gate")."""

    def detect(self, source):
        caption = " ".join(str(source).split())
        tokens = _TOKEN_RE.findall(caption.lower())

        color = next((token for token in tokens if token in COLOR_WORDS), None)
        detection = None
        for token in tokens:
            if token in PERSON_WORDS:
                detection = Detection(
                    kind="person", label=token, color=color, bbox=None, conf=1.0
                )
                break
            if token in VEHICLE_WORDS:
                detection = Detection(
                    kind="vehicle", label=token, color=color, bbox=None, conf=1.0
                )
                break

        detections = (detection,) if detection is not None else ()
        return PerceptionResult(caption=caption, detections=detections)
