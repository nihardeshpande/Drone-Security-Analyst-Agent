"""Cache optional polished patrol-area summaries (offline only).

Usage: python -m scripts.build_zone_summaries [--data-dir DIR] [--force] [--no-polish]

Facts and the template sentence always come from SQL. Only when a Gemini key is
available is each configured zone's sentence reworded once, paced by
ZONE_SUMMARY["requests_per_minute"]. A candidate is stored only when every
number, time, zone, rule and colour in it matches the card's facts; any failure
keeps the template. The runtime never calls Gemini or validates this table.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from app.config import COLOR_ALIASES, COLOR_WORDS, DATA_DIR, LEGS, RULES, ZONE_SUMMARY
from app.db import connect, init_db
from app.routers.overview import zone_facts
from scripts.run_vlm import load_api_key

PROMPT = (
    "Rewrite this patrol-area summary in one or two sentences. Preserve every "
    "number, time, zone name, rule, colour and severity exactly. Do not add or "
    "infer facts. Return only the summary."
)

INSERT_SUMMARY = """
INSERT INTO zone_summaries (zone, text) VALUES (?, ?)
ON CONFLICT(zone) DO UPDATE SET text = excluded.text
"""

TIME_TOKEN = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?")
NUMBER_TOKEN = re.compile(r"\d+(?:\.\d+)?")
MAX_CHARS = 400


class PhrasingError(Exception):
    pass


class GeminiPhraser:
    """Text-only Gemini polish. Offline script only; imported lazily."""

    def __init__(self, api_key, model=ZONE_SUMMARY["gemini_model"]):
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
            http_options=types.HttpOptions(timeout=ZONE_SUMMARY["timeout_sec"] * 1000),
        )

    def phrase(self, card):
        payload = {
            "zone": card["label"],
            "template": card["summary"],
            "facts": {
                "alert_count": card["alert_count"],
                "counts": card["counts"],
                "window": card["window"],
                "entities": [
                    {
                        "type": entity["type"],
                        "color": entity["color"],
                        "visits": entity["visits"],
                    }
                    for entity in card["entities"]
                ],
                "alerts": [
                    {
                        "rule": alert["rule"],
                        "severity": alert["severity"],
                        "ts": alert["ts"],
                        "action": alert["action"],
                    }
                    for alert in card["alerts"]
                ],
            },
        }
        response = self._client.models.generate_content(
            model=self._model,
            contents=json.dumps(payload),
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


def _clean(text):
    value = str(text or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        value = "\n".join(lines)
    return value.strip().strip("\"'`").strip()


def _collect_times(value, out):
    if isinstance(value, str):
        out.update(TIME_TOKEN.findall(value))
    elif isinstance(value, dict):
        for item in value.values():
            _collect_times(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_times(item, out)


def _allowed_times(card):
    allowed = set()
    _collect_times(card, allowed)
    for value in list(allowed):
        parts = value.split(":")
        if len(parts) == 3:
            allowed.add(":".join(parts[:2]))
        allowed.add(f"{int(parts[0])}:{':'.join(parts[1:])}")
    return allowed


def _collect_numbers(value, out):
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        out.add(str(value))
        if isinstance(value, float) and value.is_integer():
            out.add(str(int(value)))
    elif isinstance(value, str):
        out.update(NUMBER_TOKEN.findall(TIME_TOKEN.sub(" ", value)))
    elif isinstance(value, dict):
        for item in value.values():
            _collect_numbers(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_numbers(item, out)


def _allowed_numbers(card):
    allowed = set()
    _collect_numbers(card, allowed)
    people = sum(1 for entity in card["entities"] if entity["type"] == "person")
    vehicles = sum(1 for entity in card["entities"] if entity["type"] == "vehicle")
    for number in (card["alert_count"], people, vehicles, len(card["entities"])):
        allowed.add(str(number))
    return allowed


def _allowed_colors(entities):
    used = {entity["color"] for entity in entities if entity["color"]}
    allowed = set(used)
    for canonical, aliases in COLOR_ALIASES.items():
        if used.intersection(aliases):
            allowed.update(aliases)
            allowed.add(canonical)
    return allowed


def _mentions(text, phrase):
    return re.search(rf"\b{re.escape(phrase)}\b", text, re.IGNORECASE) is not None


def validate(text, card):
    """Accept only text whose every fact matches the card. Returns (ok, reason)."""
    cleaned = _clean(text)
    if not cleaned:
        return False, "empty text"
    if "\n" in cleaned:
        return False, "more than one line"
    if len(cleaned) > MAX_CHARS:
        return False, f"longer than {MAX_CHARS} characters"
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", cleaned) if part.strip()]
    if len(sentences) > ZONE_SUMMARY["max_sentences"]:
        return False, "more than two sentences"

    allowed_times = _allowed_times(card)
    for token in TIME_TOKEN.findall(cleaned):
        if token not in allowed_times:
            return False, f"invented time {token}"
    allowed_numbers = _allowed_numbers(card)
    for token in NUMBER_TOKEN.findall(TIME_TOKEN.sub(" ", cleaned)):
        if token not in allowed_numbers:
            return False, f"invented number {token}"

    for zone in LEGS.values():
        phrase = zone["zone"].replace("_", " ")
        if zone["zone"] != card["zone"] and _mentions(cleaned, phrase):
            return False, f"mentions another zone: {phrase}"

    used_rules = {alert["rule"] for alert in card["alerts"]}
    for rule in RULES:
        phrase = rule.replace("_", " ")
        if rule not in used_rules and _mentions(cleaned, phrase):
            return False, f"mentions an unused rule: {phrase}"

    allowed_colors = _allowed_colors(card["entities"])
    for color in COLOR_WORDS:
        if color not in allowed_colors and _mentions(cleaned, color):
            return False, f"mentions an unseen colour: {color}"

    return True, "accepted"


def build_summaries(conn, phraser=None, force=False, sleep=time.sleep, pacing_sec=None):
    """Validate and cache one polished sentence per configured zone."""
    if pacing_sec is None:
        pacing_sec = 60 / ZONE_SUMMARY["requests_per_minute"]

    stats = {"polished": 0, "kept": 0, "rejected": 0, "cached": 0}
    calls = 0
    for card in zone_facts(conn)["zones"]:
        if card["unassigned"]:
            continue
        zone = card["zone"]
        if phraser is None:
            stats["kept"] += 1
            continue
        cached = conn.execute(
            "SELECT 1 FROM zone_summaries WHERE zone = ?", (zone,)
        ).fetchone()
        if cached and not force:
            stats["cached"] += 1
            continue
        if force:
            with conn:
                conn.execute("DELETE FROM zone_summaries WHERE zone = ?", (zone,))
        if calls:
            sleep(pacing_sec)
        calls += 1
        try:
            candidate = phraser.phrase(card)
        except Exception as exc:  # rate limit, timeout, empty or SDK error
            print(f"{zone}: polish failed — {exc}; keeping template", file=sys.stderr)
            stats["kept"] += 1
            continue
        accepted, reason = validate(candidate, card)
        if not accepted:
            print(f"{zone}: rejected — {reason}; keeping template", file=sys.stderr)
            stats["rejected"] += 1
            continue
        with conn:
            conn.execute(INSERT_SUMMARY, (zone, _clean(candidate)))
        stats["polished"] += 1
    return stats


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Cache optional polished summaries for the patrol areas."
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="data directory")
    parser.add_argument(
        "--force", action="store_true", help="rebuild rows that are already cached"
    )
    parser.add_argument(
        "--no-polish", action="store_true", help="never call Gemini; write nothing"
    )
    return parser.parse_args(argv)


def main(argv=None, phraser=None, sleep=time.sleep):
    args = parse_args(argv)

    if phraser is None and not args.no_polish:
        api_key = load_api_key("gemini")
        if api_key:
            try:
                phraser = build_phraser(api_key)
            except PhrasingError as exc:
                print(f"polish disabled — {exc}", file=sys.stderr)
        else:
            print("GEMINI_API_KEY not set — using template summaries", file=sys.stderr)

    conn = connect(args.data_dir / "droneops.db")
    init_db(conn)
    try:
        stats = build_summaries(conn, phraser=phraser, force=args.force, sleep=sleep)
    except Exception as exc:
        print(f"zone_summaries: FAILED — {exc}", file=sys.stderr)
        conn.close()
        return 1
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    print(
        f"zone_summaries: {stats['polished']} polished, "
        f"{stats['kept']} kept, {stats['rejected']} rejected, "
        f"{stats['cached']} cached"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
