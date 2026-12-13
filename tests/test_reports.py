import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.deps as deps
from app import reports
from app.config import DB_PATH
from app.db import connect, init_db
from app.deps import get_conn
from app.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)

REPORT_KEYS = {
    "header", "summary", "timeline", "alerts", "entities", "telemetry",
    "assumptions",
}
HEADER_KEYS = {
    "type", "title", "site", "scope", "zone", "leg", "data_as_of",
    "time_range", "severity", "data_notes",
}
SUMMARY_KEYS = {"headline", "counts", "zones"}
COUNT_KEYS = {"critical", "high", "medium", "low", "total"}
CARD_KEYS = {
    "zone", "label", "unassigned", "window", "status", "counts",
    "alert_count", "summary",
}
TIMELINE_KEYS = {
    "id", "ts", "zone", "leg", "video_offset", "kind", "text", "video_url",
}
ALERT_KEYS = {
    "id", "rule", "severity", "zone", "ts", "first_ts", "last_ts",
    "duration_sec", "frame_count", "leg", "video_offset", "entity_id",
    "frame_id", "evidence_frame_id", "message", "action", "evidence_thumb",
    "evidence_url", "entities", "video_url",
}
ENTITY_KEYS = {
    "id", "type", "color", "zone", "labels", "detection_count",
    "first_seen", "last_seen", "visits", "thumb_url",
}
TELEMETRY_KEYS = {
    "leg", "zone", "kind", "rows", "start_ts", "end_ts", "battery_min",
    "battery_max", "altitude_min", "altitude_max",
}

SITE_HEADLINE = (
    "12 alerts across 3 patrol areas between 06:40 and 07:10: "
    "3 critical, 7 high, 2 medium and 0 low; 20 entities tracked."
)
BASEMENT_HEADLINE = (
    "6 alerts (2 critical, 2 high, 2 medium, 0 low) at 06:40; "
    "2 people and 2 vehicles tracked."
)
INCIDENT_HEADLINE = (
    "3 selected alerts (1 critical, 2 high, 0 medium and 0 low) "
    "from 06:40 to 06:50 across 2 patrol areas; 3 entities referenced."
)


def _with_conn(conn):
    def override():
        yield conn

    app.dependency_overrides[get_conn] = override
    return TestClient(app)


def _seed_alert(conn, message):
    conn.execute(
        "INSERT INTO frames (id, leg, ts, video_offset, image_path, thumb_path) "
        "VALUES (1, 'B', '2026-06-12T06:40:00.000Z', 0.0, "
        "'frames/B/x.jpg', 'thumbnails/B/x.jpg')"
    )
    conn.execute(
        "INSERT INTO alerts (id, rule, severity, zone, ts, entity_id, frame_id, "
        "evidence_thumb, message, action, dedup_key) VALUES "
        "(1, 'after_hours_person', 'critical', 'basement_exit', "
        "'2026-06-12T06:40:00.000Z', NULL, 1, 'thumbnails/B/x.jpg', ?, "
        "'Challenge <b>now</b>.', 'escape-one')",
        (message,),
    )
    conn.commit()


