#!/usr/bin/env python3
"""
GazeGuard calibration wizard (multi-monitor).

1. Intro      – waits until your face is visible, explains the procedure.
2. Training   – on every monitor a dot sweeps the perimeter and diagonals,
                then holds on a 3×3 grid. Samples are matched to where the dot
                was when the frame was captured (minus smooth-pursuit lag);
                blinks and post-jump saccades are discarded.
3. Validation – fresh points the model has never seen; the error measured
                here is the real accuracy and sizes the clear zone.
4. Results    – per-point colours. Enter = save · R = redo weak points ·
                A = start over · Esc = cancel.

Usage: python ui/continuous_calibration_ui.py [--mode fixation|animated|sweep|grid] [--monitors eDP-1,HDMI-1]
"""

import argparse
import math
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from core.session_detector import prepare_gdk_backend

prepare_gdk_backend()

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
import cairo
from gi.repository import Gdk, GLib, Gtk

import config
from core.calibration import CalibrationProfile, CalibrationSession
from core.calibration_scorer import score_points, weak_points
from core.face_tracker import CameraError, FaceTracker, configured_camera_device
from core.ipc import send_ipc_command
from core.screens import Layout, current_layout
from core.settings_manager import load_settings

MARGIN = 0.06
SWEEP_NORM = [  # perimeter, both diagonals, centre
    (0, 0), (1, 0), (1, 1), (0, 1), (0, 0), (1, 1), (1, 0), (0, 1), (0.5, 0.5),
]
GRID_NORM = [(x, y) for y in (0.0, 0.5, 1.0) for x in (0.0, 0.5, 1.0)]
# Fixation grid (default): 5x4 per monitor in snake order. Real recordings showed
# still-dot fixations give much cleaner training data than following a moving dot.
FIX_COLS = (0.0, 0.25, 0.5, 0.75, 1.0)
FIX_ROWS = (0.0, 0.33, 0.67, 1.0)
FIX_NORM = [(x if r % 2 == 0 else FIX_COLS[-1 - i], y)
            for r, y in enumerate(FIX_ROWS) for i, x in enumerate(FIX_COLS)]
FIX_HOLD = 1.45
# Head-motion dots: keep looking at the dot while gently moving the head. Without
# these the model never sees head movement and fails when posture changes
# (measured on real data: a still-head calibration was 100px in-session but
# 230-560px after the user's head pitch changed by ~11 degrees).
HEAD_NORM = [(0.5, 0.5), (0.12, 0.2), (0.88, 0.2), (0.12, 0.85), (0.88, 0.85)]
HEAD_HOLD = 3.5
# Animated mode (the original GazeGuard style): a dot glides along the perimeter
# and both diagonals and pauses at the significant waypoints. Slower than the old
# "sweep" (eyes track a moving target smoothly only up to ~15-20 deg/s).
ANIM_SPEED = 0.15  # fraction of monitor width per second (~290 px/s on 1920 px)
ANIM_PAUSE = 0.9  # seconds at each waypoint
ANIM_PATH = [  # perimeter (clockwise from top-centre), diagonals, centre
    (0.5, 0.0), (1.0, 0.0), (1.0, 0.5), (1.0, 1.0), (0.5, 1.0), (0.0, 1.0), (0.0, 0.5),
    (0.0, 0.0), (0.5, 0.0), (0.5, 0.5), (1.0, 1.0), (0.0, 0.0), (0.5, 0.5), (0.0, 1.0),
    (1.0, 0.0), (0.5, 0.5),
]
VALIDATION_NORM = [(0.5, 0.5), (0.18, 0.22), (0.82, 0.22), (0.18, 0.8), (0.82, 0.8)]
MIN_SAMPLES = 150

COLORS = {"green": (0.3, 0.85, 0.45), "yellow": (0.95, 0.8, 0.25), "red": (0.95, 0.3, 0.35)}


def _norm_to_px(m, nx, ny, margin=MARGIN):
    return (m.x + m.width * (margin + nx * (1 - 2 * margin)),
            m.y + m.height * (margin + ny * (1 - 2 * margin)))


