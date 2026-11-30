"""Velocity-adaptive (One Euro) gaze smoother."""

import numpy as np

from core.smoother import GazeSmoother


def test_first_output_equals_input():
    assert GazeSmoother("medium").update(500, 300) == (500, 300)


def test_steady_input_stays_put():
    s = GazeSmoother("medium")
    for _ in range(30):
        x, y = s.update(960, 540)
    assert abs(x - 960) < 1 and abs(y - 540) < 1


def test_fixation_jitter_suppressed():
    rng = np.random.default_rng(0)
    for level in ("low", "medium", "high"):
        s = GazeSmoother(level)
        raw = 960 + rng.normal(0, 25, 120)
        out = [s.update(x, 540)[0] for x in raw]
        assert np.std(out[20:]) < np.std(raw[20:]) * 0.6, level


def test_high_smoothing_lags_more_than_low():
    high, low = GazeSmoother("high"), GazeSmoother("low")
    for _ in range(20):
        high.update(0, 0)
        low.update(0, 0)
    for _ in range(3):
        hx, _ = high.update(500, 0)
        lx, _ = low.update(500, 0)
    assert abs(lx - 500) < abs(hx - 500)


def test_saccade_reaches_target_quickly():
    s = GazeSmoother("medium")
    for _ in range(20):
        s.update(200, 500)
    for _ in range(8):  # ~270 ms at 30 fps
        x, _ = s.update(1600, 500)
    assert abs(x - 1600) < 100


def test_timestamps_supported():
    s = GazeSmoother("medium")
    t = 0.0
    for _ in range(10):
        t += 0.066  # 15 fps camera
        x, y = s.update(800, 400, t)
    assert np.isfinite(x) and abs(x - 800) < 1


def test_reset_reinitializes_filter():
    s = GazeSmoother("medium")
    for _ in range(30):
        s.update(100, 100)
    s.reset()
    assert s.update(900, 700) == (900, 700)


def test_unknown_preset_falls_back_to_medium():
    assert GazeSmoother("ultra").level == "medium"