def test_site_report_committed():
    data = client.get("/api/reports?type=site").json()
    assert set(data) == REPORT_KEYS
    assert set(data["header"]) == HEADER_KEYS
    assert set(data["summary"]) == SUMMARY_KEYS
    assert set(data["summary"]["counts"]) == COUNT_KEYS
    assert set(data["summary"]["zones"][0]) == CARD_KEYS

    assert data["header"]["type"] == "site"
    assert data["header"]["title"] == "Site patrol report"
    assert data["header"]["site"] == "Flytbase site"
    assert data["header"]["scope"] == "All patrol areas"
    assert data["header"]["zone"] is None
    assert data["header"]["leg"] is None
    assert data["header"]["data_as_of"] == "2026-06-12T07:10:24.000Z"
    assert data["header"]["time_range"] is None
    assert data["header"]["severity"] is None
    assert data["header"]["data_notes"] == [
        "Footage covers the daytime patrol window only (06:40–07:10 UTC).",
        "Telemetry is simulated from app/config.py, not recorded from a real drone.",
        "Basement exit and main gate are closed until 08:00; the perimeter street is always open.",
    ]

    assert data["summary"]["headline"] == SITE_HEADLINE
    assert data["summary"]["counts"] == {
        "critical": 3, "high": 7, "medium": 2, "low": 0, "total": 12,
    }
    assert [card["zone"] for card in data["summary"]["zones"]] == [
        "perimeter_street", "basement_exit", "main_gate",
    ]
    assert [card["status"] for card in data["summary"]["zones"]] == [
        "high", "critical", "critical",
    ]
    assert [card["alert_count"] for card in data["summary"]["zones"]] == [1, 6, 5]
    assert [card["summary"] for card in data["summary"]["zones"]] == [
        "1 alert (0 critical, 1 high, 0 medium, 0 low) at 07:10; "
        "0 people and 12 vehicles tracked.",
        BASEMENT_HEADLINE,
        "5 alerts (1 critical, 4 high, 0 medium, 0 low) at 06:50; "
        "1 person and 3 vehicles tracked.",
    ]

    assert [alert["id"] for alert in data["alerts"]] == list(range(1, 13))
    assert all(set(alert) == ALERT_KEYS for alert in data["alerts"])
    assert all(
        alert["evidence_url"].startswith("/media/thumbs/")
        for alert in data["alerts"]
    )
    assert all(
        alert["video_url"] == f"/video?leg={alert['leg']}&t={alert['video_offset']:.1f}"
        for alert in data["alerts"]
    )

    assert len(data["timeline"]) == 29
    assert all(set(row) == TIMELINE_KEYS for row in data["timeline"])
    assert len(data["entities"]) == 20
    assert all(set(entity) == ENTITY_KEYS for entity in data["entities"])
    assert {entity["id"] for entity in data["entities"]} == set(range(1, 21))

    telemetry = {row["leg"]: row for row in data["telemetry"]}
    assert list(telemetry) == ["A", "B", "C"]
    assert all(set(row) == TELEMETRY_KEYS for row in data["telemetry"])
    assert (
        telemetry["A"]["rows"],
        telemetry["A"]["battery_min"],
        telemetry["A"]["battery_max"],
        telemetry["A"]["altitude_min"],
        telemetry["A"]["altitude_max"],
    ) == (25, 10.526, 95.0, 36.385, 60.0)
    assert (
        telemetry["B"]["rows"],
        telemetry["B"]["battery_min"],
        telemetry["B"]["battery_max"],
        telemetry["B"]["altitude_min"],
        telemetry["B"]["altitude_max"],
    ) == (17, 93.677, 96.0, 10.635, 11.633)
    assert (
        telemetry["C"]["rows"],
        telemetry["C"]["battery_min"],
        telemetry["C"]["battery_max"],
        telemetry["C"]["altitude_min"],
        telemetry["C"]["altitude_max"],
    ) == (12, 93.268, 95.0, 10.4, 11.807)

    assert data["assumptions"] == [
        "Detections come from an offline vision pass sampled at 2 fps; events shorter than a frame interval may be missed.",
        "Entity matching is per zone, so the same object seen in two zones stays two entities.",
        "Captions describe visible objects only; there is no audio, identity or plate recognition.",
        "The report is composed from the committed SQLite snapshot; no live drone feed or model is queried.",
        "All timestamps are UTC and taken from the committed rows.",
    ]


def test_zone_report_committed():
    data = client.get("/api/reports?type=zone&zone=basement_exit").json()
    assert data["header"]["scope"] == "Basement exit"
    assert data["header"]["zone"] == "basement_exit"
    assert data["summary"]["headline"] == BASEMENT_HEADLINE
    assert data["summary"]["counts"] == {
        "critical": 2, "high": 2, "medium": 2, "low": 0, "total": 6,
    }
    assert [alert["id"] for alert in data["alerts"]] == [1, 2, 3, 4, 5, 6]
    assert len(data["timeline"]) == 5
    assert [entity["id"] for entity in data["entities"]] == [13, 14, 15, 16]
    assert [row["leg"] for row in data["telemetry"]] == ["B"]

    main_gate = client.get("/api/reports?type=zone&leg=C").json()
    assert main_gate["header"]["zone"] == "main_gate"
    assert main_gate["header"]["leg"] == "C"
    assert main_gate["header"]["scope"] == "Main gate"
    assert main_gate["summary"]["counts"]["total"] == 5
    assert len(main_gate["timeline"]) == 6
    assert [row["leg"] for row in main_gate["telemetry"]] == ["C"]

    street = client.get("/api/reports?type=zone&zone=perimeter_street").json()
    assert street["summary"]["counts"]["total"] == 1
    assert len(street["timeline"]) == 18
    assert len(street["entities"]) == 12
    assert [row["leg"] for row in street["telemetry"]] == ["A"]


