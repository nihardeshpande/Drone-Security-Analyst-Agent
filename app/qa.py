"""Deterministic QA agent over the committed SQLite data (feature 10).

Four local tools (search_frames, get_entity, get_alerts, get_summary) are
selected by a keyword router; answers are composed from their payloads.
`qa_cache` holds offline-built answers for the suggested questions. Pure
Python + SQLite: no network, no model, no writes at runtime.
"""

from __future__ import annotations

import json
import re

from app.config import COLOR_WORDS, LEGS
from app.routers.alerts import alerts as list_alerts
from app.routers.entities import entities as list_entities
from app.routers.overview import summary as summary_payload
from app.search import search_frames as find_frames

SEVERITIES = ("critical", "high", "medium", "low")

SEVERITY_RE = re.compile(r"\b(critical|high|medium|low)\b")
ALERT_RE = re.compile(
    r"\b(alerts?|alarms?|critical|high|medium|low|battery|burst|loitering)\b"
    r"|\bafter[-\s]hours\b"
)
HAPPENED_RE = re.compile(r"\b(happened|going on|occurred|activity)\b")
TIME_RE = re.compile(r"\b([01]\d|2[0-3]):([0-5]\d)\b")
LEG_RE = re.compile(r"\bleg\s*([abc])\b")
ENTITY_RE = re.compile(r"\b(entit(?:y|ies)|who|tracked)\b")
WHICH_RE = re.compile(r"\bwhich\b")
FRAME_RE = re.compile(
    r"\b(objects?|see|seen|frames?|video|footage|detections?|show)\b"
)
CHIP_RE = re.compile(
    r"\b(black|white|grey|gray|red|blue|green|silver|yellow|orange|brown)"
    r"\s+(car|cars|truck|trucks|van|vans|suv|suvs|sedan|sedans|pickup|pickups"
    r"|vehicle|vehicles|person|persons|people)\b"
)
NOUN_RE = re.compile(
    r"\b(person|persons|people|worker|workers|guard|guards|car|cars|truck"
    r"|trucks|van|vans|suv|suvs|sedan|sedans|pickup|pickups|vehicle|vehicles)\b"
)

ZONE_ALIASES = (
    ("basement", "basement_exit"),
    ("main gate", "main_gate"),
    ("gate", "main_gate"),
    ("perimeter", "perimeter_street"),
    ("street", "perimeter_street"),
)
ZONE_LEGS = {leg["zone"]: leg_id for leg_id, leg in LEGS.items()}
PERSON_WORDS = {"person", "persons", "people", "worker", "workers", "guard", "guards"}
TRUCK_WORDS = {"truck", "trucks", "pickup", "pickups"}

ARG_ORDER = {
    "search_frames": ("objects", "q", "leg"),
    "get_alerts": ("severity", "zone", "leg", "at"),
    "get_entity": ("kind", "color", "zone"),
}


def normalize(question):
    """Cache key and router input: case- and whitespace-insensitive."""
    return " ".join(str(question or "").lower().split())


def _zone(question):
    for alias, zone in ZONE_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", question):
            return zone
    return None


def _chip(question):
    match = CHIP_RE.search(question)
    if match:
        color, noun = match.group(1), match.group(2)
        if noun in PERSON_WORDS:
            name = "person"
        elif noun in TRUCK_WORDS:
            name = "truck"
        else:
            name = "car"
        return f"{name}:{color}"
    match = NOUN_RE.search(question)
    if match is None:
        return None
    noun = match.group(1)
    if noun in PERSON_WORDS:
        return "person"
    if noun in TRUCK_WORDS:
        return "truck"
    return "car"


def _explicit_leg(question):
    match = LEG_RE.search(question)
    return match.group(1).upper() if match else None


def _search_leg(question):
    return _explicit_leg(question) or ZONE_LEGS.get(_zone(question))


def route(question):
    """Map free-form text to one tool and its parameters; never raises."""
    q = normalize(question)
    time = TIME_RE.search(q)

    if ALERT_RE.search(q) or (time and HAPPENED_RE.search(q)):
        params = {}
        severity = SEVERITY_RE.search(q)
        if severity:
            params["severity"] = severity.group(1)
        zone = _zone(q)
        if zone:
            params["zone"] = zone
        leg = _explicit_leg(q)
        if leg:
            params["leg"] = leg
        if time:
            params["at"] = time.group(0)
        return {"tool": "get_alerts", "params": params}

    if ENTITY_RE.search(q) or (WHICH_RE.search(q) and NOUN_RE.search(q)) or (
        re.search(r"\bhow many\b", q) and NOUN_RE.search(q)
    ):
        params = {}
        noun = NOUN_RE.search(q)
        if noun:
            params["kind"] = (
                "person" if noun.group(1) in PERSON_WORDS else "vehicle"
            )
        color = next(
            (word for word in COLOR_WORDS if re.search(rf"\b{word}\b", q)), None
        )
        if color:
            params["color"] = color
        zone = _zone(q)
        if zone:
            params["zone"] = zone
        return {"tool": "get_entity", "params": params}

    chip = _chip(q)
    if FRAME_RE.search(q) or chip:
        params = {}
        if chip:
            params["objects"] = chip
        leg = _search_leg(q)
        if leg:
            params["leg"] = leg
        return {"tool": "search_frames", "params": params}

    return {"tool": "get_summary", "params": {}}


