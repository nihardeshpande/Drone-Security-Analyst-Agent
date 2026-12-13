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
    "/": (
        "summary-text", "kpi-grid", "zone-grid", "latest-alert-list",
        "mini-assistant-form",
    ),
    "/video": (
        "player", "timeline", "now-panel", "now-caption", "caption-objects",
        "leg-alerts", "entity-strip", "altitude-chart", "battery-chart",
    ),
    "/alerts": (
        "alert-list", "alert-filters", "alert-zone-filters", "alert-group",
        "alert-sort", "alert-search", "alert-selection", "generate-report",
    ),
    "/events": (
        "event-list", "event-table", "event-zone", "event-from", "event-to",
        "event-csv",
    ),
    "/search": ("search-results", "search-legs", "search-chips", "search-q"),
    "/entities": ("entity-grid",),
    "/assistant": (
        "chat-form", "chat-log", "chat-suggestions", "chat-status",
        "evidence-list", "assistant-tabs",
    ),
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
}

NAV_PATHS = [
    "/", "/video", "/alerts", "/events", "/search", "/entities",
    "/telemetry", "/assistant", "/reports",
]

NAV_LABELS = [
    "Overview", "Video", "Alerts", "Events", "Search", "Entities",
    "Telemetry", "Assistant", "Reports",
]

API_PATHS = (
    "/api/summary", "/api/summary/zones", "/api/kpis", "/api/legs",
    "/api/alerts", "/api/events", "/api/frames/search", "/api/entities",
    "/api/telemetry", "/api/scenarios", "/api/detections", "/api/qa",
    "/api/assistant", "/api/reports", "/api/reports/markdown",
)

STATE_COPY = (
    "Loading", "No alerts", "No events", "No frames match", "No entities",
    "Video unavailable", "Retry", "Thinking", "Captions load",
    "No telemetry samples", "No telemetry rows", "Charts unavailable",
    "Chart unavailable", "Telemetry unavailable", "Replay stopped",
    "Replay complete", "No simulated scenarios",
)

SHARED_HELPERS = (
    "apiGet", "apiPost", "esc", "clock", "clockFromMs", "clockAt",
    "offsetLabel", "shortOffset", "humanize", "titleCase", "severityLabel",
    "severityRank", "severityBadge", "ruleLabel", "entityTitle", "plural",
    "colorHex", "skeletonRows", "skeletonCards", "showError", "showEmpty",
    "showEmptyAction", "focusPressed", "prefersReducedMotion", "readParams", "updateParams",
    "resolveLeg", "videoLink", "captionAt", "filterChip", "evidenceCard",
    "toast", "navigate", "sourceMode", "detectionColor", "detectionBox",
    "loadBoxes",
)


