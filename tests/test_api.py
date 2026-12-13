import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.deps as deps
import app.routers.media as media_router
from app.config import LEGS
from app.db import connect, init_db
from app.deps import get_conn
from app.main import app
from scripts.build_search_index import build_index
from scripts.ingest_frames import build_frame, upsert_frames

SEED_FRAMES = {"A": 3, "B": 2, "C": 1}

CAPTIONS = {
    ("A", 0): "A black sedan on the street.",
    ("A", 1): "A person walks by.",
    ("A", 2): "Cars parked along the street.",
    ("B", 0): "A black car exiting the basement.",
    ("B", 1): "Empty basement exit.",
    ("C", 0): "A red car at the main gate.",
}

VIDEO_BYTES = bytes(range(256)) * 8
THUMB_BYTES = b"\xff\xd8\xff\xe0" + b"0" * 16 + b"\xff\xd9"

ALERT_KEYS = {
    "id", "rule", "severity", "zone", "ts", "first_ts", "last_ts",
    "duration_sec", "frame_count", "leg", "video_offset",
    "entity_id", "frame_id", "evidence_frame_id", "message", "action",
    "evidence_thumb", "evidence_url", "entities",
}
ZONE_KEYS = {
    "zone", "label", "order", "unassigned", "window", "status",
    "counts", "alert_count", "entities", "alerts", "summary",
}
ZONE_ENTITY_KEYS = {
    "id", "type", "color", "visits", "first_seen", "last_seen", "thumb_url",
}
ENTITY_KEYS = {
    "id", "type", "color", "zone", "labels", "detection_count",
    "first_seen", "last_seen", "visits", "best_frame_id", "thumb_path",
    "thumb_url",
}
FRAME_KEYS = {
    "id", "leg", "ts", "video_offset", "image_path", "thumb_path",
    "thumb_url", "caption", "raw_caption", "objects", "zone",
}
DETECTION_KEYS = {"id", "frame_id", "kind", "label", "color", "bbox", "conf"}
EVENT_KEYS = {
    "id", "ts", "zone", "leg", "video_offset", "entity_id", "frame_id",
    "kind", "text",
}
TELEMETRY_KEYS = {
    "leg", "ts", "video_offset", "x", "y", "lat", "lon", "altitude",
    "battery", "speed", "zone",
}


def _frame(conn, leg_id, index):
    return conn.execute(
        "SELECT * FROM frames WHERE leg = ? AND video_offset = ?",
        (leg_id, index / 2),
    ).fetchone()


def _add_caption(conn, frame_id, caption):
    conn.execute(
        "INSERT INTO vlm_cache (content_hash, frame_id, caption, model, response_json) "
        "VALUES (?, ?, ?, 'test', '{}')",
        (f"hash-{frame_id}", frame_id, caption),
    )


def _add_detection(conn, frame_id, kind, label, color):
    conn.execute(
        "INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption) "
        "VALUES (?, ?, ?, ?, NULL, 0.9, 'test caption')",
        (frame_id, kind, label, color),
    )


def _add_telemetry(conn, frame):
    drone = frame["leg"] == "A"
    conn.execute(
        "INSERT INTO telemetry "
        "(leg, ts, x, y, lat, lon, altitude, battery, speed, zone) "
        "VALUES (?, ?, 0.5, 0.5, NULL, NULL, ?, ?, ?, ?)",
        (
            frame["leg"],
            frame["ts"],
            45.0 if drone else 11.0 + frame["video_offset"],
            95.0 - frame["video_offset"] * 10 if drone else 96.0 - frame["video_offset"],
            4.5 if drone else 0.2,
            LEGS[frame["leg"]]["zone"],
        ),
    )


def _add_entity(conn, entity_id, kind, color, zone, labels, detections, best_frame):
    conn.execute(
        "INSERT INTO entities "
        "(id, type, color, features, first_seen, last_seen, visits, best_frame_id, thumb_path) "
        "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
        (
            entity_id,
            kind,
            color,
            json.dumps({"zone": zone, "labels": labels, "detections": detections}),
            best_frame["ts"],
            best_frame["ts"],
            best_frame["id"],
            best_frame["thumb_path"],
        ),
    )


