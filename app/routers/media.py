"""Video and thumbnail files from the committed data directory."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import THUMBS_DIR, VIDEOS_DIR

router = APIRouter(tags=["media"])


def _safe_path(root: Path, relative: str) -> Path:
    root = root.resolve()
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return candidate


@router.get("/videos/{file}")
def video(file: str):
    return FileResponse(_safe_path(VIDEOS_DIR, file), media_type="video/mp4")


@router.get("/thumbs/{path:path}")
def thumbnail(path: str):
    return FileResponse(_safe_path(THUMBS_DIR, path), media_type="image/jpeg")