def rendered(path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


def nav_block(body):
    match = re.search(r'<nav class="rail-nav"[^>]*>(.*?)</nav>', body, re.S)
    assert match, "missing rail nav"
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
        assert '<nav class="rail-nav"' in body
        assert "The mission-control dashboard arrives in feature 9" not in body
        for panel_id in PANEL_IDS[page["path"]]:
            assert f'id="{panel_id}"' in body, f"{page['path']} missing #{panel_id}"


def test_pages_do_not_leak_each_others_panels():
    overview = rendered("/")
    for panel_id in ("player", "alert-list", "chat-form", "search-results"):
        assert f'id="{panel_id}"' not in overview

    video = rendered("/video")
    for panel_id in ("chat-form", "entity-grid", "search-results", "alert-list"):
        assert f'id="{panel_id}"' not in video

    alerts = rendered("/alerts")
    assert 'id="player"' not in alerts
    assert 'id="chat-form"' not in alerts

    assistant = rendered("/assistant")
    assert 'id="player"' not in assistant
    assert 'id="alert-list"' not in assistant


def test_shell_contract():
    for page in PAGES:
        body = rendered(page["path"])
        for token in (
            'id="global-search"', 'id="zone-filter"', 'id="leg-filter"',
            'id="source-real"', 'id="source-simulated"', 'id="status-pill"',
            'id="shortcuts-panel"', 'id="toast-region"', 'id="site-footer"',
            "Replaying patrol data", "Real footage", "Simulated scenario",
            "About this demo", "telemetry is simulated",
        ):
            assert token in body, f"{page['path']} missing shell token {token}"
        assert "/docs" in body


def test_nav_is_shared_and_active():
    for page in PAGES:
        body = rendered(page["path"])
        nav = nav_block(body)
        hrefs = re.findall(r'href="([^"]+)"', nav)
        assert hrefs == NAV_PATHS
        labels = re.findall(r'<span class="nav-label">([^<]+)</span>', nav)
        assert labels == NAV_LABELS

        active = re.findall(
            r'<a class="nav-link is-active" href="([^"]+)" aria-current="page">',
            nav,
        )
        if page["nav"]:
            assert active == [page["path"]]
        else:
            assert active == []
        assert nav.count('aria-current="page"') == (1 if page["nav"] else 0)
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
        "js/core.js", "js/shell.js", "js/overview.js", "js/video.js",
        "js/telemetry.js", "js/alerts.js", "js/events.js", "js/search.js",
        "js/entities.js", "js/assistant.js", "js/reports.js",
    ):
        response = client.get(f"/static/{script}")
        assert response.status_code == 200
        assert "javascript" in response.headers["content-type"]

    assert client.get("/static/js/experiments.js").status_code == 404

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
        allowed = {"/static/js/core.js", "/static/js/shell.js"}
        allowed.update(f"/static/{script}" for script in page["scripts"])
        if page["key"] in ("video", "telemetry"):
            allowed.add("/static/vendor/chart.umd.min.js")
        assert set(sources) <= allowed, (page["path"], sources)
        assert "cdn.tailwindcss.com" not in body
        assert "cdn.jsdelivr.net" not in body
        assert "https://fonts.googleapis.com" in body


def test_script_order():
    for page in PAGES:
        expected = ["/static/js/core.js", "/static/js/shell.js"] + [
            f"/static/{script}" for script in page["scripts"]
        ]
        if page["key"] in ("video", "telemetry"):
            expected = ["/static/vendor/chart.umd.min.js"] + expected
        assert script_sources(rendered(page["path"])) == expected, page["path"]


def test_shared_helpers_and_no_duplication():
    core = read_js("core.js")
    for helper in SHARED_HELPERS:
        assert helper in core, f"core.js missing {helper}"

    for path in JS.glob("*.js"):
        source = path.read_text(encoding="utf-8")
        for forbidden in (
            "http://", "eval(", "new Function", "localStorage",
            "sessionStorage", "document.cookie",
        ):
            assert forbidden not in source, f"{path.name} contains {forbidden}"

    for path in JS.glob("*.js"):
        if path.name == "core.js":
            continue
        source = path.read_text(encoding="utf-8")
        assert "DSA" in source, f"{path.name} does not use the shared helpers"
        for duplicate in (
            "function esc(", "function clock(", "function apiGet(",
            "function severityLabel(",
        ):
            assert duplicate not in source, f"{path.name} redefines {duplicate}"


def test_shell_keyboard_and_source_contract():
    shell = read_js("shell.js")
    for token in (
        "shortcuts-panel", "global-search", "zone-filter", "leg-filter",
        "source-real", "source-simulated", "keydown", 'event.key === "/"',
        'event.key === "?"', 'event.key === "g"', 'event.key === "a"',
        "/alerts",
    ):
        assert token in shell, f"shell.js missing {token}"
    assert 'page === "overview"' in shell
    assert 'switchEl.remove()' in shell
    assert "localStorage" not in shell


