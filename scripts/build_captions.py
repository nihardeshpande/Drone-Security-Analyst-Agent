"""Rewrite cached VLM captions as deterministic display captions, offline.

Usage: python -m scripts.build_captions [--data-dir DIR]

The original model sentence is preserved in ``vlm_cache.raw_caption`` on the
first run. No VLM call, no network: the input is the cached detections and the
frame's telemetry zone.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from app.captions import build_caption, objects_json
from app.config import CAPTION, DATA_DIR
from app.db import connect, init_db


class CaptionBuildError(Exception):
    pass


FRAME_QUERY = """
SELECT f.id, f.leg, f.video_offset, v.content_hash AS cache_id, t.zone
FROM frames f
LEFT JOIN vlm_cache v ON v.frame_id = f.id
LEFT JOIN telemetry t ON t.leg = f.leg AND t.ts = f.ts
ORDER BY f.leg, f.video_offset
"""

DETECTIONS_QUERY = "SELECT kind, label, color FROM detections WHERE frame_id = ?"
UPDATE_CACHE = "UPDATE vlm_cache SET caption = ?, objects_json = ? WHERE frame_id = ?"
UPDATE_DETECTIONS = "UPDATE detections SET caption = ? WHERE frame_id = ?"


def _check_invariants(conn) -> None:
    rows = conn.execute(
        "SELECT frame_id, raw_caption, caption, objects_json FROM vlm_cache"
    ).fetchall()
    for row in rows:
        text = row["caption"] or ""
        if (
            not text
            or not text.endswith(".")
            or text.count(".") != 1
            or "!" in text
            or "?" in text
            or "\n" in text
        ):
            raise CaptionBuildError(
                f"caption invariant failed for frame {row['frame_id']}: {text!r}"
            )
        if len(text.split()) > CAPTION["max_words"]:
            raise CaptionBuildError(
                f"caption exceeds {CAPTION['max_words']} words for frame "
                f"{row['frame_id']}: {text!r}"
            )
        if row["raw_caption"] is None or row["objects_json"] is None:
            raise CaptionBuildError(
                f"missing raw_caption/objects_json for frame {row['frame_id']}"
            )


def build_captions(conn) -> dict:
    """Rewrite every cached caption in one transaction; returns run stats."""
    frames = conn.execute(FRAME_QUERY).fetchall()
    if not frames:
        raise CaptionBuildError("no frames rows — run scripts.ingest_frames first")
    missing = [row["id"] for row in frames if row["cache_id"] is None]
    if missing:
        raise CaptionBuildError(
            f"{len(missing)} frames without captions — run scripts.run_vlm first"
        )

    per_leg = Counter()
    unique = set()
    with conn:
        conn.execute("UPDATE vlm_cache SET raw_caption = caption WHERE raw_caption IS NULL")
        for frame in frames:
            detections = [
                (row["kind"], row["label"], row["color"])
                for row in conn.execute(DETECTIONS_QUERY, (frame["id"],))
            ]
            caption = build_caption(detections, frame["zone"])
            conn.execute(
                UPDATE_CACHE,
                (caption.text, objects_json(caption), frame["id"]),
            )
            conn.execute(UPDATE_DETECTIONS, (caption.text, frame["id"]))
            per_leg[frame["leg"]] += 1
            unique.add(caption.text)
        _check_invariants(conn)

    preserved = conn.execute(
        "SELECT COUNT(*) FROM vlm_cache WHERE raw_caption IS NOT NULL"
    ).fetchone()[0]
    return {
        "frames": len(frames),
        "per_leg": dict(per_leg),
        "raw_preserved": preserved,
        "unique": len(unique),
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Rewrite cached VLM captions as deterministic display captions."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        stats = build_captions(conn)
    except CaptionBuildError as exc:
        print(f"captions: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1

    print(
        f"captions: {stats['frames']} frames "
        f"(A {stats['per_leg'].get('A', 0)}, "
        f"B {stats['per_leg'].get('B', 0)}, "
        f"C {stats['per_leg'].get('C', 0)}), "
        f"{stats['raw_preserved']} raw preserved, "
        f"{stats['unique']} unique display captions"
    )
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
