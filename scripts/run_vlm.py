"""Offline Gemini Flash vision pass over ingested frames, cached in SQLite.

Usage: python -m scripts.run_vlm [--leg A|B|C] [--data-dir DIR] [--limit N] [--force]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from app.captions import build_caption, objects_json as caption_objects_json
from app.config import DATA_DIR, LEGS, ROOT, VLM
from app.db import connect, init_db
from app.perception import bbox_to_text, parse_vlm_response

PROMPT = """You are analysing one frame from a building security video feed.
Return strict JSON:
{"caption": "<one sentence describing the frame>", "detections": [{"kind": "person|vehicle", "label": "<short object label>", "color": "<lowercase colour or null>", "bbox": [x, y, w, h], "conf": <0-1>}]}
Rules:
- caption: exactly one sentence, present tense, mentions the main objects and motion, no camera jargon.
- kind: "person" for humans, "vehicle" for cars, trucks, vans and similar. Nothing else.
- label: lowercase, e.g. "sedan", "suv", "truck", "person", "worker".
- color: lowercase main colour, or null when unclear.
- bbox: [x, y, w, h] normalized to 0-1 from the top-left corner.
- conf: your confidence, 0-1.
- detections: every clearly visible person and vehicle; empty list if none.
Never invent objects that are not visible."""

FRAME_QUERY = "SELECT id, image_path FROM frames WHERE leg = ? ORDER BY video_offset"

SELECT_CACHE = "SELECT content_hash, response_json FROM vlm_cache WHERE content_hash = ?"
SELECT_FRAME_CACHE = "SELECT 1 FROM vlm_cache WHERE frame_id = ?"
ZONE_QUERY = """
SELECT t.zone FROM frames f
LEFT JOIN telemetry t ON t.leg = f.leg AND t.ts = f.ts
WHERE f.id = ?
"""

INSERT_CACHE = """
INSERT INTO vlm_cache
    (content_hash, frame_id, caption, raw_caption, objects_json, model, response_json)
VALUES
    (:content_hash, :frame_id, :caption, :raw_caption, :objects_json, :model, :response_json)
ON CONFLICT(content_hash) DO UPDATE SET
    caption = excluded.caption,
    raw_caption = excluded.raw_caption,
    objects_json = excluded.objects_json,
    model = excluded.model,
    response_json = excluded.response_json
"""

INSERT_CACHE_IF_NEW = """
INSERT INTO vlm_cache
    (content_hash, frame_id, caption, raw_caption, objects_json, model, response_json)
VALUES
    (:content_hash, :frame_id, :caption, :raw_caption, :objects_json, :model, :response_json)
