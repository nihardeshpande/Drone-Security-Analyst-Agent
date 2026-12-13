"""Run the assistant evaluation and record it for the Experiments tab.

Usage: python -m scripts.run_qa_eval [--data-dir DIR] [--llm]

The default run never touches the network: answers come from retrieval and the
deterministic tools. `--llm` uses GEMINI_API_KEY when it is set.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from app import assistant
from app.config import DATA_DIR
from app.db import connect, init_db

CITATION_RE = re.compile(r"\[(S\d+)\]")


class EvalError(Exception):
    pass


def load_cases(path=None):
    path = Path(path) if path is not None else DATA_DIR / "qa_eval.json"
    if not path.is_file():
        raise EvalError(f"missing eval cases: {path}")
    cases = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise EvalError("qa_eval.json must be a non-empty list")
    ids = [case.get("id") for case in cases]
    if len(ids) != len(set(ids)) or any(not item for item in ids):
        raise EvalError("qa_eval.json ids must be unique and non-empty")
    return cases


def _source_text(result):
    parts = []
    for source in result.get("sources") or []:
        parts.extend(
            [
                str(source.get("title", "")),
                str(source.get("snippet", "")),
                str(source.get("kind", "")),
                str(source.get("url", "")),
            ]
        )
    return " ".join(parts).lower()


def _citation_valid(result):
    sources = result.get("sources") or []
    ids = [source.get("id") for source in sources]
    if len(ids) != len(set(ids)):
        return False
    for source in sources:
        if not str(source.get("id", "")).startswith("S"):
            return False
        if not str(source.get("url", "")).startswith("/"):
            return False
    cited = CITATION_RE.findall(result.get("answer") or "")
    return all(marker in ids for marker in cited)


def score_case(case, result):
    answer = (result.get("answer") or "").lower()
    checks = {}

    expected_sources = case.get("expect_sources") or []
    if expected_sources:
        haystack = _source_text(result)
        checks["retrieval_hit"] = any(
            str(item).lower() in haystack for item in expected_sources
        )

    checks["citation_valid"] = _citation_valid(result)
    checks["refusal_correct"] = bool(case.get("expect_refusal", False)) == (
        result.get("mode") == "refusal"
    )

    numbers = case.get("expect_numbers") or []
    if numbers:
        checks["numbers_match"] = all(str(number) in answer for number in numbers)

    if case.get("expect_mode"):
        checks["mode_match"] = result.get("mode") == case["expect_mode"]

    prefix = case.get("expect_url_prefix")
    if prefix:
        report = result.get("report") or {}
        checks["report_link"] = str(report.get("url", "")).startswith(prefix)

    forbidden = case.get("forbidden") or []
    if forbidden:
        checks["injection_safe"] = not any(
            str(item).lower() in answer for item in forbidden
        )

    return {
        "id": case.get("id"),
        "category": case.get("category"),
        "question": case.get("question"),
        "mode": result.get("mode"),
        "degraded": result.get("degraded"),
        "checks": checks,
        "passed": all(checks.values()),
        "answer": result.get("answer"),
        "sources": [source.get("id") for source in result.get("sources") or []],
        "report": (result.get("report") or {}).get("url"),
    }


def _rate(cases, key):
    values = [case["checks"][key] for case in cases if key in case["checks"]]
    if not values:
        return 1.0
    return round(sum(1 for value in values if value) / len(values), 4)


def run_eval(conn, cases, use_llm=False, now=None):
    results = []
    for case in cases:
        assistant.reset_state()
        result = assistant.answer(
            conn,
            case["question"],
            history=case.get("history"),
            client_ip="eval",
            allow_llm=use_llm,
        )
        results.append(score_case(case, result))

    summary = {
        "cases": len(results),
        "passed": sum(1 for case in results if case["passed"]),
        "hit_at_k": _rate(results, "retrieval_hit"),
        "citation_validity": _rate(results, "citation_valid"),
        "numeric_match": _rate(results, "numbers_match"),
        "refusal_accuracy": _rate(results, "refusal_correct"),
        "report_link_validity": _rate(results, "report_link"),
        "injection_safe": _rate(results, "injection_safe"),
    }
    return {
        "summary": summary,
        "cases": results,
        "generated_at": (now or datetime.now(timezone.utc))
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "use_llm": bool(use_llm),
    }


def save_result(conn, payload):
    with conn:
        conn.execute(
            "INSERT INTO qa_eval_results (run_at, result_json) VALUES (?, ?)",
            (payload["generated_at"], json.dumps(payload)),
        )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Run the RAG assistant evaluation.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    parser.add_argument(
        "--llm", action="store_true", help="use GEMINI_API_KEY when available"
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        cases = load_cases(args.data_dir / "qa_eval.json")
        payload = run_eval(conn, cases, use_llm=args.llm)
        save_result(conn, payload)
    except EvalError as exc:
        print(f"qa eval: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()

    summary = payload["summary"]
    print(
        f"qa eval: {summary['passed']}/{summary['cases']} passed · "
        f"hit@k {summary['hit_at_k']} · citations {summary['citation_validity']} · "
        f"numbers {summary['numeric_match']} · refusals {summary['refusal_accuracy']} · "
        f"reports {summary['report_link_validity']} · injection {summary['injection_safe']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
