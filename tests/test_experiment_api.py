import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import app.deps as deps
from app.config import DB_PATH, EXPERIMENTS, FPS
from app.db import connect, init_db
from app.deps import get_conn
from app.main import app

FPS_PAYLOAD = {
    "rows": [
        {
            "leg": "B", "fps": 1, "frames": 18, "vlm_calls": 18,
            "person_detections": 0, "caught": True,
            "target": "second person (top-left)",
        }
    ],
    "decision": {"fps": 2, "rationale": "1 fps misses leg C."},
}

MERGE_PAYLOAD = {
    "rows": [
        {
            "leg": "B", "target": "sustained person", "strategy": "stateless",
            "entities": 5, "visits": 5,
        }
    ]
}


@pytest.fixture
def api(tmp_path):
    conn = connect(tmp_path / "droneops.db")
    init_db(conn)

    def override():
        yield conn

    app.dependency_overrides[get_conn] = override
    with TestClient(app) as client:
        yield client, conn
    app.dependency_overrides.clear()
    conn.close()


def _add_result(conn, experiment, payload, generated_at):
    conn.execute(
        "INSERT INTO experiment_results (experiment, result_json, generated_at) "
        "VALUES (?, ?, ?)",
        (experiment, json.dumps(payload), generated_at),
    )
    conn.commit()


def test_experiments_empty(api):
    client, _ = api
    assert client.get("/api/experiments").json() == {
        "generated_at": None,
        "fps": None,
        "merge": None,
        "qa": None,
    }


def test_experiments_populated(api):
    client, conn = api
    _add_result(conn, "fps", FPS_PAYLOAD, "2026-06-13T09:00:00.000Z")
    _add_result(conn, "merge", MERGE_PAYLOAD, "2026-06-13T09:05:00.000Z")

    assert client.get("/api/experiments").json() == {
        "generated_at": "2026-06-13T09:05:00.000Z",
        "fps": FPS_PAYLOAD,
        "merge": MERGE_PAYLOAD,
        "qa": None,
    }


def test_experiments_is_read_only(api):
    client, conn = api
    _add_result(conn, "merge", MERGE_PAYLOAD, "2026-06-13T09:05:00.000Z")
    before = conn.execute("SELECT COUNT(*) FROM experiment_results").fetchone()[0]

    client.get("/api/experiments")

    after = conn.execute("SELECT COUNT(*) FROM experiment_results").fetchone()[0]
    assert after == before


def test_experiments_503_without_db(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, "DB_PATH", tmp_path / "missing.db")
    with TestClient(app) as client:
        response = client.get("/api/experiments")
    assert response.status_code == 503


def test_committed_decision_matches_config():
    conn = connect(DB_PATH)
    try:
        row = conn.execute(
            "SELECT result_json FROM experiment_results WHERE experiment = 'fps'"
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    finally:
        conn.close()

    if row is None:
        pytest.skip("fps experiment has not been run yet")

    payload = json.loads(row["result_json"])
    assert payload["decision"]["fps"] == EXPERIMENTS["decision"]["fps"] == FPS
