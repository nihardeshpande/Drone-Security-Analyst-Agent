import sqlite3

from app.db import connect, init_db
from app.search import (
    parse_chip,
    sanitize_query,
    search_by_object,
    search_by_time,
    search_free_text,
    search_frames,
)
from scripts.build_search_index import build_index, main
from scripts.ingest_frames import build_frame, upsert_frames


def _seed_frames(conn, counts):
    rows = []
    for leg_id, count in counts.items():
        rows.extend(build_frame(leg_id, index) for index in range(count))
    upsert_frames(conn, rows)


def _frame_id(conn, leg_id, index):
    return conn.execute(
        "SELECT id FROM frames WHERE leg = ? AND video_offset = ?",
        (leg_id, index / 2),
    ).fetchone()["id"]


def _add_caption(conn, frame_id, caption):
    conn.execute(
        "INSERT INTO vlm_cache (content_hash, frame_id, caption, model, response_json) "
        "VALUES (?, ?, ?, 'test', '{}')",
        (f"hash-{frame_id}", frame_id, caption),
    )


def _add_detection(conn, frame_id, kind, label, color=None):
    conn.execute(
        "INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption) "
        "VALUES (?, ?, ?, ?, NULL, 0.9, 'caption')",
        (frame_id, kind, label, color),
    )


def _add_telemetry(conn, leg_id, ts, zone):
    conn.execute(
        "INSERT INTO telemetry (leg, ts, x, y, zone) VALUES (?, ?, 0.5, 0.5, ?)",
        (leg_id, ts, zone),
    )


def _ids(rows):
    return [row["id"] for row in rows]


def _fts_rows(data_dir):
    conn = sqlite3.connect(data_dir / "droneops.db")
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT text, kind, ref_id FROM search_fts ORDER BY ref_id"
            )
        ]
    finally:
        conn.close()


def test_sanitize_query():
    assert sanitize_query("black car") == '"black" "car"'
    assert sanitize_query('NEAR(x) AND "y"') == '"near" "x" "and" "y"'
    assert sanitize_query("Truck") == '"truck"'
    assert sanitize_query("...") is None
    assert sanitize_query("") is None
    assert sanitize_query(None) is None


def test_parse_chip():
    assert parse_chip("person") == ("person", None, None)
    assert parse_chip("car:black") == ("vehicle", ["car", "sedan", "suv", "van"], ("black",))
    assert parse_chip("car:grey") == ("vehicle", ["car", "sedan", "suv", "van"], ("grey", "gray"))
    assert parse_chip("Car:Black") == ("vehicle", ["car", "sedan", "suv", "van"], ("black",))
    assert parse_chip("boat") is None
    assert parse_chip("car:mauve") is None
    assert parse_chip("") is None


def test_schema_fts(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)

    frame_indexes = {row["name"] for row in conn.execute("PRAGMA index_list('frames')")}
    detection_indexes = {
        row["name"] for row in conn.execute("PRAGMA index_list('detections')")
    }
    assert "idx_frames_leg_ts" in frame_indexes
    assert "idx_detections_kind_label" in detection_indexes

    conn.execute(
        "INSERT INTO search_fts (text, kind, ref_id) VALUES ('black car at gate', 'frame', 1)"
    )
    hit = conn.execute(
        "SELECT ref_id FROM search_fts WHERE search_fts MATCH ?", ('"black" "car"',)
    ).fetchall()
    assert [row["ref_id"] for row in hit] == [1]
    conn.close()