def build_training_plan(monitors, mode="fixation"):
    """List of steps: ("jump", p) | ("move", p0, p1, secs) | ("hold", p, secs)."""
    steps = []
    hold = config.CALIBRATION_HOLD_SECONDS
    if mode == "animated":
        for m in monitors:
            speed = ANIM_SPEED * m.width
            pts = [_norm_to_px(m, *p) for p in ANIM_PATH]
            steps.append(("jump", pts[0]))
            steps.append(("hold", pts[0], ANIM_PAUSE + 0.5))
            for a, b in zip(pts, pts[1:]):
                steps.append(("move", a, b, math.dist(a, b) / speed))
                steps.append(("hold", b, ANIM_PAUSE))
            for p in HEAD_NORM:
                q = _norm_to_px(m, *p)
                steps.append(("jump", q))
                steps.append(("hold", q, HEAD_HOLD, "head"))
        return steps
    if mode == "fixation":
        for m in monitors:
            for p in [(0.5, 0.5)] + FIX_NORM:
                q = _norm_to_px(m, *p)
                steps.append(("jump", q))
                steps.append(("hold", q, FIX_HOLD))
            for p in HEAD_NORM:
                q = _norm_to_px(m, *p)
                steps.append(("jump", q))
                steps.append(("hold", q, HEAD_HOLD, "head"))
        return steps
    for m in monitors:
        speed = config.CALIBRATION_SWEEP_SPEED * m.width
        if mode == "sweep":
            pts = [_norm_to_px(m, *p) for p in SWEEP_NORM]
            steps.append(("jump", pts[0]))
            steps.append(("hold", pts[0], hold + 0.4))
            for a, b in zip(pts, pts[1:]):
                steps.append(("move", a, b, math.dist(a, b) / speed))
                steps.append(("hold", b, hold * 0.6))
        for p in GRID_NORM:
            q = _norm_to_px(m, *p)
            steps.append(("jump", q))
            steps.append(("hold", q, hold + (0.6 if mode == "grid" else 0.0)))
    return steps


def build_validation_plan(monitors):
    pts = []
    for m in monitors:
        for p in VALIDATION_NORM:
            pts.append((m.connector, _norm_to_px(m, *p, margin=0.0)))
    return pts


class SyntheticEyes:
    """Self-test: fake observations generated from where the dot is (with noise + lag)."""

    def __init__(self, wizard, noise_px=25.0):
        import numpy as np

        self.np = np
        self.w = wizard
        self.noise = noise_px
        self.rng = np.random.default_rng(7)
        self.hist = []

    def features_for(self, x, y):
        """
        Eyes of a user whose monitors are physically in the REVERSE order of the
        display settings (like an external monitor on the left that GNOME has on
        the right). The wizard must detect this on its own.
        """
        np = self.np
        from core.screens import Arrangement, arrange

        lay = self.w.layout
        m = lay.nearest_monitor(x, y)
        rev = Arrangement("x", [mm.connector for mm in sorted(lay.monitors, key=lambda q: -q.x)])
        phys = arrange(lay, rev, "mm")
        pm = phys.by_connector(m.connector)
        k = m.mm_per_px()
        px_mm = pm.x + (x - m.x) * k + self.rng.normal(0, self.noise * k)
        py_mm = pm.y + (y - m.y) * k + self.rng.normal(0, self.noise * k)
        x0, y0, x1, y1 = phys.bounds()
        ang_x = np.arctan2(px_mm - (x0 + x1) / 2, 550.0)
        ang_y = np.arctan2(py_mm - (y0 + y1) / 2, 550.0)
        head_x, head_y = 0.3 * ang_x, 0.25 * ang_y
        u, v = 0.45 * np.sin(ang_x - head_x), 0.35 * np.sin(ang_y - head_y)
        return np.array([u, v, 0.33 + 0.3 * v, np.sin(head_x), np.sin(head_y), -1.5, -7.0, -57.0])

    def loop(self):
        from core.face_tracker import Observation

        while self.w._cam_run:
            time.sleep(1 / 15)
            now = time.monotonic()
            tgt = self.w.target
            self.hist.append((now, tgt))
            past = [t for ts, t in self.hist if ts <= now - config.CALIBRATION_PURSUIT_LAG]
            look = past[-1] if past else tgt
            self.hist = self.hist[-60:]
            feats = self.features_for(*look) if look else self.features_for(0, 0)
            try:
                self.w._obs_q.put_nowait(Observation(now, 1, 1, feats, False))
            except queue.Full:
                pass