def test_incident_report_committed():
    data = client.get(
        "/api/reports?type=incident&alert_ids=1&alert_ids=3&alert_ids=7"
    ).json()
    assert data["header"]["scope"] == "3 selected alerts"
    assert data["summary"]["headline"] == INCIDENT_HEADLINE
    assert data["summary"]["counts"] == {
        "critical": 1, "high": 2, "medium": 0, "low": 0, "total": 3,
    }
    assert [alert["id"] for alert in data["alerts"]] == [1, 3, 7]
    assert [entity["id"] for entity in data["entities"]] == [13, 14, 17]
    assert len(data["timeline"]) == 11
    assert [card["zone"] for card in data["summary"]["zones"]] == [
        "basement_exit", "main_gate",
    ]
    assert [row["leg"] for row in data["telemetry"]] == ["B", "C"]
    assert data["header"]["data_as_of"] == "2026-06-12T06:50:11.000Z"

    duplicates = client.get(
        "/api/reports?type=incident&alert_ids=1&alert_ids=1"
    ).json()
    assert [alert["id"] for alert in duplicates["alerts"]] == [1]

    missing = client.get(
        "/api/reports?type=incident&alert_ids=999"
    ).json()
    assert missing["summary"]["headline"] == "Nothing in this scope."
    assert missing["summary"]["counts"]["total"] == 0


def test_filters():
    critical = client.get("/api/reports?type=site&severity=critical").json()
    assert critical["summary"]["counts"] == {
        "critical": 3, "high": 0, "medium": 0, "low": 0, "total": 3,
    }
    assert [alert["id"] for alert in critical["alerts"]] == [1, 5, 9]
    assert len(critical["summary"]["zones"]) == 3

    window = client.get(
        "/api/reports?type=site&from=2026-06-12T06:45:00Z"
        "&to=2026-06-12T07:11:00Z"
    ).json()
    assert [alert["id"] for alert in window["alerts"]] == [
        7, 8, 9, 10, 11, 12,
    ]
    assert window["summary"]["counts"]["total"] == 6
    assert len(window["timeline"]) == 24
    assert len(window["entities"]) == 16
    assert [row["leg"] for row in window["telemetry"]] == ["A", "C"]
    assert window["header"]["time_range"] == {
        "from": "2026-06-12T06:45:00Z", "to": "2026-06-12T07:11:00Z",
    }


def test_empty_scope():
    for query in (
        "type=zone&zone=roof",
        "type=incident",
        "type=incident&alert_ids=999",
    ):
        data = client.get(f"/api/reports?{query}").json()
        assert data["summary"]["headline"] == "Nothing in this scope."
        assert data["summary"]["counts"] == {
            "critical": 0, "high": 0, "medium": 0, "low": 0, "total": 0,
        }
        for key in ("zones", "timeline", "alerts", "entities", "telemetry"):
            value = data["summary"][key] if key == "zones" else data[key]
            assert value == []
        assert data["header"]["data_as_of"] is None

    view = client.get("/reports/view?type=zone&zone=roof")
    assert view.status_code == 200
    assert "Nothing in this scope." in view.text


def test_empty_database(tmp_path):
    conn = connect(tmp_path / "empty.db")
    init_db(conn)
    with _with_conn(conn) as test_client:
        data = test_client.get("/api/reports?type=site").json()
        assert data["summary"]["counts"]["total"] == 0
        assert len(data["summary"]["zones"]) == 3
        assert data["header"]["data_as_of"] is None
        assert data["timeline"] == [] and data["alerts"] == []
        assert data["entities"] == [] and data["telemetry"] == []
        assert data["summary"]["headline"] == (
            "No alerts across 3 patrol areas between 06:40 and 07:10; "
            "0 entities tracked."
        )
        assert test_client.get("/api/reports/markdown?type=site").status_code == 200
        assert test_client.get("/reports/view?type=site").status_code == 200
    app.dependency_overrides.clear()
    conn.close()


def test_param_errors():
    cases = (
        "/api/reports?type=nope",
        "/api/reports?type=zone",
        "/api/reports?type=zone&leg=Z",
        "/api/reports?type=zone&leg=B&zone=main_gate",
        "/api/reports?severity=urgent",
        "/api/reports?from=not-a-date",
        "/api/reports?from=2026-06-12T07:00:00Z&to=2026-06-12T06:00:00Z",
        "/api/reports?alert_ids=x",
        "/api/reports/markdown?type=nope",
        "/reports/view?type=nope",
    )
    for path in cases:
        response = client.get(path)
        assert response.status_code == 422, path
        assert "detail" in response.json()

    ignored = client.get("/api/reports?type=site&leg=B&zone=main_gate").json()
    assert ignored["header"]["leg"] is None
    assert ignored["header"]["zone"] is None