def test_time_path(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    _seed_frames(conn, {"A": 6, "B": 4})
    for row in conn.execute("SELECT leg, ts FROM frames").fetchall():
        _add_telemetry(conn, row["leg"], row["ts"], f"zone_{row['leg']}")
    conn.commit()

    rows = search_by_time(conn, leg="A")
    assert len(rows) == 6
    assert [row["ts"] for row in rows] == sorted(row["ts"] for row in rows)
    assert {row["zone"] for row in rows} == {"zone_A"}
    assert rows[0]["caption"] is None

    sliced = search_by_time(
        conn,
        leg="A",
        ts_from="2026-06-12T07:10:00.500Z",
        ts_to="2026-06-12T07:10:02.000Z",
    )
    assert len(sliced) == 4

    assert search_by_time(conn, ts_from="2026-06-12T09:00:00.000Z", ts_to="2026-06-12T08:00:00.000Z") == []
    assert len(search_by_time(conn)) == 10
    conn.close()


def test_object_path(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    _seed_frames(conn, {"A": 3})
    first, second, third = (_frame_id(conn, "A", index) for index in range(3))
    _add_detection(conn, first, "vehicle", "sedan", "black")
    _add_detection(conn, second, "vehicle", "car", "white")
    _add_detection(conn, third, "person", "person", "black")
    _add_detection(conn, third, "vehicle", "car", "gray")
    conn.commit()

    assert _ids(search_by_object(conn, "car:black")) == [first]
    assert _ids(search_by_object(conn, "person")) == [third]
    assert _ids(search_by_object(conn, "car:grey")) == [third]  # matches stored 'gray'
    assert search_by_object(conn, "truck") == []
    assert search_by_object(conn, "boat") == []
    assert search_by_object(conn, "car:mauve") == []
    conn.close()


def test_free_text_path(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    _seed_frames(conn, {"A": 3})
    first, second, third = (_frame_id(conn, "A", index) for index in range(3))
    _add_caption(conn, first, "A black car exits the basement.")
    _add_caption(conn, second, "A white car parks near the entrance.")
    _add_caption(conn, third, "A person walks along the sidewalk.")
    conn.commit()
    assert build_index(conn) == 3

    assert _ids(search_free_text(conn, "black car")) == [first]
    assert _ids(search_free_text(conn, "car")) == [first, second]
    assert search_free_text(conn, "zzz-nonexistent") == []
    assert search_free_text(conn, "...") == []
    conn.close()


def test_composition(tmp_path):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    _seed_frames(conn, {"A": 4})
    first, second, third, fourth = (_frame_id(conn, "A", index) for index in range(4))

    _add_caption(conn, first, "A black car exits the basement.")
    _add_detection(conn, first, "vehicle", "sedan", "black")
    _add_caption(conn, second, "A black car exits the basement.")
    _add_detection(conn, second, "person", "person", "black")
    _add_caption(conn, third, "A white car parks near the entrance.")
    _add_detection(conn, third, "vehicle", "sedan", "black")
    _add_caption(conn, fourth, "A black car exits the basement.")
    _add_detection(conn, fourth, "vehicle", "sedan", "black")
    conn.commit()
    build_index(conn)

    combined = search_frames(
        conn,
        leg="A",
        ts_to="2026-06-12T07:10:01.000Z",
        chip="car:black",
        q="black car",
    )
    assert _ids(combined) == [first]

    assert _ids(search_frames(conn, chip="person")) == _ids(
        search_by_object(conn, "person")
    )
    assert _ids(search_frames(conn, q="white car")) == _ids(
        search_free_text(conn, "white car")
    )
    assert search_frames(conn, leg="A", chip="person", q="white car") == []
    conn.close()


def test_build_idempotent(tmp_path):
    data_dir = tmp_path / "data"
    conn = connect(data_dir / "droneops.db")
    init_db(conn)
    _seed_frames(conn, {"A": 2})
    _add_caption(conn, _frame_id(conn, "A", 0), "A black car exits.")
    _add_caption(conn, _frame_id(conn, "A", 1), "A white car parks.")
    conn.commit()
    conn.close()

    assert main(["--data-dir", str(data_dir)]) == 0
    first = _fts_rows(data_dir)
    assert len(first) == 2

    assert main(["--data-dir", str(data_dir)]) == 0
    assert _fts_rows(data_dir) == first

    conn = connect(data_dir / "droneops.db")
    upsert_frames(conn, [build_frame("A", 2)])
    _add_caption(conn, _frame_id(conn, "A", 2), "A person walks.")
    conn.commit()
    conn.close()

    assert main(["--data-dir", str(data_dir)]) == 0
    after = _fts_rows(data_dir)
    assert len(after) == 3
    assert {row["text"] for row in first} <= {row["text"] for row in after}


def test_empty_db(tmp_path, capsys):
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    assert search_by_time(conn) == []
    assert search_by_object(conn, "person") == []
    assert search_free_text(conn, "black") == []
    assert search_frames(conn, leg="A") == []
    conn.close()

    data_dir = tmp_path / "data"
    assert main(["--data-dir", str(data_dir)]) == 1
    assert "scripts.ingest_frames" in capsys.readouterr().err
    assert _fts_rows(data_dir) == []
