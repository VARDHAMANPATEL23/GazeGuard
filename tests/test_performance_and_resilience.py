"""Performance and resilience checks."""

import time

import numpy as np

from core.calibration import CalibrationProfile
from core.gaze_engine import GazeEngine, Status
from core.gaze_features import N_FEATURES
from overlay.focus_region import make_spec, sprite_bgra_premultiplied


def _profile(layout):
    from core.calibration import CalibrationSession

    rng = np.random.default_rng(0)
    X = rng.normal(size=(3000, N_FEATURES))
    s = CalibrationSession()
    s.X = list(X)
    s.Y = [tuple(p) for p in np.stack([X[:, 0] * 900 + 1920, X[:, 1] * 300 + 540], axis=1)]
    mapper, _ = s.train(layout, "auto")
    return CalibrationProfile(mapper)


def test_profile_load_is_fast(tmp_path, two_monitor_layout):
    path = tmp_path / "p.json"
    _profile(two_monitor_layout).save(path)
    t = time.perf_counter()
    CalibrationProfile.load(path)
    assert time.perf_counter() - t < 0.2


def test_prediction_is_fast(two_monitor_layout):
    p = _profile(two_monitor_layout)
    f = np.zeros(N_FEATURES)
    t = time.perf_counter()
    for _ in range(300):
        p.predict(f, two_monitor_layout)
    assert (time.perf_counter() - t) / 300 < 0.002  # < 2 ms per frame


def test_sprite_build_is_fast():
    t = time.perf_counter()
    sprite_bgra_premultiplied(make_spec("circle", 700, "large_soft", 0.975))
    assert time.perf_counter() - t < 0.25


def test_camera_disconnect_then_reconnect(two_monitor_layout):
    e = GazeEngine(layout=two_monitor_layout)
    e.require_profile = False
    e.set_camera_state(False)
    assert e.snapshot().status == Status.CAMERA_LOST
    assert e.is_camera_connected() is False
    e.feed_point((100, 100), 1)
    assert e.snapshot().status == Status.TRACKING


def test_power_detection(tmp_path):
    from core.power import on_battery

    def supply(name, **kw):
        d = tmp_path / name
        d.mkdir()
        for k, v in kw.items():
            (d / k).write_text(v)
    supply("AC", type="Mains", online="0")
    supply("BAT0", type="Battery", status="Discharging")
    assert on_battery(tmp_path) is True
    (tmp_path / "AC" / "online").write_text("1")
    assert on_battery(tmp_path) is False


def test_pipeline_releases_camera_when_paused():
    """Calibration/pausing must free the camera; resuming must take it back quickly."""
    import threading

    from core.face_tracker import Observation
    from core.gaze_pipeline import GazePipeline

    class FakeTracker:
        def __init__(self):
            self.open_ = False
            self.opens = 0
            self.cap = type("C", (), {"grab": lambda self: True})()

        def open(self):
            self.open_ = True
            self.opens += 1

        def is_open(self):
            return self.open_

        def close_camera(self):
            self.open_ = False

        def close(self):
            self.open_ = False

        def read(self):
            time.sleep(0.01)
            return Observation(time.monotonic(), 1, 1, None)

    states, got = [], threading.Event()
    tr = FakeTracker()
    p = GazePipeline("/dev/fake", lambda o: got.set(), states.append, tracker=tr)
    p.start()
    try:
        assert got.wait(2)
        p.set_paused(True)
        t = time.monotonic()
        while tr.is_open() and time.monotonic() - t < 2:
            time.sleep(0.02)
        assert not tr.is_open() and None in states
        p.set_paused(False)
        t = time.monotonic()
        while not tr.is_open() and time.monotonic() - t < 2:
            time.sleep(0.02)
        assert tr.is_open() and tr.opens == 2
    finally:
        p.stop()
