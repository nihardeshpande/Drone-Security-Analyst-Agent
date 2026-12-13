"""Assignment-format event log."""

from fastapi import APIRouter, Depends, Query

from app.deps import get_conn

router = APIRouter(tags=["events"])


@router.get("/events")
def events(
    ts_from: str | None = Query(None, alias="from"),
    ts_to: str | None = Query(None, alias="to"),
    zone: str | None = None,
    conn=Depends(get_conn),
):
    where, params = [], []
    if ts_from:
        where.append("e.ts >= ?")
        params.append(ts_from)
    if ts_to:
        where.append("e.ts <= ?")
        params.append(ts_to)
    if zone:
        where.append("e.zone = ?")
        params.append(zone)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        "SELECT e.id, e.ts, e.zone, f.leg, f.video_offset, e.entity_id, "
        "e.frame_id, e.kind, e.text FROM events e "
        f"LEFT JOIN frames f ON f.id = e.frame_id{clause} "
        "ORDER BY e.ts, e.id",
        params,
    )
    return [dict(row) for row in rows]
