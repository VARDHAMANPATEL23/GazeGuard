"""Centralised configuration and constants for GazeGuard.

The user config directory can be overridden with the GAZEGUARD_CONFIG_DIR
environment variable (used by the test-suite so it never touches the real
~/.config/gazeguard).
"""

import os
from pathlib import Path

# Project root and user config paths
BASE_DIR = Path(__file__).parent.absolute()
APP_NAME = "gazeguard"
CONFIG_DIR = Path(
    os.environ.get("GAZEGUARD_CONFIG_DIR", str(Path.home() / ".config" / APP_NAME))
)
PROFILES_DIR = CONFIG_DIR / "profiles"

CONFIG_DIR.mkdir(parents=True, exist_ok=True)
PROFILES_DIR.mkdir(parents=True, exist_ok=True)

# File paths
SETTINGS_FILE = CONFIG_DIR / "settings.json"
CAMERA_FILE = CONFIG_DIR / "camera.json"
DEFAULT_PROFILE_FILE = PROFILES_DIR / "default.json"
FACE_MODEL_FILE = BASE_DIR / "face_landmarker.task"

# --- Calibration ---
PROFILE_VERSION = 6  # v6 = range-clamped model (eye quad + head linear), recentre bias
CALIBRATION_GRID_COLS = 3  # per-monitor hold points appended to the sweep
CALIBRATION_GRID_ROWS = 3
CALIBRATION_SWEEP_SPEED = 0.22  # fraction of monitor width per second
CALIBRATION_HOLD_SECONDS = 0.9
CALIBRATION_PURSUIT_LAG = 0.10  # seconds the eye trails a moving target
CALIBRATION_SETTLE_SECONDS = 0.45  # ignore samples right after a target jump
VALIDATION_HOLD_SECONDS = 1.6
VALIDATION_SETTLE_SECONDS = 0.6

# Calibration quality thresholds (pixels). The spec's 80/150 px assumed a dedicated
# eye tracker; a laptop webcam at 50-60 cm realistically achieves ~80-150 px
# (1.5-2 degrees), so the labels are scaled to what a webcam can do.
SCORE_GREEN_PX = 120
SCORE_YELLOW_PX = 220

# --- Overlay ---
DEFAULT_BLUR_INTENSITY = "medium"  # privacy mask strength: low, medium, high
# Measured on a real dark-theme editor: bright text stays legible through a
# 93% mask, so "medium" must be close to opaque.
MASK_ALPHA = {"low": 0.90, "medium": 0.975, "high": 1.0}
DEFAULT_FOCUS_SHAPE = "circle"  # circle, rectangle
DEFAULT_ZONE_MODE = "large_soft"  # small_sharp, large_soft
DEFAULT_FOCUS_SIZE = 320  # px diameter (circle) / height (rectangle, strip)
AUTO_FOCUS_SIZE = True  # size the clear zone from measured calibration error
FOCUS_SIZE_MIN = 120
FOCUS_SIZE_MAX = 700
GAZE_LOST_GRACE_SECONDS = 0.6  # keep the clear zone this long after gaze is lost
OVERLAY_FPS = 60

# --- Multi-face ---
MULTI_FACE_TRIGGER_FRAMES = 4
MULTI_FACE_RELEASE_SECONDS = 1.5
MULTI_FACE_MIN_RELATIVE_SIZE = 0.35  # 2nd face width vs primary face width

# --- Boss Mode ---
BOSS_MODE_ENABLED = True
BOSS_MODE_GRACE_SECONDS = 3
BOSS_MODE_NOTIFY = True
BOSS_MODE_RESUME_FADE_MS = 500

# --- Reading Mode ---
READING_MODE_WINDOW_FRAMES = 45
READING_MODE_MIN_DETECTIONS = 3
READING_MODE_STRIP_HEIGHT_DEFAULT = 160

# --- Emergency unblur ---
EMERGENCY_UNBLUR_SECONDS = 10

# --- Hotkeys (GNOME accelerator syntax) ---
DEFAULT_HOTKEYS = {
    "toggle_gazeguard": "<Control><Shift>g",
    "emergency_unblur": "<Control><Shift>space",
    "pause_10m": "<Control><Shift>p",
    "toggle_reading_mode": "<Control><Shift>r",
    "toggle_boss_mode": "<Control><Shift>b",
}
