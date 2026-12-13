"""Deterministic printable reports over the committed SQLite snapshot (feature 20).

One builder produces a JSON-ready ReportDoc; the API, Markdown download, printable
HTML view and (later) the assistant all consume it. Rows come from the existing
alert/event/entity serializers and from SQL; prose is template text. There is no
wall clock, model call or network access, so identical params and DB contents
produce byte-identical output.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone

from app.config import LEGS, REPORTS
from app.routers.alerts import alerts as list_alerts
from app.routers.entities import entities as list_entities
from app.routers.events import events as list_events
from app.routers.overview import (
    SEVERITIES,
    _empty_zone_sentence,
    _plural,
    _site_sentence,
    _times,
    _zone_label,
    _zone_sentence,
    summary_zones,
    zone_facts,
)

TYPES = ("site", "zone", "incident")
TITLES = {
    "site": "Site patrol report",
    "zone": "Zone report",
    "incident": "Incident report",
}
NOTHING = "Nothing in this scope."
ZONE_ORDER = tuple(dict.fromkeys(leg["zone"] for leg in LEGS.values()))


def _clock(ts):
    return str(ts or "")[11:19] or "—"


def _date_time(ts):
    text = str(ts or "")
    if len(text) < 19:
        return "—"
    return f"{text[:10]} {text[11:19]} UTC"


def _parse_ts(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_bound(value, label):
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"invalid {label} timestamp: {text}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _max_ts(values):
    parsed = [item for item in (_parse_ts(value) for value in values) if item]
    if not parsed:
        return None
    return max(parsed).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _in_range(ts, from_dt, to_dt):
    parsed = _parse_ts(ts)
    if parsed is None:
        return False
    if from_dt and parsed < from_dt:
        return False
    if to_dt and parsed > to_dt:
        return False
    return True


def _overlap(start, end, from_dt, to_dt):
    start_dt = _parse_ts(start)
    end_dt = _parse_ts(end) or start_dt
    if start_dt is None:
        return False
    if to_dt and start_dt > to_dt:
        return False
    if from_dt and end_dt and end_dt < from_dt:
        return False
    return True


def normalize_report_params(
    type="site",
    leg=None,
    zone=None,
    ts_from=None,
    ts_to=None,
    severity=None,
    alert_ids=(),
):
    """Validate request params; raise ValueError with a short readable detail."""
    report_type = str(type or "site").strip().lower()
    if report_type not in TYPES:
        raise ValueError(f"unknown report type: {report_type}")

    raw_leg = None
    if leg not in (None, ""):
        raw_leg = str(leg).strip().upper()
        if raw_leg not in LEGS:
            raise ValueError(f"unknown leg: {raw_leg}")

    raw_zone = str(zone).strip() if zone not in (None, "") else None
    raw_severity = str(severity).strip().lower() if severity not in (None, "") else None
    if raw_severity and raw_severity not in SEVERITIES:
        raise ValueError(f"unknown severity: {raw_severity}")

    from_dt = _parse_bound(ts_from, "from")
    to_dt = _parse_bound(ts_to, "to")
    if from_dt and to_dt and from_dt > to_dt:
        raise ValueError("from must not be after to")

    if report_type == "zone":
        if raw_leg is None and raw_zone is None:
            raise ValueError("type=zone requires leg or zone")
        if raw_leg and raw_zone and LEGS[raw_leg]["zone"] != raw_zone:
            raise ValueError("leg and zone do not match")
        if raw_leg and raw_zone is None:
            raw_zone = LEGS[raw_leg]["zone"]
    elif report_type == "site":
        raw_leg = None
        raw_zone = None
    elif raw_leg and raw_zone and LEGS[raw_leg]["zone"] != raw_zone:
        raise ValueError("leg and zone do not match")

    ids = sorted({int(value) for value in (alert_ids or ())})
    return {
        "type": report_type,
        "leg": raw_leg,
        "zone": raw_zone,
        "from": ts_from or None,
        "to": ts_to or None,
        "from_dt": from_dt,
        "to_dt": to_dt,
        "severity": raw_severity,
        "alert_ids": tuple(ids),
    }


def _normalized(params):
    if "from_dt" in params:
        return params
    return normalize_report_params(
        type=params.get("type", "site"),
        leg=params.get("leg"),
        zone=params.get("zone"),
        ts_from=params.get("from"),
        ts_to=params.get("to"),
        severity=params.get("severity"),
        alert_ids=params.get("alert_ids", ()),
    )


def _counts(rows):
    counts = {severity: 0 for severity in SEVERITIES}
    for row in rows:
        counts[row["severity"]] += 1
    return counts


def _status(counts):
    for severity in SEVERITIES:
        if counts[severity]:
            return severity
    return "clear"


def _card(card, counts, alert_count, summary):
    return {
        "zone": card["zone"],
        "label": card["label"],
        "unassigned": bool(card.get("unassigned")),
        "window": card.get("window"),
        "status": _status(counts),
        "counts": counts,
        "alert_count": alert_count,
        "summary": summary,
    }


def _video_link(leg, offset):
    if leg is None or offset is None:
        return None
    return f"/video?leg={leg}&t={float(offset):.1f}"


def _select_alerts(conn, params):
    rows = list_alerts(conn=conn)
    if params["type"] == "incident":
        selected = set(params["alert_ids"])
        rows = [row for row in rows if row["id"] in selected]
    elif params["type"] == "zone":
        rows = [row for row in rows if row["zone"] == params["zone"]]

    if params["type"] == "incident":
        if params["zone"]:
            rows = [row for row in rows if row["zone"] == params["zone"]]
        if params["leg"]:
            rows = [row for row in rows if row["leg"] == params["leg"]]
    if params["severity"]:
        rows = [row for row in rows if row["severity"] == params["severity"]]
    if params["from_dt"] or params["to_dt"]:
        rows = [
            row
            for row in rows
            if _overlap(row["ts"], row.get("last_ts"), params["from_dt"], params["to_dt"])
        ]
    return rows


def _select_events(conn, params, alerts):
    rows = list_events(ts_from=None, ts_to=None, zone=None, conn=conn)
    if params["type"] == "zone":
        rows = [row for row in rows if row["zone"] == params["zone"]]
    elif params["type"] == "incident":
        zones = {alert["zone"] for alert in alerts}
        rows = [row for row in rows if row["zone"] in zones]
    if params["from_dt"] or params["to_dt"]:
        rows = [
            row
            for row in rows
            if _in_range(row["ts"], params["from_dt"], params["to_dt"])
        ]
    return rows


def _select_entities(conn, params, alerts):
    rows = list_entities(conn=conn)
    if params["type"] == "site":
        if params["from_dt"] or params["to_dt"]:
            rows = [
                row
                for row in rows
                if _overlap(
                    row["first_seen"], row["last_seen"], params["from_dt"], params["to_dt"]
                )
            ]
    elif params["type"] == "zone":
        rows = [row for row in rows if row["zone"] == params["zone"]]
        if params["from_dt"] or params["to_dt"]:
            rows = [
                row
                for row in rows
                if _overlap(
                    row["first_seen"], row["last_seen"], params["from_dt"], params["to_dt"]
                )
            ]
    else:
        referenced = set()
        for alert in alerts:
            if alert.get("entity_id"):
                referenced.add(alert["entity_id"])
            referenced.update(alert.get("entities") or [])
        rows = [row for row in rows if row["id"] in referenced]
    return rows


def _scope_legs(params, alerts):
    if params["type"] == "site":
        return set(LEGS)
    if params["type"] == "zone":
        return {leg_id for leg_id, leg in LEGS.items() if leg["zone"] == params["zone"]}
    return {alert["leg"] for alert in alerts if alert.get("leg")}


def _select_telemetry(conn, params, alerts):
    legs = _scope_legs(params, alerts)
    if not legs:
        return []
    grouped = {}
    rows = conn.execute(
        "SELECT leg, ts, altitude, battery FROM telemetry ORDER BY leg, ts"
    )
    for row in rows:
        if row["leg"] not in legs:
            continue
        if params["from_dt"] or params["to_dt"]:
            if not _in_range(row["ts"], params["from_dt"], params["to_dt"]):
                continue
        grouped.setdefault(row["leg"], []).append(row)

    result = []
    for leg_id, leg in LEGS.items():
        samples = grouped.get(leg_id)
        if not samples:
            continue
        batteries = [row["battery"] for row in samples if row["battery"] is not None]
        altitudes = [row["altitude"] for row in samples if row["altitude"] is not None]
        result.append(
            {
                "leg": leg_id,
                "zone": leg["zone"],
                "kind": leg["kind"],
                "rows": len(samples),
                "start_ts": samples[0]["ts"],
                "end_ts": samples[-1]["ts"],
                "battery_min": min(batteries) if batteries else None,
                "battery_max": max(batteries) if batteries else None,
                "altitude_min": min(altitudes) if altitudes else None,
                "altitude_max": max(altitudes) if altitudes else None,
            }
        )
    return result


def _frame_maxes(conn, legs, params):
    if not legs:
        return []
    values = []
    for row in conn.execute("SELECT leg, MAX(ts) AS ts FROM frames GROUP BY leg"):
        if row["leg"] not in legs:
            continue
        if params["from_dt"] or params["to_dt"]:
            if not _in_range(row["ts"], params["from_dt"], params["to_dt"]):
                continue
        values.append(row["ts"])
    return values


def _data_as_of(conn, params, alerts, events, entities, telemetry):
    values = []
    for alert in alerts:
        values.extend([alert.get("last_ts"), alert.get("ts")])
    for event in events:
        values.append(event["ts"])
    for entity in entities:
        values.append(entity["last_seen"])
    for leg in telemetry:
        values.extend([leg["start_ts"], leg["end_ts"]])
    values.extend(_frame_maxes(conn, _scope_legs(params, alerts), params))
    return _max_ts(values)


def _incident_headline(alerts, zone_count, entity_count):
    counts = _counts(alerts)
    total = len(alerts)
    if total == 0:
        return "No alerts selected."
    first = min(alert["ts"][11:16] for alert in alerts)
    last = max(alert["ts"][11:16] for alert in alerts)
    return (
        f"{total} selected {_plural(total, 'alert')} "
        f"({counts['critical']} critical, {counts['high']} high, "
        f"{counts['medium']} medium and {counts['low']} low) "
        f"{_times(first, last)} across {zone_count} "
        f"{_plural(zone_count, 'patrol area')}; {entity_count} "
        f"{_plural(entity_count, 'entity', 'entities')} referenced."
    )


def _group_by_zone(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["zone"], []).append(row)
    return grouped


def _summary_cards(conn, params, alerts, entities):
    facts = zone_facts(conn)["zones"]
    facts_by_zone = {card["zone"]: card for card in facts}
    cached = {
        row["zone"]: row["text"]
        for row in conn.execute("SELECT zone, text FROM zone_summaries")
    }
    alerts_by_zone = _group_by_zone(alerts)
    entities_by_zone = _group_by_zone(entities)
    unfiltered = params["type"] != "incident" and not (
        params["from_dt"] or params["to_dt"] or params["severity"]
    )

    if params["type"] == "site":
        ordered = [card for card in facts if not card["unassigned"]]
        ordered += [
            card
            for card in facts
            if card["unassigned"] and card["zone"] in alerts_by_zone
        ]
        cards = []
        for card in ordered:
            zone = card["zone"]
            zone_alerts = alerts_by_zone.get(zone, [])
            zone_entities = entities_by_zone.get(zone, [])
            counts = _counts(zone_alerts)
            if unfiltered and zone in cached:
                summary = cached[zone]
            elif unfiltered:
                summary = card["summary"]
            elif zone_alerts:
                summary = _zone_sentence(
                    zone_alerts, zone_entities, card["unassigned"], card["window"]
                )
            elif card["window"]:
                summary = _empty_zone_sentence(zone_entities, card["window"])
            else:
                summary = "No alerts."
            cards.append(_card(card, counts, len(zone_alerts), summary))

        if unfiltered:
            headline = summary_zones(conn)["summary"]
        else:
            sentence_cards = [
                dict(card, alerts=alerts_by_zone.get(card["zone"], []))
                for card in ordered
            ]
            headline = _site_sentence(sentence_cards, len(entities))
        return headline, cards

    if params["type"] == "zone":
        card = facts_by_zone.get(params["zone"])
        if card is None:
            return NOTHING, []
        zone_alerts = alerts_by_zone.get(params["zone"], [])
        zone_entities = entities_by_zone.get(params["zone"], [])
        counts = _counts(zone_alerts)
        if unfiltered and params["zone"] in cached:
            summary = cached[params["zone"]]
        elif unfiltered:
            summary = card["summary"]
        elif zone_alerts:
            summary = _zone_sentence(
                zone_alerts, zone_entities, card["unassigned"], card["window"]
            )
        elif card["window"]:
            summary = _empty_zone_sentence(zone_entities, card["window"])
        else:
            summary = "No alerts."
        return summary, [_card(card, counts, len(zone_alerts), summary)]

    order = [card["zone"] for card in facts if not card["unassigned"]]
    extra = sorted(zone for zone in alerts_by_zone if zone not in order)
    ordered_zones = [zone for zone in order if zone in alerts_by_zone] + extra
    cards = []
    for zone in ordered_zones:
        card = facts_by_zone.get(zone) or {
            "zone": zone,
            "label": _zone_label(zone),
            "unassigned": True,
            "window": None,
        }
        zone_alerts = alerts_by_zone.get(zone, [])
        zone_entities = entities_by_zone.get(zone, [])
        counts = _counts(zone_alerts)
        summary = _zone_sentence(
            zone_alerts, zone_entities, card["unassigned"], card["window"]
        )
        cards.append(_card(card, counts, len(zone_alerts), summary))
    return _incident_headline(alerts, len(cards), len(entities)), cards


def build_report(conn, params):
    """Compose one ReportDoc from the committed rows; pure of request/page state."""
    params = _normalized(dict(params or {}))
    alerts = _select_alerts(conn, params)
    events = _select_events(conn, params, alerts)
    entities = _select_entities(conn, params, alerts)
    telemetry = _select_telemetry(conn, params, alerts)
    headline, zone_cards = _summary_cards(conn, params, alerts, entities)

    counts = _counts(alerts)
    counts["total"] = len(alerts)
    if not alerts and not events and not entities and not telemetry and not zone_cards:
        headline = NOTHING

    if params["type"] == "site":
        scope = "All patrol areas"
    elif params["type"] == "zone":
        card = next(
            (item for item in zone_cards if item["zone"] == params["zone"]), None
        )
        scope = card["label"] if card else _zone_label(params["zone"])
    else:
        total = len(alerts)
        scope = (
            f"{total} selected {_plural(total, 'alert')}"
            if total
            else "No alerts selected"
        )

    header = {
        "type": params["type"],
        "title": TITLES[params["type"]],
        "site": REPORTS["site_name"],
        "scope": scope,
        "zone": params["zone"] if params["type"] != "site" else None,
        "leg": params["leg"] if params["type"] != "site" else None,
        "data_as_of": _data_as_of(conn, params, alerts, events, entities, telemetry),
        "time_range": (
            {"from": params["from"], "to": params["to"]}
            if params["from"] or params["to"]
            else None
        ),
        "severity": params["severity"],
        "data_notes": list(REPORTS["data_notes"]),
    }

    timeline = [
        {
            "id": row["id"],
            "ts": row["ts"],
            "zone": row["zone"],
            "leg": row["leg"],
            "video_offset": row["video_offset"],
            "kind": row["kind"],
            "text": row["text"],
            "video_url": _video_link(row["leg"], row["video_offset"]),
        }
        for row in events
    ]

    alert_rows = [
        {**row, "video_url": _video_link(row["leg"], row["video_offset"])}
        for row in alerts
    ]

    entity_rows = [
        {
            "id": row["id"],
            "type": row["type"],
            "color": row["color"],
            "zone": row["zone"],
            "labels": row["labels"],
            "detection_count": row["detection_count"],
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
            "visits": row["visits"],
            "thumb_url": row["thumb_url"],
        }
        for row in entities
    ]

    return {
        "header": header,
        "summary": {"headline": headline, "counts": counts, "zones": zone_cards},
        "timeline": timeline,
        "alerts": alert_rows,
        "entities": entity_rows,
        "telemetry": telemetry,
        "assumptions": list(REPORTS["limits"]),
    }


def markdown_filename(params):
    params = _normalized(dict(params or {}))
    if params["type"] == "site":
        return "report-site.md"
    if params["type"] == "incident":
        return "report-incident.md"
    slug = re.sub(r"[^a-z0-9]+", "-", (params["zone"] or "zone").lower()).strip("-")
    return f"report-zone-{slug or 'zone'}.md"


# ---------- Markdown rendering ----------


def _md(value):
    text = str(value if value is not None else "")
    return (
        text.replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", r"\|")
        .replace("\r", " ")
        .replace("\n", " ")
        .strip()
    )


def _md_link(doc, alert):
    if not alert["video_url"]:
        return "—"
    return f"[Open footage]({alert['video_url']})"


def _md_range(value):
    if not value:
        return "—"
    return f"{_md(value.get('from') or 'start')} to {_md(value.get('to') or 'end')}"


def render_markdown(doc):
    header = doc["header"]
    lines = [f"# {_md(header['title'])}", ""]
    lines += [
        f"- **Site:** {_md(header['site'])}",
        f"- **Scope:** {_md(header['scope'])}",
        f"- **Data as of:** {_date_time(header['data_as_of'])}",
        f"- **Time range:** {_md_range(header['time_range'])}",
        f"- **Severity filter:** {_md(header['severity']) or 'all'}",
    ]
    lines += [f"- **Data notes:** {_md(note)}" for note in header["data_notes"]]
    lines += ["", "## Executive summary", "", _md(doc["summary"]["headline"]), ""]

    counts = doc["summary"]["counts"]
    lines += [
        "| Severity | Count |",
        "| --- | ---: |",
        f"| Critical | {counts['critical']} |",
        f"| High | {counts['high']} |",
        f"| Medium | {counts['medium']} |",
        f"| Low | {counts['low']} |",
        f"| Total | {counts['total']} |",
        "",
    ]
    if not doc["summary"]["zones"]:
        lines += ["_Nothing in this scope._", ""]
    for card in doc["summary"]["zones"]:
        window = (
            f"{card['window']['start']}–{card['window']['end']}"
            if card["window"]
            else "—"
        )
        lines += [
            f"### {_md(card['label'])}",
            "",
            f"- Window: {_md(window)}",
            f"- Status: {_md(card['status'])}",
            f"- Alerts: {card['alert_count']}",
            f"- {_md(card['summary'])}",
            "",
        ]

    lines += ["## Event timeline", ""]
    if not doc["timeline"]:
        lines += ["_Nothing in this scope._", ""]
    else:
        lines += [
            "| Time | Zone | Event | Footage |",
            "| --- | --- | --- | --- |",
        ]
        for row in doc["timeline"]:
            footage = (
                f"[Open footage]({row['video_url']})" if row["video_url"] else "—"
            )
            lines.append(
                f"| {_clock(row['ts'])} | {_md(row['zone'])} | "
                f"{_md(row['text'])} | {footage} |"
            )
        lines.append("")

    lines += ["## Alert details", ""]
    if not doc["alerts"]:
        lines += ["_Nothing in this scope._", ""]
    for alert in doc["alerts"]:
        lines += [
            f"### {_md(alert['severity'].capitalize())} · "
            f"{_md(alert['rule'].replace('_', ' '))} · "
            f"{_md(alert['zone'])} · {_clock(alert['ts'])}",
            "",
        ]
        if alert.get("first_ts") and alert.get("last_ts"):
            lines.append(
                f"- Episode: {_clock(alert['first_ts'])}–{_clock(alert['last_ts'])}"
                f" · {float(alert.get('duration_sec') or 0):.1f} s"
                f" · {int(alert.get('frame_count') or 0)} frames"
            )
        lines += [
            f"- Message: {_md(alert['message'])}",
            f"- **Action:** {_md(alert.get('action') or 'No recommended action recorded.')}",
            f"- Evidence: ![evidence]({alert['evidence_url']})",
            f"- Footage: {_md_link(doc, alert)}",
            "",
        ]

    lines += ["## Entity table", ""]
    if not doc["entities"]:
        lines += ["_Nothing in this scope._", ""]
    else:
        lines += [
            "| Type | Colour | Zone | First seen | Last seen | Visits |",
            "| --- | --- | --- | --- | --- | ---: |",
        ]
        for entity in doc["entities"]:
            lines.append(
                f"| {_md(entity['type'])} | {_md(entity['color'] or 'unknown')} | "
                f"{_md(entity['zone'])} | {_clock(entity['first_seen'])} | "
                f"{_clock(entity['last_seen'])} | {entity['visits']} |"
            )
        lines.append("")

    lines += ["## Telemetry snapshot", ""]
    if not doc["telemetry"]:
        lines += ["_Nothing in this scope._", ""]
    else:
        lines += [
            "| Leg | Zone | Samples | Battery | Altitude | Window |",
            "| --- | --- | ---: | --- | --- | --- |",
        ]
        for leg in doc["telemetry"]:
            battery = (
                f"{leg['battery_min']:.1f}–{leg['battery_max']:.1f}%"
                if leg["battery_min"] is not None and leg["battery_max"] is not None
                else "—"
            )
            altitude = (
                f"{leg['altitude_min']:.1f}–{leg['altitude_max']:.1f} m"
                if leg["altitude_min"] is not None and leg["altitude_max"] is not None
                else "—"
            )
            lines.append(
                f"| {leg['leg']} | {_md(leg['zone'])} | {leg['rows']} | "
                f"{battery} | {altitude} | "
                f"{_clock(leg['start_ts'])}–{_clock(leg['end_ts'])} |"
            )
        lines.append("")

    lines += ["## Assumptions and limits", ""]
    lines += [f"- {_md(item)}" for item in doc["assumptions"]]
    return "\n".join(lines).rstrip() + "\n"


# ---------- Printable HTML rendering ----------


def _e(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def _range_html(value):
    if not value:
        return "—"
    return f"{_e(value.get('from') or 'start')} → {_e(value.get('to') or 'end')}"


def _empty(section):
    return f'<p class="report-empty">Nothing in this scope.</p>'


def _counts_html(counts):
    return "".join(
        f'<span class="report-count sev-{severity}">'
        f'<span class="report-dot" aria-hidden="true"></span>'
        f"{counts[severity]} {severity.capitalize()}</span>"
        for severity in SEVERITIES
    )


def render_html(doc):
    header = doc["header"]
    counts = doc["summary"]["counts"]
    e = _e

    notes = "".join(f"<li>{e(note)}</li>" for note in header["data_notes"])
    meta = (
        '<dl class="report-meta">'
        f"<div><dt>Site</dt><dd>{e(header['site'])}</dd></div>"
        f"<div><dt>Scope</dt><dd>{e(header['scope'])}</dd></div>"
        f"<div><dt>Data as of</dt><dd class=\"mono\">"
        f"{e(_date_time(header['data_as_of']))}</dd></div>"
        f"<div><dt>Time range</dt><dd class=\"mono\">"
        f"{_range_html(header['time_range'])}</dd></div>"
        f"<div><dt>Severity filter</dt><dd>{e(header['severity'] or 'All')}</dd></div>"
        "</dl>"
    )

    summary = (
        '<section class="report-section report-section--summary" '
        'id="report-summary">'
        '<h2>Executive summary</h2>'
        f'<p class="report-headline">{e(doc["summary"]["headline"])}</p>'
        f'<p class="report-counts">{_counts_html(counts)}'
        f'<span class="report-count"><span class="report-dot" aria-hidden="true"></span>'
        f'{counts["total"]} Total</span></p>'
    )
    if not doc["summary"]["zones"]:
        summary += _empty("summary")
    for card in doc["summary"]["zones"]:
        window = (
            f"{e(card['window']['start'])} – {e(card['window']['end'])}"
            if card["window"]
            else "—"
        )
        summary += (
            '<article class="report-zone-card">'
            f'<h3>{e(card["label"])}</h3>'
            f'<p class="report-zone-meta"><span class="mono">{window}</span>'
            f'<span class="badge sev-{e(card["status"])}">'
            f'{e(card["status"].capitalize())}</span></p>'
            f'<p>{e(card["summary"])}</p>'
            f'<p class="report-zone-counts">{_counts_html(card["counts"])}'
            f'<span class="report-count">{card["alert_count"]} Total</span></p>'
            "</article>"
        )
    summary += "</section>"

    timeline = (
        '<section class="report-section report-section--timeline" '
        'id="report-timeline">'
        "<h2>Event timeline</h2>"
    )
    if not doc["timeline"]:
        timeline += _empty("timeline")
    else:
        timeline += (
            '<table class="report-table"><thead><tr>'
            "<th>Time</th><th>Zone</th><th>Event</th><th>Footage</th>"
            "</tr></thead><tbody>"
        )
        for row in doc["timeline"]:
            footage = (
                f'<a href="{e(row["video_url"])}" target="_top">Open footage</a>'
                if row["video_url"]
                else "—"
            )
            timeline += (
                "<tr>"
                f'<td class="mono">{e(_clock(row["ts"]))}</td>'
                f"<td>{e(row['zone'])}</td>"
                f"<td>{e(row['text'])}</td>"
                f"<td>{footage}</td>"
                "</tr>"
            )
        timeline += "</tbody></table>"
    timeline += "</section>"

    alerts = (
        '<section class="report-section report-section--alerts" '
        'id="report-alerts">'
        "<h2>Alert details</h2>"
    )
    if not doc["alerts"]:
        alerts += _empty("alerts")
    for alert in doc["alerts"]:
        episode = ""
        if alert.get("first_ts") and alert.get("last_ts"):
            episode = (
                f'<p class="report-episode mono">{e(_clock(alert["first_ts"]))}'
                f'–{e(_clock(alert["last_ts"]))} · '
                f'{float(alert.get("duration_sec") or 0):.1f} s · '
                f'{int(alert.get("frame_count") or 0)} frames</p>'
            )
        footage = (
            f'<a href="{e(alert["video_url"])}" target="_top">Open footage</a>'
            if alert["video_url"]
            else "No footage recorded."
        )
        alerts += (
            f'<article class="report-alert sev-{e(alert["severity"])}">'
            '<div class="report-alert-head">'
            f'<span class="badge sev-{e(alert["severity"])}">'
            f'{e(alert["severity"].capitalize())}</span>'
            f'<span class="report-rule">{e(alert["rule"].replace("_", " "))}</span>'
            f'<span class="report-zone">{e(alert["zone"])}</span>'
            f'<span class="mono">{e(_clock(alert["ts"]))}</span>'
            "</div>"
            f"{episode}"
            f'<p class="report-message">{e(alert["message"])}</p>'
            f'<p class="report-action"><strong>Action:</strong> '
            f'{e(alert.get("action") or "No recommended action recorded.")}</p>'
            f'<img class="report-thumb" src="{e(alert["evidence_url"])}" alt="">'
            f'<p class="report-footage">{footage}</p>'
            "</article>"
        )
    alerts += "</section>"

    entities = (
        '<section class="report-section report-section--entities" '
        'id="report-entities">'
        "<h2>Entity table</h2>"
    )
    if not doc["entities"]:
        entities += _empty("entities")
    else:
        entities += (
            '<table class="report-table"><thead><tr>'
            "<th>Type</th><th>Colour</th><th>Zone</th>"
            "<th>First seen</th><th>Last seen</th><th>Visits</th>"
            "</tr></thead><tbody>"
        )
        for entity in doc["entities"]:
            entities += (
                "<tr>"
                f"<td>{e(entity['type'])}</td>"
                f"<td>{e(entity['color'] or 'unknown')}</td>"
                f"<td>{e(entity['zone'])}</td>"
                f'<td class="mono">{e(_clock(entity["first_seen"]))}</td>'
                f'<td class="mono">{e(_clock(entity["last_seen"]))}</td>'
                f"<td>{entity['visits']}</td>"
                "</tr>"
            )
        entities += "</tbody></table>"
    entities += "</section>"

    telemetry = (
        '<section class="report-section report-section--telemetry" '
        'id="report-telemetry">'
        "<h2>Telemetry snapshot</h2>"
    )
    if not doc["telemetry"]:
        telemetry += _empty("telemetry")
    else:
        telemetry += (
            '<table class="report-table"><thead><tr>'
            "<th>Leg</th><th>Zone</th><th>Samples</th>"
            "<th>Battery</th><th>Altitude</th><th>Window</th>"
            "</tr></thead><tbody>"
        )
        for leg in doc["telemetry"]:
            battery = (
                f"{leg['battery_min']:.1f}–{leg['battery_max']:.1f}%"
                if leg["battery_min"] is not None and leg["battery_max"] is not None
                else "—"
            )
            altitude = (
                f"{leg['altitude_min']:.1f}–{leg['altitude_max']:.1f} m"
                if leg["altitude_min"] is not None and leg["altitude_max"] is not None
                else "—"
            )
            telemetry += (
                "<tr>"
                f"<td>{e(leg['leg'])}</td>"
                f"<td>{e(leg['zone'])}</td>"
                f"<td>{leg['rows']}</td>"
                f"<td>{battery}</td>"
                f"<td>{altitude}</td>"
                f'<td class="mono">{e(_clock(leg["start_ts"]))}–'
                f'{e(_clock(leg["end_ts"]))}</td>'
                "</tr>"
            )
        telemetry += "</tbody></table>"
    telemetry += "</section>"

    assumptions = (
        '<section class="report-section report-section--assumptions" '
        'id="report-assumptions">'
        "<h2>Assumptions and limits</h2><ul class=\"report-limits\">"
        + "".join(f"<li>{e(item)}</li>" for item in doc["assumptions"])
        + "</ul></section>"
    )

    title = f"{header['title']} · {header['site']}"
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{e(title)}</title>"
        f'<meta name="description" content="{e(header["title"])} from the committed patrol data.">'
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
        '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700'
        '&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">'
        '<link rel="stylesheet" href="/static/report.css">'
        "</head><body>"
        f'<main class="report"><p class="report-back"><a href="/reports" '
        'target="_top">Back to reports</a></p>'
        f'<header class="report-header"><h1 class="report-title">{e(header["title"])}</h1>'
        f'<p class="report-site">{e(header["site"])}</p>{meta}'
        f'<ul class="report-notes">{notes}</ul></header>'
        f"{summary}{timeline}{alerts}{entities}{telemetry}{assumptions}"
        '<p class="report-footnote">Generated from the committed patrol snapshot '
        "— every value comes from SQLite and a template.</p>"
        "</main></body></html>"
    )
