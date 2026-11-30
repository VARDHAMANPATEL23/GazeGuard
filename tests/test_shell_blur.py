"""Blur-extension client: fovea placement in GNOME's logical coordinates."""

from core.screens import Arrangement, arrange
from overlay.shell_blur import holes_for
from synthetic_user import user_layout


def test_hole_on_single_monitor():
    L = user_layout()
    holes = holes_for((500, 400), L, L, 200)
    assert holes == [(500, 400, 0, 0, 1920, 1080)]


def test_hole_follows_physical_not_logical_adjacency():
    """HDMI-1 physically left of eDP-1 but logically right: gaze at HDMI's physical
    left edge must not open a circle on eDP-1's right edge."""
    L = user_layout()
    phys = arrange(L, Arrangement("x", ["HDMI-1", "eDP-1"]), "px")
    holes = holes_for((30, 500), phys, L, 200)  # physical: 30px into HDMI-1
    assert len(holes) == 1
    cx, cy, mx, my, mw, mh = holes[0]
    assert (mx, my, mw, mh) == (1920, 0, 1920, 1080) and cx == 1950
    # at the physical border both monitors get their half of the circle
    holes = holes_for((1920, 500), phys, L, 200)
    assert sorted(h[2] for h in holes) == [0, 1920]


def test_no_gaze_no_holes():
    L = user_layout()
    assert holes_for(None, L, L, 200) == []


def test_app_and_extension_agree_on_names():
    """The packaged extension and the app's D-Bus client must use the same identifiers."""
    import json

    from overlay import shell_blur

    meta = json.loads((shell_blur.SRC_DIR / "metadata.json").read_text())
    js = (shell_blur.SRC_DIR / "extension.js").read_text()
    assert shell_blur.SRC_DIR.name == meta["uuid"] == shell_blur.UUID
    assert f'<interface name="{shell_blur.IFACE}">' in js
    assert f"'{shell_blur.OBJ_PATH}'" in js
    assert meta["name"] == "GazeGuard"
