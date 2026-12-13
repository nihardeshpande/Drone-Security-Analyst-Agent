"""Deploy contract for the Render free-tier service (feature 11)."""

import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

from app.config import LEGS, VIDEOS_DIR

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB = DATA / "droneops.db"

START_COMMAND = "uvicorn app.main:app --host 0.0.0.0 --port $PORT"
EXPECTED_REQUIREMENTS = {
    "fastapi==0.168.0",
    "starlette==1.10.0",
    "uvicorn==0.56.0",
}
EXPECTED_COUNTS = {
    "frames": 106,
    "detections": 550,
    "telemetry": 54,
    "entities": 20,
    "entity_sightings": 206,
    "alerts": 12,
    "events": 29,
    "qa_cache": 2,
    "kb_chunks": 86,
}
VIDEO_SIZES = {
    "legA_perimeter_street.mp4": 5289259,
    "legB_basement_exit.mp4": 3223460,
    "legC_main_gate.mp4": 2522796,
}


def test_requirements_are_pinned_runtime_only():
    lines = [
        line.strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(lines) == 3
    assert set(lines) == EXPECTED_REQUIREMENTS


def test_render_blueprint_contract():
    blueprint = (ROOT / "render.yaml").read_text(encoding="utf-8")
    for expected in (
        "type: web",
        "runtime: python",
        "plan: free",
        "region: singapore",
        "branch: main",
        "buildCommand: pip install -r requirements.txt",
        f"startCommand: {START_COMMAND}",
        "healthCheckPath: /api/kpis",
        "key: PYTHON_VERSION",
        "value: 3.12.12",
    ):
        assert expected in blueprint
    for forbidden in ("dockerfilePath", "preDeployCommand", "disk:", "npm"):
        assert forbidden not in blueprint


@pytest.mark.parametrize(
    "name",
    ["Dockerfile", "docker-compose.yml", "Procfile", "runtime.txt", ".python-version", "package.json"],
)
def test_no_container_or_node_build(name):
    assert not (ROOT / name).exists()


def _exact_case_file(relative: str) -> None:
    current = DATA
    for part in Path(relative).parts:
        assert part in os.listdir(current), f"{part!r} missing from {current} (exact case)"
        current = current / part
    assert current.is_file()


def test_committed_deployment_artifacts():
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in EXPECTED_COUNTS
        }
        assert counts == EXPECTED_COUNTS

        for image_path, thumb_path in conn.execute(
            "SELECT image_path, thumb_path FROM frames"
        ):
            _exact_case_file(image_path)
            _exact_case_file(thumb_path)
        for (thumb_path,) in conn.execute("SELECT thumb_path FROM entities"):
            _exact_case_file(thumb_path)
        for (thumb_path,) in conn.execute("SELECT evidence_thumb FROM alerts"):
            _exact_case_file(thumb_path)
    finally:
        conn.close()

    videos = {leg["video_file"] for leg in LEGS.values()}
    assert videos == set(VIDEO_SIZES)
    for name, size in VIDEO_SIZES.items():
        video = VIDEOS_DIR / name
        assert video.is_file()
        assert video.stat().st_size == size


def test_committed_zone_summaries_table():
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        table = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'zone_summaries'"
        ).fetchone()
        assert table is not None
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def test_committed_telemetry_is_complete():
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT t.leg, t.ts, t.zone, t.x, t.y, t.altitude, t.battery, "
            "t.speed, f.video_offset FROM telemetry t LEFT JOIN frames f "
            "ON f.leg = t.leg AND f.ts = t.ts"
        ).fetchall()
        assert rows
        by_leg = {}
        for row in rows:
            by_leg.setdefault(row["leg"], []).append(row)
            assert row["ts"] and row["zone"]
            assert row["x"] is not None and row["y"] is not None
            assert row["altitude"] is not None
            assert row["battery"] is not None
            assert row["speed"] is not None
            assert row["video_offset"] is not None

        assert {leg: len(items) for leg, items in by_leg.items()} == {
            "A": 25, "B": 17, "C": 12,
        }
        for leg, items in by_leg.items():
            rate = len(items) / LEGS[leg]["duration_sec"]
            assert 0.8 <= rate <= 1.2, (leg, rate)
        for leg in ("B", "C"):
            assert all(10.0 <= row["altitude"] <= 12.0 for row in by_leg[leg])
            assert all(row["battery"] > 20.0 for row in by_leg[leg])
    finally:
        conn.close()


def _tracked_files():
    result = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return set(result.stdout.splitlines())


def test_no_committed_wal_or_secrets():
    try:
        tracked = _tracked_files()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available")

    assert "data/droneops.db" in tracked
    assert not any(name.endswith((".db-wal", ".db-shm")) for name in tracked)
    assert ".env" not in tracked

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in (".env", "data/*.db-wal", "data/*.db-shm"):
        assert entry in gitignore


def test_readme_deploy_contract():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    lowered = readme.lower()
    assert START_COMMAND in readme
    assert "spin down" in lowered or "spin-down" in lowered
    assert "cold start" in lowered
    assert "Range: bytes=0-1023" in readme
    for size in VIDEO_SIZES.values():
        assert f"bytes 0-1023/{size}" in readme
    assert "What objects were in the video?" in readme
    assert "no key" in lowered
    assert "main" in readme


def test_start_command_parity():
    for relative in ("render.yaml", "README.md", ".claude/CLAUDE.md"):
        assert START_COMMAND in (ROOT / relative).read_text(encoding="utf-8"), relative
