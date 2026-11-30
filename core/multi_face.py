"""
Debounced multi-face (shoulder-surfer) detection.

A single false-positive frame (poster, reflection, detector glitch) used to
black out the whole screen. Now a second face must be seen for several
consecutive frames to trigger, and the shield is held for a short time after
the bystander disappears so it does not flicker.
"""

import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
import config


class MultiFaceGuard:
    def __init__(self, trigger_frames=config.MULTI_FACE_TRIGGER_FRAMES,
                 release_seconds=config.MULTI_FACE_RELEASE_SECONDS):
        self.trigger_frames = trigger_frames
        self.release_seconds = release_seconds
        self._streak = 0
        self._active = False
        self._last_seen = 0.0

    def update(self, face_count, now=None):
        now = time.monotonic() if now is None else now
        if face_count >= 2:
            self._streak += 1
            if self._streak >= self.trigger_frames:
                self._active = True
                self._last_seen = now
        else:
            self._streak = 0
            if self._active and now - self._last_seen >= self.release_seconds:
                self._active = False
        return self._active

    @property
    def active(self):
        return self._active

    def reset(self):
        self._streak = 0
        self._active = False
