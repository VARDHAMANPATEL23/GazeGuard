"""
Saved calibration/settings snapshots ("fallbacks").

    ~/.config/gazeguard/backups/<name>/default.json   (calibration profile)
                                      /settings.json  (settings)
                                      /info.json      (when, quality, method)

A new calibration automatically snapshots the previous profile as
"previous", so a worse calibration can always be undone.
"""

import datetime
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
import config

BACKUP_DIR = config.CONFIG_DIR / "backups"


def _safe(name):
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()) or "backup"
    return name[:60]


def save(name=None):
    """Snapshot the current profile + settings. Returns the backup name."""
    name = _safe(name or f"backup-{datetime.datetime.now():%Y%m%d-%H%M%S}")
    dst = BACKUP_DIR / name
    dst.mkdir(parents=True, exist_ok=True)
    info = {"saved": datetime.datetime.now().isoformat(timespec="seconds")}
    if config.DEFAULT_PROFILE_FILE.exists():
        shutil.copy2(config.DEFAULT_PROFILE_FILE, dst / "default.json")
        try:
            p = json.loads(config.DEFAULT_PROFILE_FILE.read_text())
            q = p.get("quality") or {}
            info.update(profile_created=p.get("created"), method=p.get("method"),
                        quality=q.get("label"), mean_error=q.get("mean_error"),
                        version=p.get("version"))
        except (OSError, json.JSONDecodeError):
            pass
    if config.SETTINGS_FILE.exists():
        shutil.copy2(config.SETTINGS_FILE, dst / "settings.json")
    (dst / "info.json").write_text(json.dumps(info, indent=2))
    return name


def list_backups():
    out = []
    if BACKUP_DIR.exists():
        for d in sorted(BACKUP_DIR.iterdir()):
            if d.is_dir():
                try:
                    info = json.loads((d / "info.json").read_text())
                except (OSError, json.JSONDecodeError):
                    info = {}
                info["name"] = d.name
                info["has_profile"] = (d / "default.json").exists()
                out.append(info)
    return out


def restore(name, settings_too=True):
    """Make a backup the active profile (and settings). The current state is saved as 'before-restore'."""
    src = BACKUP_DIR / _safe(name)
    if not (src / "default.json").exists():
        raise FileNotFoundError(f"no backup named {name!r}")
    if name != "before-restore":
        save("before-restore")
    config.DEFAULT_PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "default.json", config.DEFAULT_PROFILE_FILE)
    if settings_too and (src / "settings.json").exists():
        shutil.copy2(src / "settings.json", config.SETTINGS_FILE)
    return True
