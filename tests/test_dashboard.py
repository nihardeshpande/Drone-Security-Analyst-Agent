import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
client = TestClient(app)

PANEL_IDS = (
    "summary-panel", "summary-text", "kpi-grid",
    "video-panel", "leg-tabs", "player", "player-status", "timeline",
    "timeline-markers", "timeline-progress", "timeline-playhead",
    "caption-panel", "caption-clock", "caption-zone", "caption-text",
    "alert-feed", "alert-filters", "alert-count", "alert-list",
    "event-log", "event-list",
    "frame-search", "search-legs", "search-from", "search-to",
    "search-from-label", "search-to-label", "search-chips", "search-q",
    "search-clear", "search-count", "search-results",
    "entity-grid-section", "entity-grid", "entity-count",
    "chat-panel", "chat-log", "chat-suggestions", "chat-form",
    "chat-input", "chat-send", "chat-status",
)

API_PATHS = (
    "/api/summary", "/api/kpis", "/api/legs", "/api/alerts",
    "/api/events", "/api/frames/search", "/api/entities", "/api/qa",
)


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
    assert 'src="/static/app.js" defer' in body
    assert "https://fonts.googleapis.com" in body

    scripts = re.findall(r'<script[^>]+src="([^"]+)"', body)
    assert scripts, "no scripts found"
    assert all(
        src in ("https://cdn.tailwindcss.com", "/static/app.js") for src in scripts
    ), scripts
    assert "onsubmit=" not in body


def test_dashboard_panels_have_states():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    for phrase in (
        "Loading", "No alerts", "No events", "No frames match", "No entities",
        "Video unavailable", "Retry", "Thinking", "Captions load",
    ):
        assert phrase in source, f"missing state copy: {phrase}"
    assert "aria-busy" in source
    assert "AbortController" in source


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
