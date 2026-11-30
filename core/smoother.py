"""
Velocity-adaptive gaze smoothing (One Euro filter, Casiez et al. 2012).

During fixations the eye barely moves, so the cutoff frequency stays low and
webcam jitter is heavily suppressed. During saccades the speed term raises the
cutoff so the clear zone follows the eye quickly. This replaces the previous
constant-velocity Kalman filter, which had to trade jitter against lag.

Presets name the *amount* of smoothing:
    low    – light smoothing, fastest response
    medium – balanced (default)
    high   – heavy smoothing, steadiest fixation, a little more lag
"""

import math

# (min_cutoff Hz, beta, d_cutoff Hz)
PRESETS = {
    "low": (1.2, 0.004, 1.0),
    "medium": (0.6, 0.002, 1.0),
    "high": (0.25, 0.001, 1.0),
}
DEFAULT_DT = 1.0 / 30.0


def _alpha(cutoff, dt):
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class _OneEuro1D:
    def __init__(self, min_cutoff, beta, d_cutoff):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.x = None
        self.dx = 0.0

    def __call__(self, value, dt):
        if self.x is None:
            self.x = value
            self.dx = 0.0
            return value
        raw_dx = (value - self.x) / dt
        a_d = _alpha(self.d_cutoff, dt)
        self.dx = a_d * raw_dx + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        a = _alpha(cutoff, dt)
        self.x = a * value + (1 - a) * self.x
        return self.x


class GazeSmoother:
    def __init__(self, smoothing_level="medium"):
        self.level = smoothing_level if smoothing_level in PRESETS else "medium"
        p = PRESETS[self.level]
        self._fx = _OneEuro1D(*p)
        # Vertical webcam gaze is noisier (eyelids), so smooth Y a bit more.
        self._fy = _OneEuro1D(p[0] * 0.75, p[1], p[2])
        self._last_t = None

    def update(self, x, y, t=None):
        """Feed a raw gaze point (and optional monotonic timestamp); returns smoothed (x, y)."""
        if t is None:
            dt = DEFAULT_DT
            self._last_t = None
        else:
            dt = DEFAULT_DT if self._last_t is None else max(1e-3, min(t - self._last_t, 0.5))
            self._last_t = t
        return (self._fx(float(x), dt), self._fy(float(y), dt))

    def reset(self):
        p = PRESETS[self.level]
        self._fx = _OneEuro1D(*p)
        self._fy = _OneEuro1D(p[0] * 0.75, p[1], p[2])
        self._last_t = None