def _seed(conn):
    upsert_frames(
        conn,
        [
            build_frame(leg_id, index)
            for leg_id, count in SEED_FRAMES.items()
            for index in range(count)
        ],
    )
    frames = {
        (leg_id, index): _frame(conn, leg_id, index)
        for leg_id, count in SEED_FRAMES.items()
        for index in range(count)
    }

    for (leg_id, index), frame in frames.items():
        _add_caption(conn, frame["id"], CAPTIONS[(leg_id, index)])
        _add_telemetry(conn, frame)

    _add_detection(conn, frames[("A", 0)]["id"], "vehicle", "sedan", "black")
    _add_detection(conn, frames[("A", 1)]["id"], "person", "person", "black")

    _add_entity(
        conn, 1, "vehicle", "white", "perimeter_street", ["car"], 5, frames[("A", 0)]
    )
    _add_entity(
        conn, 2, "person", "black", "perimeter_street", ["person"], 2, frames[("A", 1)]
    )
    _add_entity(
        conn, 3, "vehicle", "black", "basement_exit", ["car"], 9, frames[("B", 0)]
    )
    conn.execute(
        "UPDATE entities SET last_seen = ? WHERE id = 3", (frames[("B", 1)]["ts"],)
    )

    conn.executemany(
        "INSERT INTO entity_sightings (entity_id, frame_id, ts, zone) VALUES (?, ?, ?, ?)",
        [
            (1, frames[("A", 0)]["id"], frames[("A", 0)]["ts"], "perimeter_street"),
            (1, frames[("A", 1)]["id"], frames[("A", 1)]["ts"], "perimeter_street"),
            (2, frames[("A", 1)]["id"], frames[("A", 1)]["ts"], "perimeter_street"),
            (3, frames[("B", 0)]["id"], frames[("B", 0)]["ts"], "basement_exit"),
            (3, frames[("B", 1)]["id"], frames[("B", 1)]["ts"], "basement_exit"),
        ],
    )

    conn.executemany(
        "INSERT INTO alerts (id, rule, severity, zone, ts, entity_id, frame_id, "
        "evidence_thumb, message, action, dedup_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                1, "after_hours_vehicle", "high", "perimeter_street",
                frames[("A", 0)]["ts"], 1, frames[("A", 0)]["id"],
                frames[("A", 0)]["thumb_path"], "Vehicle at perimeter street, 07:10.",
                "Check the vehicle.", "alert-one",
            ),
            (
                2, "after_hours_person", "critical", "basement_exit",
                frames[("B", 0)]["ts"], 3, frames[("B", 0)]["id"],
                frames[("B", 0)]["thumb_path"], "Person at basement exit, 06:40.",
                "Challenge the person.", "alert-two",
            ),
        ],
    )

    conn.executemany(
        "INSERT INTO events (id, ts, zone, entity_id, frame_id, text) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                1, frames[("A", 0)]["ts"], "perimeter_street", 1,
                frames[("A", 0)]["id"], "White car on the perimeter street, 07:10.",
            ),
            (
                2, frames[("B", 0)]["ts"], "basement_exit", 3,
                frames[("B", 0)]["id"], "Black car exiting the basement, 06:40.",
            ),
        ],
    )
    conn.commit()
    build_index(conn)


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "droneops.db"
    conn = connect(db_path)
    init_db(conn)
    _seed(conn)

    videos = tmp_path / "videos"
    thumbnails = tmp_path / "thumbnails"
    (thumbnails / "A").mkdir(parents=True)
    videos.mkdir()
    (videos / "legX.mp4").write_bytes(VIDEO_BYTES)
    (thumbnails / "A" / "A_0000.jpg").write_bytes(THUMB_BYTES)
    monkeypatch.setattr(media_router, "VIDEOS_DIR", videos)
    monkeypatch.setattr(media_router, "THUMBS_DIR", thumbnails)

    def override():
        yield conn

    app.dependency_overrides[get_conn] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    conn.close()


def test_summary(client):
    data = client.get("/api/summary").json()
    assert set(data) == {"overall", "per_leg"}
    assert data["overall"] == (
        "2 alerts (1 critical, 1 high, 0 medium, 0 low) across 3 patrol legs; "
        "3 entities and 2 events over 6 frames."
    )
    assert data["per_leg"] == {
        "A": "Leg A — drone over perimeter street, 07:10; 3 frames, 2 entities, 1 alert.",
        "B": "Leg B — cctv over basement exit, 06:40; 2 frames, 1 entity, 1 alert.",
        "C": "Leg C — cctv over main gate, 06:50; 1 frame, 0 entities, 0 alerts.",
    }


