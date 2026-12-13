"""Run the feature-13 experiments: sampling rate recall vs. cost and merge strategy.

Usage: python -m scripts.run_experiments [--experiment all|fps|merge]
       [--data-dir DIR] [--scratch-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app.config import DATA_DIR, ENTITY_MERGE, EXPERIMENTS, FPS
from app.db import connect, init_db
from scripts import ingest_frames
from scripts.build_entities import bucket_color, segment, ts_seconds
from scripts.run_vlm import (
    KEY_ENV,
    VLM,
    VLMError,
    build_detector,
    load_api_key,
    run_leg,
)

DEFAULT_SCRATCH_DIR = DATA_DIR / "experiments"
BASELINE_FPS = 2
EXPERIMENT_KEYS = ("fps", "merge")

MERGE_QUERY = """
SELECT d.id AS detection_id, d.frame_id, d.kind, d.label, d.color, d.conf,
       f.leg, f.ts, f.video_offset, t.zone
FROM detections d
JOIN frames f ON f.id = d.frame_id
LEFT JOIN telemetry t ON t.leg = f.leg AND t.ts = f.ts
WHERE f.leg = ? AND d.kind = ?
ORDER BY f.video_offset, d.id
"""

UPSERT_RESULT = """
INSERT INTO experiment_results (experiment, result_json, generated_at)
VALUES (?, ?, ?)
ON CONFLICT(experiment) DO UPDATE SET
    result_json = excluded.result_json,
    generated_at = excluded.generated_at
