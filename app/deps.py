"""Shared FastAPI dependency and JSON helpers for the read-only API."""

from fastapi import HTTPException

from app.config import DB_PATH
from app.db import connect


def get_conn():
    """One SQLite connection per request; never creates or writes the database."""
    if not DB_PATH.is_file():
        raise HTTPException(status_code=503, detail="database not initialized")
    conn = connect(DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def thumb_url(path):
    """Stored thumbnail path ("thumbnails/A/A_0000.jpg") as a media URL."""
    return "/media/thumbs/" + str(path).removeprefix("thumbnails/")


def video_url(file):
    return f"/media/videos/{file}"