def test_kpis(client):
    assert client.get("/api/kpis").json() == {
        "alert_count": 2,
        "alerts_by_severity": {"critical": 1, "high": 1, "medium": 0, "low": 0},
        "entity_count": 3,
        "entities_by_type": {"person": 1, "vehicle": 2},
        "detection_count": 2,
        "event_count": 2,
        "frame_count": 6,
        "leg_count": 3,
    }


def test_legs(client):
    legs = client.get("/api/legs").json()
    assert [leg["leg"] for leg in legs] == ["A", "B", "C"]
    assert legs[0] == {
        "leg": "A",
        "kind": "drone",
        "zone": "perimeter_street",
        "duration_sec": 24.704,
        "clock_start": "07:10:00",
        "video_file": "legA_perimeter_street.mp4",
        "video_url": "/media/videos/legA_perimeter_street.mp4",
        "frame_count": 3,
        "entity_count": 2,
        "alert_count": 1,
        "alerts_by_severity": {"critical": 0, "high": 1, "medium": 0, "low": 0},
    }
    assert (legs[1]["frame_count"], legs[1]["entity_count"], legs[1]["alert_count"]) == (
        2,
        1,
        1,
    )
    assert legs[2]["alerts_by_severity"] == {
        "critical": 0, "high": 0, "medium": 0, "low": 0,
    }


def test_summary_zones(client):
    data = client.get("/api/summary/zones").json()
    assert set(data) == {"summary", "zones"}
    assert data["summary"] == (
        "2 alerts across 3 patrol areas between 06:40 and 07:10: "
        "1 critical, 1 high, 0 medium and 0 low; 3 entities tracked."
    )

    zones = data["zones"]
    assert [zone["zone"] for zone in zones] == [
        "perimeter_street", "basement_exit", "main_gate",
    ]
    assert [zone["order"] for zone in zones] == [1, 2, 3]
    assert [zone["label"] for zone in zones] == [
        "Perimeter street", "Basement exit", "Main gate",
    ]
    assert all(zone["unassigned"] is False for zone in zones)
    assert [zone["window"] for zone in zones] == [
        {"start": "07:10:00", "end": "07:10:24"},
        {"start": "06:40:00", "end": "06:40:17"},
        {"start": "06:50:00", "end": "06:50:11"},
    ]
    assert [zone["status"] for zone in zones] == ["high", "critical", "clear"]
    assert [zone["counts"] for zone in zones] == [
        {"critical": 0, "high": 1, "medium": 0, "low": 0},
        {"critical": 1, "high": 0, "medium": 0, "low": 0},
        {"critical": 0, "high": 0, "medium": 0, "low": 0},
    ]
    assert [zone["alert_count"] for zone in zones] == [1, 1, 0]
    assert [zone["summary"] for zone in zones] == [
        "1 alert (0 critical, 1 high, 0 medium, 0 low) at 07:10; "
        "1 person and 1 vehicle tracked.",
        "1 alert (1 critical, 0 high, 0 medium, 0 low) at 06:40; "
        "0 people and 1 vehicle tracked.",
        "No alerts. No objects were tracked between 06:50:00 and 06:50:11.",
    ]
    assert [[entity["id"] for entity in zone["entities"]] for zone in zones] == [
        [1, 2], [3], [],
    ]
    assert zones[0]["entities"][0]["thumb_url"] == "/media/thumbs/A/A_0000.jpg"

    for zone in zones:
        assert set(zone) == ZONE_KEYS
        for entity in zone["entities"]:
            assert set(entity) == ZONE_ENTITY_KEYS
        for alert in zone["alerts"]:
            assert set(alert) == ALERT_KEYS

    assert zones[0]["alerts"] == client.get("/api/alerts?zone=perimeter_street").json()
    assert zones[1]["alerts"] == client.get("/api/alerts?zone=basement_exit").json()
    assert sum(zone["alert_count"] for zone in zones) == client.get(
        "/api/kpis"
    ).json()["alert_count"]


