from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = ROOT / "data"
CLIPS_DIR = ROOT / "clips"
DB_PATH = DATA_DIR / "droneops.db"
FRAMES_DIR = DATA_DIR / "frames"
THUMBS_DIR = DATA_DIR / "thumbnails"
VIDEOS_DIR = DATA_DIR / "videos"

ANCHOR_DATE = "2026-06-12"
# Confirmed by the feature-13 spike: 1 fps misses leg C's sub-second person,
# while 4 fps doubles VLM calls with no added recall (see EXPERIMENTS).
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

# QA agent (feature 10): suggested questions are seeded into qa_cache offline;
# Gemini only rephrases locally composed answers, paced by requests_per_minute.
QA = {
    "suggested_questions": [
        "What objects were in the video?",
        "Show all truck events",
    ],
    "gemini_model": VLM["models"]["gemini"],
    "requests_per_minute": VLM["requests_per_minute"],
    "timeout_sec": 60,
}

# RAG assistant (feature 21). Gemini composes answers only at runtime and only
# when GEMINI_API_KEY is set; every threshold here bounds free-tier usage.
ASSISTANT = {
    "model": VLM["models"]["gemini"],
    "temperature": 0.2,
    "timeout_sec": 12,
    "max_output_tokens": 700,
    "top_k": 6,
    "history_turns": 3,
    "per_ip_per_minute": 10,
    "daily_cap": 300,
    "cache_size": 256,
    "snippet_chars": 240,
    "suggested_questions": [
        "What objects were in the video?",
        "Show all truck events",
        "What should we do for an after-hours person?",
        "How many critical alerts were at the main gate?",
        "What is the loitering procedure?",
        "Generate a report for the main gate",
    ],
    "examples": [
        "How many critical alerts were at the main gate?",
        "What is the after-hours vehicle procedure?",
        "Generate a report for the basement exit",
    ],
}

# The knowledge-base documents built into kb_chunks by scripts.build_kb.
KB_DOCS = (
    "severity-matrix",
    "after-hours-person",
    "after-hours-vehicle",
    "brief-unexplained-person",
    "multi-vehicle-burst",
    "battery-low",
    "altitude-out-of-band",
    "loitering",
    "perimeter-breach",
    "zone-sops",
    "main-gate-sop",
    "basement-exit-sop",
    "perimeter-street-sop",
    "drone-operations-safety",
    "evidence-handling",
    "privacy-and-retention",
    "escalation-and-contact",
    "glossary",
    "faq",
)

