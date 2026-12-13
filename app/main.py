"""FastAPI application: JSON endpoints and media from the committed SQLite DB."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import pages
from app.routers import (
    alerts,
    assistant,
    entities,
    events,
    experiments,
    frames,
    media,
    overview,
    qa,
    reports,
    scenarios,
    telemetry,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Drone Security Analyst Agent")

app.include_router(overview.router, prefix="/api")
app.include_router(alerts.router, prefix="/api")
app.include_router(events.router, prefix="/api")
app.include_router(frames.router, prefix="/api")
app.include_router(entities.router, prefix="/api")
app.include_router(telemetry.router, prefix="/api")
app.include_router(scenarios.router, prefix="/api")
app.include_router(experiments.router, prefix="/api")
app.include_router(qa.router, prefix="/api")
app.include_router(assistant.router, prefix="/api")
app.include_router(assistant.page_router)
app.include_router(reports.router, prefix="/api")
app.include_router(reports.view_router)
app.include_router(media.router, prefix="/media")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

pages.register_pages(app)
