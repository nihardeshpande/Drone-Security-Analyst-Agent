from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = ROOT / "data"
CLIPS_DIR = ROOT / "clips"
DB_PATH = DATA_DIR / "droneops.db"
FRAMES_DIR = DATA_DIR / "frames"
THUMBS_DIR = DATA_DIR / "thumbnails"
VIDEOS_DIR = DATA_DIR / "videos"

ANCHOR_DATE = "2026-06-12"
FPS = 2
THUMB_WIDTH = 320
FRAME_JPEG_Q = 2
THUMB_JPEG_Q = 5

# Optional scene-change gating; deferred — extraction always samples at FPS.
MOTION_GATING = {"enabled": False, "threshold": 0.03}

# Offline vision pass; results are cached, never called at runtime.
VLM = {
    "provider": "openrouter",  # "gemini" or "openrouter"
    "models": {
        "gemini": "gemini-3.8-flash",
        "openrouter": "qwen/qwen4-35b-a3b",
    },
    "requests_per_minute": 10,
    "max_retries": 3,
    "retry_backoff_sec": 20,
    "request_timeout_sec": 150,
    "max_output_tokens": 2000,
}

# TextDetector keyword lists for scripted text scenarios.
PERSON_WORDS = (
    "person", "people", "human", "worker", "guard", "intruder",
    "man", "woman", "pedestrian", "individual",
)
VEHICLE_WORDS = (
    "car", "truck", "van", "suv", "sedan", "pickup", "f150", "bus",
    "motorcycle", "vehicle",
)
COLOR_WORDS = (
    "black", "white", "grey", "gray", "red", "blue", "green",
    "silver", "yellow", "orange", "brown",
)

# Search object chips: chip name -> detection filter. Labels mirror the VLM's
# vocabulary in the committed DB; None means any label of that kind.
OBJECT_CHIPS = {
    "person": {"kind": "person", "labels": None},
    "car": {"kind": "vehicle", "labels": ["car", "sedan", "suv", "van"]},
    "truck": {"kind": "vehicle", "labels": ["truck", "pickup"]},
}
# The VLM emits both spellings; a chip color matches every alias.
COLOR_ALIASES = {"grey": ("grey", "gray")}

LOW_BATTERY_PCT = 20

# Simulated telemetry scenarios, interpolated by video_offset.
# Drone: piecewise-linear (t, value) waypoints; CCTV: fixed camera position.
TELEMETRY = {
    "A": {
        "path": [(0.0, 0.08, 0.82), (12.0, 0.45, 0.50), (24.704, 0.90, 0.18)],
        "altitude": [(0.0, 45.0), (12.0, 60.0), (24.704, 35.0)],
        "battery": [(0.0, 95.0), (10.0, 65.0), (14.0, 18.0), (24.704, 10.0)],
    },
    "B": {"camera_pos": (0.50, 0.50)},
    "C": {"camera_pos": (0.50, 0.50)},
}

LEGS = {
    "A": {
        "source_clip": "leg1_perimeter_street_drone.mp4.mp4",
        "video_file": "legA_perimeter_street.mp4",
        "kind": "drone",
        "zone": "perimeter_street",
        "duration_sec": 24.704,
        "clock_start": "07:10:00",
    },
    "B": {
        "source_clip": "leg2_basement_exit_cctv.mp4.mp4",
        "video_file": "legB_basement_exit.mp4",
        "kind": "cctv",
        "zone": "basement_exit",
        "duration_sec": 17.216,
        "clock_start": "06:40:00",
    },
    "C": {
        "source_clip": "leg3_main_gate_cctv.mp4.mp4",
        "video_file": "legC_main_gate.mp4",
        "kind": "cctv",
        "zone": "main_gate",
        "duration_sec": 11.433,
        "clock_start": "06:50:00",
    },
}
