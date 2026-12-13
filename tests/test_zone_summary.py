"""Unit and integration tests for feature 19 (zone summaries)."""

from fastapi.testclient import TestClient

import app.routers.overview as overview
from app.config import ZONE_SUMMARY
from app.db import connect, init_db
from app.deps import get_conn
from app.main import app
from app.routers.overview import _site_sentence, _zone_sentence, zone_facts
from scripts.build_zone_summaries import build_phraser, build_summaries, validate
from test_api import client  # noqa: F401 — reuse the seeded-DB fixture

WINDOWS = [
    {"start": "07:10:00", "end": "07:10:24"},
    {"start": "06:40:00", "end": "06:40:17"},
    {"start": "06:50:00", "end": "06:50:11"},
]


def _alert(severity, ts, rule="loitering"):
    return {"severity": severity, "ts": ts, "rule": rule, "action": "Act."}


def _entity(kind, color="white", visits=1, entity_id=1):
    return {
        "id": entity_id,
        "type": kind,
        "color": color,
        "visits": visits,
        "first_seen": "2026-06-12T07:10:00.000Z",
        "last_seen": "2026-06-12T07:10:24.000Z",
        "thumb_url": "/media/thumbs/A/A_0000.jpg",
    }


def _cards(alerts_by_zone):
    return [
        {"alerts": alerts, "window": window}
        for alerts, window in zip(alerts_by_zone, WINDOWS)
    ]


def _conn():
    return next(app.dependency_overrides[get_conn]())


class FakePhraser:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def phrase(self, card):
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else card["summary"]
        if isinstance(reply, Exception):
            raise reply
        return reply


class TemplatePhraser:
    def phrase(self, card):
        return card["summary"]


class RaisingPhraser:
    def __init__(self):
        self.calls = 0

    def phrase(self, card):
        self.calls += 1
        raise RuntimeError("must not be called")


# ---------- Pure sentence builders ----------


def test_site_sentence():
    assert _site_sentence(_cards([[], [], []]), 0) == (
        "No alerts across 3 patrol areas between 06:40 and 07:10; "
        "0 entities tracked."
    )
    assert _site_sentence(
        _cards([[_alert("high", "2026-06-12T07:10:14.000Z")], [], []]), 20
    ) == (
        "1 alert across 3 patrol areas between 07:10 and 07:10: "
        "0 critical, 1 high, 0 medium and 0 low; 20 entities tracked."
    )
    assert _site_sentence(
        _cards(
            [
                [_alert("high", "2026-06-12T07:10:14.000Z")],
                [
                    _alert("critical", "2026-06-12T06:40:00.000Z"),
                    _alert("medium", "2026-06-12T06:42:00.000Z"),
                ],
                [],
            ]
        ),
        3,
    ) == (
        "3 alerts across 3 patrol areas between 06:40 and 07:10: "
        "1 critical, 1 high, 1 medium and 0 low; 3 entities tracked."
    )


def test_zone_sentence():
    assert _zone_sentence(
        [_alert("high", "2026-06-12T07:10:14.000Z")],
        [_entity("person"), _entity("vehicle", entity_id=2)],
        False,
        WINDOWS[0],
    ) == (
        "1 alert (0 critical, 1 high, 0 medium, 0 low) at 07:10; "
        "1 person and 1 vehicle tracked."
    )
    assert _zone_sentence(
        [
            _alert("critical", "2026-06-12T06:40:00.000Z"),
            _alert("medium", "2026-06-12T06:42:00.000Z"),
        ],
        [_entity("person"), _entity("person", entity_id=2), _entity("vehicle", entity_id=3)],
        False,
        WINDOWS[1],
    ) == (
        "2 alerts (1 critical, 0 high, 1 medium, 0 low) from 06:40 to 06:42; "
        "2 people and 1 vehicle tracked."
    )
    assert _zone_sentence([], [], False, WINDOWS[2]) == (
        "No alerts. No objects were tracked between 06:50:00 and 06:50:11."
    )
    assert _zone_sentence([], [_entity("person")], False, WINDOWS[2]) == (
        "No alerts. 1 person and 0 vehicles were tracked between "
        "06:50:00 and 06:50:11."
    )
    assert _zone_sentence(
        [_alert("medium", "2026-06-12T06:50:00.000Z")], [], True, None
    ) == (
        "1 alert (0 critical, 0 high, 1 medium, 0 low) at 06:50; "
        "outside the configured patrol areas."
    )


# ---------- Windows and patrol order ----------


def test_window_and_order(client):  # noqa: F811
    payload = zone_facts(_conn())
    assert [card["zone"] for card in payload["zones"]] == [
        "perimeter_street", "basement_exit", "main_gate",
    ]
    assert [card["order"] for card in payload["zones"]] == [1, 2, 3]
    assert [card["window"] for card in payload["zones"]] == WINDOWS


def test_second_leg_widens_the_window(client, monkeypatch):  # noqa: F811
    legs = dict(overview.LEGS)
    legs["D"] = dict(legs["A"], clock_start="07:11:00", duration_sec=5.0)
    monkeypatch.setattr(overview, "LEGS", legs)
    payload = zone_facts(_conn())
    assert payload["zones"][0]["window"] == {
        "start": "07:10:00",
        "end": "07:11:05",
    }


# ---------- Offline validator ----------


def test_validate_accepts_templates(client):  # noqa: F811
    for card in zone_facts(_conn())["zones"]:
        accepted, reason = validate(card["summary"], card)
        assert accepted, (card["zone"], reason)
    first = zone_facts(_conn())["zones"][0]
    assert validate(
        "One high alert on the perimeter street at 07:10; one person "
        "and one vehicle tracked.",
        first,
    ) == (True, "accepted")


