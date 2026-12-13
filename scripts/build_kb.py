"""Build the assistant knowledge base: documents + generated site-data chunks.

Usage: python -m scripts.build_kb [--data-dir DIR]

The rebuild is full and idempotent: kb_chunks and the kind='kb' rows in
search_fts are replaced, then one chunk per document and per site record is
written. Offline only; app/ never imports this module.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from app.config import DATA_DIR, KB_DOCS
from app.db import connect, init_db
from app.routers.alerts import alerts as list_alerts
from app.routers.entities import entities as list_entities
from app.routers.events import events as list_events
from app.routers.overview import zone_facts

HEADING_RE = re.compile(r"^#{1,6}\s*", re.MULTILINE)
BULLET_RE = re.compile(r"^\s*[-*]\s+", re.MULTILINE)
BOLD_RE = re.compile(r"(\*\*|__)")

INSERT_CHUNK = """
INSERT INTO kb_chunks
    (source, title, kind, text, zone, leg, ts_from, ts_to, severity, ref_type, ref_id)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
INSERT_FTS = "INSERT INTO search_fts (text, kind, ref_id) VALUES (?, 'kb', ?)"


class KBError(Exception):
    pass


def _plain(markdown):
    """Strip the small Markdown subset used by data/kb into indexed prose."""
    text = HEADING_RE.sub("", markdown)
    text = BULLET_RE.sub("", text)
    text = BOLD_RE.sub("", text)
    return " ".join(text.replace("`", "").split())


def _clock(ts):
    return str(ts or "")[11:16]


def load_docs(kb_dir):
    docs = []
    for slug in KB_DOCS:
        path = Path(kb_dir) / f"{slug}.md"
        if not path.is_file():
            raise KBError(f"missing knowledge-base document: {path}")
        markdown = path.read_text(encoding="utf-8").strip()
        if not markdown:
            raise KBError(f"empty knowledge-base document: {path}")
        lines = markdown.splitlines()
        first = lines[0]
        title = first.lstrip("#").strip() if first.startswith("#") else slug
        # Drop the title line: it is stored separately and would only repeat
        # itself in retrieved snippets.
        body = "\n".join(lines[1:]) if first.startswith("# ") else markdown
        text = _plain(body)
        if not text:
            raise KBError(f"knowledge-base document has no prose: {path}")
        docs.append(
            {
                "source": f"kb/{slug}.md",
                "title": title,
                "kind": "doc",
                "text": text,
                "ref_type": "doc",
                "ref_id": slug,
            }
        )
    return docs


def alert_chunks(conn):
    chunks = []
    for row in list_alerts(conn=conn):
        episode = ""
        if row.get("first_ts") and row.get("last_ts"):
            episode = (
                f" Episode from {_clock(row['first_ts'])} to "
                f"{_clock(row['last_ts'])} ({float(row.get('duration_sec') or 0):.1f} s, "
                f"{int(row.get('frame_count') or 0)} frames)."
            )
        text = (
            f"Alert {row['id']} is a {row['severity']} {row['rule'].replace('_', ' ')} "
            f"alert in {row['zone']} at {_clock(row['ts'])}.{episode} "
            f"{row['message']} Recommended action: "
            f"{row.get('action') or 'No recommended action recorded.'}"
        )
        chunks.append(
            {
                "source": f"site/alert/{row['id']}",
                "title": f"Alert {row['id']}: {row['rule'].replace('_', ' ')}",
                "kind": "alert",
                "text": " ".join(text.split()),
                "zone": row["zone"],
                "leg": row.get("leg"),
                "ts_from": row.get("first_ts") or row["ts"],
                "ts_to": row.get("last_ts") or row["ts"],
                "severity": row["severity"],
                "ref_type": "alert",
                "ref_id": str(row["id"]),
            }
        )
    return chunks


def event_chunks(conn):
    chunks = []
    for row in list_events(ts_from=None, ts_to=None, zone=None, conn=conn):
        text = f"Event at {_clock(row['ts'])} in {row['zone']}: {row['text']}"
        chunks.append(
            {
                "source": f"site/event/{row['id']}",
                "title": f"Event {row['id']}: {row['zone']}",
                "kind": "event",
                "text": text,
                "zone": row["zone"],
                "leg": row.get("leg"),
                "ts_from": row["ts"],
                "ts_to": row["ts"],
                "ref_type": "event",
                "ref_id": str(row["id"]),
            }
        )
    return chunks


