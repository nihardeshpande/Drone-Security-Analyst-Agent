"""Retrieval over the assistant knowledge base (feature 21).

FTS5 BM25 over `search_fts kind='kb'`, joined to `kb_chunks` for metadata
filters and source links. Pure Python + SQLite: no network, no model.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from app import qa

STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has
    have how i if in into is it its just me my no not of on or our should so
    than that the their them then there these they this those to was we were
    what when where which who why will with would you your
    """.split()
)

SECURITY_TERMS = (
    "alert", "alarm", "security", "patrol", "intrusion", "perimeter", "breach",
    "person", "people", "worker", "guard", "intruder", "vehicle", "car", "truck",
    "van", "gate", "basement", "loitering", "after-hours", "after hours",
    "battery", "altitude", "drone", "evidence", "privacy", "retention",
    "escalation", "incident", "suspicious", "authorised", "unauthorised",
    "camera", "footage", "zone", "record", "report", "event", "frame",
    "entity", "tracked", "log", "object", "clip", "clips", "video", "scene",
    "leg", "overview", "summary", "site",
)

TOKEN_RE = re.compile(r"[a-z0-9]+")
POLICY_RE = re.compile(
    r"\b(procedure|playbook|policy|sop|respond|response|steps?|should|"
    r"what do (we|i)|how do (we|i)|guidance|process|action|actions|"
    r"recommend|recommended|dispatch|handle|approach)\b"
)
BM25_FLOOR = -0.4


def _variants(token):
    """Cheap suffix variants so 'escalated' also hits 'escalate' (FTS has no stemming)."""
    variants = [token]
    if token.endswith("ing") and len(token) > 5:
        variants.append(token[:-3])
    if token.endswith("ed") and len(token) > 4:
        variants.extend((token[:-1], token[:-2]))
    elif token.endswith("d") and len(token) > 4:
        variants.append(token[:-1])
    if token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        variants.append(token[:-1])
    if token.endswith("ion") and len(token) > 5:
        variants.append(token[:-3])
    return variants


def _tokens(question):
    tokens = []
    for token in TOKEN_RE.findall(str(question or "").lower()):
        if len(token) < 2 or token in STOPWORDS:
            continue
        for variant in _variants(token):
            if variant not in tokens:
                tokens.append(variant)
    return tokens


def parse_filters(question):
    """Best-effort structured filters; always returns a dict."""
    text = qa.normalize(question)
    severity = qa.SEVERITY_RE.search(text)
    clock = qa.TIME_RE.search(text)
    return {
        "zone": qa._zone(text),
        "leg": qa._explicit_leg(text),
        "severity": severity.group(1) if severity else None,
        "at": clock.group(0) if clock else None,
        "chip": qa._chip(text),
        "tokens": _tokens(text),
    }


def is_security_related(question, filters=None):
    text = qa.normalize(question)
    filters = filters or {}
    if any(filters.get(key) for key in ("zone", "leg", "severity", "at", "chip")):
        return True
    return any(term in text for term in SECURITY_TERMS)


def _match(tokens):
    if not tokens:
        return None
    return " OR ".join(f'"{token}"' for token in tokens)


def _boost(chunk, filters, policy=False):
    score = 0.0
    if filters.get("zone") and chunk["zone"] == filters["zone"]:
        score += 2.0
    if filters.get("leg") and chunk["leg"] == filters["leg"]:
        score += 1.5
    if filters.get("severity") and chunk["severity"] == filters["severity"]:
        score += 1.0
    # A document whose title/slug names the question's subject is the specific
    # playbook, not a generic SOP that happens to mention the same words.
    title = set(
        TOKEN_RE.findall(
            f"{chunk['title']} {chunk.get('ref_id') or ''}".lower()
        )
    )
    score += min(3, len(title & set(filters["tokens"])))
    if chunk["kind"] == "doc":
        # Policy questions want the written playbook over a matching alert row.
        score += 3.0 if policy else 0.25
    return score


def _rows(conn, tokens):
    match = _match(tokens)
    if match is None:
        return conn.execute(
            "SELECT id, source, title, kind, text, zone, leg, ts_from, ts_to, "
            "severity, ref_type, ref_id, NULL AS rank FROM kb_chunks "
            "ORDER BY id LIMIT 50"
        ).fetchall()
    return conn.execute(
        "SELECT c.id, c.source, c.title, c.kind, c.text, c.zone, c.leg, "
        "c.ts_from, c.ts_to, c.severity, c.ref_type, c.ref_id, "
        "bm25(search_fts) AS rank "
        "FROM search_fts JOIN kb_chunks c ON c.id = CAST(search_fts.ref_id AS INTEGER) "
        "WHERE search_fts MATCH ? AND search_fts.kind = 'kb' "
        "LIMIT 50",
        (match,),
    ).fetchall()


def retrieve(conn, question, top_k=6):
    """Ranked chunks plus the weak-retrieval flag; never raises on empty KB."""
    filters = parse_filters(question)
    policy = POLICY_RE.search(qa.normalize(question)) is not None
    rows = _rows(conn, filters["tokens"])
    scored = []
    for row in rows:
        chunk = dict(row)
        rank = chunk.pop("rank")
        chunk["raw_bm25"] = rank
        chunk["score"] = (-float(rank) if rank is not None else 0.0) + _boost(
            chunk, filters, policy
        )
        scored.append(chunk)
    scored.sort(key=lambda chunk: (-chunk["score"], chunk["id"]))
    top = scored[: max(1, int(top_k))]

    if not top:
        weak = True
    elif top[0]["raw_bm25"] is None:
        weak = False
    else:
        weak = float(top[0]["raw_bm25"]) > BM25_FLOOR
    return {"chunks": top, "filters": filters, "weak": weak, "policy": policy}


def overlap(question, chunk):
    """Distinct query tokens present in a chunk; used to reject off-topic matches."""
    tokens = set(parse_filters(question)["tokens"])
    words = set(TOKEN_RE.findall(str(chunk["text"] or "").lower()))
    return len(tokens & words)


def source_url(chunk):
    kind = chunk["kind"]
    if kind == "doc":
        return f"/kb/{chunk['ref_id']}"
    if kind in ("alert", "zone"):
        zone = chunk.get("zone")
        return f"/alerts?zone={quote(zone)}" if zone else "/alerts"
    if kind == "event":
        return "/events"
    if kind == "entity":
        return "/entities"
    if kind == "telemetry":
        leg = chunk.get("leg")
        return f"/telemetry?leg={quote(leg)}" if leg else "/telemetry"
    return "/assistant"


def citation(chunk, index, snippet_chars=240):
    text = str(chunk["text"] or "")
    snippet = text if len(text) <= snippet_chars else text[: snippet_chars - 1] + "…"
    return {
        "id": f"S{index}",
        "title": chunk["title"],
        "kind": chunk["kind"],
        "url": source_url(chunk),
        "snippet": snippet,
        "ref_type": chunk.get("ref_type"),
        "ref_id": chunk.get("ref_id"),
        "zone": chunk.get("zone"),
        "leg": chunk.get("leg"),
        "severity": chunk.get("severity"),
        "ts_from": chunk.get("ts_from"),
    }


def sources(chunks, snippet_chars=240):
    return [
        citation(chunk, index, snippet_chars)
        for index, chunk in enumerate(chunks, start=1)
    ]
