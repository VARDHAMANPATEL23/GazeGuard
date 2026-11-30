"""
Gaze simulator — drives the engine without a camera.

Used for demos, automated end-to-end tests and debugging the overlay on
multi-monitor setups:  python main.py --simulate
The simulated gaze tours every monitor; IPC `SIM_GAZE:x:y` pins it to a point
(in physical-layout pixels)
and `SIM_FACES:n` simulates bystanders (2) or absence (0).
"""

import math
import threading
import time


class GazeSimulator:
    def __init__(self, engine, fps=30.0):
        self.engine = engine
        self.fps = fps
        self.pinned = None
        self.faces = 1
        self._running = False
        self._thread = None
        self.pipeline = None  # engine.stop() compatibility

    def start(self):
        self.engine.set_camera_state(True)
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="GazeSimulator")
        self._thread.start()

    def stop(self):
        self._running = False

    def _tour_point(self, t):
        mons = self.engine.physical.monitors
        if not mons:
            return (960 + 600 * math.cos(t * 0.6), 540 + 300 * math.sin(t * 1.1))
        per = 8.0
        m = mons[int(t // per) % len(mons)]
        u = (t % per) / per * 2 * math.pi
        return (m.x + m.width * (0.5 + 0.38 * math.cos(u)),
                m.y + m.height * (0.5 + 0.36 * math.sin(2 * u)))

    def _loop(self):
        t0 = time.monotonic()
        while self._running:
            now = time.monotonic()
            pt = self.pinned or self._tour_point(now - t0)
            self.engine.feed_point(pt if self.faces >= 1 else None, self.faces, t=now)
            time.sleep(1.0 / self.fps)
