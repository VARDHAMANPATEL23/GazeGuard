"""
Synthetic user for testing gaze mapping on a realistic physical setup.

Geometry (millimetres, eye at the origin, +z towards the screens, +y up):
  * laptop panel (eDP-1, 310×174 mm) straight ahead at `distance`, centre
    120 mm below eye level, webcam on its top bezel;
  * external monitor (HDMI-1, 480×270 mm) physically on the LEFT (or right),
    60 mm gap, toed-in 25° towards the user, 40 mm below eye level.

Gaze = head rotation (≈30% of the gaze angle, like real people) + eye-in-head
rotation. Features mimic what core.gaze_features produces, with webcam-level
noise, so the full calibration → mapping → validation chain can be measured.
"""

import math

import numpy as np

from core.screens import Layout, Monitor


class SyntheticUser:
    def __init__(self, layout: Layout, external_side="left", distance=550.0, seed=0,
                 noise=1.0, head_motion=1.0):
        self.layout = layout
        self.rng = np.random.default_rng(seed)
        self.noise = noise
        self.head_motion = head_motion
        d = distance
        lap_w, lap_h = 310.0, 174.0
        ext_w, ext_h = 480.0, 270.0
        gap = 60.0
        toe = math.radians(25)
        sign = -1 if external_side == "left" else 1
        inner_x = sign * (lap_w / 2 + gap)  # external edge nearest the laptop
        # external centre: walk half its width outward from the inner edge, along the toed-in axis
        dirx, dirz = math.cos(toe), -sign * math.sin(toe)  # unit vector left→right along the panel
        # inner edge sits at z = d + 30; the outer edge is closer to the user (toed-in)
        cx = inner_x + sign * (ext_w / 2) * dirx
        cz = d + 30 + sign * (ext_w / 2) * dirz
        self.screens = {
            "eDP-1": dict(c=np.array([0.0, -120.0, d]), ax=np.array([1.0, 0, 0]), w=lap_w, h=lap_h),
            "HDMI-1": dict(c=np.array([cx, -40.0, cz]), ax=np.array([dirx, 0, dirz]), w=ext_w, h=ext_h),
        }

    def point_3d(self, connector, lx_px, ly_px):
        m = self.layout.by_connector(connector)
        s = self.screens[connector]
        u = (lx_px / m.width - 0.5) * s["w"]
        v = (ly_px / m.height - 0.5) * s["h"]
        return s["c"] + u * s["ax"] + np.array([0.0, -v, 0.0])

    def features(self, connector, lx_px, ly_px):
        r, hm, nz = self.rng, self.head_motion, self.noise
        head = np.array([r.normal(0, 12 * hm), r.normal(0, 8 * hm), r.normal(0, 25 * hm)])
        p = self.point_3d(connector, lx_px, ly_px) - head
        yaw = math.atan2(p[0], p[2])
        pitch = math.atan2(p[1], math.hypot(p[0], p[2]))
        h_yaw = 0.3 * yaw + r.normal(0, math.radians(2.5) * hm)
        h_pitch = 0.25 * pitch + r.normal(0, math.radians(2) * hm)
        e_yaw, e_pitch = yaw - h_yaw, pitch - h_pitch
        return np.array([
            0.45 * math.sin(e_yaw) + r.normal(0, 0.012 * nz),
            -0.35 * math.sin(e_pitch) + r.normal(0, 0.015 * nz),
            0.33 + 0.3 * math.sin(e_pitch) + r.normal(0, 0.02 * nz),
            math.sin(h_yaw) + r.normal(0, 0.01 * nz),
            math.sin(h_pitch) + r.normal(0, 0.01 * nz),
            head[0] / 10 + r.normal(0, 0.3 * nz),
            head[1] / 10 + r.normal(0, 0.3 * nz),
            -(550 + head[2]) / 10 + r.normal(0, 0.5 * nz),
        ])

    def observe_logical(self, x, y):
        m = self.layout.nearest_monitor(x, y)
        return self.features(m.connector, x - m.x, y - m.y)


def user_layout():
    """The user's real setup: display settings put HDMI-1 on the RIGHT of eDP-1."""
    return Layout([
        Monitor("eDP-1", 0, 0, 1920, 1080, width_mm=310, height_mm=170),
        Monitor("HDMI-1", 1920, 0, 1920, 1080, width_mm=480, height_mm=260),
    ])


def calibration_samples(user, layout, fps=15.0, mode="sweep"):
    """Samples along the real calibration plan (moves + holds), as the wizard would collect."""
    from ui.continuous_calibration_ui import build_training_plan

    X, Y = [], []
    for step in build_training_plan(layout.monitors, mode):
        if step[0] == "move":
            _, a, b, dur = step
            n = max(2, int(dur * fps))
            pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
        elif step[0] == "hold":
            pts = [step[1]] * max(1, int(step[2] * fps))
        else:
            continue
        for p in pts:
            X.append(user.observe_logical(*p))
            Y.append(p)
    return np.array(X), Y
