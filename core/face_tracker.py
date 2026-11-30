"""
Shared camera + MediaPipe face tracking.

Both calibration and the runtime pipeline use this exact class so the gaze
features are computed identically in both places (previously the two code
paths differed in frame size handling).
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

sys.path.append(str(Path(__file__).parent.parent))
import config
from core.gaze_features import BlinkDetector, extract_features, face_width_px
from utils.camera import open_camera, release_camera

PROCESS_WIDTH = 640


class CameraError(RuntimeError):
    pass


@dataclass
class Observation:
    timestamp: float  # time.monotonic() when the frame was captured
    face_count: int  # faces considered relevant (see secondary-face filter)
    raw_face_count: int  # all faces MediaPipe returned
    features: object = None  # np.ndarray | None for the primary face
    blink: bool = False
    secondary_face_ratio: float = 0.0  # width of 2nd face relative to primary


class FaceTracker:
    def __init__(self, device="/dev/video0", num_faces=2, full_frame_rate=None):
        if full_frame_rate is None:
            try:
                from core.settings_manager import load_settings

                full_frame_rate = load_settings()["camera"].get("full_frame_rate", True)
            except Exception:
                full_frame_rate = True
        self.full_frame_rate = full_frame_rate
        self.device = device
        self.num_faces = num_faces
        self.cap = None
        self.detector = None
        self.blink = BlinkDetector()
        self._t0 = time.monotonic()
        self._last_ts_ms = -1

    # ------------------------------------------------------------------
    def open(self):
        if self.detector is None:
            opts = vision.FaceLandmarkerOptions(
                base_options=mp_python.BaseOptions(
                    model_asset_path=str(config.FACE_MODEL_FILE)
                ),
                running_mode=vision.RunningMode.VIDEO,
                output_face_blendshapes=False,
                output_facial_transformation_matrixes=True,
                num_faces=self.num_faces,
                min_face_detection_confidence=0.6,
                min_face_presence_confidence=0.6,
                min_tracking_confidence=0.5,
            )
            self.detector = vision.FaceLandmarker.create_from_options(opts)
        self.cap = open_camera(self.device, full_frame_rate=self.full_frame_rate)
        if not self.cap.isOpened():
            release_camera(self.cap, self.device)
            self.cap = None
            raise CameraError(f"Cannot open camera {self.device}")

    def is_open(self):
        return self.cap is not None and self.cap.isOpened()

    def close_camera(self):
        if self.cap is not None:
            release_camera(self.cap, self.device)
            self.cap = None

    def close(self):
        self.close_camera()
        if self.detector is not None:
            self.detector.close()
            self.detector = None

    # ------------------------------------------------------------------
    def read(self) -> Observation | None:
        """Grab one frame and analyse it. Returns None on a transient read failure."""
        if not self.is_open():
            raise CameraError("camera not open")
        ok, frame = self.cap.read()
        ts = time.monotonic()
        if not ok or frame is None:
            return None
        return self.process_frame(frame, ts)

    def process_frame(self, frame, ts=None) -> Observation:
        ts = time.monotonic() if ts is None else ts
        h, w = frame.shape[:2]
        if w > PROCESS_WIDTH:
            s = PROCESS_WIDTH / w
            frame = cv2.resize(frame, (PROCESS_WIDTH, int(h * s)), interpolation=cv2.INTER_AREA)
            h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        ts_ms = int((ts - self._t0) * 1000)
        if ts_ms <= self._last_ts_ms:  # VIDEO mode needs strictly increasing stamps
            ts_ms = self._last_ts_ms + 1
        self._last_ts_ms = ts_ms
        result = self.detector.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts_ms
        )
        faces = result.face_landmarks or []
        mats = result.facial_transformation_matrixes or []
        if not faces:
            return Observation(ts, 0, 0)

        # Primary face = largest (closest to the camera).
        widths = [face_width_px(f, (w, h)) for f in faces]
        order = sorted(range(len(faces)), key=lambda i: -widths[i])
        primary = order[0]
        ratio = widths[order[1]] / widths[primary] if len(order) > 1 and widths[primary] else 0.0
        relevant = 1 + sum(
            1 for i in order[1:] if widths[i] >= widths[primary] * config.MULTI_FACE_MIN_RELATIVE_SIZE
        )

        matrix = mats[primary] if primary < len(mats) else None
        feats, aperture = extract_features(faces[primary], matrix, (w, h))
        blink = False
        if feats is not None:
            blink = self.blink.update(aperture)
        return Observation(ts, relevant, len(faces), feats, blink, ratio)


def configured_camera_device():
    """Camera device from settings.json, falling back to camera.json."""
    import json

    try:
        from core.settings_manager import load_settings

        dev = load_settings().get("camera", {}).get("device")
        if dev:
            return dev
    except Exception:
        pass
    if config.CAMERA_FILE.exists():
        try:
            with open(config.CAMERA_FILE) as f:
                return json.load(f).get("device", "/dev/video0")
        except Exception:
            pass
    return "/dev/video0"
