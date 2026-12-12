"""Overview endpoints: one-sentence summary, KPI counts and patrol legs."""

from fastapi import APIRouter, Depends

from app.config import LEGS
from app.deps import get_conn, video_url

router = APIRouter(tags=["overview"])

SEVERITIES = ("critical", "high", "medium", "low")


def _plural(count, singular, plural=None):
    return singular if count == 1 else (plural or f"{singular}s")


def _severity_counts(rows):
    counts = {severity: 0 for severity in SEVERITIES}
    for row in rows:
        counts[row["severity"]] = row["n"]
    return counts


def _frames_by_leg(conn):
    return {
        row["leg"]: row["n"]
        for row in conn.execute("SELECT leg, COUNT(*) AS n FROM frames GROUP BY leg")
    }


def _entities_by_leg(conn):
    return {
        row["leg"]: row["n"]
        for row in conn.execute(
            "SELECT f.leg, COUNT(DISTINCT s.entity_id) AS n "
            "FROM entity_sightings s JOIN frames f ON f.id = s.frame_id "
            "GROUP BY f.leg"
        )
    }


def _alerts_by_leg(conn):
    return {
        (row["leg"], row["severity"]): row["n"]
        for row in conn.execute(
            "SELECT f.leg, a.severity, COUNT(*) AS n "
            "FROM alerts a JOIN frames f ON f.id = a.frame_id "
            "GROUP BY f.leg, a.severity"
        )
    }


@router.get("/summary")
def summary(conn=Depends(get_conn)):
    by_severity = _severity_counts(
        conn.execute("SELECT severity, COUNT(*) AS n FROM alerts GROUP BY severity")
    )
    total_alerts = sum(by_severity.values())
    frame_count = conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0]
    entity_count = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
    event_count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    frames_by_leg = _frames_by_leg(conn)
    entities_by_leg = _entities_by_leg(conn)
    alerts_by_leg = _alerts_by_leg(conn)

    overall = (
        f"{total_alerts} {_plural(total_alerts, 'alert')} "
        f"({by_severity['critical']} critical, {by_severity['high']} high, "
        f"{by_severity['medium']} medium, {by_severity['low']} low) across "
        f"{len(LEGS)} {_plural(len(LEGS), 'patrol leg')}; "
        f"{entity_count} {_plural(entity_count, 'entity', 'entities')} and "
        f"{event_count} {_plural(event_count, 'event')} over "
        f"{frame_count} {_plural(frame_count, 'frame')}."
    )
    per_leg = {}
    for leg_id, leg in LEGS.items():
        frame_total = frames_by_leg.get(leg_id, 0)
        entity_total = entities_by_leg.get(leg_id, 0)
        alert_total = sum(
            alerts_by_leg.get((leg_id, severity), 0) for severity in SEVERITIES
        )
        per_leg[leg_id] = (
            f"Leg {leg_id} — {leg['kind']} over "
            f"{leg['zone'].replace('_', ' ')}, {leg['clock_start'][:5]}; "
            f"{frame_total} {_plural(frame_total, 'frame')}, "
            f"{entity_total} {_plural(entity_total, 'entity', 'entities')}, "
            f"{alert_total} {_plural(alert_total, 'alert')}."
        )
    return {"overall": overall, "per_leg": per_leg}


@router.get("/kpis")
def kpis(conn=Depends(get_conn)):
    by_severity = _severity_counts(
        conn.execute("SELECT severity, COUNT(*) AS n FROM alerts GROUP BY severity")
    )
    by_type = {kind: 0 for kind in ("person", "vehicle")}
    for row in conn.execute("SELECT type, COUNT(*) AS n FROM entities GROUP BY type"):
        by_type[row["type"]] = row["n"]
    return {
        "alert_count": sum(by_severity.values()),
        "alerts_by_severity": by_severity,
        "entity_count": conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
        "entities_by_type": by_type,
        "detection_count": conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0],
        "event_count": conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "frame_count": conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0],
        "leg_count": len(LEGS),
    }


@router.get("/legs")
def legs(conn=Depends(get_conn)):
    frames_by_leg = _frames_by_leg(conn)
    entities_by_leg = _entities_by_leg(conn)
    alerts_by_leg = _alerts_by_leg(conn)
    return [
        {
            "leg": leg_id,
            "kind": leg["kind"],
            "zone": leg["zone"],
            "duration_sec": leg["duration_sec"],
            "clock_start": leg["clock_start"],
            "video_file": leg["video_file"],
            "video_url": video_url(leg["video_file"]),
            "frame_count": frames_by_leg.get(leg_id, 0),
            "entity_count": entities_by_leg.get(leg_id, 0),
            "alert_count": sum(
                alerts_by_leg.get((leg_id, severity), 0) for severity in SEVERITIES
            ),
            "alerts_by_severity": {
                severity: alerts_by_leg.get((leg_id, severity), 0)
                for severity in SEVERITIES
            },
        }
        for leg_id, leg in LEGS.items()
    ]
