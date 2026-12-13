import json
from pathlib import Path

from app.config import ENTITY_MERGE, EXPERIMENTS, FPS
from app.db import connect, init_db
from app.perception import Detection, PerceptionResult
from scripts.ingest_frames import build_frame, upsert_frames
from scripts.run_experiments import (
    ExperimentError,
    build_merge_rows,
    choose_fps,
    count_target_persons,
    main,
    measure_rate,
    merge_rows_from_detections,
)
from scripts.run_vlm import run_leg


def _detection(offset, detection_id):
    return {
        "detection_id": detection_id,
        "frame_id": detection_id,
        "kind": "person",
        "label": "person",
        "color": "black",
        "conf": 0.9,
        "zone": "basement_exit",
        "video_offset": offset,
        "seconds": offset,
    }


def _seed_merge_db(conn):
    frames = [build_frame("B", index) for index in range(35)]
    upsert_frames(conn, frames)
    for index in (0, 1, 2, 3, 4, 32, 33):
        frame_id = conn.execute(
            "SELECT id FROM frames WHERE leg = 'B' AND video_offset = ?",
            (index / 2,),
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO detections "
            "(frame_id, kind, label, color, bbox, conf, caption) "
            "VALUES (?, 'person', 'person', 'black', NULL, 0.9, 'caption')",
            (frame_id,),
        )
    conn.commit()


class FakeDetector:
    """Flags the leg C 2 fps frame at 8.5 s only."""

    def detect(self, image_path):
        if Path(image_path).name == "C_0017.jpg":
            return PerceptionResult(
                "A person crosses the gate.",
                (Detection("person", "person", "black", None, 0.9),),
            )
        return PerceptionResult("Empty scene.", ())


def _seed_rate_dir(tmp_path, fps, count):
    data_dir = tmp_path / f"fps{fps}"
    conn = connect(data_dir / "droneops.db")
    init_db(conn)
    frames = [build_frame("C", index, fps) for index in range(count)]
    upsert_frames(conn, frames)
    for index, frame in enumerate(frames):
        image = data_dir / frame["image_path"]
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b"\xff\xd8" + str(index).encode())
    return conn, data_dir


def test_count_target_persons():
    def detection(kind, offset):
        return {"kind": kind, "video_offset": offset}

    window = (8.25, 8.75)
    assert count_target_persons([detection("person", 8.5)], window) == 1
    assert count_target_persons([detection("person", 8.0)], window) == 0
    assert count_target_persons([detection("vehicle", 8.5)], window) == 0
    assert count_target_persons([], window) == 0


def test_choose_fps():
    def row(fps, leg, caught):
        return {"fps": fps, "leg": leg, "caught": caught}

    rates = (1, 2, 4)
    expected = [
        row(1, "B", True), row(1, "C", False),
        row(2, "B", True), row(2, "C", True),
        row(4, "B", True), row(4, "C", True),
    ]
    assert choose_fps(expected, rates) == 2

    all_caught = [row(fps, leg, True) for fps in rates for leg in ("B", "C")]
    assert choose_fps(all_caught, rates) == 1

    only_four = [
        row(1, "B", False), row(1, "C", False),
        row(2, "B", False), row(2, "C", False),
        row(4, "B", True), row(4, "C", True),
    ]
    assert choose_fps(only_four, rates) == 4

    nothing = [row(fps, leg, False) for fps in rates for leg in ("B", "C")]
    assert choose_fps(nothing, rates) == FPS


def test_merge_counts():
    offsets = (0, 0.5, 1.0, 1.5, 2.0, 16.0, 16.5)
    detections = [_detection(offset, index + 1) for index, offset in enumerate(offsets)]
    rows = merge_rows_from_detections(
        detections, EXPERIMENTS["merge"], ENTITY_MERGE
    )
    counts = {
        (row["target"], row["strategy"]): (row["entities"], row["visits"])
        for row in rows
    }
    assert counts[("sustained person", "stateless")] == (5, 5)
    assert counts[("sustained person", "stateful")] == (1, 1)
    assert counts[("brief person", "stateless")] == (2, 2)
    assert counts[("brief person", "stateful")] == (1, 1)
    assert counts[("all person detections", "stateless")] == (7, 7)
    assert counts[("all person detections", "stateful")] == (2, 2)

    assert [(row["target"], row["strategy"]) for row in rows] == [
        ("sustained person", "stateless"),
        ("sustained person", "stateful"),
        ("brief person", "stateless"),
        ("brief person", "stateful"),
        ("all person detections", "stateless"),
        ("all person detections", "stateful"),
    ]


def test_fps_without_key_exits(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "scripts.run_experiments.load_api_key", lambda: None
    )
    assert main(["--experiment", "all", "--data-dir", str(tmp_path)]) == 1


def test_merge_only_needs_no_key(tmp_path):
    db_path = tmp_path / "droneops.db"
    conn = connect(db_path)
    init_db(conn)
    _seed_merge_db(conn)
    conn.close()

    assert main(["--experiment", "merge", "--data-dir", str(tmp_path)]) == 0

    conn = connect(db_path)
    rows = conn.execute(
        "SELECT experiment, result_json FROM experiment_results"
    ).fetchall()
    assert [row["experiment"] for row in rows] == ["merge"]
    payload = json.loads(rows[0]["result_json"])
    assert payload["rows"][0] == {
        "leg": "B",
        "target": "sustained person",
        "strategy": "stateless",
        "entities": 5,
        "visits": 5,
    }
    assert conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0] == 7
    conn.close()


def test_merge_results_are_idempotent(tmp_path):
    db_path = tmp_path / "droneops.db"
    conn = connect(db_path)
    init_db(conn)
    _seed_merge_db(conn)
    conn.close()

    assert main(["--experiment", "merge", "--data-dir", str(tmp_path)]) == 0
    conn = connect(db_path)
    first = conn.execute(
        "SELECT result_json FROM experiment_results WHERE experiment = 'merge'"
    ).fetchone()["result_json"]
    conn.close()

    assert main(["--experiment", "merge", "--data-dir", str(tmp_path)]) == 0
    conn = connect(db_path)
    rows = conn.execute(
        "SELECT result_json FROM experiment_results WHERE experiment = 'merge'"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["result_json"] == first
    conn.close()


def test_build_merge_rows_errors_without_detections(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)
    try:
        try:
            build_merge_rows(conn, EXPERIMENTS["merge"], ENTITY_MERGE)
        except ExperimentError as exc:
            assert "no detections rows" in str(exc)
        else:
            raise AssertionError("expected ExperimentError")
    finally:
        conn.close()


def test_fps_measurement_with_fake_detector(tmp_path):
    conn_one, dir_one = _seed_rate_dir(tmp_path, 1, 12)
    try:
        run_leg(
            conn_one, "C", FakeDetector(), dir_one,
            pacing_sec=0, sleep=lambda _: None,
        )
        one = measure_rate(conn_one, "C", 1)
    finally:
        conn_one.close()

    conn_two, dir_two = _seed_rate_dir(tmp_path, 2, 23)
    try:
        run_leg(
            conn_two, "C", FakeDetector(), dir_two,
            pacing_sec=0, sleep=lambda _: None,
        )
        two = measure_rate(conn_two, "C", 2)
    finally:
        conn_two.close()

    assert one == {
        "leg": "C", "fps": 1, "frames": 12, "vlm_calls": 12,
        "person_detections": 0, "caught": False,
        "target": "sub-second person",
    }
    assert two["frames"] == 23
    assert two["vlm_calls"] == 23
    assert two["person_detections"] == 1
    assert two["caught"] is True
