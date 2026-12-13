import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pages import PAGES

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
LAYOUT = ROOT / "app" / "templates" / "layout.html"

client = TestClient(app)

PANEL_IDS = {
    "/": ("summary-text", "kpi-grid", "zone-grid", "zone-mode", "simulated-zone-grid"),
    "/video": ("player", "timeline", "caption-objects", "altitude-chart", "battery-chart"),
    "/alerts": ("alert-list", "alert-filters"),
    "/events": ("event-list",),
    "/search": ("search-results",),
    "/entities": ("entity-grid",),
    "/assistant": ("chat-form", "chat-log", "chat-suggestions", "chat-status"),
    "/experiments": ("experiments-fps", "experiments-merge", "experiments-qa"),
    "/telemetry": (
        "telemetry-page", "telemetry-legs", "telemetry-summary",
        "telemetry-altitude-chart", "telemetry-battery-chart",
        "telemetry-speed-chart", "telemetry-status", "telemetry-note",
    ),
    "/reports": (
        "report-builder", "report-form", "report-type", "report-zone",
        "report-alert-list", "report-preview", "report-print",
        "report-markdown", "report-json",
    ),
    "/how-it-works": ("pipeline-diagram",),
}

NAV_PATHS = [
    "/", "/video", "/alerts", "/events", "/search", "/entities",
    "/telemetry", "/assistant", "/reports", "/experiments", "/how-it-works",
]

NAV_LABELS = [
    "Overview", "Video", "Alerts", "Events", "Search", "Entities",
    "Telemetry", "Assistant", "Reports", "Experiments", "How it works",
]

API_PATHS = (
    "/api/summary", "/api/summary/zones", "/api/kpis", "/api/legs",
    "/api/alerts", "/api/events", "/api/frames/search", "/api/entities",
    "/api/telemetry", "/api/scenarios", "/api/experiments", "/api/qa",
    "/api/assistant", "/api/reports", "/api/reports/markdown",
)

STATE_COPY = (
    "Loading", "No alerts", "No events", "No frames match", "No entities",
    "Video unavailable", "Retry", "Thinking", "Captions load",
    "No telemetry samples", "No telemetry rows", "Charts unavailable",
    "Chart unavailable", "Telemetry unavailable", "Replay stopped",
    "Replay complete", "No simulated scenarios",
    "Loading experiment results", "No experiment results yet",
    "Results unavailable",
)


