"""
Settings Manager for GazeGuard.
Persistent configuration in ~/.config/gazeguard/settings.json.

load_settings() only writes to disk when the file is missing or new default
keys had to be filled in (it previously rewrote the file on every read).
Writes are atomic (temp file + rename) so a crash never leaves a truncated file.
"""

import copy
import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
import config
from core.ipc import send_ipc_command

DEFAULT_SETTINGS = {
    # Empty device = use camera.json from the setup screen, else /dev/video0.
    "camera": {"device": "", "full_frame_rate": True},
    "focus": {
        "shape": config.DEFAULT_FOCUS_SHAPE,
        "zone_mode": config.DEFAULT_ZONE_MODE,
        "size": config.DEFAULT_FOCUS_SIZE,
        "auto_size": config.AUTO_FOCUS_SIZE,
        "inner_radius": 150,  # sharp zone radius (px) when not sized automatically
        "fade": 90,  # width (px) of the soft sharp→blurred transition ring
    },
    "blur": {"intensity": config.DEFAULT_BLUR_INTENSITY, "smoothing": "medium"},
    # style: "blur" = system-wide blur via the GNOME Shell extension (falls back to
    # "mask" = dark XWayland mask when the extension is not running)
    "overlay": {"reveal_top_bar": True, "style": "blur"},
    # Physical monitor arrangement used for calibration:
    # "auto" (detect from your eye movements), "display" (trust GNOME display
    # settings) or explicit, e.g. "x:HDMI-1,eDP-1" (left→right) / "y:..." (top→bottom).
    "calibration": {"arrangement": "auto"},
    "security": {"multi_face": True},
    "boss_mode": {
        "enabled": config.BOSS_MODE_ENABLED,
        "grace_seconds": config.BOSS_MODE_GRACE_SECONDS,
        "notify": config.BOSS_MODE_NOTIFY,
    },
    "reading_mode": {
        "enabled": False,  # manual strip mode (hotkey / tray)
        "auto_detect": True,  # switch to strip automatically while reading
        "strip_height": config.READING_MODE_STRIP_HEIGHT_DEFAULT,
    },
    "hotkeys": dict(config.DEFAULT_HOTKEYS),
}


def _fill_defaults(defaults, target):
    """Recursively add keys missing from `target`. Returns True if anything changed."""
    changed = False
    for key, value in defaults.items():
        if key not in target:
            target[key] = copy.deepcopy(value)
            changed = True
        elif isinstance(value, dict) and isinstance(target[key], dict):
            changed |= _fill_defaults(value, target[key])
        elif isinstance(value, dict):
            target[key] = copy.deepcopy(value)
            changed = True
    return changed


def load_settings(filepath=None):
    filepath = Path(filepath or config.SETTINGS_FILE)
    settings = None
    if filepath.exists():
        try:
            with open(filepath, "r") as f:
                data = json.load(f)
            if isinstance(data, dict):
                settings = data
        except (OSError, json.JSONDecodeError):
            settings = None
    needs_write = settings is None
    if settings is None:
        settings = copy.deepcopy(DEFAULT_SETTINGS)
    needs_write |= _fill_defaults(DEFAULT_SETTINGS, settings)
    if needs_write:
        save_settings(settings, filepath=filepath, notify_overlay=False)
    return settings


def save_settings(settings_dict, filepath=None, notify_overlay=True):
    """Persist settings to JSON and notify a running overlay engine."""
    filepath = Path(filepath or config.SETTINGS_FILE)
    try:
        filepath.parent.mkdir(parents=True, exist_ok=True)
        tmp = filepath.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(settings_dict, f, indent=4)
        tmp.replace(filepath)
        if notify_overlay:
            send_ipc_command("RELOAD_SETTINGS")
        return True
    except OSError as e:
        print(f"Error saving settings to {filepath}: {e}")
        return False


def get_setting(key_path, default=None, filepath=None):
    """Retrieve a value by dot path, e.g. 'focus.size'."""
    val = load_settings(filepath)
    for k in key_path.split("."):
        if isinstance(val, dict) and k in val:
            val = val[k]
        else:
            return default
    return val


def update_setting(key_path, value, filepath=None, notify_overlay=True):
    """Update a value by dot path, e.g. 'focus.size'."""
    settings = load_settings(filepath)
    keys = key_path.split(".")
    target = settings
    for k in keys[:-1]:
        if k not in target or not isinstance(target[k], dict):
            target[k] = {}
        target = target[k]
    target[keys[-1]] = value
    return save_settings(settings, filepath=filepath, notify_overlay=notify_overlay)