"""


class ExperimentError(Exception):
    pass


def in_window(offset, window):
    return window[0] <= offset <= window[1]


def count_target_persons(detections, window):
    """Person detections whose video offset falls inside the target window."""
    return sum(
        1
        for detection in detections
        if detection["kind"] == "person"
        and in_window(detection["video_offset"], window)
    )


def measure_rate(conn, leg, fps):
    """Frames, VLM calls and target recall recorded in one data directory."""
    target = EXPERIMENTS["fps_targets"][leg]
    frames = conn.execute(
        "SELECT COUNT(*) FROM frames WHERE leg = ?", (leg,)
    ).fetchone()[0]
    # One cache row per unique frame content; stable across re-runs.
    calls = conn.execute(
        "SELECT COUNT(*) FROM vlm_cache c JOIN frames f ON f.id = c.frame_id "
        "WHERE f.leg = ?",
        (leg,),
    ).fetchone()[0]
    persons = conn.execute(
        "SELECT COUNT(*) FROM detections d JOIN frames f ON f.id = d.frame_id "
        "WHERE f.leg = ? AND d.kind = 'person' "
        "AND f.video_offset >= ? AND f.video_offset <= ?",
        (leg, target["window_sec"][0], target["window_sec"][1]),
    ).fetchone()[0]
    return {
        "leg": leg,
        "fps": fps,
        "frames": frames,
        "vlm_calls": calls,
        "person_detections": persons,
        "caught": persons > 0,
        "target": target["label"],
    }


def caught_by_rate(rows, rates):
    return {
        fps: {row["leg"] for row in rows if row["fps"] == fps and row["caught"]}
        for fps in rates
    }


def choose_fps(rows, rates, current_fps=FPS):
    """Lowest tested rate that catches every target caught by any tested rate."""
    caught = caught_by_rate(rows, rates)
    union = set().union(*caught.values())
    if not union:
        return current_fps
    candidates = [fps for fps in rates if caught[fps] == union]
    return min(candidates)


def build_rationale(rows, rates, decision):
    parts = []
    for fps in rates:
        rate_rows = [row for row in rows if row["fps"] == fps]
        frames = sum(row["frames"] for row in rate_rows)
        calls = sum(row["vlm_calls"] for row in rate_rows)
        missed = [row["leg"] for row in rate_rows if not row["caught"]]
        outcome = (
            "catches every target" if not missed else "misses " + ", ".join(missed)
        )
        parts.append(f"{fps} fps: {frames} frames, {calls} VLM calls, {outcome}")
    if decision == FPS and not any(row["caught"] for row in rows):
        return "; ".join(parts) + f". No target was caught; keeping {FPS} fps."
    return (
        "; ".join(parts)
        + f". {decision} fps is the lowest rate with full recall."
    )


def fps_payload(rows):
    rates = tuple(EXPERIMENTS["fps"])
    decision = choose_fps(rows, rates)
    return {
        "rows": rows,
        "decision": {
            "fps": decision,
            "rationale": build_rationale(rows, rates, decision),
        },
    }


def scratch_dir(scratch_root, fps):
    return Path(scratch_root) / f"fps{fps}"


def run_rate(leg, fps, scratch_root, detector, pacing_sec=None, sleep=time.sleep):
    """Extract, caption and measure one leg at one rate in its own scratch dir."""
    data_dir = scratch_dir(scratch_root, fps)
    exit_code = ingest_frames.main(
        ["--leg", leg, "--fps", str(fps), "--data-dir", str(data_dir)]
    )
    if exit_code != 0:
        raise ExperimentError(f"ingest failed for leg {leg} at {fps} fps")

    conn = connect(data_dir / "droneops.db")
    init_db(conn)
    try:
        stats = run_leg(
            conn, leg, detector, data_dir, pacing_sec=pacing_sec, sleep=sleep
        )
        if stats["failed"]:
            raise ExperimentError(
                f"VLM failed for {stats['failed']} frames on leg {leg} at {fps} fps"
            )
        return measure_rate(conn, leg, fps)
    finally:
        conn.close()


def run_fps_phase(detector, scratch_root, data_dir=DATA_DIR):
    """Measure the committed 2 fps baseline, then run 1/4 fps in scratch dirs."""
    rows = []
    conn = connect(Path(data_dir) / "droneops.db")
    try:
        for leg in EXPERIMENTS["legs"]:
            rows.append(measure_rate(conn, leg, BASELINE_FPS))
    finally:
        conn.close()

    for fps in EXPERIMENTS["fps"]:
        if fps == BASELINE_FPS:
            continue
        for leg in EXPERIMENTS["legs"]:
            rows.append(run_rate(leg, fps, scratch_root, detector))

    leg_order = {leg: index for index, leg in enumerate(EXPERIMENTS["legs"])}
    rows.sort(key=lambda row: (leg_order[row["leg"]], row["fps"]))
    return fps_payload(rows)


def stateful_entities(detections, entity_merge):
    """Apply the shipped zone + time-window merge to a detection list."""
    groups = defaultdict(list)
    for detection in detections:
        key = (
            detection["zone"] or "unknown",
            detection["kind"],
            bucket_color(detection["color"]),
        )
        groups[key].append(detection)

    entities = []
    for group in groups.values():
        group.sort(
            key=lambda detection: (
                detection["seconds"],
                detection["frame_id"],
                detection["detection_id"],
            )
        )
        entities.extend(
            segment(
                group,
                entity_merge["merge_gap_sec"],
                entity_merge["visit_gap_sec"],
            )
        )
    return entities


def merge_rows_from_detections(detections, merge_config, entity_merge):
    """Stateless vs stateful entity/visit counts per configured target."""
    stateful = stateful_entities(detections, entity_merge)
    targets = list(merge_config["targets"]) + [None]
    rows = []
    for target in targets:
        if target is None:
            label = f"all {merge_config['kind']} detections"
            stateless_members = detections
            stateful_members = stateful
        else:
            label = target["label"]
            stateless_members = [
                detection
                for detection in detections
                if in_window(detection["video_offset"], target["window_sec"])
            ]
            stateful_members = [
                entity
                for entity in stateful
                if in_window(
                    entity["detections"][0]["video_offset"], target["window_sec"]
                )
            ]

        rows.append(
            {
                "leg": merge_config["leg"],
                "target": label,
                "strategy": "stateless",
                "entities": len(stateless_members),
                "visits": len(stateless_members),
            }
        )
        rows.append(
            {
                "leg": merge_config["leg"],
                "target": label,
                "strategy": "stateful",
                "entities": len(stateful_members),
                "visits": sum(entity["visits"] for entity in stateful_members),
            }
        )
    return rows


def build_merge_rows(conn, merge_config, entity_merge):
    rows = conn.execute(
        MERGE_QUERY, (merge_config["leg"], merge_config["kind"])
    ).fetchall()
    if not rows:
        raise ExperimentError("no detections rows — run scripts.run_vlm first")
    detections = []
    for row in rows:
        detection = dict(row)
        detection["seconds"] = ts_seconds(detection["ts"])
        detections.append(detection)
    return merge_rows_from_detections(detections, merge_config, entity_merge)


def generated_at_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def write_results(conn, payloads, generated_at=None):
    """Store the payloads; validates each JSON string round-trips."""
    generated_at = generated_at or generated_at_now()
    encoded = {}
    for key, payload in payloads.items():
        text = json.dumps(payload, sort_keys=True)
        if json.loads(text) != payload:
            raise ExperimentError(f"{key} payload does not round-trip")
        encoded[key] = text
    with conn:
        for key in EXPERIMENT_KEYS:
            if key in encoded:
                conn.execute(UPSERT_RESULT, (key, encoded[key], generated_at))
    return generated_at


def print_fps(rows):
    print("fps  leg  frames  vlm_calls  caught")
    for row in rows:
        caught = "yes" if row["caught"] else "no"
        print(
            f"{row['fps']:<4} {row['leg']:<4} {row['frames']:<7} "
            f"{row['vlm_calls']:<10} {caught}"
        )


def print_merge(rows):
    print("merge  target                       strategy   entities  visits")
    for row in rows:
        print(
            f"       {row['target']:<28} {row['strategy']:<10} "
            f"{row['entities']:<9} {row['visits']}"
        )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the feature-13 sampling and entity-merge experiments."
    )
    parser.add_argument(
        "--experiment",
        choices=("all", "fps", "merge"),
        default="all",
        help="which experiment to run (default: all)",
    )
    parser.add_argument(
        "--data-dir", type=Path, default=DATA_DIR, help="committed data directory"
    )
    parser.add_argument(
        "--scratch-dir",
        type=Path,
        default=DEFAULT_SCRATCH_DIR,
        help="scratch directory for 1/4 fps frames (default: data/experiments)",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    data_dir = Path(args.data_dir)
    payloads = {}
    failures = 0

    detector = None
    if args.experiment in ("all", "fps"):
        api_key = load_api_key()
        if not api_key:
            print(
                f"{KEY_ENV[VLM['provider']]} not set — create .env with "
                f"{KEY_ENV[VLM['provider']]}=... (see README)",
                file=sys.stderr,
            )
            return 1
        try:
            detector = build_detector(api_key)
        except VLMError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    if args.experiment in ("all", "merge"):
        conn = connect(data_dir / "droneops.db")
        init_db(conn)
        try:
            merge_rows = build_merge_rows(conn, EXPERIMENTS["merge"], ENTITY_MERGE)
            payloads["merge"] = {"rows": merge_rows}
        except ExperimentError as exc:
            failures += 1
            print(f"merge: FAILED — {exc}", file=sys.stderr)
        finally:
            conn.close()

    if detector is not None:
        try:
            fps_payload_data = run_fps_phase(
                detector, args.scratch_dir, data_dir
            )
            payloads["fps"] = fps_payload_data
        except (ExperimentError, VLMError) as exc:
            failures += 1
            print(f"fps: FAILED — {exc}", file=sys.stderr)

    if payloads:
        conn = connect(data_dir / "droneops.db")
        init_db(conn)
        try:
            write_results(conn, payloads)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except ExperimentError as exc:
            failures += 1
            print(f"experiments: FAILED — {exc}", file=sys.stderr)
        finally:
            conn.close()

    if "fps" in payloads:
        print_fps(payloads["fps"]["rows"])
        print(
            f"decision: {payloads['fps']['decision']['fps']} fps — "
            f"{payloads['fps']['decision']['rationale']}"
        )
    if "merge" in payloads:
        print_merge(payloads["merge"]["rows"])

    if payloads:
        written = " + ".join(key for key in EXPERIMENT_KEYS if key in payloads)
        print(f"experiments: {written} written")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