def _color_rows(conn, kind):
    return [
        [row["color"], row["n"]]
        for row in conn.execute(
            "SELECT color, COUNT(*) AS n FROM detections WHERE kind = ? "
            "GROUP BY color ORDER BY n DESC, color IS NULL, color",
            (kind,),
        )
    ]


def search_frames(conn, objects=None, q=None, leg=None):
    """Frame inventory when unfiltered; match metadata when filtered."""
    if not objects and not q and not leg:
        by_kind = {kind: 0 for kind in ("person", "vehicle")}
        for row in conn.execute(
            "SELECT kind, COUNT(*) AS n FROM detections GROUP BY kind"
        ):
            by_kind[row["kind"]] = row["n"]
        return {
            "mode": "inventory",
            "frame_count": conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0],
            "legs": [
                row["leg"]
                for row in conn.execute(
                    "SELECT DISTINCT leg FROM frames ORDER BY leg"
                )
            ],
            "detection_count": sum(by_kind.values()),
            "detections_by_kind": by_kind,
            "vehicle_colors": _color_rows(conn, "vehicle"),
            "person_colors": _color_rows(conn, "person"),
        }

    rows = find_frames(conn, leg=leg, chip=objects, q=q)
    first = rows[0] if rows else None
    last = rows[-1] if rows else None
    return {
        "mode": "frames",
        "query": {"objects": objects, "q": q, "leg": leg},
        "frame_count": len(rows),
        "legs": sorted({row["leg"] for row in rows}),
        "first": _frame_ref(first),
        "last": _frame_ref(last),
    }


def _frame_ref(row):
    if row is None:
        return None
    return {"leg": row["leg"], "video_offset": row["video_offset"]}


def get_alerts(conn, severity=None, zone=None, leg=None, at=None):
    rows = list_alerts(severity=severity, zone=zone, leg=leg, conn=conn)
    if at:
        rows = [row for row in rows if row["ts"][11:16] == at]
    by_severity = {level: 0 for level in SEVERITIES}
    for row in rows:
        by_severity[row["severity"]] += 1
    return {
        "mode": "alerts",
        "count": len(rows),
        "by_severity": by_severity,
        "latest": rows[-1] if rows else None,
        "alerts": rows,
    }


def get_entity(conn, kind=None, color=None, zone=None):
    rows = list_entities(conn=conn)
    if kind:
        rows = [row for row in rows if row["type"] == kind]
    if color:
        rows = [row for row in rows if row["color"] == color]
    if zone:
        rows = [row for row in rows if row["zone"] == zone]
    return {"mode": "entities", "count": len(rows), "entities": rows}


def get_summary(conn):
    return {"mode": "summary", **summary_payload(conn)}


TOOLS = {
    "search_frames": search_frames,
    "get_alerts": get_alerts,
    "get_entity": get_entity,
    "get_summary": get_summary,
}


def run_tool(conn, name, params):
    return TOOLS[name](conn, **params)


def _plural(count, one, many=None):
    return one if count == 1 else (many or f"{one}s")


def _spaces(value):
    return str(value or "unknown").replace("_", " ")


