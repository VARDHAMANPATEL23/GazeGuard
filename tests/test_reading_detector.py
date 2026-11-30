"""Reading-mode detection (spec §12)."""

import numpy as np

from core.reading_detector import ReadingDetector


def reading_path(lines=4, per_line=60, x0=300, x1=1500, y0=300, dy=40):
    pts = []
    for ln in range(lines):
        for i in range(per_line):
            pts.append((x0 + (x1 - x0) * i / (per_line - 1), y0 + ln * dy))
    return pts


def test_left_to_right_reading_activates():
    rd = ReadingDetector()
    active_at = None
    for i, (x, y) in enumerate(reading_path()):
        if rd.update(x, y) and active_at is None:
            active_at = i
    assert active_at is not None
    assert active_at < 60 + 30  # within ~3 s at 30 fps


def test_random_movement_does_not_activate():
    rng = np.random.default_rng(1)
    rd = ReadingDetector()
    assert not any(rd.update(*rng.uniform([0, 0], [1920, 1080])) for _ in range(300))


def test_stationary_fixation_does_not_activate():
    rd = ReadingDetector()
    assert not any(rd.update(960 + i % 3, 540) for _ in range(1) for i in range(200))


def test_large_vertical_jump_exits():
    rd = ReadingDetector()
    for x, y in reading_path():
        rd.update(x, y)
    assert rd.active
    assert rd.update(900, 40) is False  # glanced up at the menu bar


def test_erratic_leftward_movement_exits():
    rd = ReadingDetector()
    for x, y in reading_path():
        rd.update(x, y)
    assert rd.active
    rng = np.random.default_rng(2)
    x = 1500
    exited = False
    for _ in range(45):  # ~1.5 s of mostly leftward jitter on the same line
        x -= rng.uniform(5, 40)
        if not rd.update(x, 420):
            exited = True
            break
    assert exited
