"""GazeEngine state logic, driven without a camera."""

import numpy as np
import pytest

from core.calibration import CalibrationProfile
from core.gaze_engine import GazeEngine, Status
from core.gaze_features import N_FEATURES


@pytest.fixture
def engine(two_monitor_layout):
    e = GazeEngine(layout=two_monitor_layout)
    e.require_profile = False
    e.boss_mode.enabled = True
    e.boss_mode.grace_seconds = 0
    e.boss_mode.notify = False
    e.set_camera_state(True)
    return e


def test_tracking_follows_points_across_monitors(engine):
    for i in range(30):
        engine.feed_point((2900, 500), 1, t=i / 30)
    s = engine.snapshot()
    assert s.status == Status.TRACKING
    assert s.gaze[0] == pytest.approx(2900, abs=2)


def test_off_desktop_gaze_hides_clear_zone(engine):
    engine.feed_point((500, 500), 1, t=0.0)
    for i in range(1, 30):
        engine.feed_point((500, 2500), 1, t=i / 30)  # looking at the keyboard
    engine._last_gaze_t -= 5  # let the grace period expire
    assert engine.snapshot().status == Status.NO_GAZE


def test_multi_face_needs_several_frames(engine):
    engine.feed_point((500, 500), 2, t=0.0)
    assert engine.snapshot().status == Status.TRACKING
    for i in range(1, 6):
        engine.feed_point((500, 500), 2, t=i / 30)
    assert engine.snapshot().status == Status.MULTI_FACE


def test_multi_face_respects_setting(engine):
    engine.settings["security"]["multi_face"] = False
    for i in range(10):
        engine.feed_point((500, 500), 2, t=i / 30)
    assert engine.snapshot().status != Status.MULTI_FACE


def test_absence_triggers_boss_mode(engine):
    for i in range(5):
        engine.feed_point(None, 0, t=i / 30)
    assert engine.snapshot().status == Status.BOSS


def test_camera_loss(engine):
    engine.set_camera_state(False)
    assert engine.snapshot().status == Status.CAMERA_LOST
    assert engine.get_gaze_point() is None


def test_no_profile_status(two_monitor_layout):
    e = GazeEngine(layout=two_monitor_layout, profile=None)
    e.profile = None
    e.set_camera_state(True)
    assert e.snapshot().status == Status.NO_PROFILE


def test_process_uses_profile_and_blinks_hold(engine, two_monitor_layout):
    from core.face_tracker import Observation

    from core.calibration import CalibrationSession

    rng = np.random.default_rng(0)
    X = rng.normal(size=(600, N_FEATURES))
    Y = np.stack([1920 + 800 * X[:, 0], 540 + 300 * X[:, 1]], axis=1)
    s = CalibrationSession()
    s.X, s.Y = list(X), [tuple(y) for y in Y]
    mapper, _ = s.train(two_monitor_layout, "display")
    engine.profile = CalibrationProfile(mapper)
    engine.set_layout(two_monitor_layout)
    f = np.zeros(N_FEATURES)
    engine.process(Observation(0.0, 1, 1, f, False))
    g = engine.snapshot().gaze
    assert g == pytest.approx(engine.profile.predict(f, two_monitor_layout), abs=1)
    engine.process(Observation(0.03, 1, 1, f + 5, True))  # blink: ignored
    assert engine.snapshot().gaze == pytest.approx(g)


def test_notice_when_monitor_unplugged_after_calibration(two_monitor_layout):
    """Calibrated with eDP-1 + HDMI-1, then HDMI-1 is unplugged → user is told to recalibrate."""
    from core.calibration import CalibrationSession
    from core.screens import Layout

    rng = np.random.default_rng(1)
    X = rng.normal(size=(600, N_FEATURES))
    Y = np.stack([1920 + 900 * X[:, 0], 540 + 300 * X[:, 1]], axis=1)
    s = CalibrationSession()
    s.X, s.Y = list(X), [tuple(y) for y in Y]
    mapper, _ = s.train(two_monitor_layout, "display")
    e = GazeEngine(layout=two_monitor_layout, profile=CalibrationProfile(mapper))
    e.profile = CalibrationProfile(mapper)
    e.set_layout(two_monitor_layout)
    assert e.snapshot().notice is None
    e.set_layout(Layout([two_monitor_layout.monitors[0]]))
    n = e.snapshot().notice
    assert n and "HDMI-1 disconnected" in n
