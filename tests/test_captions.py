import json
import random

import pytest

from app.captions import build_caption, objects_json
from app.config import CAPTION, LEGS
from app.db import connect, init_db
from app.search import frame_at, search_free_text
from scripts.build_captions import CaptionBuildError, build_captions, main
from scripts.build_search_index import build_index
from scripts.ingest_frames import build_frame, upsert_frames


def det(kind, label, color=None):
    return (kind, label, color)


def _caption(detections, zone="main_gate"):
    return build_caption(detections, zone).text


def test_vehicle_label_canonicalisation():
    caption = build_caption(
        [
            det("vehicle", "car", "white"),
            det("vehicle", "sedan", "white"),
            det("vehicle", "suv", "white"),
            det("vehicle", "pickup", "white"),
        ],
        "main_gate",
    )
    assert caption.text == "Several white cars at the main gate."
    assert len(caption.objects) == 1
    assert caption.objects[0].label == "car"
    assert caption.objects[0].count == 3

    assert _caption([det("vehicle", "van", "white")]) == "One white van at the main gate."
    assert _caption([det("vehicle", "trailer", "black")]) == "One black truck at the main gate."
    assert _caption([det("vehicle", "bus", "blue")]) == "One blue vehicle at the main gate."


def test_color_canonicalisation():
    grey = build_caption(
        [det("vehicle", "car", "gray"), det("vehicle", "sedan", "grey")], "main_gate"
    )
    assert grey.text == "Two grey cars at the main gate."
    assert grey.objects[0].color == "grey"

    dark = build_caption(
        [det("vehicle", "car", "dark"), det("vehicle", "car", "black")], "main_gate"
    )
    assert dark.text == "Two black cars at the main gate."

    unknown = build_caption(
        [det("vehicle", "car", None), det("vehicle", "car", "mauve")], "main_gate"
    )
    assert unknown.text == "Two cars at the main gate."
    assert unknown.objects[0].color is None


def test_person_canonicalisation():
    caption = build_caption(
        [
            det("person", "worker", "orange"),
            det("person", "person", "black"),
            det("person", "man", "black"),
            det("person", "pedestrian", None),
        ],
        "main_gate",
    )
    assert caption.text == "Several people and one worker at the main gate."
    assert [obj.label for obj in caption.objects] == ["person", "worker"]
    assert all(obj.color is None for obj in caption.objects)


def test_exact_grammar():
    assert _caption(
        [det("vehicle", "sedan", "black"), det("person", "person", "black")],
        "basement_exit",
    ) == "One black car at the basement exit; one person."
    assert _caption(
        [det("vehicle", "car", "white"), det("vehicle", "car", "white")],
        "basement_exit",
    ) == "Two white cars at the basement exit."
    assert _caption(
        [det("vehicle", "car", "white")] * 3, "basement_exit"
    ) == "Several white cars at the basement exit."
    assert _caption(
        [
            det("vehicle", "suv", "white"),
            det("vehicle", "truck", "black"),
            det("person", "worker", "orange"),
        ],
        "main_gate",
    ) == "One white car and one black truck at the main gate; one worker."
    assert _caption([], "main_gate") == "No clearly visible objects at the main gate."
    assert _caption([det("vehicle", "car", "black")], None) == "One black car in view."


def test_empty_and_zero():
    caption = build_caption([], "main_gate")
    assert caption.text == "No clearly visible objects at the main gate."
    assert caption.objects == ()
    assert objects_json(caption) == "[]"


def test_object_order_and_text():
    caption = build_caption(
        [
            det("person", "worker", "orange"),
            det("vehicle", "truck", "black"),
            det("vehicle", "car", "white"),
            det("person", "person", "black"),
        ],
        "main_gate",
    )
    assert [obj.text for obj in caption.objects] == [
        "white car",
        "black truck",
        "person",
        "worker",
    ]
    assert [obj.count for obj in caption.objects] == [1, 1, 1, 1]
    assert all(obj.kind in ("vehicle", "person") for obj in caption.objects)


