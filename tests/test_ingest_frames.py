import hashlib
import math
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from app import config
from app.db import connect, init_db
from scripts.ingest_frames import (
    build_frame,
    expected_frame_count,
    frame_timestamp,
    main,
    upsert_frames,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _iso(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _query_rows(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(row)
            for row in conn.execute("SELECT * FROM frames ORDER BY leg, video_offset")
        ]
    finally:
        conn.close()


def _run(tmp_path, *extra):
    return main(["--data-dir", str(tmp_path / "data"), *extra])


def _digests(data_dir):
    files = sorted((data_dir / "frames").rglob("*.jpg")) + sorted(
        (data_dir / "thumbnails").rglob("*.jpg")
    )
    return {
        path.relative_to(data_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in files
    }


def test_expected_counts():
    assert expected_frame_count(config.LEGS["A"]["duration_sec"]) == 50
    assert expected_frame_count(config.LEGS["B"]["duration_sec"]) == 35
    assert expected_frame_count(config.LEGS["C"]["duration_sec"]) == 23


def test_row_build():
    first = build_frame("B", 0)
    assert first["ts"] == "2026-06-12T06:40:00.000Z"
    assert first["video_offset"] == 0.0
    assert first["image_path"] == "frames/B/B_0000.jpg"
    assert first["thumb_path"] == "thumbnails/B/B_0000.jpg"

    fourth = build_frame("B", 3)
    assert fourth["ts"] == "2026-06-12T06:40:01.500Z"
    assert fourth["video_offset"] == 1.5


def test_midnight_rollover():
    assert frame_timestamp("23:59:59", 4) == "2026-06-13T00:00:01.000Z"


def test_paths_posix():
    row = build_frame("A", 0)
    assert "\\" not in row["image_path"]
    assert "\\" not in row["thumb_path"]


def test_schema_and_upsert(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    index_names = {row["name"] for row in conn.execute("PRAGMA index_list('frames')")}
    assert "idx_frames_leg_ts" in index_names

    row = build_frame("A", 0)
    upsert_frames(conn, [row])
    first_id = conn.execute("SELECT id FROM frames").fetchone()["id"]

    updated = dict(row, ts="2026-06-12T07:10:00.500Z")
    upsert_frames(conn, [updated])
    rows = conn.execute("SELECT * FROM frames").fetchall()
    assert len(rows) == 1
    assert rows[0]["id"] == first_id
    assert rows[0]["ts"] == "2026-06-12T07:10:00.500Z"
    conn.close()


def test_ingest_leg_a(tmp_path):
    assert _run(tmp_path, "--leg", "A") == 0
    data_dir = tmp_path / "data"
    rows = _query_rows(data_dir / "droneops.db")

    assert {row["leg"] for row in rows} == {"A"}
    assert 49 <= len(rows) <= 51
    assert [row["video_offset"] for row in rows] == [i / 2 for i in range(len(rows))]

    for row in rows:
        image = data_dir / row["image_path"]
        thumb = data_dir / row["thumb_path"]
        assert image.read_bytes()[:2] == b"\xff\xd8"
        assert thumb.read_bytes()[:2] == b"\xff\xd8"
        assert image.stat().st_size > 0
        assert thumb.stat().st_size > 0

    source = PROJECT_ROOT / "clips" / config.LEGS["A"]["source_clip"]
    copy = data_dir / "videos" / config.LEGS["A"]["video_file"]
    assert copy.read_bytes() == source.read_bytes()

    timestamps = [_iso(row["ts"]) for row in rows]
    assert all(b > a for a, b in zip(timestamps, timestamps[1:]))


def test_rerun_idempotent(tmp_path):
    assert _run(tmp_path) == 0
    data_dir = tmp_path / "data"
    db_path = data_dir / "droneops.db"
    first_rows = _query_rows(db_path)
    first_digests = _digests(data_dir)

    assert _run(tmp_path) == 0
    second_rows = _query_rows(db_path)

    assert [row["id"] for row in second_rows] == [row["id"] for row in first_rows]
    assert [
        (row["leg"], row["video_offset"], row["ts"]) for row in second_rows
    ] == [
        (row["leg"], row["video_offset"], row["ts"]) for row in first_rows
    ]
    assert _digests(data_dir) == first_digests


def test_ingest_all_legs(tmp_path):
    assert _run(tmp_path) == 0
    data_dir = tmp_path / "data"
    counts = Counter(row["leg"] for row in _query_rows(data_dir / "droneops.db"))
    expected = {"A": 50, "B": 35, "C": 23}
    for leg_id, count in expected.items():
        assert abs(counts[leg_id] - count) <= 1
    assert len(list((data_dir / "videos").glob("*.mp4"))) == 3
    assert {config.LEGS[leg]["zone"] for leg in config.LEGS} == {
        "perimeter_street",
        "basement_exit",
        "main_gate",
    }


def test_leg_filter(tmp_path):
    assert _run(tmp_path, "--leg", "B") == 0
    data_dir = tmp_path / "data"
    assert {row["leg"] for row in _query_rows(data_dir / "droneops.db")} == {"B"}
    assert not (data_dir / "frames" / "A").exists()


def test_missing_clip(tmp_path, capsys):
    empty_clips = tmp_path / "empty_clips"
    empty_clips.mkdir()
    rc = main(
        [
            "--leg", "A",
            "--data-dir", str(tmp_path / "data"),
            "--clips-dir", str(empty_clips),
        ]
    )
    assert rc == 1
    assert "source clip not found" in capsys.readouterr().err
    assert _query_rows(tmp_path / "data" / "droneops.db") == []


def test_corrupt_clip(tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / config.LEGS["A"]["source_clip"]).write_bytes(b"")
    rc = main(
        [
            "--leg", "A",
            "--data-dir", str(tmp_path / "data"),
            "--clips-dir", str(clips),
        ]
    )
    assert rc == 1
    assert _query_rows(tmp_path / "data" / "droneops.db") == []


def test_invalid_leg():
    with pytest.raises(SystemExit) as excinfo:
        main(["--leg", "Z"])
    assert excinfo.value.code == 2


def test_invalid_fps():
    with pytest.raises(SystemExit) as excinfo:
        main(["--fps", "0"])
    assert excinfo.value.code == 2


def test_fps_override(tmp_path):
    assert _run(tmp_path, "--leg", "C", "--fps", "4") == 0
    rows = _query_rows(tmp_path / "data" / "droneops.db")
    expected = math.ceil(config.LEGS["C"]["duration_sec"] * 4)
    assert abs(len(rows) - expected) <= 1
    assert [row["video_offset"] for row in rows] == [i / 4 for i in range(len(rows))]

    timestamps = [_iso(row["ts"]) for row in rows]
    assert all(
        (later - earlier).total_seconds() == 0.25
        for earlier, later in zip(timestamps, timestamps[1:])
    )
