"""Gaze model training, persistence and calibration sample association."""

import json

import numpy as np
import pytest

from core.calibration import CalibrationProfile, CalibrationSession, GazeModel, ProfileError
from core.face_tracker import Observation
from core.gaze_features import N_FEATURES


def synthetic(n=1500, seed=0, noise=0.0):
    """Targets on a 3840x1080 desktop generated from eye + head features (nonlinear)."""
    rng = np.random.default_rng(seed)
    X = np.zeros((n, N_FEATURES))
    X[:, 0] = rng.uniform(-0.2, 0.2, n)  # u
    X[:, 1] = rng.uniform(-0.1, 0.1, n)  # v
    X[:, 2] = 0.3 + 0.5 * X[:, 1] + rng.normal(0, 0.01, n)
    X[:, 3] = rng.uniform(-0.25, 0.25, n)  # yaw
    X[:, 4] = rng.uniform(-0.15, 0.15, n)  # pitch
    X[:, 5:7] = rng.normal(0, 3, (n, 2))
    X[:, 7] = rng.uniform(-60, -45, n)
    gx = 1920 + 6000 * X[:, 0] + 4000 * X[:, 3] + 3000 * X[:, 0] ** 2
    # No eye x head interaction: on real recordings adding such terms made
    # cross-session accuracy worse (326 → 523 px), so the model omits them.
    gy = 540 + 4000 * X[:, 1] + 2500 * X[:, 4] + 1500 * X[:, 1] ** 2
    Y = np.stack([gx, gy], axis=1) + rng.normal(0, noise, (n, 2))
    return X, Y


def test_model_fits_nonlinear_head_pose_mapping():
    X, Y = synthetic(noise=15)
    m = GazeModel()
    rms = m.fit(X, Y)
    Xt, Yt = synthetic(400, seed=1)
    err = np.linalg.norm(m.predict_many(Xt) - Yt, axis=1)
    assert rms < 40
    assert np.median(err) < 25, f"median error {np.median(err):.1f}px"


def test_model_rejects_outliers():
    X, Y = synthetic(noise=5)
    Y[:60] += 900  # e.g. user glanced away during calibration
    m = GazeModel()
    m.fit(X, Y)
    Xt, Yt = synthetic(300, seed=2)
    assert np.median(np.linalg.norm(m.predict_many(Xt) - Yt, axis=1)) < 30


def test_model_needs_samples():
    with pytest.raises(ValueError):
        GazeModel().fit(np.zeros((5, N_FEATURES)), np.zeros((5, 2)))


def test_model_serialisation_roundtrip():
    X, Y = synthetic()
    m = GazeModel()
    m.fit(X, Y)
    m2 = GazeModel.from_dict(json.loads(json.dumps(m.to_dict())))
    assert np.allclose(m.predict_many(X[:50]), m2.predict_many(X[:50]))


def test_profile_save_load(tmp_path, two_monitor_layout):
    X, Y = synthetic()  # targets span 0..3840 → both monitors
    s = CalibrationSession()
    s.X, s.Y = list(X), [tuple(y) for y in Y]
    mapper, stats = s.train(two_monitor_layout, "display")
    p = CalibrationProfile(mapper, quality={"recommended_focus_size": 280}, n_samples=len(X), stats=stats)
    path = tmp_path / "p.json"
    p.save(path)
    q = CalibrationProfile.load(path)
    assert q.recommended_focus_size() == 280
    assert [mm.connector for mm in q.layout.monitors] == ["eDP-1", "HDMI-1"]
    assert q.arrangement.order == ["eDP-1", "HDMI-1"]
    for f in X[:20]:
        a, b = p.predict(f, two_monitor_layout), q.predict(f, two_monitor_layout)
        assert (a is None and b is None) or np.allclose(a, b)


def test_old_profile_version_rejected(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"version": 3, "model_x_coef": [0.0]}))
    with pytest.raises(ProfileError):
        CalibrationProfile.load(path)


def test_missing_profile_rejected(tmp_path):
    with pytest.raises(ProfileError):
        CalibrationProfile.load(tmp_path / "nope.json")


def _obs(t, feats=None, blink=False, faces=1):
    return Observation(t, faces, faces, np.ones(N_FEATURES) if feats is None else feats, blink)


def test_session_uses_pursuit_lag():
    s = CalibrationSession(lag=0.1, settle=0.0)
    for i in range(101):  # target moves 0 → 1000 px over 1 s
        s.set_target(i / 100, i * 10.0, 0.0)
    assert s.add_observation(_obs(0.6))
    assert s.Y[-1][0] == pytest.approx(500.0, abs=1e-6)  # where the target was 100 ms earlier


def test_session_drops_blinks_jumps_and_missing_faces():
    s = CalibrationSession(lag=0.0, settle=0.4)
    for i in range(200):
        s.set_target(i / 100, 100.0, 100.0)
    s.jump(1.0)
    assert not s.add_observation(_obs(0.5, blink=True))
    assert not s.add_observation(_obs(1.2))  # inside settle window after the jump
    assert not s.add_observation(Observation(1.6, 0, 0, None))
    assert s.add_observation(_obs(1.6))
    assert s.dropped["blink"] == 1 and s.dropped["settle"] == 1 and s.dropped["no_face"] == 1


def test_session_ignores_observations_before_target():
    s = CalibrationSession(lag=0.0, settle=0.0)
    s.set_target(1.0, 0, 0)
    assert not s.add_observation(_obs(0.5))


def test_head_pose_shift_does_not_explode():
    """Calibrated with a still head, used with a very different posture (real failure mode):
    the prediction must stay near the desktop instead of flying thousands of px away."""
    X, Y = synthetic(noise=10)
    X[:, 3:] = X[:, 3:].mean(axis=0) + 0.05 * (X[:, 3:] - X[:, 3:].mean(axis=0))  # head almost still
    m = GazeModel()
    m.fit(X, Y)
    shifted = X[:50].copy()
    shifted[:, 4] += 0.2   # head pitch ~11 degrees different
    shifted[:, 6] += 12.0  # head 12 cm lower/higher
    P = m.predict_many(shifted)
    assert np.all(np.abs(P[:, 0] - 1920) < 3000) and np.all(np.abs(P[:, 1] - 540) < 2000)


def test_dot_grouped_cv_picks_regularisation():
    rng = np.random.default_rng(5)
    dots = rng.uniform([0, 0], [1920, 1080], (21, 2))
    X, Y = [], []
    for d in dots:  # 30 near-identical samples per still dot (fixation calibration)
        base = np.zeros(N_FEATURES)
        base[0], base[1] = (d[0] - 960) / 6000, (d[1] - 540) / 6000
        base[7] = -50
        for _ in range(30):
            X.append(base + rng.normal(0, 0.004, N_FEATURES))
            Y.append(d)
    m = GazeModel()
    m.fit(np.array(X), np.array(Y))
    assert m.cv_error is not None and m.alpha is not None
