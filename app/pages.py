"""Server-composed dashboard pages: one shell, one page table, real URLs."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app.config import CAPTION, LEGS

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

# Authored single-stroke icons; one system, no emoji or icon font.
_NAV_ICONS = {
    "overview": (
        '<rect x="3" y="3" width="7" height="7" rx="1.2"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1.2"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.2"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1.2"/>'
    ),
    "video": (
        '<rect x="2.5" y="5" width="19" height="14" rx="3"/>'
        '<path d="M10 9.2v5.6L14.6 12z"/>'
    ),
    "alerts": (
        '<path d="M12 3.5 20 18.5H4z"/>'
        '<path d="M12 8.5v5.2"/>'
        '<path d="M12 17.5h.01"/>'
    ),
    "events": (
        '<path d="M4 5h16M4 12h16M4 19h16"/>'
        '<circle cx="7" cy="5" r="1.1"/>'
        '<circle cx="7" cy="12" r="1.1"/>'
        '<circle cx="7" cy="19" r="1.1"/>'
    ),
    "search": (
        '<circle cx="10.5" cy="10.5" r="6"/>'
        '<path d="M15 15l5 5"/>'
    ),
    "entities": (
        '<circle cx="12" cy="8" r="3.2"/>'
        '<path d="M5.5 21c0-5.6 2.9-8.4 6.5-8.4s6.5 2.8 6.5 8.4"/>'
    ),
    "telemetry": (
        '<path d="M3 16l4.5-6 4 3.5L16 7l5 4"/>'
        '<path d="M3 20.5h18"/>'
    ),
    "assistant": (
        '<path d="M4 5h16v11H9l-5 4V5z"/>'
        '<path d="M8 9h8"/>'
    ),
    "reports": (
        '<path d="M6 2.5h12v19H6z"/>'
        '<path d="M9 7h6M9 11h6M9 15h4"/>'
    ),
}

PAGES = (
    {
        "key": "overview",
        "path": "/",
        "label": "Overview",
        "title": "Overview · Drone Security Analyst",
        "description": "Site summary, KPIs, patrol-area cards and the latest security alerts.",
        "fragment": "overview.html",
        "scripts": ("js/overview.js",),
        "nav": True,
    },
    {
        "key": "video",
        "path": "/video",
        "label": "Video",
        "title": "Patrol footage · Drone Security Analyst",
        "description": "Patrol player with a severity timeline, live captions, entities and flight telemetry.",
        "fragment": "video.html",
        "scripts": ("js/video.js",),
        "nav": True,
    },
    {
        "key": "alerts",
        "path": "/alerts",
        "label": "Alerts",
        "title": "Alerts · Drone Security Analyst",
        "description": "Evidence cards grouped and sorted by zone, rule and severity, ready for an incident report.",
        "fragment": "alerts.html",
        "scripts": ("js/alerts.js",),
        "nav": True,
    },
    {
        "key": "events",
        "path": "/events",
        "label": "Events",
        "title": "Event log · Drone Security Analyst",
        "description": "Sortable assignment-format event table with footage links and CSV export.",
        "fragment": "events.html",
        "scripts": ("js/events.js",),
        "nav": True,
    },
    {
        "key": "search",
        "path": "/search",
        "label": "Search",
        "title": "Frame search · Drone Security Analyst",
        "description": "Search patrol frames by leg, time window, object and caption text.",
        "fragment": "search.html",
        "scripts": ("js/search.js",),
        "nav": True,
    },
    {
        "key": "entities",
        "path": "/entities",
        "label": "Entities",
        "title": "Entities · Drone Security Analyst",
        "description": "Entity memory cards with type, colour, first and last seen, visits and a mini timeline.",
        "fragment": "entities.html",
        "scripts": ("js/entities.js",),
        "nav": True,
    },
    {
        "key": "telemetry",
        "path": "/telemetry",
        "label": "Telemetry",
        "title": "Telemetry · Drone Security Analyst",
        "description": "Altitude, battery and speed charts per patrol leg with alert markers.",
        "fragment": "telemetry.html",
        "scripts": ("js/telemetry.js",),
        "nav": True,
    },
    {
        "key": "assistant",
        "path": "/assistant",
        "label": "Assistant",
        "title": "Assistant · Drone Security Analyst",
        "description": "Ask the security assistant about site data, procedures or reports and inspect the evidence.",
        "fragment": "assistant.html",
        "scripts": ("js/assistant.js",),
        "nav": True,
    },
    {
        "key": "reports",
        "path": "/reports",
        "label": "Reports",
        "title": "Reports · Drone Security Analyst",
        "description": "Build and print site, zone and incident reports from the committed data.",
        "fragment": "reports.html",
        "scripts": ("js/reports.js",),
        "nav": True,
    },
    {
        "key": "experiments",
        "path": "/experiments",
        "label": "Experiments",
        "title": "Experiments · Drone Security Analyst",
        "description": "Sampling and entity-memory experiment results.",
        "fragment": "experiments.html",
        "scripts": ("js/experiments.js",),
        "nav": False,
    },
    {
        "key": "how-it-works",
        "path": "/how-it-works",
        "label": "How it works",
        "title": "How it works · Drone Security Analyst",
        "description": "Offline analysis pipeline and the online dashboard it feeds.",
        "fragment": "how-it-works.html",
        "scripts": (),
        "nav": False,
    },
)

PAGE_BY_KEY = {page["key"]: page for page in PAGES}


def _icon(key):
    return (
        '<svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" '
        'fill="none" stroke="currentColor" stroke-width="1.6" '
        f'stroke-linecap="round" stroke-linejoin="round">{_NAV_ICONS[key]}</svg>'
    )


def _nav(active_key):
    links = []
    for page in PAGES:
        if not page["nav"]:
            continue
        active = page["key"] == active_key
        classes = "nav-link is-active" if active else "nav-link"
        current = ' aria-current="page"' if active else ""
        links.append(
            f'<a class="{classes}" href="{page["path"]}"{current}>'
            f'{_icon(page["key"])}<span class="nav-label">{page["label"]}</span></a>'
        )
    return "\n".join(links)


CHART_PAGES = frozenset({"video", "telemetry"})


def _scripts(page):
    files = []
    if page["key"] in CHART_PAGES:
        files.append("vendor/chart.umd.min.js")
    files.append("js/core.js")
    files.append("js/shell.js")
    files.extend(page["scripts"])
    return "\n".join(
        f'<script src="/static/{name}" defer></script>' for name in files
    )


def _zone_options():
    options = ['<option value="">All zones</option>']
    seen = []
    for leg in LEGS.values():
        zone = leg["zone"]
        if zone in seen:
            continue
        seen.append(zone)
        options.append(
            f'<option value="{zone}">{zone.replace("_", " ").capitalize()}</option>'
        )
    return "".join(options)


def _leg_options():
    options = ['<option value="">All windows</option>']
    for leg_id, leg in LEGS.items():
        options.append(
            f'<option value="{leg_id}" data-zone="{leg["zone"]}">'
            f'{leg["clock_start"][:5]} · {leg["zone"].replace("_", " ").capitalize()}'
            "</option>"
        )
    return "".join(options)


def render_page(key):
    """Compose one page from the shell and its fragment. No request or DB."""
    page = PAGE_BY_KEY[key]
    layout = (TEMPLATES_DIR / "layout.html").read_text(encoding="utf-8")
    fragment = (TEMPLATES_DIR / "pages" / page["fragment"]).read_text(encoding="utf-8")
    return (
        layout.replace("{{TITLE}}", page["title"])
        .replace("{{DESCRIPTION}}", page["description"])
        .replace("{{PAGE_KEY}}", page["key"])
        .replace("{{NAV}}", _nav(key))
        .replace("{{BODY}}", fragment)
        .replace("{{CAPTION_MIN_MS}}", str(CAPTION["min_display_ms"]))
        .replace("{{ZONE_OPTIONS}}", _zone_options())
        .replace("{{LEG_OPTIONS}}", _leg_options())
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
