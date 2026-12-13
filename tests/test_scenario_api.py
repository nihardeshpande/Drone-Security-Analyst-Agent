"""Contract tests for the simulated-scenario endpoint (feature 12)."""

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.deps import get_conn
from app.main import app

client = TestClient(app)

ALERT_KEYS = {
    "id", "rule", "severity", "zone", "ts", "leg", "video_offset",
    "entity_id", "frame_id", "message", "action", "evidence_url", "simulated",
}

RULE_SET = {
    "after_hours_person", "brief_person", "after_hours_vehicle",
    "multi_vehicle_burst", "battery_low", "altitude_out_of_band", "loitering",
}


def _rows():
    response = client.get("/api/scenarios")
    assert response.status_code == 200
    return response.json()


def test_scenarios_contract():
    rows = _rows()
    assert len(rows) == 7
    for row in rows:
        assert set(row) == ALERT_KEYS
        assert row["simulated"] is True
        assert row["leg"] is None
        assert row["video_offset"] is None
        assert row["evidence_url"] is None
        assert row["message"]
        assert row["action"]
        assert row["severity"] in {"critical", "high", "medium", "low"}


def test_scenarios_cover_every_rule():
    rows = _rows()
    assert {row["rule"] for row in rows} == RULE_SET
    assert len({row["id"] for row in rows}) == len(rows)


def test_scenarios_are_deterministic():
    assert _rows() == _rows()


def test_scenarios_work_without_db():
    def unavailable():
        raise HTTPException(status_code=503, detail="database not initialized")

    app.dependency_overrides[get_conn] = unavailable
    try:
        assert client.get("/api/scenarios").status_code == 200
        assert client.get("/api/alerts").status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_scenarios_do_not_leak_into_real_alerts():
    alerts = client.get("/api/alerts")
    assert alerts.status_code == 200
    rows = alerts.json()
    assert rows
    assert all("simulated" not in row for row in rows)
    assert client.get("/api/kpis").json()["alert_count"] == len(rows)


def test_scenarios_use_rule_engine_messages():
    rows = {row["rule"]: row for row in _rows()}

    person = rows["after_hours_person"]
    assert (person["severity"], person["zone"]) == ("critical", "main_gate")
    assert person["message"] == "After-hours person at main gate, 00:00."

    assert "for 12 s" in rows["loitering"]["message"]
    assert rows["battery_low"]["message"] == (
        "Drone battery at 18% on perimeter street, 00:00."
    )
    assert "130 m outside 30-120 m" in rows["altitude_out_of_band"]["message"]
    assert rows["multi_vehicle_burst"]["message"] == (
        "3 vehicles at main gate within 10 s, 08:00."
    )