def entity_chunks(conn):
    chunks = []
    for row in list_entities(conn=conn):
        labels = ", ".join(row.get("labels") or []) or row["type"]
        text = (
            f"Entity {row['id']} is a {row['color'] or 'unclassified'} "
            f"{row['type']} in {row['zone']}. Labels: {labels}. "
            f"First seen {_clock(row['first_seen'])}, last seen "
            f"{_clock(row['last_seen'])}, {row['visits']} visits across "
            f"{row['detection_count']} detections."
        )
        chunks.append(
            {
                "source": f"site/entity/{row['id']}",
                "title": f"Entity {row['id']}: {row['color'] or 'unknown'} {row['type']}",
                "kind": "entity",
                "text": text,
                "zone": row["zone"],
                "ts_from": row["first_seen"],
                "ts_to": row["last_seen"],
                "ref_type": "entity",
                "ref_id": str(row["id"]),
            }
        )
    return chunks


def zone_chunks(conn):
    cached = {
        row["zone"]: row["text"]
        for row in conn.execute("SELECT zone, text FROM zone_summaries")
    }
    chunks = []
    for card in zone_facts(conn)["zones"]:
        if card["unassigned"]:
            continue
        summary = cached.get(card["zone"]) or card["summary"]
        window = card.get("window")
        window_text = (
            f" Patrol window {window['start']} to {window['end']}."
            if window
            else ""
        )
        counts = card["counts"]
        text = (
            f"{card['label']} summary: {summary}{window_text} "
            f"{card['alert_count']} alerts "
            f"({counts['critical']} critical, {counts['high']} high, "
            f"{counts['medium']} medium, {counts['low']} low) and "
            f"{len(card.get('entities') or [])} tracked entities."
        )
        chunks.append(
            {
                "source": f"site/zone/{card['zone']}",
                "title": f"Zone: {card['label']}",
                "kind": "zone",
                "text": " ".join(text.split()),
                "zone": card["zone"],
                "ref_type": "zone",
                "ref_id": card["zone"],
            }
        )
    return chunks


def telemetry_chunks(conn):
    chunks = []
    for row in conn.execute(
        "SELECT leg, zone, COUNT(*) AS n, MIN(ts) AS start_ts, MAX(ts) AS end_ts, "
        "MIN(battery) AS battery_min, MAX(battery) AS battery_max, "
        "MIN(altitude) AS altitude_min, MAX(altitude) AS altitude_max "
        "FROM telemetry GROUP BY leg, zone ORDER BY leg"
    ):
        text = (
            f"Leg {row['leg']} telemetry over {row['zone']}: {row['n']} samples, "
            f"{_clock(row['start_ts'])} to {_clock(row['end_ts'])}. "
            f"Battery {row['battery_min']:.1f} to {row['battery_max']:.1f} percent; "
            f"altitude {row['altitude_min']:.1f} to {row['altitude_max']:.1f} metres."
        )
        chunks.append(
            {
                "source": f"site/telemetry/{row['leg']}",
                "title": f"Telemetry: leg {row['leg']} ({row['zone']})",
                "kind": "telemetry",
                "text": text,
                "zone": row["zone"],
                "leg": row["leg"],
                "ts_from": row["start_ts"],
                "ts_to": row["end_ts"],
                "ref_type": "telemetry",
                "ref_id": row["leg"],
            }
        )
    return chunks


def _chunks(conn, kb_dir):
    docs = load_docs(kb_dir)
    site = (
        alert_chunks(conn)
        + event_chunks(conn)
        + entity_chunks(conn)
        + zone_chunks(conn)
        + telemetry_chunks(conn)
    )
    return docs + site


def _insert(conn, chunk):
    cursor = conn.execute(
        INSERT_CHUNK,
        (
            chunk["source"],
            chunk["title"],
            chunk["kind"],
            chunk["text"],
            chunk.get("zone"),
            chunk.get("leg"),
            chunk.get("ts_from"),
            chunk.get("ts_to"),
            chunk.get("severity"),
            chunk.get("ref_type"),
            chunk.get("ref_id"),
        ),
    )
    conn.execute(INSERT_FTS, (chunk["text"], str(cursor.lastrowid)))


def build_kb(conn, kb_dir=None):
    """Full rebuild; returns per-kind counts. Safe to re-run."""
    kb_dir = Path(kb_dir) if kb_dir is not None else DATA_DIR / "kb"
    chunks = _chunks(conn, kb_dir)
    if not chunks:
        raise KBError("no chunks to index")

    with conn:
        conn.execute("DELETE FROM search_fts WHERE kind = 'kb'")
        conn.execute("DELETE FROM kb_chunks")
        for chunk in chunks:
            _insert(conn, chunk)

    counts = {}
    for chunk in chunks:
        counts[chunk["kind"]] = counts.get(chunk["kind"], 0) + 1
    counts["total"] = len(chunks)
    return counts


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Build the assistant knowledge base from data/kb and SQLite."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        counts = build_kb(conn, args.data_dir / "kb")
    except KBError as exc:
        print(f"kb: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    print(
        "kb_chunks: "
        + ", ".join(f"{kind}={count}" for kind, count in sorted(counts.items()))
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
