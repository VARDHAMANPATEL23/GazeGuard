"""Calibration plan covers every monitor (multi-monitor calibration)."""

import pytest

from ui.continuous_calibration_ui import build_training_plan, build_validation_plan


def _points(steps):
    pts = []
    for s in steps:
        if s[0] in ("jump", "hold"):
            pts.append(s[1])
        else:
            pts += [s[1], s[2]]
    return pts


def test_training_plan_visits_every_monitor_and_stays_on_screen(two_monitor_layout):
    for mode in ("fixation", "sweep", "grid"):
        pts = _points(build_training_plan(two_monitor_layout.monitors, mode))
        hits = {two_monitor_layout.monitor_at(*p).connector for p in pts}
        assert hits == {"eDP-1", "HDMI-1"}
        assert all(two_monitor_layout.monitor_at(*p) is not None for p in pts)


@pytest.mark.parametrize("mode", ["fixation", "sweep"])
def test_plan_reaches_monitor_corners(two_monitor_layout, mode):
    pts = _points(build_training_plan(two_monitor_layout.monitors, mode))
    for m in two_monitor_layout.monitors:
        mine = [p for p in pts if m.contains(*p)]
        xs, ys = [p[0] for p in mine], [p[1] for p in mine]
        assert max(xs) - min(xs) > 0.85 * m.width
        assert max(ys) - min(ys) > 0.85 * m.height


def test_validation_points_per_monitor(two_monitor_layout):
    vp = build_validation_plan(two_monitor_layout.monitors)
    assert len(vp) == 10
    for conn, p in vp:
        assert two_monitor_layout.monitor_at(*p).connector == conn


def test_default_mode_is_fixation(two_monitor_layout):
    steps = build_training_plan(two_monitor_layout.monitors)
    assert {s[0] for s in steps} == {"jump", "hold"}
    holds = [s for s in steps if s[0] == "hold"]
    head = [s for s in holds if len(s) > 3 and s[3] == "head"]
    assert len(holds) - len(head) == 2 * 21  # centre + 5x4 still dots per monitor
    assert len(head) == 2 * 5  # head-motion dots per monitor


def test_animated_mode_moves_between_waypoints_and_includes_head_dots(two_monitor_layout):
    steps = build_training_plan(two_monitor_layout.monitors, "animated")
    moves = [s for s in steps if s[0] == "move"]
    assert len(moves) == 2 * 15  # 16 waypoints → 15 glides per monitor
    assert all(s[3] > 0 for s in moves)
    # glide speed stays slow enough for smooth eye pursuit (< ~350 px/s)
    import math
    assert max(math.dist(s[1], s[2]) / s[3] for s in moves) < 350
    assert sum(1 for s in steps if len(s) > 3 and s[3] == "head") == 2 * 5