def test_overview_contract():
    overview = read_js("overview.js")
    page = rendered("/")
    for token in (
        "DSA.API.summaryZones", "DSA.videoLink", "DSA.severityBadge",
        "DSA.entityTitle", "zone-card", "zone-alerts-wrap", "latest-alert-list",
        "mini-assistant", "No alerts", "zoneSnapshot", "data-frame-id",
        "DSA.loadBoxes", "params.get(\"zone\")",
    ):
        assert token in overview, f"overview.js missing {token}"
    assert "sourceMode" not in overview
    assert 'id="zone-grid"' in page
    assert 'id="latest-alert-list"' in page
    assert 'id="simulated-zone-grid"' not in page
    assert 'class="box-legend"' in page


def test_evidence_box_contract():
    core = read_js("core.js")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for token in (
        "detectionColor", "detectionBox", "loadBoxes", "API.detections",
        "data-frame-id", "#f43f5e", "#fb923c", "#facc15", "#34d399",
        "media-frame", "bbox-layer",
    ):
        assert token in core, f"core.js missing {token}"
    assert "DSA.loadBoxes" in read_js("alerts.js")
    assistant = read_js("assistant.js")
    for token in ("DSA.loadBoxes", "media-frame", "bbox-layer"):
        assert token in assistant, f"assistant.js missing {token}"
    for selector in (".media-frame", ".bbox", ".box-legend", ".box-swatch"):
        assert selector in css, f"styles.css missing {selector}"


def test_removed_pages_are_gone():
    assert client.get("/experiments").status_code == 404
    assert client.get("/how-it-works").status_code == 404
    layout = LAYOUT.read_text(encoding="utf-8")
    assert "/experiments" not in layout
    assert "/how-it-works" not in layout


def test_alerts_contract():
    alerts = read_js("alerts.js")
    page = rendered("/alerts")
    for token in (
        "DSA.evidenceCard", "evidence-card", "alert-group", "alert-search",
        "alert-sort", "alert-group", "generate-report",
        "/reports?type=incident&alert_ids=", "checkbox",
        "No simulated scenarios", "sourceMode", "params.get(\"severity\")",
        "params.get(\"zone\")",
    ):
        assert token in alerts, f"alerts.js missing {token}"
    assert 'id="alert-selection"' in page
    assert 'id="generate-report"' in page
    assert "Clear all" in page


def test_video_contract():
    video = read_js("video.js")
    page = rendered("/video")
    for token in (
        "DSA.toast", "Jumped to", "DSA.clockAt", "seekTo", "leg-alerts",
        "entity-strip", "now-altitude", "now-caption",
        "Video unavailable", "Replay complete", "Charts unavailable",
        "No telemetry samples",
    ):
        assert token in video, f"video.js missing {token}"
    assert 'id="now-panel"' in page
    assert 'data-min-display-ms="1000"' in page
    assert 'id="leg-alerts"' in page
    assert 'id="entity-strip"' in page


def test_events_contract():
    events = read_js("events.js")
    page = rendered("/events")
    for token in (
        "event-csv", "th-sort", "Blob", "text/csv", "entityLabel",
        "No events recorded", "params.get(\"zone\")", "params.get(\"from\")",
        "params.get(\"to\")", "DSA.videoLink",
    ):
        assert token in events, f"events.js missing {token}"
    assert 'id="event-table"' in page
    assert 'id="event-csv"' in page


def test_search_contract():
    search = read_js("search.js")
    for token in (
        "frame-caption-hover", "AbortController", "params.get(\"zone\")",
        "params.get(\"from\")", "params.get(\"to\")", "params.get(\"objects\")",
        "params.get(\"q\")", "No frames match", "DSA.videoLink",
    ):
        assert token in search, f"search.js missing {token}"


def test_entities_contract():
    entities = read_js("entities.js")
    for token in (
        "entity-timeline", "entity-span", "params.get(\"zone\")",
        "params.get(\"leg\")", "No entities", "DSA.entityTitle",
    ):
        assert token in entities, f"entities.js missing {token}"


