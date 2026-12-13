"""Offline frame ingestion for the drone security analyst agent.

Usage: python -m scripts.ingest_frames [--leg A|B|C] [--data-dir DIR]
       [--clips-dir DIR] [--force]
"""

from __future__ import annotations

import argparse
import filecmp
import math
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import imageio_ffmpeg

from app.config import (
    ANCHOR_DATE,
    CLIPS_DIR,
    DATA_DIR,
    FPS,
    FRAME_JPEG_Q,
    LEGS,
    THUMB_JPEG_Q,
    THUMB_WIDTH,
)
from app.db import connect, init_db

INSERT_SQL = """
INSERT INTO frames (leg, ts, video_offset, image_path, thumb_path)
VALUES (:leg, :ts, :video_offset, :image_path, :thumb_path)
ON CONFLICT(leg, video_offset) DO UPDATE SET
    ts = excluded.ts,
    image_path = excluded.image_path,
    thumb_path = excluded.thumb_path
"""


class IngestError(Exception):
    pass


def expected_frame_count(duration_sec, fps=FPS):
    return math.ceil(duration_sec * fps)


def frame_timestamp(clock_start, index, fps=FPS, anchor_date=ANCHOR_DATE):
    base = datetime.fromisoformat(f"{anchor_date}T{clock_start}+00:00")
    moment = base + timedelta(seconds=index / fps)
    return f"{moment:%Y-%m-%dT%H:%M:%S}.{moment.microsecond // 1000:03d}Z"


def build_frame(leg_id, index, fps=FPS):
    leg = LEGS[leg_id]
    name = f"{leg_id}_{index:04d}.jpg"
    return {
        "leg": leg_id,
        "ts": frame_timestamp(leg["clock_start"], index, fps),
        "video_offset": index / fps,
        "image_path": f"frames/{leg_id}/{name}",
        "thumb_path": f"thumbnails/{leg_id}/{name}",
    }


def probe_duration(clip_path):
    try:
        _, seconds = imageio_ffmpeg.count_frames_and_secs(str(clip_path))
    except Exception as exc:
        raise IngestError(f"cannot probe clip: {exc}") from exc
    return float(seconds)


def copy_video(src, dst, force=False):
    if not force and dst.exists() and filecmp.cmp(src, dst, shallow=False):
        return "skipped"
    shutil.copy2(src, dst)
    return "copied"


def extract_frames(src, frames_dir, thumbs_dir, leg_id, fps=FPS):
    for directory in (frames_dir, thumbs_dir):
        for stale in directory.glob(f"{leg_id}_*.jpg"):
            stale.unlink()

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-filter_complex",
        f"[0:v]fps={fps},split=2[f][t];[t]scale={THUMB_WIDTH}:-2[tt]",
        "-map", "[f]", "-start_number", "0", "-q:v", str(FRAME_JPEG_Q),
        str(frames_dir / f"{leg_id}_%04d.jpg"),
        "-map", "[tt]", "-start_number", "0", "-q:v", str(THUMB_JPEG_Q),
        str(thumbs_dir / f"{leg_id}_%04d.jpg"),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        tail = " | ".join(result.stderr.strip().splitlines()[-3:])
        raise IngestError(f"ffmpeg failed ({result.returncode}): {tail}")

    frames = sorted(frames_dir.glob(f"{leg_id}_*.jpg"))
    thumbs = sorted(thumbs_dir.glob(f"{leg_id}_*.jpg"))
    return frames, thumbs


def ingest_leg(leg_id, data_dir=DATA_DIR, clips_dir=CLIPS_DIR, force=False, fps=FPS):
    leg = LEGS[leg_id]
    src = Path(clips_dir) / leg["source_clip"]
    if not src.exists():
        raise IngestError(f"source clip not found: {src}")
    if src.stat().st_size == 0:
        raise IngestError(f"source clip is empty: {src}")

    duration = probe_duration(src)
    if abs(duration - leg["duration_sec"]) > 0.1:
        raise IngestError(
            f"duration mismatch: probed {duration:.3f}s, config "
            f"{leg['duration_sec']:.3f}s — update app/config.py"
        )

    data_dir = Path(data_dir)
    videos_dir = data_dir / "videos"
    frames_dir = data_dir / "frames" / leg_id
    thumbs_dir = data_dir / "thumbnails" / leg_id
    for directory in (videos_dir, frames_dir, thumbs_dir):
        directory.mkdir(parents=True, exist_ok=True)

    video_status = copy_video(src, videos_dir / leg["video_file"], force=force)
    frames, thumbs = extract_frames(src, frames_dir, thumbs_dir, leg_id, fps=fps)

    expected = expected_frame_count(leg["duration_sec"], fps)
    if abs(len(frames) - expected) > 1:
        raise IngestError(
            f"expected ~{expected} frames for {leg['duration_sec']:.2f}s at {fps} fps, "
            f"extracted {len(frames)}"
        )
    if len(thumbs) != len(frames):
        raise IngestError(f"thumbnail count {len(thumbs)} != frame count {len(frames)}")

    rows = [build_frame(leg_id, index, fps) for index in range(len(frames))]
    summary = {
        "leg": leg_id,
        "frames": len(frames),
        "thumbs": len(thumbs),
        "video": video_status,
        "duration": duration,
    }
    return summary, rows


def upsert_frames(conn, rows):
    conn.executemany(INSERT_SQL, rows)
    conn.commit()


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("fps must be >= 1")
    return number


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Extract frames and thumbnails from the patrol clips."
    )
    parser.add_argument("--leg", choices=sorted(LEGS), help="only ingest one leg")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="output data directory")
    parser.add_argument("--clips-dir", type=Path, default=CLIPS_DIR, help="source clips directory")
    parser.add_argument(
        "--fps", type=positive_int, default=FPS, help="sampling rate (default: %(default)s)"
    )
    parser.add_argument("--force", action="store_true", help="re-copy videos and re-extract frames")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    leg_ids = [args.leg] if args.leg else list(LEGS)
    failures = 0
    for leg_id in leg_ids:
        try:
            summary, rows = ingest_leg(
                leg_id, args.data_dir, args.clips_dir, force=args.force, fps=args.fps
            )
            upsert_frames(conn, rows)
        except IngestError as exc:
            failures += 1
            print(f"leg {leg_id}: FAILED — {exc}", file=sys.stderr)
            continue
        print(
            f"leg {leg_id}: {summary['frames']} frames, {summary['thumbs']} thumbs, "
            f"video {summary['video']}, {summary['duration']:.2f}s"
        )
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
