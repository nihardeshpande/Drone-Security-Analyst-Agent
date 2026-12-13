"""Frame search over the SQLite FTS5 index and point lookup by playback time."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_conn, thumb_url
from app.search import frame_at, search_frames

router = APIRouter(tags=["frames"])


def _frame_payload(row):
    return {
        "id": row["id"],
        "leg": row["leg"],
        "ts": row["ts"],
        "video_offset": row["video_offset"],
        "image_path": row["image_path"],
        "thumb_path": row["thumb_path"],
        "thumb_url": thumb_url(row["thumb_path"]),
        "caption": row["caption"],
        "raw_caption": row["raw_caption"],
        "objects": json.loads(row["objects_json"]) if row["objects_json"] else [],
        "zone": row["zone"],
    }


@router.get("/frames/search")
def frames_search(
    leg: str | None = None,
    ts_from: str | None = Query(None, alias="from"),
    ts_to: str | None = Query(None, alias="to"),
    objects: str | None = None,
    q: str | None = None,
    conn=Depends(get_conn),
):
    rows = search_frames(
        conn,
        leg=leg or None,
        ts_from=ts_from or None,
        ts_to=ts_to or None,
        chip=objects or None,
        q=q or None,
    )
    return [_frame_payload(row) for row in rows]


@router.get("/frames/at")
def frames_at(leg: str, t: float, conn=Depends(get_conn)):
    row = frame_at(conn, leg, t)
    if row is None:
        raise HTTPException(status_code=404, detail="frame not found")
    return _frame_payload(row)
