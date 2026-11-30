"""
Vertical tracking regression test (Phase 4b): predicted gaze must span the full
height of every monitor when the eyes sweep top → bottom.
"""

import numpy as np

from core.calibration import GazeModel
from core.gaze_features import N_FEATURES


def test_vertical_range_adequate():
    rng = np.random.default_rng(3)
    n = 800
    X = np.zeros((n, N_FEATURES))
    X[:, 0] = rng.uniform(-0.2, 0.2, n)
    X[:, 1] = rng.uniform(-0.06, 0.06, n)  # vertical iris travel is small on webcams
    X[:, 2] = 0.3 + 0.8 * X[:, 1]
    X[:, 7] = -50
    Y = np.stack([960 + 4500 * X[:, 0], 540 + 8000 * X[:, 1]], axis=1) + rng.normal(0, 10, (n, 2))
    m = GazeModel()
    m.fit(X, Y)
    top = np.zeros(N_FEATURES); top[1] = -0.06; top[2] = 0.3 - 0.048; top[7] = -50
    bottom = top.copy(); bottom[1] = 0.06; bottom[2] = 0.3 + 0.048
    vr = abs(m.predict(bottom)[1] - m.predict(top)[1])
    assert vr > 1080 * 0.8, f"vertical range {vr:.0f}px"
