"""Generate simulated telemetry per leg, joined to frames by timestamp.

Usage: python -m scripts.gen_telemetry [--leg A|B|C] [--data-dir DIR] [--force]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.config import DATA_DIR, LEGS, TELEMETRY
from app.db import connect, init_db

FRAME_QUERY = "SELECT id, ts, video_offset FROM frames WHERE leg = ? ORDER BY video_offset"

INSERT_SQL = """
INSERT INTO telemetry (leg, ts, x, y, lat, lon, altitude, battery, zone)
VALUES (:leg, :ts, :x, :y, :lat, :lon, :altitude, :battery, :zone)
ON CONFLICT(leg, ts) DO UPDATE SET
    x = excluded.x,
    y = excluded.y,
    lat = excluded.lat,
    lon = excluded.lon,
    altitude = excluded.altitude,
    battery = excluded.battery,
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


def build_row(leg_id, ts, video_offset):
    """Pure mapping from (leg scenario, frame ts/offset) to one telemetry row."""
    leg = LEGS[leg_id]
    scenario = TELEMETRY[leg_id]
    row = {"leg": leg_id, "ts": ts, "lat": None, "lon": None, "zone": leg["zone"]}
    if leg["kind"] == "drone":
        key = f"TELEMETRY[{leg_id}]"
        x, y = interp_path(scenario["path"], video_offset, f"{key}['path']")
        row.update(
            x=round(x, 3),
            y=round(y, 3),
            altitude=round(interp(scenario["altitude"], video_offset, f"{key}['altitude']"), 3),
            battery=round(interp(scenario["battery"], video_offset, f"{key}['battery']"), 3),
        )
    else:
        row["x"], row["y"] = scenario["camera_pos"]
        row["altitude"] = None
        row["battery"] = None
    return row


def run_leg(conn, leg_id, force=False):
    frame_rows = conn.execute(FRAME_QUERY, (leg_id,)).fetchall()
    if not frame_rows:
        raise TelemetryError("no frames rows — run scripts.ingest_frames first")

    rows = [
        build_row(leg_id, frame["ts"], frame["video_offset"])
        for frame in frame_rows
    ]
    with conn:
        if force:
            conn.execute("DELETE FROM telemetry WHERE leg = ?", (leg_id,))
        conn.executemany(INSERT_SQL, rows)

    written = conn.execute(
        "SELECT COUNT(*) FROM telemetry WHERE leg = ?", (leg_id,)
    ).fetchone()[0]
    if written != len(frame_rows):
        raise TelemetryError(f"row count mismatch: expected {len(frame_rows)}, wrote {written}")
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