def test_determinism():
    detections = [
        det("vehicle", "car", "white"),
        det("vehicle", "truck", "black"),
        det("person", "person", "black"),
        det("vehicle", "sedan", "white"),
    ]
    first = build_caption(detections, "basement_exit")
    shuffled = detections[:]
    random.Random(7).shuffle(shuffled)
    second = build_caption(shuffled, "basement_exit")
    assert first == second
    assert objects_json(first) == objects_json(second)


def test_word_cap():
    detections = [
        det("vehicle", "car", color)
        for color in CAPTION["color_order"]
    ]
    caption = build_caption(detections, "main_gate")
    assert len(caption.text.split()) <= CAPTION["max_words"]
    assert caption.text.endswith(".")
    assert caption.text.count(".") == 1


def test_single_sentence_and_no_model_ese():
    sets = [
        [],
        [det("vehicle", "car", "black")],
        [det("vehicle", "sedan", "white"), det("person", "person", None)],
        [det("vehicle", "truck", "black"), det("person", "worker", "orange")],
        [det("vehicle", "car", color) for color in CAPTION["color_order"]],
    ]
    banned = ("aerial", "overhead", "perspective", "captures", "shows")
    for detections in sets:
        text = _caption(detections)
        assert text.count(".") == 1
        assert text.endswith(".")
        assert "!" not in text and "?" not in text and "\n" not in text
        assert not any(word in text.lower() for word in banned)


def test_objects_json():
    caption = build_caption(
        [det("vehicle", "sedan", "black"), det("person", "person", "black")],
        "basement_exit",
    )
    parsed = json.loads(objects_json(caption))
    assert parsed == [
        {
            "kind": "vehicle",
            "label": "car",
            "color": "black",
            "count": 1,
            "text": "black car",
        },
        {
            "kind": "person",
            "label": "person",
            "color": None,
            "count": 1,
            "text": "person",
        },
    ]


def _seed(tmp_path, with_captions=True):
    data_dir = tmp_path / "data"
    conn = connect(data_dir / "droneops.db")
    init_db(conn)
    upsert_frames(
        conn,
        [build_frame("A", 0), build_frame("A", 1), build_frame("B", 0)],
    )
    frames = {
        (row["leg"], row["video_offset"]): row
        for row in conn.execute("SELECT * FROM frames")
    }
    for row in frames.values():
        conn.execute(
            "INSERT INTO telemetry (leg, ts, x, y, zone) VALUES (?, ?, 0.5, 0.5, ?)",
            (row["leg"], row["ts"], LEGS[row["leg"]]["zone"]),
        )

    if with_captions:
        _add_caption(
            conn,
            frames[("A", 0.0)]["id"],
            "A black sedan drives past parked cars.",
            [("vehicle", "sedan", "black")],
        )
        _add_caption(
            conn,
            frames[("A", 0.5)]["id"],
            "A person walks along the sidewalk.",
            [("person", "person", "black")],
        )
        _add_caption(
            conn,
            frames[("B", 0.0)]["id"],
            "An empty basement exit.",
            [],
        )
    conn.commit()
    return conn, data_dir


def _add_caption(conn, frame_id, raw, detections):
    conn.execute(
        "INSERT INTO vlm_cache (content_hash, frame_id, caption, model, response_json) "
        "VALUES (?, ?, ?, 'test', '{}')",
        (f"hash-{frame_id}", frame_id, raw),
    )
    for kind, label, color in detections:
        conn.execute(
            "INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption) "
            "VALUES (?, ?, ?, ?, NULL, 0.9, ?)",
            (frame_id, kind, label, color, raw),
        )


def _cache_rows(conn):
    return [
        dict(row)
        for row in conn.execute(
            "SELECT content_hash, frame_id, caption, raw_caption, objects_json, "
            "model, response_json FROM vlm_cache ORDER BY frame_id"
        )
    ]


