"""Build cached answers for the suggested QA questions (offline only).

Usage: python -m scripts.build_qa_cache [--data-dir DIR] [--force] [--no-phrase]

Answers are composed by the deterministic agent first. Only when a Gemini key
is available (and phrasing is enabled) is each answer reworded once, paced by
QA["requests_per_minute"]; any failure keeps the local answer.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.config import DATA_DIR, QA
from app.db import connect, init_db
from app.qa import answer_local, normalize
from scripts.run_vlm import load_api_key

PROMPT = (
    "You are a security operations assistant. Rewrite the analyst answer in at "
    "most two sentences. Preserve every number, time, zone, colour and severity "
    "exactly. Return only the rewritten answer."
)

INSERT_CACHE = """
INSERT INTO qa_cache (question, answer, tool_trace)
VALUES (?, ?, ?)
ON CONFLICT(question) DO UPDATE SET
    answer = excluded.answer,
    tool_trace = excluded.tool_trace
"""


class PhrasingError(Exception):
    pass


class GeminiPhraser:
    """Text-only Gemini phrasing. Offline script only; imported lazily."""

    def __init__(self, api_key, model=QA["gemini_model"]):
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise PhrasingError(
                "google-genai is not installed — pip install -r requirements-dev.txt"
            ) from exc
        self._types = types
        self._model = model
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=QA["timeout_sec"] * 1000),
        )

    def phrase(self, answer):
        response = self._client.models.generate_content(
            model=self._model,
            contents=answer,
            config=self._types.GenerateContentConfig(
                system_instruction=PROMPT,
                temperature=0,
            ),
        )
        text = (response.text or "").strip()
        if not text:
            raise PhrasingError("empty phrasing response")
        return text


def build_phraser(api_key):
    return GeminiPhraser(api_key) if api_key else None


def build_cache(conn, phraser=None, force=False, sleep=time.sleep, pacing_sec=None):
    """Compose (and optionally rephrase) one row per suggested question."""
    if pacing_sec is None:
        pacing_sec = 60 / QA["requests_per_minute"]

    stats = {"written": 0, "phrased": 0, "local": 0}
    for question in QA["suggested_questions"]:
        key = normalize(question)
        cached = conn.execute(
            "SELECT 1 FROM qa_cache WHERE question = ?", (key,)
        ).fetchone()
        if cached and not force:
            continue

        result = answer_local(conn, question)
        answer = result["answer"]
        trace = list(result["tool_trace"])

        if phraser is not None:
            if stats["phrased"]:
                sleep(pacing_sec)
            try:
                answer = phraser.phrase(answer)
                trace.append("phrased:gemini")
                stats["phrased"] += 1
            except Exception as exc:  # rate limit, timeout, empty or SDK error
                print(
                    f"{question}: phrasing failed — {exc}; using local answer",
                    file=sys.stderr,
                )
                trace.append("phrased:none")
        else:
            trace.append("phrased:none")

        with conn:
            conn.execute(INSERT_CACHE, (key, answer, json.dumps(trace)))
        stats["written"] += 1
        stats["local"] = stats["written"] - stats["phrased"]

    return stats


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Cache deterministic answers for the suggested QA questions."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    parser.add_argument(
        "--force", action="store_true", help="rebuild rows that are already cached"
    )
    parser.add_argument(
        "--no-phrase", action="store_true", help="never call Gemini; store local answers"
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    phraser = None
    if not args.no_phrase:
        api_key = load_api_key("gemini")
        if api_key:
            try:
                phraser = build_phraser(api_key)
            except PhrasingError as exc:
                print(f"phrasing disabled — {exc}", file=sys.stderr)
        else:
            print("GEMINI_API_KEY not set — using local answers", file=sys.stderr)

    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        stats = build_cache(conn, phraser=phraser, force=args.force)
    except Exception as exc:
        print(f"qa_cache: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    print(
        f"qa_cache: {stats['written']} written, "
        f"{stats['phrased']} phrased, {stats['local']} local"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