ON CONFLICT(content_hash) DO NOTHING
"""

INSERT_DETECTION = """
INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption)
VALUES (:frame_id, :kind, :label, :color, :bbox, :conf, :caption)
"""


class VLMError(Exception):
    pass


KEY_ENV = {"gemini": "GEMINI_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


def active_model():
    return VLM["models"][VLM["provider"]]


def load_api_key(provider=None, env_path=None):
    provider = provider or VLM["provider"]
    env_name = KEY_ENV[provider]
    key = os.environ.get(env_name)
    if key:
        return key
    env_path = Path(env_path) if env_path else ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == env_name:
                return value.strip().strip('"').strip("'") or None
    return None


def content_hash(image_path):
    return hashlib.sha256(Path(image_path).read_bytes()).hexdigest()


class VLMDetector:
    """Gemini Flash vision detector. The SDK is imported here only (offline script)."""

    def __init__(self, api_key, model=VLM["models"]["gemini"]):
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise VLMError(
                "google-genai is not installed — pip install -r requirements-dev.txt"
            ) from exc
        self._types = types
        self._model = model
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=VLM["request_timeout_sec"] * 1000
            ),
        )

    def detect(self, image_path):
        payload = Path(image_path).read_bytes()
        response = self._client.models.generate_content(
            model=self._model,
            contents=[
                self._types.Part.from_bytes(data=payload, mime_type="image/jpeg"),
                "Return the JSON for this frame.",
            ],
            config=self._types.GenerateContentConfig(
                system_instruction=PROMPT,
                response_mime_type="application/json",
                temperature=0,
            ),
        )
        return parse_vlm_response(response.text)


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "caption": {"type": "string"},
        "detections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["person", "vehicle"]},
                    "label": {"type": "string"},
                    "color": {"type": ["string", "null"]},
                    "bbox": {
                        "type": ["array", "null"],
                        "items": {"type": "number"},
                        "minItems": 4,
                        "maxItems": 4,
                    },
                    "conf": {"type": "number"},
                },
                "required": ["kind", "label", "color", "bbox", "conf"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["caption", "detections"],
    "additionalProperties": False,
}


def _strip_fences(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    return text.strip()


class OpenRouterDetector:
    """OpenRouter (OpenAI-compatible) vision detector. Offline script only."""

    def __init__(self, api_key, model=VLM["models"]["openrouter"]):
        self._api_key = api_key
        self._model = model

    def detect(self, image_path):
        image = base64.b64encode(Path(image_path).read_bytes()).decode()
        body = {
            "model": self._model,
            "temperature": 0,
            "max_tokens": VLM["max_output_tokens"],
            "reasoning": {"enabled": False},
            "messages": [
                {"role": "system", "content": PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{image}"},
                        },
                        {"type": "text", "text": "Return the JSON for this frame."},
                    ],
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "frame_perception",
                    "strict": True,
                    "schema": RESPONSE_SCHEMA,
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
        return parse_vlm_response(_strip_fences(text))


def build_detector(api_key):
    if VLM["provider"] == "openrouter":
        return OpenRouterDetector(api_key)
    return VLMDetector(api_key)


def _is_permanent(exc):
    """Client errors other than rate limiting will not fix themselves on retry."""
    code = getattr(exc, "code", None)
    return isinstance(code, int) and 400 <= code < 500 and code != 429


def call_with_retries(detector, image_path, sleep=time.sleep):
    last_error = None
    for attempt in range(VLM["max_retries"] + 1):
        try:
            return detector.detect(str(image_path))
        except Exception as exc:  # network, rate limit or unparseable response
            if _is_permanent(exc):
                raise VLMError(f"VLM call failed for {image_path}: {exc}") from exc
            last_error = exc
            if attempt < VLM["max_retries"]:
                sleep(VLM["retry_backoff_sec"])
    raise VLMError(f"VLM call failed for {image_path}: {last_error}")


def write_result(conn, frame_id, digest, result, model, overwrite=True):
    """Persist one frame's cache row and detections in a single transaction.

    ``caption`` is the deterministic display text; the model sentence is kept
    in ``raw_caption`` so search and debugging retain the original prose.
    """
    zone_row = conn.execute(ZONE_QUERY, (frame_id,)).fetchone()
    zone = zone_row["zone"] if zone_row is not None else None
    caption = build_caption(
        [
            (detection.kind, detection.label, detection.color)
            for detection in result.detections
        ],
        zone,
    )
    cache_row = {
        "content_hash": digest,
        "frame_id": frame_id,
        "caption": caption.text,
        "raw_caption": result.caption,
        "objects_json": caption_objects_json(caption),
        "model": model,
        "response_json": _response_json(result),
    }
    detection_rows = [
        {
            "frame_id": frame_id,
            "kind": detection.kind,
            "label": detection.label,
            "color": detection.color,
            "bbox": bbox_to_text(detection.bbox),
            "conf": detection.conf,
            "caption": caption.text,
        }
        for detection in result.detections
    ]
    with conn:
        conn.execute(
            "DELETE FROM vlm_cache WHERE frame_id = ? AND content_hash <> ?",
            (frame_id, digest),
        )
        conn.execute(INSERT_CACHE if overwrite else INSERT_CACHE_IF_NEW, cache_row)
        conn.execute("DELETE FROM detections WHERE frame_id = ?", (frame_id,))
        conn.executemany(INSERT_DETECTION, detection_rows)


def _response_json(result):
    payload = {
        "caption": result.caption,
        "detections": [
            {
                "kind": detection.kind,
                "label": detection.label,
                "color": detection.color,
                "bbox": list(detection.bbox) if detection.bbox else None,
                "conf": detection.conf,
            }
            for detection in result.detections
        ],
    }
    return json.dumps(payload)


def run_leg(conn, leg_id, detector, data_dir=DATA_DIR, limit=None, force=False,
            pacing_sec=None, sleep=time.sleep, model=None):
    if pacing_sec is None:
        pacing_sec = 60 / VLM["requests_per_minute"]
    model = model or active_model()
    frame_rows = conn.execute(FRAME_QUERY, (leg_id,)).fetchall()
    if not frame_rows:
        raise VLMError(f"no frames for leg {leg_id} — run scripts.ingest_frames first")

    data_dir = Path(data_dir)
    stats = {"frames": len(frame_rows), "cached": 0, "calls": 0, "failed": 0}
    for frame in frame_rows:
        if limit is not None and stats["calls"] >= limit:
            break
        image_path = data_dir / frame["image_path"]
        if not image_path.exists():
            raise VLMError(f"frame image missing: {image_path} — run scripts.ingest_frames")
        digest = content_hash(image_path)

        cached = conn.execute(SELECT_CACHE, (digest,)).fetchone()
        if cached is not None and not force:
            stats["cached"] += 1
            if conn.execute(SELECT_FRAME_CACHE, (frame["id"],)).fetchone():
                continue
            # Same content as an earlier frame: reuse the cached response, no call.
            write_result(
                conn, frame["id"], digest,
                parse_vlm_response(cached["response_json"]), model,
                overwrite=False,
            )
            continue

        if stats["calls"]:
            sleep(pacing_sec)
        try:
            result = call_with_retries(detector, image_path, sleep=sleep)
        except VLMError as exc:
            stats["failed"] += 1
            print(f"leg {leg_id}: {frame['image_path']}: FAILED — {exc}", file=sys.stderr)
            continue
        stats["calls"] += 1
        write_result(conn, frame["id"], digest, result, model, overwrite=True)
    return stats


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Caption and detect objects in extracted frames with a vision model."
    )
    parser.add_argument("--leg", choices=sorted(LEGS), help="only process one leg")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    parser.add_argument("--limit", type=int, help="process only the first N uncached frames")
    parser.add_argument("--force", action="store_true", help="re-call the model and overwrite cached rows")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    api_key = load_api_key()
    if not api_key:
        env_name = KEY_ENV[VLM["provider"]]
        print(
            f"{env_name} not set — create .env with {env_name}=... (see README)",
            file=sys.stderr,
        )
        return 1
    try:
        detector = build_detector(api_key)
    except VLMError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    leg_ids = [args.leg] if args.leg else list(LEGS)
    failures = 0
    for leg_id in leg_ids:
        try:
            stats = run_leg(
                conn, leg_id, detector, args.data_dir,
                limit=args.limit, force=args.force,
            )
        except VLMError as exc:
            failures += 1
            print(f"leg {leg_id}: FAILED — {exc}", file=sys.stderr)
            continue
        if stats["failed"]:
            failures += 1
        print(
            f"leg {leg_id}: {stats['frames']} frames, {stats['cached']} cached, "
            f"{stats['calls']} calls"
            + (f", {stats['failed']} failed" if stats["failed"] else "")
        )
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