def _detection_rows(conn):
    return [
        dict(row)
        for row in conn.execute(
            "SELECT frame_id, kind, label, color, bbox, conf, caption "
            "FROM detections ORDER BY frame_id, label"
        )
    ]


def test_init_db_migrates_old_vlm_cache(tmp_path):
    conn = connect(tmp_path / "old.db")
    conn.execute(
        "CREATE TABLE vlm_cache ("
        "content_hash TEXT PRIMARY KEY, "
        "frame_id INTEGER NOT NULL UNIQUE, "
        "caption TEXT NOT NULL, "
        "model TEXT NOT NULL, "
        "response_json TEXT NOT NULL)"
    )
    conn.commit()

    init_db(conn)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(vlm_cache)")}
    assert {"raw_caption", "objects_json"} <= columns
    conn.close()


def test_rebuild_preserves_raw_and_writes_display(tmp_path):
    conn, _ = _seed(tmp_path)
    stats = build_captions(conn)

    assert stats["frames"] == 3
    assert stats["raw_preserved"] == 3
    rows = {
        row["frame_id"]: row
        for row in conn.execute("SELECT * FROM vlm_cache")
    }
    frames = {
        (row["leg"], row["video_offset"]): row["id"]
        for row in conn.execute("SELECT * FROM frames")
    }

    assert rows[frames[("A", 0.0)]]["raw_caption"] == (
        "A black sedan drives past parked cars."
    )
    assert rows[frames[("A", 0.0)]]["caption"] == (
        "One black car on the perimeter street."
    )
    assert rows[frames[("A", 0.5)]]["caption"] == (
        "One person on the perimeter street."
    )
    assert rows[frames[("B", 0.0)]]["caption"] == (
        "No clearly visible objects at the basement exit."
    )
    for row in rows.values():
        assert json.loads(row["objects_json"]) is not None

    detection_captions = {
        row["caption"] for row in conn.execute("SELECT caption FROM detections")
    }
    assert detection_captions == {
        "One black car on the perimeter street.",
        "One person on the perimeter street.",
    }
    conn.close()


def test_rebuild_is_idempotent(tmp_path):
    conn, _ = _seed(tmp_path)
    build_captions(conn)
    cache_before = _cache_rows(conn)
    detections_before = _detection_rows(conn)

    build_captions(conn)
    assert _cache_rows(conn) == cache_before
    assert _detection_rows(conn) == detections_before
    assert {row["raw_caption"] for row in cache_before} == {
        "A black sedan drives past parked cars.",
        "A person walks along the sidewalk.",
        "An empty basement exit.",
    }
    conn.close()


def test_rebuild_requires_captions(tmp_path):
    conn, data_dir = _seed(tmp_path, with_captions=False)
    with pytest.raises(CaptionBuildError, match="scripts.run_vlm"):
        build_captions(conn)
    conn.close()
    assert main(["--data-dir", str(data_dir)]) == 1


def test_rebuild_empty_db(tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path / "data")]) == 1
    assert "scripts.ingest_frames" in capsys.readouterr().err


def test_raw_caption_is_indexed(tmp_path):
    conn, _ = _seed(tmp_path)
    build_captions(conn)
    build_index(conn)

    # "sedan" / "walks" exist only in the raw sentence, not the display one.
    assert [row["leg"] for row in search_free_text(conn, "sedan")] == ["A"]
    assert [row["video_offset"] for row in search_free_text(conn, "walks")] == [0.5]
    assert [row["video_offset"] for row in search_free_text(conn, "black")] == [0.0]
    conn.close()


def test_frame_at(tmp_path):
    conn, _ = _seed(tmp_path)
    assert frame_at(conn, "A", 0.0)["video_offset"] == 0.0
    assert frame_at(conn, "A", 0.6)["video_offset"] == 0.5
    assert frame_at(conn, "A", 0.5)["video_offset"] == 0.5
    assert frame_at(conn, "A", 99)["video_offset"] == 0.5
    assert frame_at(conn, "A", -1) is None
    assert frame_at(conn, "Z", 0) is None
    conn.close()