def test_validate_rejects_invented_number(client):  # noqa: F811
    first = zone_facts(_conn())["zones"][0]
    accepted, reason = validate("7 alerts on the perimeter street at 07:10.", first)
    assert not accepted
    assert "number" in reason


def test_validate_rejects_other_zone_or_rule_or_colour(client):  # noqa: F811
    basement = zone_facts(_conn())["zones"][1]
    accepted, reason = validate("1 alert at main gate at 06:40.", basement)
    assert not accepted and "zone" in reason

    accepted, reason = validate(
        "One loitering alert at the basement exit at 06:40.", basement
    )
    assert not accepted and "rule" in reason

    accepted, reason = validate("A red vehicle at the basement exit.", basement)
    assert not accepted and "colour" in reason


def test_validate_rejects_three_sentences_or_empty(client):  # noqa: F811
    first = zone_facts(_conn())["zones"][0]
    accepted, reason = validate("", first)
    assert not accepted and "empty" in reason
    accepted, reason = validate("One alert. Two alerts. Three alerts.", first)
    assert not accepted and "sentence" in reason


# ---------- Offline builder ----------


def test_build_summaries_valid_and_rejected(client):  # noqa: F811
    conn = _conn()
    valid_a = (
        "One high alert on the perimeter street at 07:10; one person "
        "and one vehicle tracked."
    )
    valid_c = "No alerts. No objects were tracked between 06:50:00 and 06:50:11."
    phraser = FakePhraser([valid_a, "7 alerts at the basement exit.", valid_c])

    stats = build_summaries(conn, phraser=phraser)
    assert stats == {"polished": 2, "kept": 0, "rejected": 1, "cached": 0}
    assert dict(conn.execute("SELECT zone, text FROM zone_summaries")) == {
        "perimeter_street": valid_a,
        "main_gate": valid_c,
    }

    zones = client.get("/api/summary/zones").json()["zones"]
    assert zones[0]["summary"] == valid_a
    assert zones[1]["summary"].startswith("1 alert (1 critical")
    assert zones[2]["summary"] == valid_c


def test_build_summaries_cached_skips_and_force_rebuilds(client):  # noqa: F811
    conn = _conn()
    for zone in ("perimeter_street", "basement_exit", "main_gate"):
        conn.execute(
            "INSERT INTO zone_summaries (zone, text) VALUES (?, ?)",
            (zone, "Cached text."),
        )
    conn.commit()

    phraser = RaisingPhraser()
    stats = build_summaries(conn, phraser=phraser)
    assert stats == {"polished": 0, "kept": 0, "rejected": 0, "cached": 3}
    assert phraser.calls == 0

    stats = build_summaries(conn, phraser=TemplatePhraser(), force=True)
    assert stats["polished"] == 3
    assert dict(conn.execute("SELECT zone, text FROM zone_summaries"))[
        "perimeter_street"
    ] == (
        "1 alert (0 critical, 1 high, 0 medium, 0 low) at 07:10; "
        "1 person and 1 vehicle tracked."
    )

    rejected = FakePhraser(["7 alerts at the perimeter street."] * 3)
    stats = build_summaries(conn, phraser=rejected, force=True)
    assert stats["rejected"] == 3
    assert conn.execute("SELECT COUNT(*) FROM zone_summaries").fetchone()[0] == 0


def test_build_summaries_no_key(client):  # noqa: F811
    conn = _conn()
    conn.execute(
        "INSERT INTO zone_summaries (zone, text) VALUES (?, ?)",
        ("perimeter_street", "Old text."),
    )
    conn.commit()

    stats = build_summaries(conn, phraser=None, force=True)
    assert stats == {"polished": 0, "kept": 3, "rejected": 0, "cached": 0}
    assert dict(conn.execute("SELECT zone, text FROM zone_summaries")) == {
        "perimeter_street": "Old text."
    }


def test_build_summaries_pacing(client):  # noqa: F811
    sleeps = []
    stats = build_summaries(conn=_conn(), phraser=TemplatePhraser(), sleep=sleeps.append)
    assert stats["polished"] == 3
    assert sleeps == [60 / ZONE_SUMMARY["requests_per_minute"]] * 2


def test_build_phraser_none():
    assert build_phraser(None) is None
    assert build_phraser("") is None


# ---------- Schema and committed DB ----------


def test_init_db_creates_zone_summaries(tmp_path):
    conn = connect(tmp_path / "fresh.db")
    init_db(conn)
    table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'zone_summaries'"
    ).fetchone()
    assert table is not None
    init_db(conn)
    assert conn.execute("SELECT COUNT(*) FROM zone_summaries").fetchone()[0] == 0
    conn.close()


def test_committed_zone_counts_match_kpis():
    with TestClient(app) as committed:
        response = committed.get("/api/summary/zones")
        assert response.status_code == 200
        payload = response.json()
        kpis = committed.get("/api/kpis").json()

    zones = payload["zones"]
    assert payload["summary"] == (
        "12 alerts across 3 patrol areas between 06:40 and 07:10: "
        "3 critical, 7 high, 2 medium and 0 low; 20 entities tracked."
    )
    assert [card["alert_count"] for card in zones] == [1, 6, 5]
    assert sum(card["counts"]["critical"] for card in zones) == 3
    assert sum(card["counts"]["high"] for card in zones) == 7
    assert sum(card["counts"]["medium"] for card in zones) == 2
    assert sum(card["counts"]["low"] for card in zones) == 0
    assert sorted(alert["id"] for card in zones for alert in card["alerts"]) == list(
        range(1, 13)
    )
    assert sum(card["alert_count"] for card in zones) == kpis["alert_count"] == 12