def _offset(seconds):
    seconds = float(seconds or 0)
    minutes = int(seconds // 60)
    return f"{minutes:02d}:{seconds - minutes * 60:04.1f}"


def _color_list(pairs):
    if not pairs:
        return "none"
    return ", ".join(
        f"{_spaces(color)} ({count})" for color, count in pairs[:2]
    )


def _chip_text(chip):
    name, _, color = chip.partition(":")
    return f"{color} {name}" if color else name


def _what(params):
    parts = []
    if params.get("objects"):
        parts.append(_chip_text(params["objects"]))
    if params.get("q"):
        parts.append(f"“{params['q']}”")
    if params.get("leg"):
        parts.append(f"leg {params['leg']}")
    return " + ".join(parts) or "those filters"


def _where(first, last, legs):
    start, end = _offset(first["video_offset"]), _offset(last["video_offset"])
    if len(legs) == 1:
        prefix = f"all on leg {legs[0]}"
    elif len(legs) == 2:
        prefix = f"across legs {legs[0]} and {legs[1]}"
    else:
        prefix = f"across legs {', '.join(legs[:-1])} and {legs[-1]}"
    if start == end:
        return f"{prefix}, at {start}"
    return f"{prefix}, from {start} to {end}"


def _answer(tool, payload, question=""):
    if tool == "get_summary":
        leg = _explicit_leg(question)
        if leg and leg in payload.get("per_leg", {}):
            return payload["per_leg"][leg]
        zone = _zone(question)
        if zone and zone in ZONE_LEGS:
            return payload["per_leg"].get(ZONE_LEGS[zone], payload["overall"])
        if re.search(r"\b(clips?|videos?|footage|legs?)\b", question):
            per_leg = payload.get("per_leg") or {}
            return " ".join([payload["overall"], *per_leg.values()])
        return payload["overall"]

    if tool == "search_frames":
        if payload["mode"] == "inventory":
            kinds = payload["detections_by_kind"]
            return (
                f"Across {payload['frame_count']} frames the vision pass recorded "
                f"{payload['detection_count']} detections — "
                f"{kinds['person']} person and {kinds['vehicle']} vehicle. "
                f"Top vehicle colours: {_color_list(payload['vehicle_colors'])}. "
                f"Person colours: {_color_list(payload['person_colors'])}."
            )
        count = payload["frame_count"]
        what = _what(payload["query"])
        if count == 0:
            return f"No frames match {what}."
        return (
            f"{count} {_plural(count, 'frame')} "
            f"{'matches' if count == 1 else 'match'} {what}: "
            f"{_where(payload['first'], payload['last'], payload['legs'])}."
        )

    if tool == "get_alerts":
        count = payload["count"]
        if count == 0:
            return "No alerts match that question."
        levels = payload["by_severity"]
        latest = payload["latest"]
        text = (
            f"{count} {_plural(count, 'alert')} "
            f"{'matches' if count == 1 else 'match'}: "
            f"{levels['critical']} critical, {levels['high']} high, "
            f"{levels['medium']} medium, {levels['low']} low. "
            f"Latest: “{latest['message']}” "
            f"({_spaces(latest['zone'])}, {latest['ts'][11:16]})."
        )
        if re.search(
            r"\b(action|actions|recommend|recommended|dispatch|handle|respond|response)\b",
            question,
        ) and latest.get("action"):
            text += f" Recommended action: {latest['action']}"
        return text

    if tool == "get_entity":
        count = payload["count"]
        if count == 0:
            return "No entities match that question."
        rows = payload["entities"]
        people = sum(1 for row in rows if row["type"] == "person")
        vehicles = count - people
        active = max(rows, key=lambda row: (row["visits"], -row["id"]))
        return (
            f"{count} {_plural(count, 'entity', 'entities')} "
            f"{'matches' if count == 1 else 'match'}: "
            f"{people} {_plural(people, 'person', 'people')} and "
            f"{vehicles} {_plural(vehicles, 'vehicle')}. "
            f"Most active: {active['type']} {active['color'] or 'unclassified'} "
            f"at {_spaces(active['zone'])} — {active['visits']} "
            f"{_plural(active['visits'], 'visit')}, first seen "
            f"{active['first_seen'][11:19]}."
        )

    raise ValueError(f"unknown QA tool: {tool}")


def _trace(tool, params):
    args = [
        f"{key}={params[key]}"
        for key in ARG_ORDER.get(tool, ())
        if params.get(key) not in (None, "")
    ]
    return f"tool:{tool}" + (f" {', '.join(args)}" if args else "")


def answer_local(conn, question):
    """Route, run one tool and compose the answer; never reads qa_cache."""
    intent = route(question)
    payload = run_tool(conn, intent["tool"], intent["params"])
    return {
        "answer": _answer(intent["tool"], payload, question),
        "tool_trace": [_trace(intent["tool"], intent["params"])],
    }


def cached_answer(conn, question):
    """Stored answer for an exact (normalized) question, or None."""
    row = conn.execute(
        "SELECT answer, tool_trace FROM qa_cache WHERE question = ?",
        (normalize(question),),
    ).fetchone()
    if row is None:
        return None
    return {
        "answer": row["answer"],
        "tool_trace": ["cache:hit", *json.loads(row["tool_trace"])],
    }


def answer(conn, question):
    return cached_answer(conn, question) or answer_local(conn, question)
