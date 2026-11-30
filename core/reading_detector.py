"""
Reading-pattern detection (spec §12).

Reading = mostly left→right progression along a line (small vertical spread,
enough horizontal travel), with occasional return sweeps to the start of the
next line. When detected for several consecutive windows, the overlay switches
to a full-width horizontal strip that follows the gaze line.

Exit: a large vertical jump, or erratic horizontal movement.
"""

import sys
from collections import deque
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).parent.parent))
import config


class ReadingDetector:
    def __init__(self, window=config.READING_MODE_WINDOW_FRAMES,
                 min_detections=config.READING_MODE_MIN_DETECTIONS,
                 y_std_max=60.0, x_range_min=300.0, forward_ratio_min=0.7,
                 exit_jump_px=220.0, exit_x_std=None):
        self.window = window
        self.min_detections = min_detections
        self.y_std_max = y_std_max
        self.x_range_min = x_range_min
        self.forward_ratio_min = forward_ratio_min
        self.exit_jump_px = exit_jump_px
        self.history = deque(maxlen=window)
        self.positive_streak = 0
        self.erratic_streak = 0
        self.active = False

    def _is_reading_window(self):
        if len(self.history) < self.window:
            return False
        pts = np.asarray(self.history, float)
        xs, ys = pts[:, 0], pts[:, 1]
        dx = np.diff(xs)
        moving = np.abs(dx) > 2.0
        if moving.sum() < self.window * 0.3:
            return False
        # Progress = rightward steps; return sweeps are few large leftward jumps.
        forward = (dx[moving] > 0).sum() / moving.sum()
        return (
            np.std(ys) < self.y_std_max
            and xs.max() - xs.min() > self.x_range_min
            and forward >= self.forward_ratio_min
        )

    def update(self, x, y):
        """Feed a smoothed gaze point; returns True while reading mode is active."""
        prev = self.history[-1] if self.history else None
        self.history.append((x, y))

        if self.active:
            if prev is not None and abs(y - prev[1]) > self.exit_jump_px:
                return self._exit()
            if len(self.history) >= 20:
                recent = np.asarray(list(self.history)[-20:], float)
                dxr = np.diff(recent[:, 0])
                mv = np.abs(dxr) > 2.0
                if mv.sum() >= 8 and (dxr[mv] > 0).mean() < 0.4:
                    self.erratic_streak += 1
                    if self.erratic_streak >= 5:
                        return self._exit()
                else:
                    self.erratic_streak = 0
            return True

        if self._is_reading_window():
            self.positive_streak += 1
            if self.positive_streak >= self.min_detections:
                self.active = True
                self.erratic_streak = 0
        else:
            self.positive_streak = 0
        return self.active

    def _exit(self):
        self.active = False
        self.positive_streak = 0
        self.erratic_streak = 0
        self.history.clear()
        return False

    def reset(self):
        self._exit()
