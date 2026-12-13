"""Simulated telemetry series for the playback cursor."""

from fastapi import APIRouter, Depends

from app.deps import get_conn

router = APIRouter(tags=["telemetry"])


@router.get("/telemetry")
def telemetry(leg: str | None = None, conn=Depends(get_conn)):
    where = " WHERE t.leg = ?" if leg else ""
    params = [leg] if leg else []
    rows = conn.execute(
        "SELECT t.leg, t.ts, f.video_offset, t.x, t.y, t.lat, t.lon, "
        "t.altitude, t.battery, t.speed, t.zone FROM telemetry t "
        "LEFT JOIN frames f ON f.leg = t.leg AND f.ts = t.ts"
        f"{where} ORDER BY t.leg, t.ts",
        params,
    )
    return [dict(row) for row in rows]
