"""Overview endpoints: one-sentence summary, KPI counts and patrol legs."""

import json

from fastapi import APIRouter, Depends

from app.config import LEGS
from app.deps import get_conn, thumb_url, video_url
from app.routers.alerts import alerts as list_alerts

router = APIRouter(tags=["overview"])

SEVERITIES = ("critical", "high", "medium", "low")
ZONE_ORDER = tuple(dict.fromkeys(leg["zone"] for leg in LEGS.values()))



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


# ---------- Per-zone facts and template sentences (feature 19) ----------


def _zone_label(zone):
    return zone.replace("_", " ").capitalize()


def _shift(clock, seconds):
    """Add floored whole seconds to an HH:MM:SS clock, wrapping at midnight."""
    hours, minutes, secs = (int(part) for part in clock.split(":"))
    total = hours * 3600 + minutes * 60 + secs + int(seconds)
    return f"{(total // 3600) % 24:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def _zone_window(legs):
    """Patrol window across the legs mapped to one zone, seconds floored."""
    if not legs:
        return None
    return {
        "start": min(leg["clock_start"] for leg in legs),
        "end": max(_shift(leg["clock_start"], leg["duration_sec"]) for leg in legs),
    }


def _counts(alerts):
    counts = {severity: 0 for severity in SEVERITIES}
    for alert in alerts:
        counts[alert["severity"]] += 1
    return counts


def _status(counts):
    for severity in SEVERITIES:
        if counts[severity]:
            return severity
    return "clear"


def _entities_by_zone(conn):
    """One entity per zone from its features, ordered first_seen, id."""
    grouped = {}
    for row in conn.execute(
        "SELECT id, type, color, features, first_seen, last_seen, visits, thumb_path "
        "FROM entities ORDER BY first_seen, id"
    ):
        zone = json.loads(row["features"]).get("zone")
        grouped.setdefault(zone, []).append(
            {
                "id": row["id"],
                "type": row["type"],
                "color": row["color"],
                "visits": row["visits"],
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "thumb_url": thumb_url(row["thumb_path"]),
            }
        )
    return grouped


def _times(first_hm, last_hm):
    return f"at {first_hm}" if first_hm == last_hm else f"from {first_hm} to {last_hm}"


def _site_sentence(cards, entity_count):
    all_alerts = [alert for card in cards for alert in card["alerts"]]
    total = len(all_alerts)
    zones = len(ZONE_ORDER)
    counts = _counts(all_alerts)
    windows = [card["window"] for card in cards if card["window"]]
    if all_alerts:
        first = min(alert["ts"][11:16] for alert in all_alerts)
        last = max(alert["ts"][11:16] for alert in all_alerts)
    elif windows:
        first = min(window["start"] for window in windows)[:5]
        last = max(window["end"] for window in windows)[:5]
    else:
        first = last = "--:--"
    if total == 0:
        return (
            f"No alerts across {zones} patrol {_plural(zones, 'area')} "
            f"between {first} and {last}; "
            f"{entity_count} {_plural(entity_count, 'entity', 'entities')} tracked."
        )
    return (
        f"{total} {_plural(total, 'alert')} across {zones} patrol "
        f"{_plural(zones, 'area')} between {first} and {last}: "
        f"{counts['critical']} critical, {counts['high']} high, "
        f"{counts['medium']} medium and {counts['low']} low; "
        f"{entity_count} {_plural(entity_count, 'entity', 'entities')} tracked."
    )


def _zone_sentence(alerts, entities, unassigned, window):
    if not alerts:
        return _empty_zone_sentence(entities, window)
    counts = _counts(alerts)
    total = len(alerts)
    first = min(alert["ts"][11:16] for alert in alerts)
    last = max(alert["ts"][11:16] for alert in alerts)
    head = (
        f"{total} {_plural(total, 'alert')} "
        f"({counts['critical']} critical, {counts['high']} high, "
        f"{counts['medium']} medium, {counts['low']} low) "
        f"{_times(first, last)}; "
    )
    if unassigned:
        return head + "outside the configured patrol areas."
    people = sum(1 for entity in entities if entity["type"] == "person")
    vehicles = sum(1 for entity in entities if entity["type"] == "vehicle")
    return head + (
        f"{people} {_plural(people, 'person', 'people')} and "
        f"{vehicles} {_plural(vehicles, 'vehicle')} tracked."
    )


def _empty_zone_sentence(entities, window):
    people = sum(1 for entity in entities if entity["type"] == "person")
    vehicles = sum(1 for entity in entities if entity["type"] == "vehicle")
    if not entities:
        return (
            f"No alerts. No objects were tracked between "
            f"{window['start']} and {window['end']}."
        )
    return (
        f"No alerts. {people} {_plural(people, 'person', 'people')} and "
        f"{vehicles} {_plural(vehicles, 'vehicle')} were tracked between "
        f"{window['start']} and {window['end']}."
    )


def zone_facts(conn):
    """Every patrol-area card from SQL, with template summaries."""
    entities_by_zone = _entities_by_zone(conn)
    legs_by_zone = {}
    for leg in LEGS.values():
        legs_by_zone.setdefault(leg["zone"], []).append(leg)

    cards = []
    configured = set(ZONE_ORDER)
    for order, zone in enumerate(ZONE_ORDER, start=1):
        alerts = list_alerts(zone=zone, conn=conn)
        entities = entities_by_zone.get(zone, [])
        window = _zone_window(legs_by_zone[zone])
        counts = _counts(alerts)
        cards.append(
            {
                "zone": zone,
                "label": _zone_label(zone),
                "order": order,
                "unassigned": False,
                "window": window,
                "status": _status(counts),
                "counts": counts,
                "alert_count": len(alerts),
                "entities": entities,
                "alerts": alerts,
                "summary": _zone_sentence(alerts, entities, False, window),
            }
        )

    extra = sorted(
        row["zone"]
        for row in conn.execute("SELECT DISTINCT zone FROM alerts")
        if row["zone"] not in configured
    )
    for zone in extra:
        alerts = list_alerts(zone=zone, conn=conn)
        counts = _counts(alerts)
        cards.append(
            {
                "zone": zone,
                "label": _zone_label(zone),
                "order": len(cards) + 1,
                "unassigned": True,
                "window": None,
                "status": _status(counts),
                "counts": counts,
                "alert_count": len(alerts),
                "entities": [],
                "alerts": alerts,
                "summary": _zone_sentence(alerts, [], True, None),
            }
        )

    entity_count = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
    return {"summary": _site_sentence(cards, entity_count), "zones": cards}


def summary_zones(conn):
    payload = zone_facts(conn)
    cached = {
        row["zone"]: row["text"]
        for row in conn.execute("SELECT zone, text FROM zone_summaries")
    }
    for card in payload["zones"]:
        if card["zone"] in cached:
            card["summary"] = cached[card["zone"]]
    return payload


@router.get("/summary/zones")
def zones_summary(conn=Depends(get_conn)):
    return summary_zones(conn)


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
