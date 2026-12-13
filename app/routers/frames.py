"""Frame search over the SQLite FTS5 index and point lookup by playback time."""

import json
import math

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_conn, thumb_url
from app.search import frame_at, search_frames

router = APIRouter(tags=["frames"])


def _bbox_values(raw):
    """Stored bbox is 'x,y,w,h' in 0-1; return four finite floats or None."""
    if not raw:
        return None
    try:
        values = [float(part) for part in str(raw).split(",")]
    except ValueError:
        return None
    if len(values) != 4 or not all(math.isfinite(value) for value in values):
        return None
    return values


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


@router.get("/detections")
def frame_detections(frame_ids: str = "", conn=Depends(get_conn)):
    """Bounding boxes for one or more frames, keyed by frame id.

    Read-only and additive: evidence images ask for the frames they display so
    the browser can draw boxes without loading the whole detection table.
    """
    ids = sorted(
        {
            int(part.strip())
            for part in str(frame_ids).split(",")
            if part.strip().isdigit()
        }
    )
    if not ids:
        return {}
    grouped = {str(frame_id): [] for frame_id in ids}
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT id, frame_id, kind, label, color, bbox, conf FROM detections "
        f"WHERE frame_id IN ({placeholders}) ORDER BY frame_id, id",
        ids,
    )
    for row in rows:
        grouped[str(row["frame_id"])].append(
            {
                "id": row["id"],
                "frame_id": row["frame_id"],
                "kind": row["kind"],
                "label": row["label"],
                "color": row["color"],
                "bbox": _bbox_values(row["bbox"]),
                "conf": row["conf"],
            }
        )
    return grouped
