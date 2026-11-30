"""
Head-pose-aware gaze features from MediaPipe FaceLandmarker output.

The previous implementation measured the iris position relative to the whole
face bounding box, so any head movement looked like an eye movement and the
regression extrapolated wildly (predictions thousands of pixels off-screen).

This module instead measures the iris *inside each eye*, in a coordinate frame
anchored to the eye corners (which are fixed to the skull), and adds the head
pose (rotation + translation from MediaPipe's facial transformation matrix) as
separate features. The regression can then learn how head pose and eye-in-head
rotation combine into an on-screen gaze point.

Feature vector (FEATURE_NAMES):
    u        horizontal iris offset along the eye-corner axis (both eyes averaged)
    v        vertical iris offset perpendicular to that axis
    aperture eyelid opening / eye width (vertical gaze also moves the lids)
    yaw      head rotation proxy (forward-vector x component)
    pitch    head rotation proxy (forward-vector y component)
    tx, ty   head translation (cm, camera space)
    tz       head distance (cm, camera space)
"""

from __future__ import annotations

import math

import numpy as np

FEATURE_NAMES = ["u", "v", "aperture", "yaw", "pitch", "tx", "ty", "tz"]
N_FEATURES = len(FEATURE_NAMES)

# MediaPipe FaceMesh indices (image-left eye = subject's right eye)
EYE_A = {"outer": 33, "inner": 133, "upper": 159, "lower": 145, "iris": 468}
EYE_B = {"inner": 362, "outer": 263, "upper": 386, "lower": 374, "iris": 473}
MIN_LANDMARKS = 478


def _pt(lm, w, h):
    return np.array([lm.x * w, lm.y * h], dtype=float)


def _eye_measure(lms, a_idx, b_idx, eye, w, h):
    """Return (u, v, aperture, eye_width) for one eye; a→b runs left→right in the image."""
    a = _pt(lms[a_idx], w, h)
    b = _pt(lms[b_idx], w, h)
    axis = b - a
    width = float(np.hypot(*axis))
    if width < 1e-6:
        return None
    axis /= width
    normal = np.array([-axis[1], axis[0]])  # points "down" in image space
    center = (a + b) / 2.0
    iris = _pt(lms[eye["iris"]], w, h)
    d = iris - center
    u = float(d @ axis) / width
    v = float(d @ normal) / width
    up = _pt(lms[eye["upper"]], w, h)
    lo = _pt(lms[eye["lower"]], w, h)
    aperture = float(abs((lo - up) @ normal)) / width
    return u, v, aperture, width


def head_pose_from_matrix(matrix):
    """(yaw, pitch, roll, tx, ty, tz) proxies from a 4x4 facial transformation matrix."""
    m = np.asarray(matrix, dtype=float).reshape(4, 4)
    r = m[:3, :3]
    yaw = float(r[0, 2])  # sin(yaw)-like
    pitch = float(r[1, 2])  # sin(pitch)-like
    roll = float(math.atan2(r[1, 0], r[0, 0]))
    tx, ty, tz = (float(v) for v in m[:3, 3])
    return yaw, pitch, roll, tx, ty, tz


def head_pose_from_landmarks(lms, w, h):
    """Fallback head pose when no transformation matrix is available."""
    nose = _pt(lms[1], w, h)
    left = _pt(lms[234], w, h)
    right = _pt(lms[454], w, h)
    top = _pt(lms[10], w, h)
    chin = _pt(lms[152], w, h)
    face_w = max(float(np.hypot(*(right - left))), 1e-6)
    face_h = max(float(np.hypot(*(chin - top))), 1e-6)
    mid = (left + right) / 2.0
    yaw = float((nose[0] - mid[0]) / face_w)
    pitch = float((nose[1] - (top[1] + chin[1]) / 2.0) / face_h)
    # pseudo translation: face centre in normalised image coords, size as distance
    tx = float(mid[0] / w - 0.5) * 50.0
    ty = float(mid[1] / h - 0.5) * 50.0
    tz = -2000.0 / face_w
    return yaw, pitch, 0.0, tx, ty, tz


def extract_features(landmarks, matrix=None, image_size=(640, 480)):
    """
    Build the gaze feature vector for one face.
    Returns (features: np.ndarray[N_FEATURES], aperture: float) or (None, None).
    """
    lms = landmarks.landmark if hasattr(landmarks, "landmark") else landmarks
    if lms is None or len(lms) < MIN_LANDMARKS:
        return None, None
    w, h = image_size
    ea = _eye_measure(lms, EYE_A["outer"], EYE_A["inner"], EYE_A, w, h)
    eb = _eye_measure(lms, EYE_B["inner"], EYE_B["outer"], EYE_B, w, h)
    if ea is None or eb is None:
        return None, None
    # Weight eyes by apparent width: when the head turns, the far eye is
    # foreshortened and noisier.
    wa, wb = ea[3], eb[3]
    tot = wa + wb
    u = (ea[0] * wa + eb[0] * wb) / tot
    v = (ea[1] * wa + eb[1] * wb) / tot
    aperture = (ea[2] * wa + eb[2] * wb) / tot

    if matrix is not None:
        yaw, pitch, _roll, tx, ty, tz = head_pose_from_matrix(matrix)
    else:
        yaw, pitch, _roll, tx, ty, tz = head_pose_from_landmarks(lms, w, h)

    feats = np.array([u, v, aperture, yaw, pitch, tx, ty, tz], dtype=float)
    if not np.all(np.isfinite(feats)):
        return None, None
    return feats, aperture


def face_width_px(landmarks, image_size=(640, 480)):
    lms = landmarks.landmark if hasattr(landmarks, "landmark") else landmarks
    xs = [lm.x for lm in lms]
    return (max(xs) - min(xs)) * image_size[0]


class BlinkDetector:
    """
    Flags frames where the eyelid aperture collapses relative to the user's
    recent open-eye baseline. Blink frames are dropped from calibration and the
    last gaze point is held at runtime.
    """

    def __init__(self, ratio=0.55, history=90):
        self.ratio = ratio
        self.history = history
        self._vals: list[float] = []

    def update(self, aperture: float) -> bool:
        baseline = float(np.median(self._vals)) if len(self._vals) >= 10 else None
        is_blink = baseline is not None and aperture < baseline * self.ratio
        if not is_blink:
            self._vals.append(aperture)
            if len(self._vals) > self.history:
                self._vals.pop(0)
        return is_blink

    def reset(self):
        self._vals.clear()