# Deterministic stand-in for "general security knowledge" when the model key is
# absent. Keys are matched in order against the question; default always applies.
GENERAL_GUIDANCE = {
    "person": (
        "For an unexplained person, keep distance, challenge remotely through "
        "the site guard, confirm whether the person is authorised, and preserve "
        "the footage before anyone approaches."
    ),
    "vehicle": (
        "For an unverified vehicle, record the plate if visible, confirm the "
        "visit against the entry log, and ask the gate guard to hold the vehicle "
        "until authorisation is confirmed."
    ),
    "battery": (
        "When drone battery falls below the reserve threshold, stop the patrol, "
        "return to the dock on the shortest safe route, and recharge before "
        "resuming. Do not trade reserve for extra coverage."
    ),
    "altitude": (
        "Altitude excursions should be corrected immediately: descend or climb "
        "back into the approved band, confirm obstacle clearance, and log the "
        "deviation for the shift report."
    ),
    "privacy": (
        "Collect only what the security purpose requires, restrict access to "
        "footage, avoid recording private areas, and delete evidence at the end "
        "of its retention window unless it belongs to an open incident."
    ),
    "evidence": (
        "Preserve evidence by keeping the original file unchanged, recording the "
        "time, zone and source, and exporting a copy with a hash or audit note "
        "for any incident that may be escalated."
    ),
    "default": (
        "Verify the alert against the footage and zone schedule first, preserve "
        "the evidence, follow the matching zone SOP, and escalate to the shift "
        "supervisor if the activity is unexplained."
    ),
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

# Deterministic display captions (feature 17). Raw VLM captions are preserved
# in vlm_cache.raw_caption; the display caption is a pure function of the
# frame's canonical detections and zone. Labels/colors are canonicalized so
# identical detection sets always produce identical captions.
CAPTION = {
    "max_words": 20,
    "min_display_ms": 1000,
    "vehicle_classes": {
        "car": ("car", "sedan", "suv", "pickup"),
        "van": ("van",),
        "truck": ("truck", "trailer"),
    },
    "vehicle_class_order": ("car", "van", "truck", "vehicle"),
    "worker_labels": ("worker",),
    "person_class_order": ("person", "worker"),
    "color_aliases": {"gray": "grey", "dark": "black"},
    "color_order": (
        "black", "white", "grey", "silver", "red", "blue",
        "green", "yellow", "orange", "brown",
    ),
    "zone_fallback": "in view",
}

LOW_BATTERY_PCT = 20

# Normalized telemetry x/y (0-1) maps to this many metres for derived speed.
SITE_SPAN_M = 120.0

# Feature 13 sampling + merge spike. fps_targets are video_offset windows used
# to decide whether the target person was caught at each sampling rate; merge
# targets split leg B's person detections into the sustained and brief people.
EXPERIMENTS = {
    "fps": (1, 2, 4),
    "legs": ("B", "C"),
    "fps_targets": {
        "B": {"window_sec": (15.75, 16.25), "label": "second person (top-left)"},
        "C": {"window_sec": (8.25, 8.75), "label": "sub-second person"},
    },
    "merge": {
        "leg": "B",
        "kind": "person",
        "targets": (
            {"label": "sustained person", "window_sec": (0.0, 2.5)},
            {"label": "brief person", "window_sec": (15.5, 17.0)},
        ),
    },
    "decision": {
        "fps": FPS,
        "rationale": "Baseline; updated from the measured spike.",
    },
}

# Entity memory: merge detections of the same zone+type+color bucket;
# gaps larger than merge_gap_sec start a new entity, gaps larger than
# visit_gap_sec (within one entity) increment the visit count.
ENTITY_MERGE = {
    "merge_gap_sec": 4.0,
    "visit_gap_sec": 2.0,
    "cross_clip": False,  # same car in zones B and C stays two entities
}

# One alert per entity episode: consecutive sightings closer than this are
# one episode; a longer gap starts a new episode and a new alert.
EPISODE_GAP_S = 4.0

# Zone schedules and rule settings (feature 6). Open hours are site-clock
# HH:MM taken from the telemetry ts; None means the zone is always open.
ZONE_SCHEDULES = {
    "perimeter_street": {
        "open_hours": None,
        "event_phrase": "on the perimeter street",
        "caption_phrase": "on the perimeter street",
    },
    "basement_exit": {
        "open_hours": ("08:00", "18:00"),
        "event_phrase": "exiting the basement",
        "caption_phrase": "at the basement exit",
    },
    "main_gate": {
        "open_hours": ("08:00", "18:00"),
        "event_phrase": "at the main gate",
        "caption_phrase": "at the main gate",
    },
}

# Rule severity, cooldown and thresholds; dict order is the deterministic
# alert order. default_action is stored only when the offline LLM call fails.
RULES = {
    "after_hours_person": {
        "severity": "critical",
        "cooldown_sec": 300,
        "default_action": "Challenge the person at the zone and verify their authorization.",
    },
    "brief_person": {
        "severity": "medium",
        "cooldown_sec": 300,
        "max_duration_sec": 3.0,
        "explained_labels": ("worker", "guard"),
        "default_action": "Review the frames around the sighting and confirm whether the person entered the property.",
    },
    "after_hours_vehicle": {
        "severity": "high",
        "cooldown_sec": 300,
        "default_action": "Contact the site guard and verify the vehicle's authorization.",
    },
    "multi_vehicle_burst": {
        "severity": "high",
        "cooldown_sec": 600,
        "min_vehicles": 3,
        "window_sec": 10.0,
        "controlled_zones_only": True,
        "default_action": "Check the gate camera and confirm each vehicle's entry approval.",
    },
    "battery_low": {
        "severity": "high",
        "cooldown_sec": 600,
        "default_action": "Return the drone to the dock and recharge before continuing the patrol.",
    },
    "altitude_out_of_band": {
        "severity": "high",
        "cooldown_sec": 300,
        "min_altitude_m": 30.0,
        "max_altitude_m": 120.0,
        "default_action": "Return the drone to its approved altitude band and check the flight plan.",
    },
    "loitering": {
        "severity": "medium",
        "cooldown_sec": 600,
        "min_dwell_sec": 10.0,
        "default_action": "Send a guard to the zone to check on the person.",
    },
}

# Per-zone summaries (feature 19): facts come from SQL; the sentence is a
# template. The optional offline Gemini polish must pass a strict fact check
# before it is cached in zone_summaries; app/ never calls it.
ZONE_SUMMARY = {
    "gemini_model": VLM["models"]["gemini"],
    "requests_per_minute": VLM["requests_per_minute"],
    "timeout_sec": 60,
    "max_sentences": 2,
}

# Printable reports (feature 20). Facts come from SQL; prose is template text.
# No wall clock and no model call, so identical params produce identical output.
REPORTS = {
    "site_name": "Flytbase site",
    "data_notes": (
        "Footage covers the daytime patrol window only (06:40–07:10 UTC).",
        "Telemetry is simulated from app/config.py, not recorded from a real drone.",
        "Basement exit and main gate are closed until 08:00; the perimeter street is always open.",
    ),
    "limits": (
        "Detections come from an offline vision pass sampled at 2 fps; events shorter than a frame interval may be missed.",
        "Entity matching is per zone, so the same object seen in two zones stays two entities.",
        "Captions describe visible objects only; there is no audio, identity or plate recognition.",
        "The report is composed from the committed SQLite snapshot; no live drone feed or model is queried.",
        "All timestamps are UTC and taken from the committed rows.",
    ),
}

# Simulated telemetry scenarios, interpolated by video_offset.
# Every leg carries a full series; B/C model a drone hovering at an observation
# point (small drift, 10-12 m, slow drain) over their CCTV footage.
TELEMETRY = {
    "A": {
        "path": [(0.0, 0.08, 0.82), (12.0, 0.45, 0.50), (24.704, 0.90, 0.18)],
        "altitude": [(0.0, 45.0), (12.0, 60.0), (24.704, 35.0)],
        "battery": [(0.0, 95.0), (10.0, 65.0), (14.0, 18.0), (24.704, 10.0)],
    },
    "B": {
        "path": [(0.0, 0.500, 0.500), (8.5, 0.504, 0.497), (17.216, 0.501, 0.503)],
        "altitude": [(0.0, 11.2), (8.5, 10.6), (17.216, 11.8)],
        "battery": [(0.0, 96.0), (17.216, 93.5)],
    },
    "C": {
        "path": [(0.0, 0.500, 0.500), (5.5, 0.497, 0.503), (11.433, 0.503, 0.498)],
        "altitude": [(0.0, 10.4), (5.5, 11.9), (11.433, 10.8)],
        "battery": [(0.0, 95.0), (11.433, 93.2)],
    },
}

# Simulated scenarios surfaced by the dashboard's simulated-scenario switch
# (feature 12). Evaluated in-process by the pure rule engine; never stored in
# the real-footage DB. first_sec/last_sec are seconds from clock.
SIMULATED_SCENARIOS = {
    "clock": "2026-06-13T00:00:00.000Z",
    "entities": [
        {"text": "Person walking near the gate at midnight", "zone": "main_gate",
         "first_sec": 0.0, "last_sec": 1.0},
        {"text": "Worker standing on the perimeter street", "zone": "perimeter_street",
         "first_sec": 0.0, "last_sec": 12.0},
        {"text": "Black car at the basement exit", "zone": "basement_exit",
         "first_sec": 0.0, "last_sec": 0.0},
        # Opening-time burst: main_gate is open at 08:00, so these vehicles
        # exercise multi_vehicle_burst without also firing after-hours_vehicle.
        {"text": "Black car at the gate", "zone": "main_gate",
         "first_sec": 28800.0, "last_sec": 28800.0},
        {"text": "Black car at the gate", "zone": "main_gate",
         "first_sec": 28803.0, "last_sec": 28803.0},
        {"text": "Black car at the gate", "zone": "main_gate",
         "first_sec": 28808.5, "last_sec": 28808.5},
    ],
    "telemetry": [
        {"zone": "perimeter_street", "battery": 18.0, "altitude": 60.0},
        {"zone": "perimeter_street", "battery": 90.0, "altitude": 130.0},
    ],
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
