import hashlib
import sqlite3

import pytest

from app.captions import build_caption
from app.db import connect, init_db
from app.perception import Detection, PerceptionResult
from scripts import run_vlm

RESULT = PerceptionResult(
    caption="A white sedan drives past parked grey cars.",
    detections=(
        Detection("vehicle", "sedan", "white", (0.1, 0.2, 0.3, 0.4), 0.9),
        Detection("person", "person", None, None, 0.7),
    ),
)

UPDATED = PerceptionResult(
    caption="A black car reverses out of the basement.",
    detections=(
        Detection("vehicle", "car", "black", None, 0.95),
    ),
)


class FakeDetector:
    def __init__(self, result=RESULT, errors=0):
        self.result = result
        self.calls = 0
        self.errors = errors

    def detect(self, source):
        self.calls += 1
        if self.errors:
            self.errors -= 1
            raise RuntimeError("429 rate limited")
        return self.result


def _seed(tmp_path, leg="A", contents=None):
    data_dir = tmp_path / "data"
    conn = connect(data_dir / "droneops.db")
    init_db(conn)
    contents = contents or [f"frame-{index}".encode() for index in range(2)]
    for index, blob in enumerate(contents):
        rel = f"frames/{leg}/{leg}_{index:04d}.jpg"
        image = data_dir / rel
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(blob)
        conn.execute(
            "INSERT INTO frames (leg, ts, video_offset, image_path, thumb_path)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                leg,
                f"2026-06-12T07:10:{index:02d}.000Z",
                index / 2,
                rel,
                f"thumbnails/{leg}/{leg}_{index:04d}.jpg",
            ),
        )
    conn.commit()
    return conn, data_dir


def _run(conn, data_dir, detector, **kwargs):
    return run_vlm.run_leg(
        conn, "A", detector,
        data_dir=data_dir, pacing_sec=0, sleep=lambda seconds: None, **kwargs,
    )


def _row_counts(conn):
    return (
        conn.execute("SELECT COUNT(*) FROM vlm_cache").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0],
    )


def test_content_hash_stable(tmp_path):
    first = tmp_path / "a.jpg"
    second = tmp_path / "b.jpg"
    first.write_bytes(b"same bytes")
    second.write_bytes(b"same bytes")
    assert run_vlm.content_hash(first) == hashlib.sha256(b"same bytes").hexdigest()
    assert run_vlm.content_hash(first) == run_vlm.content_hash(second)
    second.write_bytes(b"other bytes")
    assert run_vlm.content_hash(first) != run_vlm.content_hash(second)


def test_schema_creates_tables(tmp_path):
    conn, _ = _seed(tmp_path)
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"frames", "vlm_cache", "detections"} <= tables
    indexes = {row["name"] for row in conn.execute("PRAGMA index_list('detections')")}
    assert "idx_detections_kind_label" in indexes
    cache_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info('vlm_cache')")
    }
    assert {"raw_caption", "objects_json"} <= cache_columns

    frame_id = conn.execute("SELECT id FROM frames LIMIT 1").fetchone()["id"]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO detections (frame_id, kind, label, conf, caption)"
            " VALUES (?, 'drone', 'quadcopter', 0.5, 'caption')",
            (frame_id,),
        )
    conn.close()


def test_full_pass_fake(tmp_path):
    conn, data_dir = _seed(tmp_path)
    stats = _run(conn, data_dir, FakeDetector())

    assert stats == {"frames": 2, "cached": 0, "calls": 2, "failed": 0}
    assert _row_counts(conn) == (2, 4)

    expected = build_caption(
        [(d.kind, d.label, d.color) for d in RESULT.detections], None
    ).text
    assert expected == "One white car in view; one person."
    captions = {row["caption"] for row in conn.execute("SELECT caption FROM vlm_cache")}
    assert captions == {expected}
    raw_captions = {
        row["raw_caption"] for row in conn.execute("SELECT raw_caption FROM vlm_cache")
    }
    assert raw_captions == {RESULT.caption}
    detection_captions = {
        row["caption"] for row in conn.execute("SELECT caption FROM detections")
    }
    assert detection_captions == {expected}
    objects = [
        row["objects_json"] for row in conn.execute("SELECT objects_json FROM vlm_cache")
    ]
    assert all(objects)

    sedan = conn.execute(
        "SELECT bbox, conf FROM detections WHERE label = 'sedan' LIMIT 1"
    ).fetchone()
    assert sedan["bbox"] == "0.100,0.200,0.300,0.400"
    assert sedan["conf"] == 0.9
    conn.close()


def test_cache_skip(tmp_path):
    conn, data_dir = _seed(tmp_path, contents=[b"only frame"])
    image = data_dir / "frames/A/A_0000.jpg"
    digest = run_vlm.content_hash(image)
    frame_id = conn.execute(
        "SELECT id FROM frames WHERE image_path = 'frames/A/A_0000.jpg'"
    ).fetchone()["id"]
    run_vlm.write_result(conn, frame_id, digest, RESULT, run_vlm.active_model())

    detector = FakeDetector(errors=99)
    stats = _run(conn, data_dir, detector, limit=1)
    assert detector.calls == 0
    assert stats["cached"] == 1
    assert stats["calls"] == 0
    conn.close()


