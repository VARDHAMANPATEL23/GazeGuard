"""
Test configuration: isolate the user config directory BEFORE `config` is
imported anywhere, so tests never read or overwrite ~/.config/gazeguard.
"""

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

_TMP = tempfile.mkdtemp(prefix="gazeguard-test-")
os.environ["GAZEGUARD_CONFIG_DIR"] = _TMP
os.environ["GAZEGUARD_NO_NOTIFY"] = "1"  # never pop desktop notifications from tests
sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np  # noqa: E402
import pytest  # noqa: E402


def make_landmarks(iris_du=0.0, iris_dv=0.0, shift=(0.0, 0.0), scale=1.0, lid_open=1.0, roll=0.0):
    """
    478 synthetic FaceMesh landmarks with two eyes. `iris_du/dv` move both
    irises (in units of eye width) along / across the eye axis; shift/scale/roll
    move the whole face rigidly in the image.
    """
    base = {i: (0.5 + 0.08 * np.cos(i), 0.5 + 0.1 * np.sin(i)) for i in range(478)}
    ew = 0.06
    eyes = [
        {"outer": 33, "inner": 133, "upper": 159, "lower": 145, "iris": 468, "cx": 0.43},
        {"inner": 362, "outer": 263, "upper": 386, "lower": 374, "iris": 473, "cx": 0.57},
    ]
    for e in eyes:
        cx, cy = e["cx"], 0.45
        left_idx = e["outer"] if e["iris"] == 468 else e["inner"]
        right_idx = e["inner"] if e["iris"] == 468 else e["outer"]
        base[left_idx] = (cx - ew / 2, cy)
        base[right_idx] = (cx + ew / 2, cy)
        base[e["upper"]] = (cx, cy - 0.012 * lid_open)
        base[e["lower"]] = (cx, cy + 0.012 * lid_open)
        base[e["iris"]] = (cx + iris_du * ew, cy + iris_dv * ew)
    base[1] = (0.5, 0.52)
    base[234], base[454] = (0.36, 0.5), (0.64, 0.5)
    base[10], base[152] = (0.5, 0.3), (0.5, 0.72)
    c, s = np.cos(roll), np.sin(roll)
    out = []
    for i in range(478):
        x, y = base[i]
        # rigid motion in *pixel* space (640x480 image), like a real head
        px, py = (x - 0.5) * 640, (y - 0.5) * 480
        px, py = c * px - s * py, s * px + c * py
        x, y = px / 640 * scale + 0.5 + shift[0], py / 480 * scale + 0.5 + shift[1]
        out.append(SimpleNamespace(x=x, y=y, z=0.0))
    return out


@pytest.fixture
def landmarks_factory():
    return make_landmarks


@pytest.fixture
def two_monitor_layout():
    from core.screens import Layout, Monitor

    return Layout([
        Monitor("eDP-1", 0, 0, 1920, 1080, work_x=0, work_y=32, work_width=1920, work_height=1048),
        Monitor("HDMI-1", 1920, 0, 1920, 1080),
    ])
