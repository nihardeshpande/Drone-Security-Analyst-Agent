"""Offline Gemini Flash vision pass over ingested frames, cached in SQLite.

Usage: python -m scripts.run_vlm [--leg A|B|C] [--data-dir DIR] [--limit N] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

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

INSERT_CACHE = """
INSERT INTO vlm_cache (content_hash, frame_id, caption, model, response_json)
VALUES (:content_hash, :frame_id, :caption, :model, :response_json)
ON CONFLICT(content_hash) DO UPDATE SET
    caption = excluded.caption,
    model = excluded.model,
    response_json = excluded.response_json
"""

INSERT_CACHE_IF_NEW = """
INSERT INTO vlm_cache (content_hash, frame_id, caption, model, response_json)
VALUES (:content_hash, :frame_id, :caption, :model, :response_json)
ON CONFLICT(content_hash) DO NOTHING
"""

INSERT_DETECTION = """
INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption)
VALUES (:frame_id, :kind, :label, :color, :bbox, :conf, :caption)
"""


class VLMError(Exception):
    pass


def load_api_key(env_path=None):
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key
    env_path = Path(env_path) if env_path else ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def content_hash(image_path):
    return hashlib.sha256(Path(image_path).read_bytes()).hexdigest()


class VLMDetector:
    """Gemini Flash vision detector. The SDK is imported here only (offline script)."""

    def __init__(self, api_key, model=VLM["model"]):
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
    """Persist one frame's cache row and detections in a single transaction."""
    cache_row = {
        "content_hash": digest,
        "frame_id": frame_id,
        "caption": result.caption,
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
            "caption": result.caption,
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
            pacing_sec=None, sleep=time.sleep):
    if pacing_sec is None:
        pacing_sec = 60 / VLM["requests_per_minute"]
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
                parse_vlm_response(cached["response_json"]), VLM["model"],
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
        write_result(conn, frame["id"], digest, result, VLM["model"], overwrite=True)
    return stats


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Caption and detect objects in extracted frames with Gemini Flash."
    )
    parser.add_argument("--leg", choices=sorted(LEGS), help="only process one leg")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    parser.add_argument("--limit", type=int, help="process only the first N uncached frames")
    parser.add_argument("--force", action="store_true", help="re-call Gemini and overwrite cached rows")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    api_key = load_api_key()
    if not api_key:
        print(
            "GEMINI_API_KEY not set — create .env with GEMINI_API_KEY=... (see README)",
            file=sys.stderr,
        )
        return 1
    try:
        detector = VLMDetector(api_key)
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