def test_summary_zones_cached_text(client):
    conn = next(app.dependency_overrides[get_conn]())
    conn.execute(
        "INSERT INTO zone_summaries (zone, text) VALUES (?, ?)",
        (
            "perimeter_street",
            "One high alert on the perimeter street at 07:10; one person "
            "and one vehicle tracked.",
        ),
    )
    conn.commit()

    zones = client.get("/api/summary/zones").json()["zones"]
    assert zones[0]["summary"] == (
        "One high alert on the perimeter street at 07:10; one person "
        "and one vehicle tracked."
    )
    assert zones[1]["summary"] == (
        "1 alert (1 critical, 0 high, 0 medium, 0 low) at 06:40; "
        "0 people and 1 vehicle tracked."
    )
    assert [[alert["id"] for alert in zone["alerts"]] for zone in zones] == [
        [1], [2], [],
    ]


def test_summary_zones_unassigned(client):
    conn = next(app.dependency_overrides[get_conn]())
    frame = conn.execute(
        "SELECT id, ts, thumb_path FROM frames WHERE leg = 'C' AND video_offset = 0"
    ).fetchone()
    conn.execute(
        "INSERT INTO alerts (id, rule, severity, zone, ts, frame_id, evidence_thumb, "
        "message, action, dedup_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            3, "loitering", "medium", "roof", frame["ts"], frame["id"],
            frame["thumb_path"], "Person on the roof.", "Check the roof.",
            "alert-three",
        ),
    )
    conn.commit()

    data = client.get("/api/summary/zones").json()
    zones = data["zones"]
    assert len(zones) == 4
    roof = zones[-1]
    assert {
        "zone": roof["zone"],
        "label": roof["label"],
        "order": roof["order"],
        "unassigned": roof["unassigned"],
        "window": roof["window"],
        "status": roof["status"],
        "entities": roof["entities"],
    } == {
        "zone": "roof",
        "label": "Roof",
        "order": 4,
        "unassigned": True,
        "window": None,
        "status": "medium",
        "entities": [],
    }
    assert [alert["id"] for alert in roof["alerts"]] == [3]
    assert roof["summary"] == (
        "1 alert (0 critical, 0 high, 1 medium, 0 low) at 06:50; "
        "outside the configured patrol areas."
    )
    assert data["summary"].startswith(
        "3 alerts across 3 patrol areas between 06:40 and 07:10"
    )
    assert sum(zone["alert_count"] for zone in zones) == client.get(
        "/api/kpis"
    ).json()["alert_count"] == 3


def test_summary_zones_missing_db(tmp_path, monkeypatch):
    missing = tmp_path / "missing.db"
    monkeypatch.setattr(deps, "DB_PATH", missing)
    with TestClient(app) as test_client:
        response = test_client.get("/api/summary/zones")
    assert response.status_code == 503
    assert response.json() == {"detail": "database not initialized"}
    assert not missing.exists()


def test_alerts_schema_filters_and_order(client):
    rows = client.get("/api/alerts").json()
    assert [row["id"] for row in rows] == [2, 1]
    assert set(rows[1]) == ALERT_KEYS
    assert rows[1]["leg"] == "A"
    assert rows[1]["video_offset"] == 0.0
    assert rows[1]["evidence_url"] == "/media/thumbs/A/A_0000.jpg"

    assert [r["id"] for r in client.get("/api/alerts?severity=high").json()] == [1]
    assert [r["id"] for r in client.get("/api/alerts?severity=critical").json()] == [2]
    assert [r["id"] for r in client.get("/api/alerts?zone=basement_exit").json()] == [2]
    assert [r["id"] for r in client.get("/api/alerts?leg=B").json()] == [2]
    assert client.get("/api/alerts?leg=B&severity=high").json() == []
    assert client.get("/api/alerts?severity=urgent").json() == []
    assert len(client.get("/api/alerts?severity=").json()) == 2


def test_events_filters(client):
    rows = client.get("/api/events").json()
    assert [row["id"] for row in rows] == [2, 1]
    assert set(rows[0]) == EVENT_KEYS
    assert rows[0]["leg"] == "B"
    assert rows[0]["video_offset"] == 0.0

    assert [r["id"] for r in client.get("/api/events?from=2026-06-12T07:10:00.000Z").json()] == [1]
    assert [r["id"] for r in client.get("/api/events?to=2026-06-12T06:40:00.000Z").json()] == [2]
    assert client.get("/api/events?zone=main_gate").json() == []
    assert client.get(
        "/api/events?from=2026-06-12T07:11:00.000Z&to=2026-06-12T06:00:00.000Z"
    ).json() == []
    assert len(client.get("/api/events?zone=").json()) == 2


