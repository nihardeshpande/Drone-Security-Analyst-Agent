import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.deps as deps
import app.qa as agent
from app.config import ASSISTANT, QA
from app.db import connect, init_db
from app.deps import get_conn
from app.main import app
from app.routers.overview import summary as summary_payload
from scripts.build_qa_cache import build_cache, build_phraser
from scripts.build_search_index import build_index
from scripts.ingest_frames import build_frame, upsert_frames

SEED_FRAMES = {"A": 3, "B": 2, "C": 1}

CAPTIONS = {
    ("A", 0): "A black sedan on the street.",
    ("A", 1): "A person walks by.",
    ("A", 2): "A white truck parked on the street.",
    ("B", 0): "A black car exiting the basement.",
    ("B", 1): "Empty basement exit.",
    ("C", 0): "A red car at the main gate.",
}


def _frame(conn, leg_id, index):
    return conn.execute(
        "SELECT * FROM frames WHERE leg = ? AND video_offset = ?",
        (leg_id, index / 2),
    ).fetchone()


def _add_detection(conn, frame_id, kind, label, color):
    conn.execute(
        "INSERT INTO detections (frame_id, kind, label, color, bbox, conf, caption) "
        "VALUES (?, ?, ?, ?, NULL, 0.9, 'test caption')",
        (frame_id, kind, label, color),
    )


