"""
Power-source detection (no dependencies): reads /sys/class/power_supply.

GazeGuard lowers its processing rate on battery so it stays a lightweight
background tool; tracking quality is kept by always processing the newest frame
(stale frames are dropped, not queued).
"""

import time
from pathlib import Path

_SYS = Path("/sys/class/power_supply")
_cache = {"t": 0.0, "value": False}


def on_battery(sys_dir=_SYS, max_age=10.0):
    """True when running from battery (no mains adapter online). Cached for `max_age` s."""
    now = time.monotonic()
    if sys_dir == _SYS and now - _cache["t"] < max_age:
        return _cache["value"]
    value = False
    try:
        supplies = list(Path(sys_dir).iterdir())
        mains = [p for p in supplies if _read(p / "type") in ("Mains", "USB", "USB_C", "USB_PD")]
        batteries = [p for p in supplies if _read(p / "type") == "Battery"]
        if batteries:
            if mains:
                value = not any(_read(p / "online") == "1" for p in mains)
            else:
                value = any(_read(p / "status") == "Discharging" for p in batteries)
    except OSError:
        value = False
    if sys_dir == _SYS:
        _cache.update(t=now, value=value)
    return value


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""