def test_rerun_zero_calls(tmp_path):
    conn, data_dir = _seed(tmp_path)
    first_detector = FakeDetector()
    _run(conn, data_dir, first_detector)
    snapshot = sorted(
        (
            row["frame_id"], row["caption"], row["raw_caption"],
            row["objects_json"], row["content_hash"],
        )
        for row in conn.execute("SELECT * FROM vlm_cache")
    )
    detections_before = sorted(
        (row["frame_id"], row["label"], row["caption"])
        for row in conn.execute("SELECT * FROM detections")
    )

    second_detector = FakeDetector(errors=99)
    stats = _run(conn, data_dir, second_detector)
    assert second_detector.calls == 0
    assert stats["calls"] == 0
    assert stats["cached"] == 2
    assert sorted(
        (
            row["frame_id"], row["caption"], row["raw_caption"],
            row["objects_json"], row["content_hash"],
        )
        for row in conn.execute("SELECT * FROM vlm_cache")
    ) == snapshot
    assert sorted(
        (row["frame_id"], row["label"], row["caption"])
        for row in conn.execute("SELECT * FROM detections")
    ) == detections_before
    conn.close()


def test_force_overwrites(tmp_path):
    conn, data_dir = _seed(tmp_path)
    _run(conn, data_dir, FakeDetector())
    detector = FakeDetector(result=UPDATED)
    stats = _run(conn, data_dir, detector, force=True)

    assert detector.calls == 2
    assert stats["calls"] == 2
    assert _row_counts(conn) == (2, 2)
    expected = build_caption(
        [(d.kind, d.label, d.color) for d in UPDATED.detections], None
    ).text
    assert expected == "One black car in view."
    captions = {row["caption"] for row in conn.execute("SELECT caption FROM vlm_cache")}
    assert captions == {expected}
    raw_captions = {
        row["raw_caption"] for row in conn.execute("SELECT raw_caption FROM vlm_cache")
    }
    assert raw_captions == {UPDATED.caption}
    conn.close()


def test_duplicate_content_reuses_cache(tmp_path):
    conn, data_dir = _seed(tmp_path, contents=[b"identical", b"identical"])
    detector = FakeDetector()
    stats = _run(conn, data_dir, detector)

    assert detector.calls == 1
    assert stats["calls"] == 1
    assert stats["cached"] == 1
    assert _row_counts(conn) == (1, 4)
    frame_ids = {row["frame_id"] for row in conn.execute("SELECT frame_id FROM detections")}
    assert len(frame_ids) == 2
    conn.close()


def test_retry_then_success(tmp_path):
    conn, data_dir = _seed(tmp_path)
    detector = FakeDetector(errors=2)
    stats = _run(conn, data_dir, detector, limit=1)

    assert detector.calls == 3
    assert stats["calls"] == 1
    assert stats["failed"] == 0
    conn.close()


def test_permanent_error_not_retried(tmp_path):
    class NotFoundDetector:
        calls = 0

        def detect(self, source):
            self.calls += 1
            error = RuntimeError("model not found")
            error.code = 404
            raise error

    conn, data_dir = _seed(tmp_path)
    detector = NotFoundDetector()
    with pytest.raises(run_vlm.VLMError):
        run_vlm.call_with_retries(detector, data_dir / "frames/A/A_0000.jpg", sleep=lambda s: None)
    assert detector.calls == 1
    conn.close()


def test_missing_frame_image(tmp_path):
    conn, data_dir = _seed(tmp_path)
    (data_dir / "frames/A/A_0000.jpg").unlink()
    with pytest.raises(run_vlm.VLMError, match="frame image missing"):
        _run(conn, data_dir, FakeDetector())
    conn.close()


def test_load_api_key(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    env = tmp_path / "test.env"
    env.write_text(
        'OTHER=1\nGEMINI_API_KEY="abc123"\nOPENROUTER_API_KEY = sk-or-456\n'
    )
    assert run_vlm.load_api_key("gemini", env) == "abc123"
    assert run_vlm.load_api_key("openrouter", env) == "sk-or-456"
    assert run_vlm.load_api_key("gemini", tmp_path / "missing.env") is None

    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert run_vlm.load_api_key("gemini", env) == "from-env"


def test_strip_fences():
    assert run_vlm._strip_fences('```json\n{"caption": "x"}\n```') == '{"caption": "x"}'
    assert run_vlm._strip_fences('{"caption": "x"}') == '{"caption": "x"}'


def test_missing_key(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(run_vlm, "load_api_key", lambda: None)
    rc = run_vlm.main(["--data-dir", str(tmp_path / "data")])
    assert rc == 1
    assert run_vlm.KEY_ENV[run_vlm.VLM["provider"]] in capsys.readouterr().err
