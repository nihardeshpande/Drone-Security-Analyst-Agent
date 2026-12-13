"""Server-composed dashboard pages: one layout, one page table, real URLs."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app.config import CAPTION

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

PAGES = (
    {
        "key": "overview",
        "path": "/",
        "label": "Overview",
        "title": "Overview · Drone Security Analyst",
        "description": "Patrol-area summary with per-zone alert cards and links to the footage.",
        "fragment": "overview.html",
        "scripts": ("js/overview.js",),
    },
    {
        "key": "video",
        "path": "/video",
        "label": "Video",
        "title": "Patrol footage · Drone Security Analyst",
        "description": "Patrol player with alert timeline, synced captions, replay and flight telemetry.",
        "fragment": "video.html",
        "scripts": ("js/video.js",),
    },
    {
        "key": "alerts",
        "path": "/alerts",
        "label": "Alerts",
        "title": "Alerts · Drone Security Analyst",
        "description": "Alert feed with severity and zone filters and a simulated-scenario switch.",
        "fragment": "alerts.html",
        "scripts": ("js/alerts.js",),
    },
    {
        "key": "events",
        "path": "/events",
        "label": "Events",
        "title": "Event log · Drone Security Analyst",
        "description": "Assignment-format event log with links to the matching footage.",
        "fragment": "events.html",
        "scripts": ("js/events.js",),
    },
    {
        "key": "search",
        "path": "/search",
        "label": "Search",
        "title": "Frame search · Drone Security Analyst",
        "description": "Frame search across patrol legs, time windows, objects and caption text.",
        "fragment": "search.html",
        "scripts": ("js/search.js",),
    },
    {
        "key": "entities",
        "path": "/entities",
        "label": "Entities",
        "title": "Entities · Drone Security Analyst",
        "description": "Entity memory cards with type, colour, zone, first and last seen and visits.",
        "fragment": "entities.html",
        "scripts": ("js/entities.js",),
    },
    {
        "key": "telemetry",
        "path": "/telemetry",
        "label": "Telemetry",
        "title": "Telemetry · Drone Security Analyst",
        "description": "Altitude, battery and speed charts per patrol leg with alert markers and links to the footage.",
        "fragment": "telemetry.html",
        "scripts": ("js/telemetry.js",),
    },
    {
        "key": "assistant",
        "path": "/assistant",
        "label": "Assistant",
        "title": "Assistant · Drone Security Analyst",
        "description": "Ask the security assistant about site data, procedures or reports, with cited sources.",
        "fragment": "assistant.html",
        "scripts": ("js/assistant.js",),
    },
    {
        "key": "reports",
        "path": "/reports",
        "label": "Reports",
        "title": "Reports · Drone Security Analyst",
        "description": "Build and print site, zone and incident reports from the committed data.",
        "fragment": "reports.html",
        "scripts": ("js/reports.js",),
    },
    {
        "key": "experiments",
        "path": "/experiments",
        "label": "Experiments",
        "title": "Experiments · Drone Security Analyst",
        "description": "Sampling and entity-memory experiment results.",
        "fragment": "experiments.html",
        "scripts": ("js/experiments.js",),
    },
    {
        "key": "how-it-works",
        "path": "/how-it-works",
        "label": "How it works",
        "title": "How it works · Drone Security Analyst",
        "description": "Offline analysis pipeline and the online dashboard it feeds.",
        "fragment": "how-it-works.html",
        "scripts": (),
    },
)

PAGE_BY_KEY = {page["key"]: page for page in PAGES}


def _nav(active_key):
    links = []
    for page in PAGES:
        active = page["key"] == active_key
        classes = "nav-link is-active" if active else "nav-link"
        current = ' aria-current="page"' if active else ""
        links.append(
            f'<a class="{classes}" href="{page["path"]}"{current}>{page["label"]}</a>'
        )
    return "\n".join(links)


CHART_PAGES = frozenset({"video", "telemetry"})


def _scripts(page):
    files = []
    if page["key"] in CHART_PAGES:
        files.append("vendor/chart.umd.min.js")
    files.append("js/core.js")
    files.extend(page["scripts"])
    return "\n".join(
        f'<script src="/static/{name}" defer></script>' for name in files
    )


def render_page(key):
    """Compose one page from the layout and its fragment. No request or DB."""
    page = PAGE_BY_KEY[key]
    layout = (TEMPLATES_DIR / "layout.html").read_text(encoding="utf-8")
    fragment = (TEMPLATES_DIR / "pages" / page["fragment"]).read_text(encoding="utf-8")
    return (
        layout.replace("{{TITLE}}", page["title"])
        .replace("{{DESCRIPTION}}", page["description"])
        .replace("{{NAV}}", _nav(key))
        .replace("{{BODY}}", fragment)
        .replace("{{CAPTION_MIN_MS}}", str(CAPTION["min_display_ms"]))
        .replace("{{SCRIPTS}}", _scripts(page))
    )


def register_pages(app: FastAPI):
    for page in PAGES:

        def endpoint(page_key=page["key"]):
            return HTMLResponse(content=render_page(page_key), status_code=200)

        app.add_api_route(
            page["path"],
            endpoint,
            methods=["GET"],
            include_in_schema=False,
            name=f"page-{page['key']}",
        )
