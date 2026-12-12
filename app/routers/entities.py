"""Entity cards and per-entity sightings."""

import json

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_conn, thumb_url

router = APIRouter(tags=["entities"])

ENTITY_COLUMNS = (
    "id, type, color, features, first_seen, last_seen, visits, "
    "best_frame_id, thumb_path"
)


def _entity(row):
    features = json.loads(row["features"])
    return {
        "id": row["id"],
        "type": row["type"],
        "color": row["color"],
        "zone": features.get("zone") or "unknown",
        "labels": features.get("labels") or [],
        "detection_count": features.get("detections") or 0,
        "first_seen": row["first_seen"],
        "last_seen": row["last_seen"],
        "visits": row["visits"],
        "best_frame_id": row["best_frame_id"],
        "thumb_path": row["thumb_path"],
        "thumb_url": thumb_url(row["thumb_path"]),
    }


@router.get("/entities")
def entities(conn=Depends(get_conn)):
    rows = conn.execute(
        f"SELECT {ENTITY_COLUMNS} FROM entities ORDER BY first_seen, id"
    )
    return [_entity(row) for row in rows]


@router.get("/entities/{entity_id}")
def entity_detail(entity_id: int, conn=Depends(get_conn)):
    row = conn.execute(
        f"SELECT {ENTITY_COLUMNS} FROM entities WHERE id = ?", (entity_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="entity not found")
    entity = _entity(row)
    sightings = conn.execute(
        "SELECT s.frame_id, s.ts, s.zone, f.video_offset, f.thumb_path "
        "FROM entity_sightings s JOIN frames f ON f.id = s.frame_id "
        "WHERE s.entity_id = ? ORDER BY s.ts",
        (entity_id,),
    )
    entity["sightings"] = [
        {
            "frame_id": sighting["frame_id"],
            "ts": sighting["ts"],
            "zone": sighting["zone"],
            "video_offset": sighting["video_offset"],
            "thumb_url": thumb_url(sighting["thumb_path"]),
        }
        for sighting in sightings
    ]
    return entity
