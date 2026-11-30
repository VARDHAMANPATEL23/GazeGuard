"""
Camera thread: FaceTracker → Observation → engine callback.

Resilient to camera loss: after repeated read failures the camera is released,
the engine is told (screen gets secured) and a reconnect is attempted every
5 seconds.
"""

import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
from core.face_tracker import CameraError, FaceTracker
from core.power import on_battery

RECONNECT_SECONDS = 5.0
MAX_FPS = 30.0
BATTERY_FPS = 15.0


def send_notification(title, message, urgency="normal"):
    import os

    if os.environ.get("GAZEGUARD_NO_NOTIFY"):
        return
    try:
        subprocess.Popen(
            ["notify-send", "-u", urgency, "-a", "GazeGuard", title, message],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


class GazePipeline:
    def __init__(self, device, on_observation, on_camera_state, tracker=None):
        self.device = device
        self.on_observation = on_observation
        self.on_camera_state = on_camera_state
        self.tracker = tracker or FaceTracker(device, num_faces=2)
        self._running = False
        self._thread = None
        self.fps = 0.0
        self.paused = False  # camera released (calibration running / GazeGuard paused)
        self.max_fps = MAX_FPS
        self.battery_fps = BATTERY_FPS
        self.on_battery = False

    def set_paused(self, paused: bool):
        """Release the camera (other apps, calibration, zero power) or take it back."""
        self.paused = bool(paused)

    def target_fps(self):
        self.on_battery = on_battery()
        return self.battery_fps if self.on_battery else self.max_fps

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="GazePipeline")
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self.tracker.close()

    # ------------------------------------------------------------------
    def _open(self, announce_failure):
        try:
            self.tracker.open()
            self.on_camera_state(True)
            return True
        except CameraError as e:
            if announce_failure:
                print(f"GazeGuard: {e}. Retrying every {RECONNECT_SECONDS:.0f}s...")
            self.on_camera_state(False)
            return False

    def _sleep(self, seconds):
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.1)

    def _loop(self):
        was_connected = self._open(announce_failure=True)
        if not was_connected:
            send_notification("GazeGuard: Camera unavailable",
                              "Screen secured. Retrying every 5 seconds...", "critical")
        failures = 0
        frame_times = []
        last_read = 0.0
        resume_pending = False
        while self._running:
            if self.paused:
                if self.tracker.is_open():
                    self.tracker.close_camera()
                    self.on_camera_state(None)  # paused, not lost
                    frame_times.clear()
                    self.fps = 0.0
                resume_pending = True
                time.sleep(0.1)
                continue
            if resume_pending and not self.tracker.is_open():
                # Back from a pause: reopen right away (retry briefly while another
                # process, e.g. the calibration wizard, finishes releasing the camera).
                for _ in range(15):
                    if not self._running or self.paused or self._open(announce_failure=False):
                        break
                    time.sleep(0.4)
                resume_pending = False
                last_read = 0.0
                continue
            if not self.tracker.is_open():
                self._sleep(RECONNECT_SECONDS)
                if self._running and self._open(announce_failure=False):
                    print("GazeGuard: camera reconnected.")
                    send_notification("GazeGuard: Camera reconnected", "Resuming gaze tracking.")
                    failures = 0
                continue

            t_start = time.monotonic()
            min_dt = 1.0 / self.target_fps()
            # When throttled (battery), frames queue in the driver while we sleep:
            # drop one so we always analyse a fresh frame (no added latency).
            if last_read and t_start - last_read > 1.5 / 30.0:
                try:
                    self.tracker.cap.grab()
                except Exception:
                    pass
            last_read = time.monotonic()
            try:
                obs = self.tracker.read()
            except Exception as e:  # MediaPipe / OpenCV runtime errors
                print(f"GazeGuard: frame processing error: {e}")
                obs = None
            if obs is None:
                failures += 1
                if failures >= 10:
                    print("GazeGuard: camera stopped delivering frames; securing screen.")
                    self.tracker.close_camera()
                    self.on_camera_state(False)
                    send_notification("GazeGuard: Camera disconnected",
                                      "Screen secured. Retrying every 5 seconds...", "critical")
                else:
                    time.sleep(0.03)
                continue
            failures = 0
            self.on_observation(obs)

            frame_times.append(obs.timestamp)
            if len(frame_times) > 30:
                frame_times.pop(0)
                self.fps = (len(frame_times) - 1) / max(frame_times[-1] - frame_times[0], 1e-6)
            elapsed = time.monotonic() - t_start
            if elapsed < min_dt:
                time.sleep(min_dt - elapsed)
