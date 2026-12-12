import sqlite3

import pytest

from app.config import LEGS, LOW_BATTERY_PCT, TELEMETRY
from app.db import connect, init_db
from scripts.gen_telemetry import INSERT_SQL, build_row, interp, interp_path, main
from scripts.ingest_frames import build_frame, upsert_frames


def _seed_frames(data_dir, counts):
    conn = connect(data_dir / "droneops.db")
    init_db(conn)
    rows = []
    for leg_id, count in counts.items():
        rows.extend(build_frame(leg_id, index) for index in range(count))
    upsert_frames(conn, rows)
    conn.close()


def _run(data_dir, *extra):
    return main(["--data-dir", str(data_dir), *extra])


def _telemetry(data_dir):
    conn = sqlite3.connect(data_dir / "droneops.db")
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(row)
            for row in conn.execute("SELECT * FROM telemetry ORDER BY leg, ts")
        ]
    finally:
        conn.close()


def test_interp():
    waypoints = [(0.0, 95.0), (10.0, 65.0)]
    assert interp(waypoints, 5.0) == 80.0
    assert interp(waypoints, -1.0) == 95.0
    assert interp(waypoints, 11.0) == 65.0


def test_interp_path():
    x, y = interp_path(TELEMETRY["A"]["path"], 6.0)
    assert round(x, 3) == 0.265
    assert round(y, 3) == 0.66


def test_battery_crossing():
    battery = TELEMETRY["A"]["battery"]
    offsets = [index / 2 for index in range(49)]
    below = [t for t in offsets if interp(battery, t, "battery") < LOW_BATTERY_PCT]
    assert below[0] == 14.0
    assert below == [t for t in offsets if t >= 14.0]
    assert round(interp(battery, 13.5, "battery"), 3) == 23.875
    assert interp(battery, 14.0, "battery") == 18.0


def test_row_build_drone():
    row = build_row("A", "2026-06-12T07:10:12.000Z", 12.0)
    assert row["x"] == 0.45
    assert row["y"] == 0.5
    assert row["altitude"] == 60.0
    assert row["battery"] == 41.5
    assert row["zone"] == "perimeter_street"
    assert row["lat"] is None
    assert row["lon"] is None


def test_row_build_cctv():
    row = build_row("B", "2026-06-12T06:40:00.000Z", 0.0)
    assert row["x"] == 0.5
    assert row["y"] == 0.5
    assert row["battery"] is None
    assert row["altitude"] is None
    assert row["zone"] == "basement_exit"


def test_zone_names():
    assert {leg: LEGS[leg]["zone"] for leg in LEGS} == {
        "A": "perimeter_street",
        "B": "basement_exit",
        "C": "main_gate",
    }


@pytest.mark.parametrize(
    "waypoints",
    [
        [],
        [(1.0, 5.0), (2.0, 6.0)],
        [(0.0, 5.0), (0.0, 6.0)],
        [(1.0, 5.0), (0.0, 6.0)],
    ],
)
def test_malformed_waypoints(waypoints):
    with pytest.raises(ValueError, match="waypoints"):
        interp(waypoints, 0.0, "TELEMETRY['A']['battery']")


def test_malformed_path_triple():
    with pytest.raises(ValueError, match="triples"):
        interp_path([(0.0, 0.1), (1.0, 0.2)], 0.5, "path")


def test_schema_and_upsert(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    index_names = {row["name"] for row in conn.execute("PRAGMA index_list('telemetry')")}
    assert "idx_telemetry_leg_ts" in index_names

    row = build_row("A", "2026-06-12T07:10:00.000Z", 0.0)
    conn.executemany(INSERT_SQL, [row])
    first_id = conn.execute("SELECT id FROM telemetry").fetchone()["id"]

    updated = dict(row, battery=50.0)
    conn.executemany(INSERT_SQL, [updated])
    rows = conn.execute("SELECT * FROM telemetry").fetchall()
    assert len(rows) == 1
    assert rows[0]["id"] == first_id
    assert rows[0]["battery"] == 50.0
    conn.close()


def test_full_generation(tmp_path):
    data_dir = tmp_path / "data"
    _seed_frames(data_dir, {"A": 10, "B": 8, "C": 6})
    assert _run(data_dir) == 0
    rows = _telemetry(data_dir)
    assert len(rows) == 24

    conn = sqlite3.connect(data_dir / "droneops.db")
    try:
        unmatched = conn.execute(
            "SELECT COUNT(*) FROM frames f LEFT JOIN telemetry t "
            "ON t.leg = f.leg AND t.ts = f.ts WHERE t.id IS NULL"
        ).fetchone()[0]
        multi = conn.execute(
            "SELECT f.id FROM frames f JOIN telemetry t "
            "ON t.leg = f.leg AND t.ts = f.ts "
            "GROUP BY f.id HAVING COUNT(t.id) != 1"
        ).fetchall()
    finally:
        conn.close()
    assert unmatched == 0
    assert multi == []

    by_leg = {}
    for row in rows:
        by_leg.setdefault(row["leg"], []).append(row)
    assert {leg: len(items) for leg, items in by_leg.items()} == {"A": 10, "B": 8, "C": 6}
    assert {row["zone"] for row in by_leg["A"]} == {"perimeter_street"}
    assert {row["zone"] for row in by_leg["B"]} == {"basement_exit"}
    assert {row["zone"] for row in by_leg["C"]} == {"main_gate"}
    assert all(
        row["battery"] is not None and row["altitude"] is not None
        for row in by_leg["A"]
    )
    assert all(
        row["battery"] is None and row["altitude"] is None
        for row in by_leg["B"] + by_leg["C"]
    )
    assert all(row["lat"] is None and row["lon"] is None for row in rows)


def test_rerun_idempotent(tmp_path):
    data_dir = tmp_path / "data"
    _seed_frames(data_dir, {"A": 6, "B": 4, "C": 3})
    assert _run(data_dir) == 0
    first = _telemetry(data_dir)

    assert _run(data_dir) == 0
    assert _telemetry(data_dir) == first


def test_leg_filter(tmp_path):
    data_dir = tmp_path / "data"
    _seed_frames(data_dir, {"A": 3, "B": 3, "C": 3})
    assert _run(data_dir, "--leg", "B") == 0
    assert {row["leg"] for row in _telemetry(data_dir)} == {"B"}


def test_new_frame_added(tmp_path):
    data_dir = tmp_path / "data"
    _seed_frames(data_dir, {"A": 5})
    assert _run(data_dir, "--leg", "A") == 0
    before = {row["ts"]: row for row in _telemetry(data_dir)}

    conn = connect(data_dir / "droneops.db")
    upsert_frames(conn, [build_frame("A", 5)])
    conn.close()

    assert _run(data_dir, "--leg", "A") == 0
    after = _telemetry(data_dir)
    assert len(after) == 6
    for row in after:
        if row["ts"] in before:
            assert row == before[row["ts"]]


def test_no_frames(tmp_path, capsys):
    data_dir = tmp_path / "data"
    assert _run(data_dir) == 1
    err = capsys.readouterr().err
    assert "leg A" in err
    assert "scripts.ingest_frames" in err
    assert _telemetry(data_dir) == []


def test_invalid_leg():
    with pytest.raises(SystemExit) as excinfo:
        main(["--leg", "Z"])
    assert excinfo.value.code == 2
