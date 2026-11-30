"""
GazeEngine — turns camera observations into an overlay state.

Pipeline per frame:
    features → calibration model → remap to current monitor layout
    → off-desktop check → One Euro smoothing → reading detector
plus Boss Mode (absence), debounced multi-face guard and camera-loss handling.

The overlay polls `snapshot()` at display rate; everything here is thread-safe.
`feed_point()` lets the simulator (and tests) drive the engine without a camera.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
import config
from core.boss_mode import BossModeController
from core.calibration import CalibrationProfile, ProfileError
from core.multi_face import MultiFaceGuard
from core.reading_detector import ReadingDetector
from core.screens import Arrangement, Layout, arrange
from core.settings_manager import load_settings
from core.smoother import GazeSmoother

# Predictions further than this outside every monitor mean "looking away"
# (keyboard, phone, window): no clear zone is shown anywhere.
OFF_DESKTOP_MARGIN = 250.0


class Status:
    STARTING = "STARTING"
    TRACKING = "TRACKING"
    NO_GAZE = "NO_GAZE"  # face visible but gaze unknown / off-screen
    MULTI_FACE = "MULTI_FACE"
    BOSS = "BOSS"
    CAMERA_LOST = "CAMERA_LOST"
    NO_PROFILE = "NO_PROFILE"


@dataclass
class Snapshot:
    status: str
    gaze: tuple | None
    boss_fade: float
    reading: bool
    face_count: int
    fps: float
    profile_error: str | None = None
    notice: str | None = None  # e.g. monitor setup changed since calibration


class GazeEngine:
    def __init__(self, layout: Layout | None = None, profile: CalibrationProfile | None = None,
                 camera_device: str | None = None):
        self._lock = threading.Lock()
        self.layout = layout or Layout([])  # logical (GNOME display settings)
        self.physical = self.layout  # where the monitors really are (gaze space)
        self.notice = None
        self.posture_notice = None
        self._posture_bad_since = None
        self._posture_ok_since = None
        self.profile = profile
        self.profile_error = None
        if self.profile is None:
            self.reload_profile()
        self.camera_device = camera_device
        self.boss_mode = BossModeController()
        self.multi_face = MultiFaceGuard()
        self.reading = ReadingDetector()
        self.settings = load_settings()
        self.smoother = GazeSmoother(self.settings["blur"].get("smoothing", "medium"))
        self.pipeline = None
        self.require_profile = True  # False when driven by the simulator

        self._camera_connected = None  # unknown until the pipeline reports
        self._face_count = 0
        self._gaze = None
        self._last_gaze_t = 0.0
        self._last_obs_t = 0.0
        self._started = time.monotonic()

    # ------------------------------------------------------------------ setup
    def reload_profile(self):
        try:
            profile = CalibrationProfile.load()
            err = None
        except ProfileError as e:
            profile, err = None, str(e)
        with self._lock:
            self.profile = profile
            self.profile_error = err
            self._update_physical()
        return profile is not None

    def _update_physical(self):
        """Physical layout = calibrated arrangement applied to the current monitors."""
        self.notice = self._layout_notice()
        if self.profile is not None:
            self.physical = self.profile.physical_layout(self.layout)
        else:
            spec = getattr(self, "settings", {}).get("calibration", {}).get("arrangement", "display")
            self.physical = arrange(self.layout, Arrangement.parse(spec, self.layout), "px") \
                if self.layout.monitors else self.layout

    def _layout_notice(self):
        """Warn when the connected monitors differ from the ones calibrated on."""
        if self.profile is None or not self.layout.monitors:
            return None
        cal = {m.connector for m in self.profile.layout.monitors}
        cur = {m.connector for m in self.layout.monitors}
        if cal == cur:
            self._notified_layout = None
            return None
        missing, new = sorted(cal - cur), sorted(cur - cal)
        parts = []
        if missing:
            parts.append(f"{', '.join(missing)} disconnected")
        if new:
            parts.append(f"{', '.join(new)} not calibrated")
        text = f"Monitors changed since calibration ({'; '.join(parts)}) - recalibrate for accurate tracking"
        key = (tuple(missing), tuple(new))
        if getattr(self, "_notified_layout", None) != key:
            self._notified_layout = key
            try:
                from core.gaze_pipeline import send_notification

                send_notification("GazeGuard: monitor setup changed", text)
            except Exception:
                pass
        return text

    def arrangement_description(self):
        if self.profile is not None:
            return self.profile.arrangement.describe()
        return "display settings (not calibrated)"

    def reload_settings(self):
        s = load_settings()
        with self._lock:
            self.settings = s
            self.smoother = GazeSmoother(s["blur"].get("smoothing", "medium"))
            self.reading.reset()
            self._update_physical()
        self.boss_mode.reload_settings()

    def set_layout(self, layout: Layout):
        with self._lock:
            self.layout = layout
            self._update_physical()

    def start(self):
        from core.face_tracker import configured_camera_device
        from core.gaze_pipeline import GazePipeline

        device = self.camera_device or configured_camera_device()
        self.pipeline = GazePipeline(device, self.process, self.set_camera_state)
        self.pipeline.start()

    def stop(self):
        if self.pipeline:
            self.pipeline.stop()
            self.pipeline = None

    # ------------------------------------------------------------------ input
    def set_camera_paused(self, paused: bool):
        """Release the camera while GazeGuard is paused/disabled or calibration runs."""
        if self.pipeline is not None:
            self.pipeline.set_paused(paused)

    def set_camera_state(self, connected):
        """True = streaming, False = lost (secure the screen), None = paused/starting."""
        with self._lock:
            self._camera_connected = connected
            if not connected:
                self._gaze = None
                self.smoother.reset()

    def process(self, obs):
        """Camera-thread entry point: one Observation per frame."""
        point = None
        with self._lock:
            profile, layout = self.profile, self.layout
        if profile is not None and obs.features is not None and not obs.blink:
            try:
                point = profile.predict(obs.features, layout)
                self._track_posture(profile.head_out_of_range(obs.features), obs.timestamp)
            except Exception:
                point = None
        self.feed_point(point, obs.face_count, blink=obs.blink, t=obs.timestamp)

    POSTURE_LIMIT = 0.6  # head pose beyond the calibrated range (in range-widths)

    def _track_posture(self, deviation, t):
        """Notice after ~3 s of head pose well outside what calibration covered."""
        if deviation > self.POSTURE_LIMIT:
            self._posture_ok_since = None
            if self._posture_bad_since is None:
                self._posture_bad_since = t
            elif t - self._posture_bad_since > 3.0:
                self.posture_notice = ("Head position differs from calibration - use tray > "
                                       "Recentre (2 s) or recalibrate")
        else:
            self._posture_bad_since = None
            if self._posture_ok_since is None:
                self._posture_ok_since = t
            elif t - self._posture_ok_since > 2.0:
                self.posture_notice = None

    def feed_point(self, point, face_count, blink=False, t=None):
        """`t` = capture timestamp (drives the smoother); arrival time drives timeouts."""
        arrived = time.monotonic()
        t = arrived if t is None else t
        with self._lock:
            self._camera_connected = True
            self._face_count = face_count
            self._last_obs_t = arrived
            self.multi_face.update(face_count, t)
        self.boss_mode.update(face_count)

        with self._lock:
            if face_count < 1:
                self._gaze = None
                self.smoother.reset()
                return
            if blink or point is None:
                return  # hold last gaze; snapshot() expires it after the grace period
            x, y = point  # physical-space pixels
            phys = self.physical
            if phys.monitors:
                x0, y0, x1, y1 = phys.bounds()
                m = OFF_DESKTOP_MARGIN
                if x < x0 - m or x > x1 + m or y < y0 - m or y > y1 + m:
                    return  # looking away from the screens
                x, y = phys.clamp(x, y, overshoot=40.0)
            sx, sy = self.smoother.update(x, y, t)
            self._gaze = (sx, sy)
            self._last_gaze_t = arrived
            rm = self.settings.get("reading_mode", {})
            if rm.get("auto_detect", True):
                self.reading.update(sx, sy)

    # ------------------------------------------------------------------ output
    def snapshot(self) -> Snapshot:
        now = time.monotonic()
        with self._lock:
            gaze = self._gaze
            if gaze is not None and now - self._last_gaze_t > config.GAZE_LOST_GRACE_SECONDS:
                gaze = None
            fps = self.pipeline.fps if self.pipeline else 0.0
            multi_on = self.settings.get("security", {}).get("multi_face", True)
            rm = self.settings.get("reading_mode", {})
            reading = bool(rm.get("enabled")) or (rm.get("auto_detect", True) and self.reading.active)

            if self.profile is None and self.require_profile:
                status = Status.NO_PROFILE
            elif self._camera_connected is False:
                status = Status.CAMERA_LOST
            elif self._camera_connected is None:
                status = Status.STARTING
            elif self._last_obs_t and now - self._last_obs_t > 2.0:
                status = Status.CAMERA_LOST  # pipeline stalled
            elif multi_on and self.multi_face.active:
                status = Status.MULTI_FACE
            elif self.boss_mode.is_boss_blur():
                status = Status.BOSS
            elif gaze is None:
                status = Status.NO_GAZE
            else:
                status = Status.TRACKING
            return Snapshot(status, gaze, self.boss_mode.get_fade_alpha(), reading,
                            self._face_count, fps, self.profile_error,
                            self.notice or self.posture_notice)

    # Back-compat helpers used by IPC / tray
    def get_gaze_point(self):
        return self.snapshot().gaze

    def is_camera_connected(self):
        return self._camera_connected is not False

    def is_multi_face(self):
        return self.snapshot().status == Status.MULTI_FACE

    def is_boss_blur(self):
        return self.boss_mode.is_boss_blur()