class CalibrationWizard:
    def __init__(self, app, layout: Layout, mode="fixation", self_test=False):
        self.self_test = self_test
        self.app = app
        self.layout = layout
        self.mode = mode
        self.phase = "intro"
        self.message = ""
        self.session = CalibrationSession()
        self.profile = None
        self.report = None
        self.saved = False
        self.physical = layout
        self.arrangement_pref = load_settings().get("calibration", {}).get("arrangement", "auto")
        if self_test:
            self.arrangement_pref = "auto"

        self.target = None
        self.target_progress = 0.0
        self.paused = False
        self.steps = []
        self.step_i = 0
        self.step_t0 = 0.0
        self.countdown_end = 0.0

        self.val_points = []
        self.val_i = 0
        self.val_preds = []
        self.val_results = []

        self.face_ok = False
        self.face_seen_t = 0.0
        self.head_dist = None
        self.cam_error = None
        self.fps = 0.0
        self._obs_q = queue.Queue(maxsize=64)
        self._cam_run = True
        target = SyntheticEyes(self).loop if self_test else self._cam_loop
        self._cam_thread = threading.Thread(target=target, daemon=True)
        self._cam_thread.start()

        self.windows = []
        gdk_mons = Gdk.Display.get_default().get_monitors()
        by_conn = {gdk_mons.get_item(i).get_connector(): gdk_mons.get_item(i)
                   for i in range(gdk_mons.get_n_items())}
        for m in layout.monitors:
            win = Gtk.ApplicationWindow(application=app)
            win.set_title(f"GazeGuard Calibration — {m.connector}")
            win.set_decorated(False)
            da = Gtk.DrawingArea()
            da.set_draw_func(self._draw, m)
            win.set_child(da)
            kc = Gtk.EventControllerKey()
            kc.connect("key-pressed", self._on_key)
            win.add_controller(kc)
            gm = by_conn.get(m.connector)
            if gm is not None:
                win.fullscreen_on_monitor(gm)
            else:
                win.fullscreen()
            win.present()
            self.windows.append((win, da))
        self._tick_id = GLib.timeout_add(16, self._tick)

    # ------------------------------------------------------------------ camera
    def _cam_loop(self):
        tracker = FaceTracker(configured_camera_device(), num_faces=1)
        # A running GazeGuard releases the camera when told to SUSPEND; give it time.
        deadline = time.monotonic() + 8.0
        while True:
            try:
                tracker.open()
                self.cam_error = None
                break
            except (CameraError, Exception) as e:
                if time.monotonic() > deadline or not self._cam_run:
                    self.cam_error = f"{e} - is another app using the camera?"
                    return
                self.cam_error = "waiting for the camera..."
                time.sleep(0.4)
        stamps = []
        try:
            while self._cam_run:
                obs = tracker.read()
                if obs is None:
                    time.sleep(0.02)
                    continue
                stamps.append(obs.timestamp)
                if len(stamps) > 20:
                    stamps.pop(0)
                    self.fps = (len(stamps) - 1) / max(stamps[-1] - stamps[0], 1e-6)
                try:
                    self._obs_q.put_nowait(obs)
                except queue.Full:
                    pass
        finally:
            tracker.close()

    def _drain(self):
        out = []
        while True:
            try:
                out.append(self._obs_q.get_nowait())
            except queue.Empty:
                return out

    # ------------------------------------------------------------------ flow
    def _start_training(self, steps=None):
        self.steps = steps if steps is not None else build_training_plan(self.layout.monitors, self.mode)
        self.step_i = 0
        self.phase = "countdown"
        self.countdown_end = time.monotonic() + 3.0

    def _begin_step(self, now):
        step = self.steps[self.step_i]
        self.step_t0 = now
        if step[0] == "jump":
            self.target = step[1]
            self.session.jump(now)
            self.step_i += 1
            if self.step_i < len(self.steps):
                self._begin_step(now)

    def _advance_training(self, now):
        if self.step_i >= len(self.steps):
            self._train()
            return
        step = self.steps[self.step_i]
        el = now - self.step_t0
        if step[0] == "move":
            _, a, b, dur = step
            t = min(el / max(dur, 1e-6), 1.0)
            self.target = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            self.target_progress = 0.0
            done = el >= dur
        else:  # hold
            p, dur = step[1], step[2]
            self.target = p
            self.target_progress = min(el / dur, 1.0)
            done = el >= dur
        self.session.set_target(now, *self.target)
        if done:
            self.step_i += 1
            if self.step_i < len(self.steps):
                self._begin_step(now)

    def _train(self):
        self.phase = "training"
        self.target = None
        self._redraw()
        n = len(self.session)
        if n < MIN_SAMPLES:
            self.phase = "error"
            self.message = (f"Only {n} usable samples were captured — is your face visible and "
                            f"well lit?  R = try again · Esc = cancel")
            return
        arr_pref = self.arrangement_pref
        try:
            mapper, stats = self.session.train(self.layout, arr_pref)
        except Exception as e:
            self.phase = "error"
            self.message = f"Training failed: {e}.  R = try again · Esc = cancel"
            return
        self.profile = CalibrationProfile(mapper, camera_device=configured_camera_device(),
                                          n_samples=n, stats=stats, method=self.mode)
        self._save_raw_samples()
        self.physical = self.profile.physical_layout(self.layout)
        arr = mapper.arrangement
        print(f"Calibration: trained on {n} samples (dropped {self.session.dropped})")
        print(f"  monitor arrangement: {arr.describe()}  confidence {arr.confidence:.2f}"
              + ("  — DIFFERS from display settings" if arr.differs_from_display(self.layout) else ""))
        print("  " + ", ".join(f"{k} {v:.0f}" for k, v in stats.items()))
        self.val_points = build_validation_plan(self.layout.monitors)
        self.val_i = 0
        self.val_results = []
        self._begin_validation_point(time.monotonic())
        self.phase = "validate"

    def _save_raw_samples(self):
        """Keep the raw training data so accuracy problems can be diagnosed later."""
        if self.self_test:
            return
        try:
            import datetime

            import numpy as np

            out = config.CONFIG_DIR / "diagnostics"
            out.mkdir(parents=True, exist_ok=True)
            conns, local_px, _ = self.session.split_by_monitor(self.layout)
            np.savez_compressed(
                out / f"calibration_{datetime.datetime.now():%Y%m%d_%H%M%S}.npz",
                X=np.array(self.session.X), target=np.array(self.session.Y, float),
                connector=conns, local_px=local_px, mode=self.mode,
                layout=np.array([[m.connector, m.x, m.y, m.width, m.height, m.width_mm, m.height_mm]
                                 for m in self.layout.monitors], dtype=object))
        except Exception as e:
            print(f"Note: could not save raw calibration samples: {e}")

    def _begin_validation_point(self, now):
        self.val_preds = []
        self.step_t0 = now
        self.target = self.val_points[self.val_i][1]

    def _advance_validation(self, now, observations):
        el = now - self.step_t0
        self.target_progress = min(el / config.VALIDATION_HOLD_SECONDS, 1.0)
        if el >= config.VALIDATION_SETTLE_SECONDS:
            for obs in observations:
                if obs.features is not None and not obs.blink and obs.timestamp - self.step_t0 > config.VALIDATION_SETTLE_SECONDS:
                    p = self.profile.predict(obs.features, self.layout)
                    # "looking away" counts as a miss far off the target
                    self.val_preds.append(p if p is not None else (-5000.0, -5000.0))
        if el >= config.VALIDATION_HOLD_SECONDS:
            conn, tgt = self.val_points[self.val_i]
            self.val_results.append({"target": self._to_physical(conn, tgt),
                                     "predictions": self.val_preds, "monitor": conn})
            self.val_i += 1
            if self.val_i >= len(self.val_points):
                self._finish_validation()
            else:
                self._begin_validation_point(now)

    def _finish_validation(self):
        self.report = score_points(self.val_results)
        self.profile.quality = self.report
        self.target = None
        self.phase = "result"
        if self.self_test:
            GLib.timeout_add(2500, lambda: self._save() or False)
        r = self.report
        print(f"Calibration quality: {r['label']}  mean error "
              f"{(r.get('mean_error') or 0):.0f}px  p90 {(r.get('p90_error') or 0):.0f}px  "
              f"→ clear zone {r.get('recommended_focus_size')}px")

    def _to_physical(self, conn, logical_pt):
        m, pm = self.layout.by_connector(conn), self.physical.by_connector(conn)
        return (pm.x + logical_pt[0] - m.x, pm.y + logical_pt[1] - m.y)

    def _to_logical(self, conn, phys_pt):
        m, pm = self.layout.by_connector(conn), self.physical.by_connector(conn)
        return (m.x + phys_pt[0] - pm.x, m.y + phys_pt[1] - pm.y)

    def _redo_weak(self):
        weak = weak_points(self.report)
        if not weak:
            return
        steps = []
        for i in weak:
            pp = self.report["per_point"][i]
            p = self._to_logical(pp["monitor"], pp["target"])
            steps.append(("jump", p))
            steps.append(("hold", p, 2.2))
        self._start_training(steps)

    def _save(self):
        if config.DEFAULT_PROFILE_FILE.exists():
            from core import profile_store

            name = profile_store.save("previous")  # always keep a way back
            print(f"Previous profile kept as backup '{name}' (ctl.py profile restore {name})")
        self.profile.save()
        self.saved = True
        send_ipc_command("RELOAD_PROFILE")
        print(f"Profile saved to {config.DEFAULT_PROFILE_FILE}")
        self._quit()

    def _quit(self):
        self._cam_run = False
        self.app.quit()

    # ------------------------------------------------------------------ tick
    def _tick(self):
        now = time.monotonic()
        observations = self._drain()
        for obs in observations:
            if obs.face_count >= 1 and obs.features is not None:
                self.face_seen_t = now
                self.head_dist = -obs.features[7]
        self.face_ok = now - self.face_seen_t < 0.5
        if self.self_test and self.phase == "intro" and self.face_ok:
            self._start_training()
        if self.phase == "recenter_wait" and self.face_ok:
            self.phase = "recenter"
            self.step_t0 = now
            self.val_preds = []
        if self.phase == "recenter":
            self._advance_recenter(now, observations)

        if self.phase == "countdown":
            if now >= self.countdown_end:
                self.phase = "training_run"
                self._begin_step(now)
        elif self.phase == "training_run" and not self.paused:
            for obs in observations:
                self.session.add_observation(obs)
            self._advance_training(now)
        elif self.phase == "validate" and not self.paused:
            self._advance_validation(now, observations)
        self._redraw()
        return True

    # ------------------------------------------------------------------ recentre
    RECENTER_HOLD = 2.6
    RECENTER_SETTLE = 0.8

    def start_recenter(self, profile):
        """One-dot drift correction for an existing profile (posture / lid angle changed)."""
        self.profile = profile
        self.physical = profile.physical_layout(self.layout)
        cam = next((m for m in self.layout.monitors if m.connector.startswith("eDP")),
                   self.layout.monitors[0])
        self.recenter_monitor = cam
        self.target = (cam.x + cam.width / 2, cam.y + cam.height / 2)
        self.phase = "recenter_wait"

    def _advance_recenter(self, now, observations):
        el = now - self.step_t0
        self.target_progress = min(el / self.RECENTER_HOLD, 1.0)
        for obs in observations:
            if obs.features is not None and not obs.blink and obs.timestamp - self.step_t0 > self.RECENTER_SETTLE:
                p = self.profile.predict_unbiased(obs.features)
                if p is not None:
                    self.val_preds.append(p)
        if el < self.RECENTER_HOLD:
            return
        import numpy as np

        if len(self.val_preds) < 8:
            self.phase = "error"
            self.message = "Could not see your eyes well enough to recentre.  R = retry · Esc = cancel"
            return
        conn = self.recenter_monitor.connector
        # target in the calibration's physical layout (bias is stored in that space)
        cal_phys = self.profile.mapper.phys.by_connector(conn)
        m = self.recenter_monitor
        tgt = (cal_phys.x + (self.target[0] - m.x) * cal_phys.width / m.width,
               cal_phys.y + (self.target[1] - m.y) * cal_phys.height / m.height)
        med = np.median(np.array(self.val_preds), axis=0)
        self.profile.bias = (float(tgt[0] - med[0]), float(tgt[1] - med[1]))
        self.profile.save()
        self.saved = True
        send_ipc_command("RELOAD_PROFILE")
        print(f"Recentred: correction {self.profile.bias[0]:+.0f}px, {self.profile.bias[1]:+.0f}px")
        self.phase = "recenter_done"
        GLib.timeout_add(900, lambda: self._quit() or False)

    def _redraw(self):
        for _, da in self.windows:
            da.queue_draw()

    def _on_key(self, ctrl, keyval, keycode, state):
        k = Gdk.keyval_name(keyval) or ""
        if keyval == Gdk.KEY_Escape:
            self._quit()
            return True
        if self.phase == "intro" and keyval in (Gdk.KEY_space, Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.face_ok:
                self._start_training()
            return True
        if self.phase in ("training_run", "validate") and keyval == Gdk.KEY_space:
            self.paused = not self.paused
            if not self.paused:
                now = time.monotonic()
                self.session.jump(now)  # discard the re-fixation after a pause
                self.step_t0 = now
                self.val_preds = []
            return True
        if self.phase == "result":
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self._save()
            elif k.lower() == "r":
                self._redo_weak()
            elif k.lower() == "a":
                self.session = CalibrationSession()
                self._start_training()
            return True
        if self.phase == "error" and k.lower() == "r":
            if getattr(self, "recenter_monitor", None) is not None:
                self.phase = "recenter_wait"
                return True
            self.session = CalibrationSession()
            self.phase = "intro"
            return True
        return False

    # ------------------------------------------------------------------ drawing
    def _text(self, cr, text, x, y, size=20, rgba=(1, 1, 1, 1), bold=False, center=True):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL,
                            cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(size)
        e = cr.text_extents(text)
        cr.set_source_rgba(*rgba)
        cr.move_to(x - (e.width / 2 + e.x_bearing if center else 0), y)
        cr.show_text(text)

    def _draw(self, area, cr, w, h, m):
        cr.set_source_rgb(0.05, 0.05, 0.08)
        cr.paint()
        cx, cy = w / 2, h / 2
        is_primary = m is self.layout.monitors[0]

        if self.phase in ("recenter_wait", "recenter", "recenter_done"):
            if self.target and m.contains(*self.target):
                self._draw_target(cr, self.target[0] - m.x, self.target[1] - m.y,
                                  self.target_progress if self.phase == "recenter" else 0.0)
                msg = {"recenter_wait": "Looking for your face..." if not self.cam_error else self.cam_error,
                       "recenter": "Recentring - look at the dot",
                       "recenter_done": "Done"}[self.phase]
                self._text(cr, msg, cx, cy + 90, 24, (1, 1, 1, 1), True)
            return

        if self.phase == "intro":
            self._text(cr, "GazeGuard calibration", cx, cy - 150, 40, bold=True)
            n = len(self.layout.monitors)
            lines = [
                f"Look at each dot until it jumps ({'about 45 s per monitor, ' + str(n) + ' monitors' if n > 1 else 'about 45 seconds'}).",
                "Sit as you normally do. For the yellow-labelled dots, keep looking at the dot",
                "while SLOWLY moving your head a little - this teaches GazeGuard your head movement.",
                "A few test dots then measure the accuracy.  SPACE pauses · ESC cancels",
            ]
            for i, ln in enumerate(lines):
                self._text(cr, ln, cx, cy - 70 + i * 34, 19, (0.82, 0.84, 0.95, 1))
            if self.cam_error:
                self._text(cr, f"Camera error: {self.cam_error}", cx, cy + 110, 22, (0.95, 0.4, 0.4, 1), True)
            elif self.face_ok:
                d = f" · distance ~{self.head_dist:.0f} cm" if self.head_dist else ""
                self._text(cr, f"Face detected{d}", cx, cy + 110, 22, (0.4, 0.9, 0.5, 1), True)
                self._text(cr, "Press SPACE or ENTER to start", cx, cy + 160, 26, (1, 1, 1, 1), True)
            else:
                self._text(cr, "Looking for your face... sit in front of the camera", cx, cy + 110, 22,
                           (0.95, 0.75, 0.3, 1), True)
            return

        if self.phase == "countdown":
            n = max(1, math.ceil(self.countdown_end - time.monotonic()))
            first = self.steps[0][1] if self.steps and self.steps[0][0] == "jump" else None
            if first and m.contains(*first):
                self._draw_target(cr, first[0] - m.x, first[1] - m.y, 0.0)
                self._text(cr, f"Look at the dot — starting in {n}", cx, cy + 200, 26, bold=True)
            elif is_primary and not (first and self.layout.monitor_at(*first)):
                self._text(cr, str(n), cx, cy, 120, bold=True)
            return

        if self.phase in ("training_run", "validate"):
            if self.target and m.contains(*self.target):
                self._draw_target(cr, self.target[0] - m.x, self.target[1] - m.y, self.target_progress)
            cur = self.steps[self.step_i] if self.phase == "training_run" and self.step_i < len(self.steps) else None
            if cur is not None and len(cur) > 3 and cur[3] == "head" and self.target and m.contains(*self.target):
                self._text(cr, "Keep looking at the dot and SLOWLY move your head a little",
                           cx, 60, 26, (1.0, 0.8, 0.3, 1), True)
                self._text(cr, "(small circle: left, up, right, down - like nodding and turning)",
                           cx, 96, 18, (0.9, 0.85, 0.7, 1))
            if self.paused:
                self._text(cr, "PAUSED — press SPACE to continue", cx, cy, 34, (1, 0.6, 0.2, 1), True)
            label = "Training" if self.phase == "training_run" else "Accuracy test"
            if self.phase == "training_run":
                prog = self.step_i / max(len(self.steps), 1)
                extra = f"{len(self.session)} samples"
            else:
                prog = self.val_i / max(len(self.val_points), 1)
                extra = f"point {self.val_i + 1}/{len(self.val_points)}"
            cr.set_source_rgba(0.25, 0.25, 0.3, 0.8)
            cr.rectangle(20, h - 14, w - 40, 5)
            cr.fill()
            cr.set_source_rgba(0.35, 0.8, 1.0, 0.9)
            cr.rectangle(20, h - 14, (w - 40) * prog, 5)
            cr.fill()
            face = "face OK" if self.face_ok else "FACE LOST"
            self._text(cr, f"{label} · {extra} · {face} · {self.fps:.0f} fps · SPACE pause · ESC cancel",
                       20, h - 24, 13, (0.6, 0.62, 0.7, 0.9), center=False)
            return

        if self.phase == "training":
            self._text(cr, "Training gaze model...", cx, cy, 32, bold=True)
            return

        if self.phase == "error":
            self._text(cr, self.message, cx, cy, 20, (0.95, 0.5, 0.4, 1), True)
            return

        if self.phase == "result":
            self._draw_result(cr, w, h, m, is_primary)

    def _draw_target(self, cr, x, y, progress):
        cr.set_source_rgba(1, 1, 1, 0.12)
        cr.arc(x, y, 30, 0, 2 * math.pi)
        cr.fill()
        if progress > 0:
            cr.set_source_rgba(0.35, 0.8, 1.0, 0.9)
            cr.set_line_width(4)
            cr.arc(x, y, 24, -math.pi / 2, -math.pi / 2 + 2 * math.pi * progress)
            cr.stroke()
        cr.set_source_rgb(1, 1, 1)
        cr.arc(x, y, 11, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(0.05, 0.05, 0.08)
        cr.arc(x, y, 3, 0, 2 * math.pi)
        cr.fill()

    def _draw_result(self, cr, w, h, m, is_primary):
        pm = self.physical.by_connector(m.connector)
        for p in self.report["per_point"]:
            if p.get("monitor") != m.connector:
                continue
            tx, ty = p["target"][0] - pm.x, p["target"][1] - pm.y
            col = COLORS[p["color"]]
            if p.get("predicted"):
                px, py = p["predicted"][0] - pm.x, p["predicted"][1] - pm.y
                cr.set_source_rgba(*col, 0.6)
                cr.set_line_width(2)
                cr.move_to(tx, ty)
                cr.line_to(px, py)
                cr.stroke()
                cr.arc(px, py, 6, 0, 2 * math.pi)
                cr.fill()
            cr.set_source_rgba(*col, 1)
            cr.arc(tx, ty, 14, 0, 2 * math.pi)
            cr.fill()
            err = "no data" if p["error"] is None else f"{p['error']:.0f}px"
            self._text(cr, err, tx, ty + 38, 15, (*col, 1), True)
        r = self.report
        cx, cy = w / 2, h * 0.62  # below the centre test point
        self._text(cr, f"Calibration quality: {r['label']}", cx, cy - 60, 36, bold=True)
        if r.get("mean_error") is not None:
            self._text(cr, f"Average error {r['mean_error']:.0f}px · 90% of gaze samples within "
                           f"{r.get('p90_error', 0):.0f}px", cx, cy - 15, 20, (0.82, 0.84, 0.95, 1))
            self._text(cr, f"Clear zone will be sized to {r.get('recommended_focus_size')}px "
                           f"(adjust in Settings > Clear Zone)", cx, cy + 18, 18, (0.7, 0.72, 0.85, 1))
        arr = self.profile.arrangement
        if len(self.layout.monitors) > 1:
            note = ("  (differs from your display settings - that is fine)"
                    if arr.differs_from_display(self.layout) else "")
            self._text(cr, f"Monitor arrangement: {arr.describe()}{note}", cx, cy + 48, 17,
                       (0.6, 0.85, 1.0, 1))
        self._text(cr, "ENTER save · R redo weak points · A start over · ESC cancel",
                   cx, cy + 90, 22, (1, 1, 1, 1), True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("fixation", "animated", "sweep", "grid"), default="fixation")
    ap.add_argument("--monitors", default="", help="comma-separated connectors (default: all)")
    ap.add_argument("--recenter", action="store_true",
                    help="2-second drift correction for the existing profile (no full calibration)")
    ap.add_argument("--self-test", action="store_true",
                    help="synthetic eyes, fast plan, auto-save (for automated testing)")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    app = Gtk.Application(application_id="com.gazeguard.calibration")
    state = {}

    def on_activate(a):
        if "wiz" in state:
            return
        layout = current_layout()
        if args.monitors:
            keep = set(args.monitors.split(","))
            layout = Layout([m for m in layout.monitors if m.connector in keep]) if keep else layout
        if not layout.monitors:
            print("No monitors found.")
            a.quit()
            return
        if args.self_test:
            config.CALIBRATION_SWEEP_SPEED *= 4
            config.CALIBRATION_HOLD_SECONDS /= 3
            config.VALIDATION_HOLD_SECONDS = 1.0
            config.VALIDATION_SETTLE_SECONDS = 0.35
            globals()["FIX_HOLD"] = 0.7
            globals()["HEAD_HOLD"] = 1.0
        if args.recenter:
            from core.calibration import CalibrationProfile, ProfileError

            try:
                profile = CalibrationProfile.load()
            except ProfileError as e:
                print(f"Cannot recentre: {e}. Run a full calibration first.")
                a.quit()
                return
            wiz = CalibrationWizard(a, layout, args.mode, self_test=False)
            wiz.start_recenter(profile)
            state["wiz"] = wiz
            return
        state["wiz"] = CalibrationWizard(a, layout, args.mode, self_test=args.self_test)

    app.connect("activate", on_activate)
    send_ipc_command("SUSPEND")  # hide a running overlay while calibrating
    try:
        app.run([sys.argv[0]])
    finally:
        send_ipc_command("UNSUSPEND")
    wiz = state.get("wiz")
    return 0 if wiz is not None and wiz.saved else 1


if __name__ == "__main__":
    sys.exit(main())