def rendered(path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


def nav_block(body):
    match = re.search(r'<nav class="primary-nav"[^>]*>(.*?)</nav>', body, re.S)
    assert match, "missing primary nav"
    return match.group(1)


def script_sources(body):
    return re.findall(r'<script[^>]+src="([^"]+)"', body)


def read_js(name):
    return (JS / name).read_text(encoding="utf-8")


def test_page_routes_served():
    for page in PAGES:
        body = rendered(page["path"])
        assert "Drone Security Analyst" in body
        assert 'id="main"' in body
        assert 'class="skip-link"' in body
        assert '<nav class="primary-nav"' in body
        assert "The mission-control dashboard arrives in feature 9" not in body
        for panel_id in PANEL_IDS[page["path"]]:
            assert f'id="{panel_id}"' in body, f"{page['path']} missing #{panel_id}"


def test_pages_do_not_leak_each_others_panels():
    overview = rendered("/")
    for panel_id in ("player", "alert-list", "chat-form", "search-results"):
        assert f'id="{panel_id}"' not in overview

    video = rendered("/video")
    for panel_id in ("chat-form", "entity-grid", "search-results"):
        assert f'id="{panel_id}"' not in video

    alerts = rendered("/alerts")
    assert 'id="player"' not in alerts
    assert 'id="chat-form"' not in alerts


def test_nav_is_shared_and_active():
    for page in PAGES:
        body = rendered(page["path"])
        nav = nav_block(body)
        hrefs = re.findall(r'href="([^"]+)"', nav)
        assert hrefs == NAV_PATHS
        labels = re.findall(r'>([^<]+)</a>', nav)
        assert labels == NAV_LABELS

        active = re.findall(r'<a class="nav-link is-active" href="([^"]+)" aria-current="page">', nav)
        assert active == [page["path"]]
        assert nav.count('aria-current="page"') == 1
        assert "http://" not in nav
        assert "https://" not in nav


def test_page_titles_and_descriptions():
    for page in PAGES:
        body = rendered(page["path"])
        assert re.search(r'<title>(.*?)</title>', body, re.S).group(1) == page["title"]
        description = re.search(r'<meta name="description" content="([^"]+)"', body)
        assert description, f"{page['path']} missing description"
        assert description.group(1) == page["description"]


def test_assets_served():
    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert "--critical" in css.text

    for script in (
        "js/core.js", "js/overview.js", "js/video.js", "js/telemetry.js",
        "js/alerts.js", "js/events.js", "js/search.js", "js/entities.js",
        "js/assistant.js", "js/experiments.js", "js/reports.js",
    ):
        response = client.get(f"/static/{script}")
        assert response.status_code == 200
        assert "javascript" in response.headers["content-type"]

    report_css = client.get("/static/report.css")
    assert report_css.status_code == 200
    assert report_css.headers["content-type"].startswith("text/css")

    vendor = client.get("/static/vendor/chart.umd.min.js")
    assert vendor.status_code == 200
    assert "javascript" in vendor.headers["content-type"]

    favicon = client.get("/static/favicon.svg")
    assert favicon.status_code == 200
    assert client.get("/static/nope.js").status_code == 404


def test_no_cdn_scripts():
    for page in PAGES:
        body = rendered(page["path"])
        sources = script_sources(body)
        allowed = {"/static/js/core.js"}
        allowed.update(f"/static/{script}" for script in page["scripts"])
        if page["key"] in ("video", "telemetry"):
            allowed.add("/static/vendor/chart.umd.min.js")
        assert set(sources) <= allowed, (page["path"], sources)
        assert "cdn.tailwindcss.com" not in body
        assert "cdn.jsdelivr.net" not in body
        assert "https://fonts.googleapis.com" in body


def test_script_order():
    for page in PAGES:
        expected = ["/static/js/core.js"] + [
            f"/static/{script}" for script in page["scripts"]
        ]
        if page["key"] in ("video", "telemetry"):
            expected = ["/static/vendor/chart.umd.min.js"] + expected
        assert script_sources(rendered(page["path"])) == expected, page["path"]


def test_shared_helpers_and_no_duplication():
    core = read_js("core.js")
    for helper in (
        "apiGet", "apiPost", "esc", "clock", "clockFromMs", "offsetLabel",
        "shortOffset", "humanize", "titleCase", "severityLabel", "ruleLabel",
        "entityTitle", "plural", "colorHex", "skeletonRows", "skeletonCards",
        "showError", "showEmpty", "focusPressed", "prefersReducedMotion",
        "readParams", "updateParams", "resolveLeg", "videoLink", "captionAt",
    ):
        assert helper in core, f"core.js missing {helper}"

    for path in JS.glob("*.js"):
        source = path.read_text(encoding="utf-8")
        for forbidden in ("http://", "eval(", "new Function", "localStorage", "sessionStorage", "document.cookie"):
            assert forbidden not in source, f"{path.name} contains {forbidden}"


def test_caption_hold_contract():
    core = read_js("core.js")
    video = read_js("video.js")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    page = rendered("/video")

    assert "function captionAt" in core
    assert "framesAt" in core
    assert "DSA.captionAt" in video
    assert "loadCaptionPreview" in video
    assert "DSA.API.framesAt" in video
    assert "+ 0.25" not in video
    assert "captionHoldMs" in video
    assert "dataset.minDisplayMs" in video
    assert "playbackRate" in video
    assert "textContent = row.caption" in video
    assert "renderCaptionRow" in video
    assert "renderObjects" in video
    assert 'id="caption-objects"' in page
    assert 'data-min-display-ms="1000"' in page
    assert ".caption-objects" in css
    assert ".object-chip" in css
    assert "min-height: 4.5em" in css

    for path in JS.glob("*.js"):
        if path.name == "core.js":
            continue
        source = path.read_text(encoding="utf-8")
        assert "DSA" in source, f"{path.name} does not use the shared helpers"
        for duplicate in ("function esc(", "function clock(", "function apiGet(", "function severityLabel("):
            assert duplicate not in source, f"{path.name} redefines {duplicate}"


def test_dashboard_references_every_used_endpoint():
    all_page_source = "\n".join(
        path.read_text(encoding="utf-8") for path in JS.glob("*.js")
    )
    for path in API_PATHS:
        assert path in all_page_source, f"dashboard does not call {path}"
    for field in ("video_url", "evidence_url", "thumb_url"):
        assert field in all_page_source, f"dashboard does not use {field}"


def test_deep_link_contract():
    core = read_js("core.js")
    assert "URLSearchParams" in core
    assert "history.replaceState" in core
    assert "resolveLeg" in core
    assert "videoLink" in core
    assert "leg[abc]" in core
    assert "leg[123]" in core

    search = read_js("search.js")
    for key in ("leg", "from", "to", "objects", "q"):
        assert f'params.get("{key}")' in search
        assert key in search
    assert "/video?leg=" in core

    alerts = read_js("alerts.js")
    for key in ("severity", "zone", "source"):
        assert f'params.get("{key}")' in alerts

    overview = read_js("overview.js")
    assert 'params.get("source")' in overview
    assert "updateParams" in overview

    video = read_js("video.js")
    assert 'params.get("leg")' in video
    assert 'params.get("t")' in video

    telemetry = read_js("telemetry.js")
    assert 'params.get("leg")' in telemetry
    assert "updateParams" in telemetry
    assert "videoLink" in telemetry

    reports = read_js("reports.js")
    for key in ("type", "zone", "severity", "from", "to", "alert_ids"):
        assert f'params.get("{key}")' in reports
    assert "DSA.updateParams" in reports
    assert "/reports/view?" in reports
    assert "contentWindow.print" in reports

    for path in JS.glob("*.js"):
        if path.name == "video.js":
            continue
        assert "seekTo" not in path.read_text(encoding="utf-8"), f"{path.name} seeks the player"


def test_zone_summary_contract():
    overview = read_js("overview.js")
    page = rendered("/")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for token in (
        "DSA.videoLink",
        "DSA.entityTitle",
        "DSA.severityLabel",
        "DSA.showError",
        "DSA.showEmpty",
        "No alerts",
        "aria-busy",
        "Simulated",
        "simulated-zone-grid",
        "zone-card",
    ):
        assert token in overview, f"overview.js missing {token}"

    assert 'id="zone-grid"' in page
    assert 'id="simulated-zone-grid"' in page
    assert 'id="zone-mode-real"' in page
    assert 'id="zone-mode-simulated"' in page
    assert 'id="latest-alert-list"' not in page
    assert 'id="latest-alerts"' not in page

    for selector in (
        ".zone-grid",
        ".zone-card",
        ".zone-alert",
        ".zone-summary",
        ".badge.sev-clear",
    ):
        assert selector in css, f"styles.css missing {selector}"


def test_states_preserved():
    all_page_source = "\n".join(
        path.read_text(encoding="utf-8") for path in JS.glob("*.js")
    )
    for phrase in STATE_COPY:
        assert phrase in all_page_source, f"missing state copy: {phrase}"
    assert "aria-busy" in all_page_source
    assert "AbortController" in read_js("search.js")
    assert "Not run yet" in rendered("/experiments")


def test_reports_page_is_a_working_builder():
    body = rendered("/reports")
    assert "Placeholder" not in body
    assert "static-lede" not in body
    assert script_sources(body) == [
        "/static/js/core.js", "/static/js/reports.js",
    ]
    assert 'id="report-preview"' in body
    assert 'id="report-alert-picker"' in body


def test_report_print_contract():
    css = client.get("/static/report.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    for token in (
        "@page", "size: A4", "break-before", "break-inside",
        "--paper: #FFFFFF", ".report-alert", ".report-table",
    ):
        assert token in css.text, f"report.css missing {token}"

    view = client.get("/reports/view?type=site")
    assert view.status_code == 200
    assert view.headers["content-type"].startswith("text/html")
    assert 'href="/static/report.css"' in view.text
    assert "<script" not in view.text
    assert 'id="report-summary"' in view.text
    assert 'id="report-timeline"' in view.text
    assert 'id="report-alerts"' in view.text
    assert 'id="report-entities"' in view.text
    assert 'id="report-telemetry"' in view.text
    assert 'id="report-assumptions"' in view.text


def test_patrol_map_removed():
    video = rendered("/video")
    for token in (
        "map-panel", "site-map", "map-readout", "map-status", "map-legend",
        "telemetry-path", "drone-marker", "camera-marker",
    ):
        assert token not in video, f"/video still contains {token}"

    source = read_js("video.js")
    for token in (
        "renderMapChrome", "renderMapTelemetry", "mapZones", "pulseZone",
        "showMapError", "site-map", "map-readout", "map-status",
    ):
        assert token not in source, f"video.js still contains {token}"

    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for token in (
        ".map-panel", ".map-stage", "#site-map", "#telemetry-path",
        "#drone-marker", "#camera-marker", ".map-legend", ".zone.is-pulse",
    ):
        assert token not in css, f"styles.css still contains {token}"


def test_telemetry_page_contract():
    page = rendered("/telemetry")
    assert "Placeholder" not in page
    assert 'id="telemetry-video-link"' in page
    assert 'role="img"' in page
    source = read_js("telemetry.js")
    for token in (
        "chart-marker", "sample-table", "battery_low", "altitude_out_of_band",
        "getPixelForValue", "showTable", "renderMarkers", "events: [\"click\"]",
        "No telemetry rows", "Chart unavailable",
    ):
        assert token in source, f"telemetry.js missing {token}"


def test_no_api_or_media_shadowing():
    api_missing = client.get("/api/definitely-not-a-route")
    assert api_missing.status_code == 404
    assert api_missing.headers["content-type"].startswith("application/json")

    media_missing = client.get("/media/definitely-not-a-file")
    assert media_missing.status_code == 404
    assert media_missing.headers["content-type"].startswith("application/json")

    page_missing = client.get("/definitely-not-a-page")
    assert page_missing.status_code == 404
    assert page_missing.headers["content-type"].startswith("application/json")


def test_keyboard_and_a11y_source():
    for page in PAGES:
        body = rendered(page["path"])
        assert body.count('class="skip-link"') == 1
        assert body.count('<nav class="primary-nav"') == 1
        assert body.count('aria-current="page"') == 1
        assert body.count("<h1>") == 1
        assert body.count("<main id=\"main\">") == 1

    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for token in (
        ":focus-visible", "prefers-reduced-motion", "--accent: #38BDF8",
        "--critical: #F43F5E", "--radius: 10px",
    ):
        assert token in css
    for token in ("aria-pressed", "aria-busy", "aria-label"):
        assert token in "\n".join(
            path.read_text(encoding="utf-8") for path in JS.glob("*.js")
        )


def test_layout_is_one_document():
    layout = LAYOUT.read_text(encoding="utf-8")
    for token in ("{{TITLE}}", "{{DESCRIPTION}}", "{{NAV}}", "{{BODY}}", "{{SCRIPTS}}"):
        assert token in layout
    assert 'id="main"' in layout
    assert 'id="toast-region"' in layout