def test_determinism():
    conn = connect(DB_PATH)
    params = reports.normalize_report_params(type="site")
    first = reports.build_report(conn, params)
    second = reports.build_report(conn, params)
    assert json.dumps(first, sort_keys=False) == json.dumps(second, sort_keys=False)
    assert reports.render_markdown(first) == reports.render_markdown(second)
    assert reports.render_html(first) == reports.render_html(second)

    source = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
    for token in ("datetime.now", "utcnow", "time.time", "random", "uuid"):
        assert token not in source, f"app/reports.py contains {token}"

    incident = reports.normalize_report_params(
        type="incident", alert_ids=(1, 3, 7)
    )
    again = reports.build_report(conn, incident)
    assert json.dumps(again, sort_keys=False) == json.dumps(
        reports.build_report(conn, incident), sort_keys=False
    )
    assert again["header"]["data_as_of"] == "2026-06-12T06:50:11.000Z"
    conn.close()


def test_markdown_export():
    response = client.get("/api/reports/markdown?type=site")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"] == (
        'attachment; filename="report-site.md"'
    )
    body = response.text
    for token in (
        "# Site patrol report",
        "## Executive summary",
        "## Event timeline",
        "## Alert details",
        "## Entity table",
        "## Telemetry snapshot",
        "## Assumptions and limits",
        "![evidence](/media/thumbs/",
        "**Action:**",
        "12 alerts across 3 patrol areas",
    ):
        assert token in body, token
    assert response.text == client.get(
        "/api/reports/markdown?type=site"
    ).text

    zone = client.get("/api/reports/markdown?type=zone&zone=basement_exit")
    assert zone.headers["content-disposition"] == (
        'attachment; filename="report-zone-basement-exit.md"'
    )
    incident = client.get("/api/reports/markdown?type=incident&alert_ids=1")
    assert incident.headers["content-disposition"] == (
        'attachment; filename="report-incident.md"'
    )


def test_report_view():
    response = client.get("/reports/view?type=site")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert 'href="/static/report.css"' in body
    assert "<script" not in body
    assert '<main class="report">' in body
    for section in (
        "report-summary", "report-timeline", "report-alerts",
        "report-entities", "report-telemetry", "report-assumptions",
    ):
        assert f'id="{section}"' in body
    assert '<img class="report-thumb"' in body
    assert "Action:" in body
    assert "Back to reports" in body


def test_escaping(tmp_path):
    conn = connect(tmp_path / "escape.db")
    init_db(conn)
    _seed_alert(conn, "<script>alert(1)</script>")
    with _with_conn(conn) as test_client:
        view = test_client.get("/reports/view?type=zone&zone=basement_exit")
        assert view.status_code == 200
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in view.text
        assert "<script>alert(1)</script>" not in view.text
        assert "&lt;b&gt;now&lt;/b&gt;" in view.text

        markdown = test_client.get(
            "/api/reports/markdown?type=zone&zone=basement_exit"
        )
        assert markdown.status_code == 200
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in markdown.text
        assert "<script>alert(1)</script>" not in markdown.text
    app.dependency_overrides.clear()
    conn.close()


def test_missing_db(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, "DB_PATH", tmp_path / "missing.db")
    with TestClient(app) as test_client:
        for path in ("/api/reports", "/api/reports/markdown", "/reports/view"):
            response = test_client.get(path)
            assert response.status_code == 503
            assert response.json() == {"detail": "database not initialized"}
    assert not (tmp_path / "missing.db").exists()


def test_markdown_filename():
    assert reports.markdown_filename({"type": "site"}) == "report-site.md"
    assert reports.markdown_filename({"type": "incident"}) == "report-incident.md"
    assert reports.markdown_filename(
        {"type": "zone", "zone": "basement_exit"}
    ) == "report-zone-basement-exit.md"


def test_normalize_params_aliases():
    assert reports.normalize_report_params(type="ZONE", leg="c")["zone"] == "main_gate"
    assert reports.normalize_report_params(
        type="incident", alert_ids=(3, 1, 3)
    )["alert_ids"] == (1, 3)
    with pytest.raises(ValueError):
        reports.normalize_report_params(type="zone")