def test_assistant_contract():
    assistant = read_js("assistant.js")
    page = rendered("/assistant")
    for token in (
        "parsed-row", "parsed-chip", "evidence-list", "highlightSource",
        "assistant-tab-evidence", "Open report", "Thinking", '.get("q")',
        "cite-ref", "is-highlighted", "sourceCard", "lookup", "ref_id",
        "DSA.loadBoxes", "media-frame",
    ):
        assert token in assistant, f"assistant.js missing {token}"
    assert 'id="evidence-panel"' in page
    assert 'id="assistant-tabs"' in page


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
    assert "min-height: 4.4em" in css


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
    for key in ("leg", "zone", "from", "to", "objects", "q"):
        assert f'params.get("{key}")' in search
    assert "/video?leg=" in core

    alerts = read_js("alerts.js")
    for key in ("severity", "zone", "leg"):
        assert f'params.get("{key}")' in alerts
    assert "sourceMode" in alerts

    overview = read_js("overview.js")
    assert 'params.get("zone")' in overview
    assert "sourceMode" not in overview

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


def test_states_preserved():
    all_page_source = "\n".join(
        path.read_text(encoding="utf-8") for path in JS.glob("*.js")
    )
    for phrase in STATE_COPY:
        assert phrase in all_page_source, f"missing state copy: {phrase}"
    assert "aria-busy" in all_page_source
    assert "AbortController" in read_js("search.js")


def test_reports_page_is_a_working_builder():
    body = rendered("/reports")
    assert "Placeholder" not in body
    assert "static-lede" not in body
    assert script_sources(body) == [
        "/static/js/core.js", "/static/js/shell.js", "/static/js/reports.js",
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
        "getPixelForValue", "showTable", "renderMarkers", 'events: ["click"]',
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


def test_design_tokens_and_components():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for token in (
        "--bg: #0b0f17", "--panel: #111827", "--card: #161e2e",
        "--border: #243044", "--text: #e6edf7", "--muted: #8b9bb4",
        "--accent: #6366f1", "--critical: #f43f5e", "--high: #fb923c",
        "--medium: #facc15", "--low: #60a5fa", "--normal: #34d399",
        "--radius: 12px", "150ms", "JetBrains Mono", "Inter",
        ":focus-visible", "prefers-reduced-motion",
    ):
        assert token in css, f"styles.css missing token {token}"
    for selector in (
        ".rail-nav", ".topbar", ".status-pill", ".filter-chip",
        ".severity-pill", ".evidence-card", ".selection-bar", ".alert-grid",
        ".zone-grid", ".zone-card", ".entity-timeline", ".frame-caption-hover",
        ".data-table", ".assistant-tabs", ".shortcuts-panel", ".toast",
    ):
        assert selector in css, f"styles.css missing {selector}"
    for severity in ("sev-critical", "sev-high", "sev-medium", "sev-low", "sev-normal"):
        assert severity in css


def test_keyboard_and_a11y_source():
    for page in PAGES:
        body = rendered(page["path"])
        assert body.count('class="skip-link"') == 1
        assert body.count('<nav class="rail-nav"') == 1
        assert body.count('aria-current="page"') == (1 if page["nav"] else 0)
        assert body.count("<h1>") == 1
        assert body.count("<main id=\"main\">") == 1
        assert 'aria-label="Primary"' in body

    js = "\n".join(path.read_text(encoding="utf-8") for path in JS.glob("*.js"))
    for token in ("aria-pressed", "aria-busy", "aria-label"):
        assert token in js


def test_layout_is_one_document():
    layout = LAYOUT.read_text(encoding="utf-8")
    for token in (
        "{{TITLE}}", "{{DESCRIPTION}}", "{{NAV}}", "{{BODY}}", "{{SCRIPTS}}",
        "{{ZONE_OPTIONS}}", "{{LEG_OPTIONS}}", "{{PAGE_KEY}}",
    ):
        assert token in layout
    assert 'id="main"' in layout
    assert 'id="toast-region"' in layout
    assert 'id="shortcuts-panel"' in layout
    assert 'id="site-footer"' in layout
