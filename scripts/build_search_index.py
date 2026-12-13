"""Build the FTS5 search index over frame captions.

Usage: python -m scripts.build_search_index [--data-dir DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.config import DATA_DIR
from app.db import connect, init_db

CAPTION_QUERY = """
SELECT v.frame_id, COALESCE(v.raw_caption, v.caption) AS text
FROM vlm_cache v ORDER BY v.frame_id
"""

INSERT_SQL = "INSERT INTO search_fts (text, kind, ref_id) VALUES (?, 'frame', ?)"


class SearchIndexError(Exception):
    pass


def build_index(conn):
    """Full, idempotent rebuild of frame rows in search_fts; returns the row count."""
    frame_count = conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0]
    if frame_count == 0:
        raise SearchIndexError("no frames rows — run scripts.ingest_frames first")

    captions = conn.execute(CAPTION_QUERY).fetchall()
    if len(captions) < frame_count:
        print(
            f"{frame_count - len(captions)} frames without captions — "
            "run scripts.run_vlm first",
            file=sys.stdout,
        )

    with conn:
        # Keep kind='kb' rows: the assistant's index is rebuilt by scripts.build_kb.
        conn.execute("DELETE FROM search_fts WHERE kind = 'frame'")
        conn.executemany(
            INSERT_SQL, [(row["text"], row["frame_id"]) for row in captions]
        )

    written = conn.execute(
        "SELECT COUNT(*) FROM search_fts WHERE kind = 'frame'"
    ).fetchone()[0]
    if written != len(captions):
        raise SearchIndexError(
            f"row count mismatch: expected {len(captions)}, wrote {written}"
        )
    return written


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Build the FTS5 index over frame captions."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        count = build_index(conn)
    except SearchIndexError as exc:
        print(f"search index: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1
    print(f"search_fts: {count} frame rows")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
