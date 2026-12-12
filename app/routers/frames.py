"""Frame search over the SQLite FTS5 index and detection chips."""

from fastapi import APIRouter, Depends, Query

from app.deps import get_conn, thumb_url
from app.search import search_frames

router = APIRouter(tags=["frames"])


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
    return [
        {
            "id": row["id"],
            "leg": row["leg"],
            "ts": row["ts"],
            "video_offset": row["video_offset"],
            "image_path": row["image_path"],
            "thumb_path": row["thumb_path"],
            "thumb_url": thumb_url(row["thumb_path"]),
            "caption": row["caption"],
            "zone": row["zone"],
        }
        for row in rows
    ]
