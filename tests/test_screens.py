"""Multi-monitor geometry."""

from core.screens import Layout, Monitor, remap_point


def test_bounds_and_hit_testing(two_monitor_layout):
    L = two_monitor_layout
    assert L.bounds() == (0, 0, 3840, 1080)
    assert L.monitor_at(100, 100).connector == "eDP-1"
    assert L.monitor_at(3000, 500).connector == "HDMI-1"
    assert L.monitor_at(5000, 500) is None


def test_clamp_with_overshoot(two_monitor_layout):
    assert two_monitor_layout.clamp(4200, -300, overshoot=40) == (3880, -40)
    assert two_monitor_layout.clamp(500, 500) == (500, 500)


def test_top_panel_height(two_monitor_layout):
    edp, hdmi = two_monitor_layout.monitors
    assert edp.top_panel_height() == 32
    assert hdmi.top_panel_height() == 0


def test_remap_identity(two_monitor_layout):
    assert remap_point(2500, 300, two_monitor_layout, two_monitor_layout) == (2500, 300)


def test_remap_when_monitors_swapped(two_monitor_layout):
    swapped = Layout([Monitor("HDMI-1", 0, 0, 1920, 1080), Monitor("eDP-1", 1920, 0, 1920, 1080)])
    # point in the middle of HDMI-1 at calibration time
    assert remap_point(2880, 540, two_monitor_layout, swapped) == (960, 540)


def test_remap_to_rescaled_monitor(two_monitor_layout):
    new = Layout([Monitor("eDP-1", 0, 0, 1920, 1080), Monitor("HDMI-1", 1920, 0, 2560, 1440)])
    assert remap_point(2880, 540, two_monitor_layout, new) == (1920 + 1280, 720)


def test_remap_monitor_unplugged(two_monitor_layout):
    only = Layout([Monitor("eDP-1", 0, 0, 1920, 1080)])
    assert remap_point(2880, 540, two_monitor_layout, only) is None


def test_layout_serialisation(two_monitor_layout):
    L2 = Layout.from_list(two_monitor_layout.to_list())
    assert L2.signature() == two_monitor_layout.signature()