def _add_entity(conn, entity_id, kind, color, zone, best_frame):
    conn.execute(
        "INSERT INTO entities "
        "(id, type, color, features, first_seen, last_seen, visits, best_frame_id, thumb_path) "
        "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
        (
            entity_id,
            kind,
            color,
            json.dumps({"zone": zone, "labels": [kind], "detections": 1}),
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
        conn.execute(
            "INSERT INTO vlm_cache (content_hash, frame_id, caption, model, response_json) "
            "VALUES (?, ?, ?, 'test', '{}')",
            (f"hash-{frame['id']}", frame["id"], CAPTIONS[(leg_id, index)]),
        )
        conn.execute(
            "INSERT INTO telemetry (leg, ts, x, y, lat, lon, altitude, battery, zone) "
            "VALUES (?, ?, 0.5, 0.5, NULL, NULL, NULL, NULL, ?)",
            (leg_id, frame["ts"], {"A": "perimeter_street", "B": "basement_exit",
                                   "C": "main_gate"}[leg_id]),
        )

    _add_detection(conn, frames[("A", 0)]["id"], "vehicle", "sedan", "black")
    _add_detection(conn, frames[("A", 1)]["id"], "person", "person", "black")
    _add_detection(conn, frames[("A", 2)]["id"], "vehicle", "truck", "white")
    _add_detection(conn, frames[("B", 0)]["id"], "vehicle", "car", "black")

    _add_entity(conn, 1, "vehicle", "white", "perimeter_street", frames[("A", 0)])
    _add_entity(conn, 2, "person", "black", "perimeter_street", frames[("A", 1)])
    _add_entity(conn, 3, "vehicle", "black", "basement_exit", frames[("B", 0)])
    conn.execute(
        "UPDATE entities SET last_seen = ? WHERE id = 3", (frames[("B", 1)]["ts"],)
    )

    conn.executemany(
        "INSERT INTO entity_sightings (entity_id, frame_id, ts, zone) VALUES (?, ?, ?, ?)",
        [
            (1, frames[("A", 0)]["id"], frames[("A", 0)]["ts"], "perimeter_street"),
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
                frames[("A", 0)]["thumb_path"],
                "Vehicle at perimeter street, 07:10.", "Check the vehicle.", "qa-one",
            ),
            (
                2, "after_hours_person", "critical", "basement_exit",
                frames[("B", 0)]["ts"], 3, frames[("B", 0)]["id"],
                frames[("B", 0)]["thumb_path"],
                "Person at basement exit, 06:40.", "Challenge the person.", "qa-two",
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
def conn(tmp_path):
    connection = connect(tmp_path / "droneops.db")
    init_db(connection)
    _seed(connection)
    yield connection
    connection.close()


@pytest.fixture
def client(conn):
    def override():
        yield conn

    app.dependency_overrides[get_conn] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_normalize():
    assert agent.normalize("  Show   ALL\n truck events ") == "show all truck events"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Show all truck events", {"tool": "search_frames", "params": {"objects": "truck"}}),
        ("What objects were in the video?", {"tool": "search_frames", "params": {}}),
        (
            "Show critical alerts",
            {"tool": "get_alerts", "params": {"severity": "critical"}},
        ),
        (
            "Show critical alerts at the gate",
            {"tool": "get_alerts", "params": {"severity": "critical", "zone": "main_gate"}},
        ),
        ("What happened at 06:40?", {"tool": "get_alerts", "params": {"at": "06:40"}}),
        (
            "Which entities were at the basement exit?",
            {"tool": "get_entity", "params": {"zone": "basement_exit"}},
        ),
        ("Who was at the basement?", {"tool": "get_entity", "params": {"zone": "basement_exit"}}),
        (
            "Show black car frames",
            {"tool": "search_frames", "params": {"objects": "car:black"}},
        ),
        ("Summarize the patrol", {"tool": "get_summary", "params": {}}),
        ("Hello there", {"tool": "get_summary", "params": {}}),
    ],
)
def test_route_intents(question, expected):
    assert agent.route(question) == expected


def test_search_frames_inventory_answer(conn):
    result = agent.answer_local(conn, "What objects were in the video?")
    assert result["answer"] == (
        "Across 6 frames the vision pass recorded 4 detections — "
        "1 person and 3 vehicle. Top vehicle colours: black (2), white (1). "
        "Person colours: black (1)."
    )
    assert result["tool_trace"] == ["tool:search_frames"]


def test_search_frames_chip_answer(conn):
    result = agent.answer_local(conn, "Show all truck events")
    assert result["answer"] == (
        "1 frame matches truck: all on leg A, at 00:01.0."
    )
    assert result["tool_trace"] == ["tool:search_frames objects=truck"]


def test_search_frames_unknown_chip_is_empty(conn):
    payload = agent.search_frames(conn, objects="boat")
    assert payload["frame_count"] == 0
    assert agent._answer("search_frames", payload) == "No frames match boat."


def test_get_alerts_answer(conn):
    result = agent.answer_local(conn, "Show critical alerts")
    assert result["answer"] == (
        "1 alert matches: 1 critical, 0 high, 0 medium, 0 low. "
        "Latest: “Person at basement exit, 06:40.” (basement exit, 06:40)."
    )
    assert result["tool_trace"] == ["tool:get_alerts severity=critical"]


def test_get_alerts_at_filter(conn):
    result = agent.answer_local(conn, "What happened at 06:40?")
    assert result["answer"].startswith("1 alert matches:")
    assert "basement exit" in result["answer"]
    assert result["tool_trace"] == ["tool:get_alerts at=06:40"]

    empty = agent.get_alerts(conn, zone="roof")
    assert empty["count"] == 0
    assert agent._answer("get_alerts", empty) == "No alerts match that question."


def test_get_entity_answer(conn):
    result = agent.answer_local(conn, "Which entities were at the basement exit?")
    assert result["answer"] == (
        "1 entity matches: 0 people and 1 vehicle. Most active: vehicle black "
        "at basement exit — 1 visit, first seen 06:40:00."
    )
    assert result["tool_trace"] == ["tool:get_entity zone=basement_exit"]

    people = agent.get_entity(conn, kind="person")
    assert people["count"] == 1
    assert agent._answer("get_entity", people).startswith(
        "1 entity matches: 1 person and 0 vehicles."
    )


def test_get_summary_answer(conn):
    result = agent.answer_local(conn, "Summarize the patrol")
    assert result["answer"] == summary_payload(conn)["overall"]


def test_cache_hit_returns_stored_answer(conn, monkeypatch):
    question = "What objects were in the video?"
    conn.execute(
        "INSERT INTO qa_cache (question, answer, tool_trace) VALUES (?, ?, ?)",
        (
            agent.normalize(question),
            "cached answer",
            json.dumps(["tool:search_frames", "phrased:none"]),
        ),
    )
    conn.commit()

    def _boom(*args, **kwargs):
        raise AssertionError("tool ran on a cache hit")

    monkeypatch.setattr(agent, "run_tool", _boom)
    assert agent.answer(conn, "  WHAT objects were in the video? ") == {
        "answer": "cached answer",
        "tool_trace": ["cache:hit", "tool:search_frames", "phrased:none"],
    }


def test_qa_endpoint_free_form(client):
    response = client.post("/api/qa", json={"question": "Show critical alerts"})
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"answer", "tool_trace"}
    assert data["answer"].startswith("1 alert matches:")
    assert data["tool_trace"] == ["tool:get_alerts severity=critical"]


def test_qa_endpoint_cache_hit(client, conn):
    question = "Show all truck events"
    conn.execute(
        "INSERT INTO qa_cache (question, answer, tool_trace) VALUES (?, ?, ?)",
        (agent.normalize(question), "cached truck answer", json.dumps(["tool:x"])),
    )
    conn.commit()

    data = client.post("/api/qa", json={"question": question}).json()
    assert data["answer"] == "cached truck answer"
    assert data["tool_trace"] == ["cache:hit", "tool:x"]


def test_qa_endpoint_suggested_falls_back_to_agent(client):
    data = client.post(
        "/api/qa", json={"question": "What objects were in the video?"}
    ).json()
    assert data["answer"].startswith("Across 6 frames")
    assert data["tool_trace"] == ["tool:search_frames"]


def test_qa_validation(client):
    assert client.post("/api/qa", json={}).status_code == 422
    assert client.post("/api/qa", json={"question": ""}).status_code == 422
    assert client.post("/api/qa", json={"question": "   "}).status_code == 422
    assert client.post("/api/qa", json={"question": "x" * 501}).status_code == 422
    assert client.post("/api/qa", json={"question": "x" * 500}).status_code == 200


def test_qa_missing_db(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, "DB_PATH", tmp_path / "missing.db")
    with TestClient(app) as test_client:
        response = test_client.post("/api/qa", json={"question": "Summarize"})
    assert response.status_code == 503
    assert response.json() == {"detail": "database not initialized"}


def test_build_cache_local_and_idempotent(conn):
    questions = [agent.normalize(q) for q in QA["suggested_questions"]]
    local = {
        agent.normalize(q): agent.answer_local(conn, q)["answer"]
        for q in QA["suggested_questions"]
    }

    stats = build_cache(conn)
    assert stats == {"written": 2, "phrased": 0, "local": 2}

    rows = {
        row["question"]: row
        for row in conn.execute("SELECT question, answer, tool_trace FROM qa_cache")
    }
    assert set(rows) == set(questions)
    for question in questions:
        assert rows[question]["answer"] == local[question]
        assert json.loads(rows[question]["tool_trace"])[-1] == "phrased:none"

    assert build_cache(conn)["written"] == 0
    assert build_cache(conn, force=True)["written"] == 2


def test_build_cache_gemini_rephrase(conn):
    class FakePhraser:
        def phrase(self, answer):
            return "Rephrased answer."

    slept = []
    stats = build_cache(
        conn, phraser=FakePhraser(), force=True, sleep=slept.append
    )
    assert stats == {"written": 2, "phrased": 2, "local": 0}
    assert slept == [pytest.approx(60 / QA["requests_per_minute"])]

    rows = list(conn.execute("SELECT answer, tool_trace FROM qa_cache"))
    assert [row["answer"] for row in rows] == ["Rephrased answer."] * 2
    assert all(
        json.loads(row["tool_trace"])[-1] == "phrased:gemini" for row in rows
    )


def test_build_cache_rate_limit_fallback(conn):
    class RateLimited:
        def phrase(self, answer):
            raise Exception("429 Too Many Requests")

    question = QA["suggested_questions"][0]
    local = agent.answer_local(conn, question)["answer"]

    stats = build_cache(conn, phraser=RateLimited(), force=True)
    assert stats == {"written": 2, "phrased": 0, "local": 2}

    row = conn.execute(
        "SELECT answer, tool_trace FROM qa_cache WHERE question = ?",
        (agent.normalize(question),),
    ).fetchone()
    assert row["answer"] == local
    assert json.loads(row["tool_trace"])[-1] == "phrased:none"


def test_no_phraser_without_key():
    assert build_phraser(None) is None
    assert build_phraser("") is None


def test_dashboard_suggestions_match_config():
    source = (
        Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "core.js"
    ).read_text(encoding="utf-8")
    for question in ASSISTANT["suggested_questions"]:
        assert question in source
    assert "Show all truck events" not in source
    assert "What is the loitering procedure?" not in source
