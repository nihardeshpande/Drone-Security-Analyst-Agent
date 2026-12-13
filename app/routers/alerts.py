"""Alert feed over the offline rule-engine rows."""

import json

from fastapi import APIRouter, Depends

from app.deps import get_conn, thumb_url

router = APIRouter(tags=["alerts"])

ALERT_COLUMNS = (
    "a.id, a.rule, a.severity, a.zone, a.ts, a.first_ts, a.last_ts, "
    "a.duration_sec, a.frame_count, f.leg, f.video_offset, "
    "a.entity_id, a.frame_id, a.evidence_frame_id, a.message, a.action, "
    "a.evidence_thumb, a.entities"
)


@router.get("/alerts")
def alerts(
    severity: str | None = None,
    zone: str | None = None,
    leg: str | None = None,
    conn=Depends(get_conn),
):
    where, params = [], []
    for column, value in (("a.severity", severity), ("a.zone", zone), ("f.leg", leg)):
        if value:
            where.append(f"{column} = ?")
            params.append(value)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT {ALERT_COLUMNS} FROM alerts a "
        f"LEFT JOIN frames f ON f.id = a.frame_id{clause} "
        "ORDER BY a.ts, a.id",
        params,
    )
    result = []
    for row in rows:
        alert = dict(row)
        alert["entities"] = json.loads(alert["entities"]) if alert["entities"] else []
        alert["evidence_url"] = thumb_url(alert["evidence_thumb"])
        result.append(alert)
    return result
