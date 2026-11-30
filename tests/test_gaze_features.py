"""Gaze feature extraction: sensitivity to eye movement, invariance to head motion."""

import numpy as np

from core.gaze_features import BlinkDetector, N_FEATURES, extract_features, head_pose_from_matrix


def feats(lms):
    f, _ = extract_features(lms, np.eye(4), (640, 480))
    return f


def test_feature_vector_shape(landmarks_factory):
    f = feats(landmarks_factory())
    assert f is not None and f.shape == (N_FEATURES,)


def test_horizontal_iris_motion_moves_u(landmarks_factory):
    left = feats(landmarks_factory(iris_du=-0.15))
    right = feats(landmarks_factory(iris_du=0.15))
    assert right[0] - left[0] > 0.25
    assert abs(right[1] - left[1]) < 1e-6


def test_vertical_iris_motion_moves_v(landmarks_factory):
    up = feats(landmarks_factory(iris_dv=-0.1))
    down = feats(landmarks_factory(iris_dv=0.1))
    assert down[1] - up[1] > 0.1  # dv is in eye-width units of the 4:3 image


def test_eye_features_invariant_to_head_translation_and_scale(landmarks_factory):
    """The old face-bbox vector broke here: moving the head looked like moving the eyes."""
    ref = feats(landmarks_factory(iris_du=0.1, iris_dv=0.05))
    moved = feats(landmarks_factory(iris_du=0.1, iris_dv=0.05, shift=(0.12, -0.07), scale=1.3))
    assert np.allclose(ref[:3], moved[:3], atol=1e-6)


def test_eye_features_invariant_to_head_roll(landmarks_factory):
    ref = feats(landmarks_factory(iris_du=0.1))
    rolled = feats(landmarks_factory(iris_du=0.1, roll=0.2))
    assert np.allclose(ref[:3], rolled[:3], atol=1e-3)


def test_too_few_landmarks_returns_none(landmarks_factory):
    f, a = extract_features(landmarks_factory()[:400], None)
    assert f is None and a is None


def test_landmark_fallback_pose_without_matrix(landmarks_factory):
    f, _ = extract_features(landmarks_factory(), None)
    assert f is not None and np.all(np.isfinite(f))


def test_head_pose_identity():
    yaw, pitch, roll, tx, ty, tz = head_pose_from_matrix(np.eye(4))
    assert abs(yaw) < 1e-9 and abs(pitch) < 1e-9 and abs(roll) < 1e-9


def test_head_pose_yaw_sign():
    a = np.radians(20)
    m = np.eye(4)
    m[:3, :3] = [[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]]
    yaw, *_ = head_pose_from_matrix(m)
    assert yaw > 0.3


def test_blink_detector(landmarks_factory):
    bd = BlinkDetector()
    for _ in range(20):
        assert bd.update(0.40) is False
    assert bd.update(0.10) is True
    assert bd.update(0.39) is False