def test_frames_search(client):
    rows = client.get("/api/frames/search?leg=A").json()
    assert len(rows) == 3
    assert set(rows[0]) == FRAME_KEYS
    assert rows[0]["thumb_url"] == "/media/thumbs/A/A_0000.jpg"
    assert [row["video_offset"] for row in rows] == [0.0, 0.5, 1.0]

    middle = client.get(
        "/api/frames/search?leg=A&from=2026-06-12T07:10:00.500Z"
        "&to=2026-06-12T07:10:01.000Z"
    ).json()
    assert [row["video_offset"] for row in middle] == [0.5, 1.0]

    people = client.get("/api/frames/search?objects=person").json()
    assert [(row["leg"], row["video_offset"]) for row in people] == [("A", 0.5)]
    black = client.get("/api/frames/search?objects=car:black").json()
    assert [(row["leg"], row["video_offset"]) for row in black] == [("A", 0.0)]

    assert len(client.get("/api/frames/search?q=black").json()) == 2
    assert len(client.get("/api/frames/search?leg=A&q=black").json()) == 1

    assert client.get("/api/frames/search?objects=boat").json() == []
    assert client.get("/api/frames/search?leg=A&objects=person&q=black").json() == []

    assert len(client.get("/api/frames/search?q=").json()) == 6
    assert len(client.get("/api/frames/search?objects=").json()) == 6
    assert client.get("/api/frames/search?q=NEAR(").json() == []
    assert rows[0]["raw_caption"] is None
    assert rows[0]["objects"] == []


def test_frames_at(client):
    frame = client.get("/api/frames/at?leg=A&t=0.6").json()
    assert frame["video_offset"] == 0.5
    assert frame["caption"] == CAPTIONS[("A", 1)]
    assert set(frame) == FRAME_KEYS

    assert client.get("/api/frames/at?leg=A&t=0").json()["video_offset"] == 0.0


def test_frame_detections(client):
    conn = next(app.dependency_overrides[get_conn]())
    frame = client.get("/api/frames/search?leg=A").json()[0]
    conn.execute(
        "UPDATE detections SET bbox = ? WHERE frame_id = ?",
        ("0.100,0.200,0.300,0.400", frame["id"]),
    )
    conn.commit()

    data = client.get(f"/api/detections?frame_ids={frame['id']},999").json()
    assert set(data) == {str(frame["id"]), "999"}
    assert data["999"] == []
    detection = data[str(frame["id"])][0]
    assert set(detection) == DETECTION_KEYS
    assert detection["frame_id"] == frame["id"]
    assert detection["bbox"] == [0.1, 0.2, 0.3, 0.4]
    assert detection["label"] == "sedan"

    assert client.get("/api/detections").json() == {}
    assert client.get("/api/detections?frame_ids=abc").json() == {}
    assert client.get("/api/frames/at?leg=A&t=99").json()["video_offset"] == 1.0
    assert client.get("/api/frames/at?leg=A&t=-1").status_code == 404
    assert client.get("/api/frames/at?leg=Z&t=0").status_code == 404
    assert client.get("/api/frames/at?leg=A").status_code == 422
    assert client.get("/api/frames/at?t=0").status_code == 422


def test_entities_list_and_detail(client):
    rows = client.get("/api/entities").json()
    assert [row["id"] for row in rows] == [3, 1, 2]
    assert set(rows[1]) == ENTITY_KEYS
    assert rows[1]["zone"] == "perimeter_street"
    assert rows[1]["labels"] == ["car"]
    assert rows[1]["detection_count"] == 5
    assert rows[1]["thumb_url"] == "/media/thumbs/A/A_0000.jpg"

    detail = client.get("/api/entities/1").json()
    assert [s["video_offset"] for s in detail["sightings"]] == [0.0, 0.5]
    assert set(detail["sightings"][0]) == {
        "frame_id", "ts", "zone", "video_offset", "thumb_url",
    }

    missing = client.get("/api/entities/9999")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "entity not found"}
    assert client.get("/api/entities/abc").status_code == 422


