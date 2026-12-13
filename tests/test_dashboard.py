import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
client = TestClient(app)

PANEL_IDS = (
    "summary-panel", "summary-text", "kpi-grid",
    "view-tabs", "tab-console", "tab-experiments", "tab-how",
    "view-console", "view-experiments", "view-how",
    "experiments-count", "experiments-status", "experiments-fps",
    "experiments-merge", "experiments-decision", "experiments-retry",
    "video-panel", "leg-tabs", "player", "player-status", "timeline",
    "timeline-markers", "timeline-progress", "timeline-playhead",
    "caption-panel", "caption-clock", "caption-zone", "caption-text",
    "replay-controls", "replay-start", "replay-speed", "replay-status",
    "alert-feed", "alert-filters", "alert-count", "alert-list",
    "alert-mode", "mode-real", "mode-simulated", "alert-mode-note",
    "map-panel", "site-map", "map-readout", "map-status",
    "telemetry-panel", "altitude-chart", "battery-chart",
    "telemetry-readout", "telemetry-status", "telemetry-note",
    "event-log", "event-list",
    "frame-search", "search-legs", "search-from", "search-to",
    "search-from-label", "search-to-label", "search-chips", "search-q",
    "search-clear", "search-count", "search-results",
    "entity-grid-section", "entity-grid", "entity-count",
    "chat-panel", "chat-log", "chat-suggestions", "chat-form",
    "chat-input", "chat-send", "chat-status",
    "toast-region",
)

API_PATHS = (
    "/api/summary", "/api/kpis", "/api/legs", "/api/alerts",
    "/api/events", "/api/frames/search", "/api/entities",
    "/api/telemetry", "/api/scenarios", "/api/experiments", "/api/qa",
)

CHART_SCRIPT = "https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"


def test_dashboard_page_served():
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")

    body = response.text
    assert "Drone Security Analyst" in body
    assert 'id="main"' in body
    assert '<video id="player" controls' in body
    assert "The mission-control dashboard arrives in feature 9" not in body

    for panel_id in PANEL_IDS:
        assert f'id="{panel_id}"' in body, f"missing panel #{panel_id}"


def test_dashboard_assets_served():
    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert "--critical" in css.text

    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]

    assert client.get("/static/nope.js").status_code == 404


def test_dashboard_references_every_endpoint():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    for path in API_PATHS:
        assert path in source, f"dashboard does not call {path}"
    for field in ("video_url", "evidence_url", "thumb_url"):
        assert field in source, f"dashboard does not use {field}"
    assert "http://" not in source
    assert "eval(" not in source
    assert "new Function" not in source


def test_dashboard_script_allowlist():
    body = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'src="https://cdn.tailwindcss.com"' in body
    assert CHART_SCRIPT in body
    assert 'src="/static/app.js" defer' in body
    assert "https://fonts.googleapis.com" in body

    scripts = re.findall(r'<script[^>]+src="([^"]+)"', body)
    assert scripts, "no scripts found"
    assert all(
        src in ("https://cdn.tailwindcss.com", CHART_SCRIPT, "/static/app.js")
        for src in scripts
    ), scripts
    assert 'src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js" defer' in body
    assert "onsubmit=" not in body


def test_dashboard_panels_have_states():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    body = (STATIC / "index.html").read_text(encoding="utf-8")
    for phrase in (
        "Loading", "No alerts", "No events", "No frames match", "No entities",
        "Video unavailable", "Retry", "Thinking", "Captions load",
        "No flight telemetry", "Charts unavailable", "Replay stopped",
        "Replay complete", "No simulated scenarios",
        "Loading experiment results", "No experiment results yet",
        "Results unavailable",
    ):
        assert phrase in source, f"missing state copy: {phrase}"
    assert "Not run yet" in body
    assert "aria-busy" in source
    assert "AbortController" in source


def test_dashboard_views_and_map():
    body = (STATIC / "index.html").read_text(encoding="utf-8")
    assert body.count('role="tablist"') == 1
    assert body.count('role="tab"') == 3
    assert body.count('role="tabpanel"') == 3
    assert body.count('aria-selected="true"') == 1
    assert 'id="tab-console"' in body and 'aria-selected="true"' in body

    for zone in ("perimeter_street", "basement_exit", "main_gate"):
        assert f'data-zone="{zone}"' in body
    for marker in ("telemetry-path", "drone-marker", "camera-marker"):
        assert f'id="{marker}"' in body
    assert 'id="site-map"' in body and 'role="img"' in body
    assert "<title id=\"map-svg-title\"" in body
    assert "<desc id=\"map-svg-desc\"" in body


def test_dashboard_wow_source_contract():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    for token in (
        "playbackRate", "playbackCursor", "timeupdate", "requestAnimationFrame",
        "window.Chart", "fireDueAlerts", "pulseZone",
        "loadExperiments", "experimentTable", "experiments-decision",
    ):
        assert token in source, f"missing dashboard capability: {token}"
    assert "http://" not in source
    assert "eval(" not in source
    assert "new Function" not in source


def test_static_mount_does_not_shadow_api():
    api_missing = client.get("/api/definitely-not-a-route")
    assert api_missing.status_code == 404
    assert api_missing.headers["content-type"].startswith("application/json")

    media_missing = client.get("/media/definitely-not-a-file")
    assert media_missing.status_code == 404
    assert media_missing.headers["content-type"].startswith("application/json")


def test_dashboard_is_self_contained():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'href="/static/styles.css"' in html
    assert "/docs" in html

    source = (STATIC / "app.js").read_text(encoding="utf-8")
    for forbidden in ("localStorage", "sessionStorage", "document.cookie"):
        assert forbidden not in source
