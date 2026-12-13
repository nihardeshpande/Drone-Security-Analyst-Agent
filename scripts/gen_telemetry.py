"""Generate simulated telemetry per leg, joined to frames by timestamp.

Usage: python -m scripts.gen_telemetry [--leg A|B|C] [--data-dir DIR] [--force]
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from app.config import DATA_DIR, LEGS, SITE_SPAN_M, TELEMETRY
from app.db import connect, init_db

FRAME_QUERY = "SELECT id, ts, video_offset FROM frames WHERE leg = ? ORDER BY video_offset"

# Telemetry is sampled at ~1 Hz: only whole-second frame offsets are used.
WHOLE_SECOND_TOLERANCE = 0.01
SAMPLE_INTERVAL_S = 1.0

INSERT_SQL = """
INSERT INTO telemetry (leg, ts, x, y, lat, lon, altitude, battery, speed, zone)
VALUES (:leg, :ts, :x, :y, :lat, :lon, :altitude, :battery, :speed, :zone)
ON CONFLICT(leg, ts) DO UPDATE SET
    x = excluded.x,
    y = excluded.y,
    lat = excluded.lat,
    lon = excluded.lon,
    altitude = excluded.altitude,
    battery = excluded.battery,
    speed = excluded.speed,
    zone = excluded.zone
"""


class TelemetryError(Exception):
    pass


def _validate_waypoints(waypoints, key):
    if not waypoints:
        raise ValueError(f"{key}: waypoints must be non-empty")
    for previous, current in zip(waypoints, waypoints[1:]):
        if current[0] <= previous[0]:
            raise ValueError(f"{key}: waypoints must be strictly increasing by t")
    if waypoints[0][0] > 0.0:
        raise ValueError(f"{key}: waypoints must start at t <= 0.0")


def interp(waypoints, t, key="waypoints"):
    """Piecewise-linear interpolation over (t, value) pairs, clamped at both ends."""
    _validate_waypoints(waypoints, key)
    if t <= waypoints[0][0]:
        return waypoints[0][1]
    if t >= waypoints[-1][0]:
        return waypoints[-1][1]
    for (t0, v0), (t1, v1) in zip(waypoints, waypoints[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return waypoints[-1][1]


def interp_path(waypoints, t, key="path"):
    """Interpolate (t, x, y) path waypoints, returning (x, y)."""
    for waypoint in waypoints:
        if len(waypoint) != 3:
            raise ValueError(f"{key}: path waypoints must be (t, x, y) triples")
    xs = [(waypoint[0], waypoint[1]) for waypoint in waypoints]
    ys = [(waypoint[0], waypoint[2]) for waypoint in waypoints]
    return interp(xs, t, key), interp(ys, t, key)


def speed_at(scenario, t):
    """Derived speed (m/s) from the path: chord over the previous second.

    The first sample uses the first path segment's rate so every row has a
    deterministic speed without a second interpolation pass.
    """
    path = scenario["path"]
    if len(path) < 2:
        return 0.0
    if t <= 0.0:
        (t0, x0, y0), (t1, x1, y1) = path[0], path[1]
        return math.hypot(x1 - x0, y1 - y0) * SITE_SPAN_M / (t1 - t0)
    previous = max(0.0, t - SAMPLE_INTERVAL_S)
    x0, y0 = interp_path(path, previous)
    x1, y1 = interp_path(path, t)
    return math.hypot(x1 - x0, y1 - y0) * SITE_SPAN_M / (t - previous)


def build_row(leg_id, ts, video_offset):
    """Pure mapping from (leg scenario, frame ts/offset) to one telemetry row."""
    leg = LEGS[leg_id]
    scenario = TELEMETRY[leg_id]
    key = f"TELEMETRY[{leg_id}]"
    x, y = interp_path(scenario["path"], video_offset, f"{key}['path']")
    return {
        "leg": leg_id,
        "ts": ts,
        "lat": None,
        "lon": None,
        "zone": leg["zone"],
        "x": round(x, 3),
        "y": round(y, 3),
        "altitude": round(
            interp(scenario["altitude"], video_offset, f"{key}['altitude']"), 3
        ),
        "battery": round(
            interp(scenario["battery"], video_offset, f"{key}['battery']"), 3
        ),
        "speed": round(speed_at(scenario, video_offset), 3),
    }


def is_whole_second(offset):
    return abs(offset - round(offset)) <= WHOLE_SECOND_TOLERANCE


def run_leg(conn, leg_id, force=False):
    frame_rows = conn.execute(FRAME_QUERY, (leg_id,)).fetchall()
    if not frame_rows:
        raise TelemetryError("no frames rows — run scripts.ingest_frames first")

    sample_rows = [
        frame for frame in frame_rows if is_whole_second(frame["video_offset"])
    ]
    if not sample_rows:
        raise TelemetryError("no whole-second frames — check the ingest fps")

    rows = [
        build_row(leg_id, frame["ts"], frame["video_offset"])
        for frame in sample_rows
    ]
    keep = {row["ts"] for row in rows}
    with conn:
        if force:
            conn.execute("DELETE FROM telemetry WHERE leg = ?", (leg_id,))
        conn.executemany(INSERT_SQL, rows)
        stale = [
            row["ts"]
            for row in conn.execute(
                "SELECT ts FROM telemetry WHERE leg = ?", (leg_id,)
            )
            if row["ts"] not in keep
        ]
        if stale:
            conn.executemany(
                "DELETE FROM telemetry WHERE leg = ? AND ts = ?",
                [(leg_id, ts) for ts in stale],
            )

    written = conn.execute(
        "SELECT COUNT(*) FROM telemetry WHERE leg = ?", (leg_id,)
    ).fetchone()[0]
    if written != len(sample_rows):
        raise TelemetryError(
            f"row count mismatch: expected {len(sample_rows)}, wrote {written}"
        )
    return written


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate simulated telemetry rows from the leg scenarios."
    )
    parser.add_argument("--leg", choices=sorted(LEGS), help="only generate one leg")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    parser.add_argument("--force", action="store_true", help="delete and regenerate the leg's rows")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    leg_ids = [args.leg] if args.leg else list(LEGS)
    failures = 0
    for leg_id in leg_ids:
        try:
            count = run_leg(conn, leg_id, force=args.force)
        except (TelemetryError, ValueError) as exc:
            failures += 1
            print(f"leg {leg_id}: FAILED — {exc}", file=sys.stderr)
            continue
        print(f"leg {leg_id}: {count} telemetry rows")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