def test_telemetry(client):
    rows = client.get("/api/telemetry?leg=A").json()
    assert len(rows) == 3
    assert set(rows[0]) == TELEMETRY_KEYS
    assert [row["video_offset"] for row in rows] == [0.0, 0.5, 1.0]
    assert rows[0]["altitude"] == 45.0
    assert rows[0]["battery"] == 95.0
    assert rows[0]["speed"] == 4.5

    all_rows = client.get("/api/telemetry").json()
    assert len(all_rows) == 6
    assert all_rows[0]["leg"] == "A"
    for row in all_rows:
        assert row["altitude"] is not None
        assert row["battery"] is not None
        assert row["speed"] is not None
    assert client.get("/api/telemetry?leg=Z").json() == []


def test_qa_contract(client):
    response = client.post(
        "/api/qa", json={"question": "What objects were in the video?"}
    )
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"answer", "tool_trace"}
    assert isinstance(data["answer"], str) and data["answer"]
    assert isinstance(data["tool_trace"], list)
    assert all(isinstance(entry, str) for entry in data["tool_trace"])

    assert client.post("/api/qa", json={}).status_code == 422
    assert client.post("/api/qa", json={"question": ""}).status_code == 422
    assert client.post("/api/qa", json={"question": "x" * 501}).status_code == 422


def test_video_range(client):
    url = "/media/videos/legX.mp4"
    size = len(VIDEO_BYTES)

    full = client.get(url)
    assert full.status_code == 200
    assert full.headers["content-type"] == "video/mp4"
    assert int(full.headers["content-length"]) == size
    assert full.content == VIDEO_BYTES

    first = client.get(url, headers={"Range": "bytes=0-1023"})
    assert first.status_code == 206
    assert first.headers["accept-ranges"] == "bytes"
    assert first.headers["content-range"] == f"bytes 0-1023/{size}"
    assert int(first.headers["content-length"]) == 1024
    assert first.content == VIDEO_BYTES[:1024]

    unsatisfiable = client.get(url, headers={"Range": f"bytes={size}-"})
    assert unsatisfiable.status_code == 416
    assert unsatisfiable.headers["content-range"] == f"bytes */{size}"

    malformed = client.get(url, headers={"Range": "nonsense"})
    assert malformed.status_code == 400

    assert client.get("/media/videos/missing.mp4").status_code == 404


def test_safe_path_blocks_traversal(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "secret").write_text("secret", encoding="utf-8")
    with pytest.raises(HTTPException) as caught:
        media_router._safe_path(root, "../secret")
    assert caught.value.status_code == 404


def test_thumbs(client):
    response = client.get("/media/thumbs/A/A_0000.jpg")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == THUMB_BYTES
    assert client.get("/media/thumbs/A/missing.jpg").status_code == 404
    assert client.get("/media/thumbs/..%2F..%2Fsecret").status_code == 404


def test_root_and_json(client):
    root = client.get("/")
    assert root.status_code == 200
    assert root.headers["content-type"].startswith("text/html")
    assert "Drone Security Analyst" in root.text

    missing = client.get("/api/nope")
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/json"
    assert client.get("/api/kpis").headers["content-type"] == "application/json"


def test_missing_db(tmp_path, monkeypatch):
    missing = tmp_path / "missing.db"
    monkeypatch.setattr(deps, "DB_PATH", missing)
    with TestClient(app) as test_client:
        response = test_client.get("/api/kpis")
    assert response.status_code == 503
    assert response.json() == {"detail": "database not initialized"}
    assert not missing.exists()


def test_no_offline_imports():
    root = Path(__file__).resolve().parent.parent / "app"
    forbidden = (
        "imageio", "ffmpeg", "google", "genai", "openrouter",
        "requests", "urllib.request", "scripts",
    )
    # Feature 21: the assistant's model client is the single runtime network
    # module; every other app module stays offline.
    network_allowed = {root / "llm.py"}
    for path in root.rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped.startswith(("import ", "from ")):
                continue
            for token in forbidden:
                if token == "urllib.request" and path in network_allowed:
                    continue
                assert token not in stripped, f"{path} imports {token!r}: {stripped}"
