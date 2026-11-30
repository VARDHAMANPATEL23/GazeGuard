#!/usr/bin/env python3
"""
Gaze diagnostics recorder (~1 minute).

Shows a dot at 13 positions on every monitor. For every camera frame it stores
several candidate gaze signals side by side, computed from the SAME frame, so
they can be compared offline (tools/analyze_gaze_data.py):

  * iris-in-eye features at full camera resolution (1280x720) and reduced (640x360)
  * MediaPipe's 52 face blendshapes (incl. eyeLookIn/Out/Up/Down per eye)
  * head pose matrix, raw eye/iris landmark pixels, face size, brightness

Nothing leaves the machine; the file goes to ~/.config/gazeguard/diagnostics/.

    venv/bin/python tools/record_gaze_data.py
"""

import datetime
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.session_detector import prepare_gdk_backend

prepare_gdk_backend()

import cv2
import gi
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mpp
from mediapipe.tasks.python import vision

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

import config
from core.face_tracker import configured_camera_device
from core.gaze_features import extract_features
from core.ipc import send_ipc_command
from core.screens import current_layout
from utils.camera import pin_frame_rate, restore_frame_rate

POINTS = [(0.5, 0.5), (0.08, 0.08), (0.5, 0.08), (0.92, 0.08), (0.92, 0.5), (0.92, 0.92),
          (0.5, 0.92), (0.08, 0.92), (0.08, 0.5), (0.28, 0.3), (0.72, 0.3), (0.28, 0.7), (0.72, 0.7)]
HOLD = 2.2
SETTLE = 0.8
RAW_IDX = [33, 133, 159, 145, 468, 469, 470, 471, 472, 362, 263, 386, 374, 473, 474, 475, 476, 477, 1, 234, 454]


def _detector():
    return vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
        base_options=mpp.BaseOptions(model_asset_path=str(config.FACE_MODEL_FILE)),
        running_mode=vision.RunningMode.VIDEO, output_face_blendshapes=True,
        output_facial_transformation_matrixes=True, num_faces=1))


class Recorder:
    def __init__(self, app, layout):
        self.app, self.layout = app, layout
        self.plan = [(m, (m.x + m.width * px, m.y + m.height * py)) for m in layout.monitors
                     for px, py in POINTS]
        self.plan.append((layout.monitors[0], self.plan[0][1]))  # repeat first point: drift check
        self.i = -1
        self.phase = "intro"
        self.t_point = 0.0
        self.face_ok = False
        self.rows = []
        self.bs_names = None
        self.q = queue.Queue(maxsize=8)
        self.run = True
        self.frames = 0
        threading.Thread(target=self._cam, daemon=True).start()
        gm = Gdk.Display.get_default().get_monitors()
        by = {gm.get_item(k).get_connector(): gm.get_item(k) for k in range(gm.get_n_items())}
        self.areas = []
        for m in layout.monitors:
            w = Gtk.ApplicationWindow(application=app)
            w.set_decorated(False)
            da = Gtk.DrawingArea()
            da.set_draw_func(self._draw, m)
            w.set_child(da)
            kc = Gtk.EventControllerKey()
            kc.connect("key-pressed", self._key)
            w.add_controller(kc)
            w.fullscreen_on_monitor(by[m.connector]) if m.connector in by else w.fullscreen()
            w.present()
            self.areas.append(da)
        GLib.timeout_add(16, self._tick)

    def _cam(self):
        dev = configured_camera_device()
        pin_frame_rate(dev)
        cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(3, 1280)
        cap.set(4, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
        hi, lo = _detector(), _detector()
        t0 = time.monotonic()
        try:
            while self.run:
                ok, f = cap.read()
                ts = time.monotonic()
                if not ok:
                    continue
                ms = int((ts - t0) * 1000)
                out = {"t": ts, "brightness": float(f.mean())}
                for name, d, img in (("hi", hi, f), ("lo", lo, cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA))):
                    h, w = img.shape[:2]
                    r = d.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,
                                                    data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)), ms)
                    if not r.face_landmarks:
                        out[name] = None
                        continue
                    lm = r.face_landmarks[0]
                    mat = np.array(r.facial_transformation_matrixes[0]) if r.facial_transformation_matrixes else None
                    feats, _ = extract_features(lm, mat, (w, h))
                    bs = r.face_blendshapes[0] if r.face_blendshapes else []
                    if self.bs_names is None and bs:
                        self.bs_names = [c.category_name for c in bs]
                    out[name] = {
                        "feats": feats,
                        "bs": np.array([c.score for c in bs]) if bs else None,
                        "mat": mat,
                        "raw": np.array([[lm[k].x * w, lm[k].y * h] for k in RAW_IDX]),
                        "face_w": (max(p.x for p in lm) - min(p.x for p in lm)) * w,
                    }
                self.frames += 1
                try:
                    self.q.put_nowait(out)
                except queue.Full:
                    pass
        finally:
            cap.release()
            restore_frame_rate(dev)

    def _tick(self):
        now = time.monotonic()
        while True:
            try:
                o = self.q.get_nowait()
            except queue.Empty:
                break
            self.face_ok = o.get("hi") is not None
            if self.phase == "run" and o["hi"] is not None and o["lo"] is not None \
                    and o["t"] - self.t_point >= SETTLE and o["t"] - self.t_point <= HOLD:
                m, p = self.plan[self.i]
                self.rows.append((self.i, m.connector, p, o))
        if self.phase == "run" and now - self.t_point >= HOLD:
            self.i += 1
            self.t_point = now
            if self.i >= len(self.plan):
                self._finish()
                return False
        for a in self.areas:
            a.queue_draw()
        return True

    def _key(self, c, keyval, *a):
        if keyval == Gdk.KEY_Escape:
            self.run = False
            self.app.quit()
        elif keyval in (Gdk.KEY_space, Gdk.KEY_Return) and self.phase == "intro" and self.face_ok:
            self.phase = "run"
            self.i = 0
            self.t_point = time.monotonic()
        return True

    def _draw(self, area, cr, w, h, m):
        cr.set_source_rgb(0.05, 0.05, 0.08)
        cr.paint()
        cr.select_font_face("Sans", 0, 1)
        if self.phase == "intro":
            lines = ["GazeGuard gaze diagnostics (about 1 minute)",
                     "Sit as you normally do. Look straight at each dot until it moves.",
                     "Face detected - press SPACE to start" if self.face_ok else "Looking for your face...",
                     "ESC to cancel"]
            for k, t in enumerate(lines):
                cr.set_font_size(30 if k == 0 else 20)
                e = cr.text_extents(t)
                cr.set_source_rgb(1, 1, 1) if k != 2 else cr.set_source_rgb(0.4, 0.9, 0.5)
                cr.move_to(w / 2 - e.width / 2, h / 2 - 60 + k * 44)
                cr.show_text(t)
            return
        mon, p = self.plan[min(self.i, len(self.plan) - 1)]
        if mon.connector == m.connector:
            x, y = p[0] - m.x, p[1] - m.y
            prog = min((time.monotonic() - self.t_point) / HOLD, 1.0)
            cr.set_source_rgba(0.35, 0.8, 1.0, 0.9)
            cr.set_line_width(4)
            cr.arc(x, y, 22, -1.5708, -1.5708 + 6.2832 * prog)
            cr.stroke()
            cr.set_source_rgb(1, 1, 1)
            cr.arc(x, y, 9, 0, 6.2832)
            cr.fill()
            cr.set_source_rgb(0, 0, 0)
            cr.arc(x, y, 2.5, 0, 6.2832)
            cr.fill()
        cr.set_font_size(13)
        cr.set_source_rgba(0.6, 0.6, 0.7, 0.8)
        cr.move_to(20, h - 20)
        cr.show_text(f"point {self.i + 1}/{len(self.plan)}  ·  {len(self.rows)} samples  ·  "
                     f"{'face OK' if self.face_ok else 'FACE LOST'}")

    def _finish(self):
        self.run = False
        out_dir = config.CONFIG_DIR / "diagnostics"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"gaze_record_{datetime.datetime.now():%Y%m%d_%H%M%S}.npz"

        def stack(key, sub):
            vals = [r[3][key][sub] for r in self.rows]
            if any(v is None for v in vals):
                return np.array([])
            return np.array(vals, float)

        np.savez_compressed(
            path,
            point_index=np.array([r[0] for r in self.rows]),
            connector=np.array([r[1] for r in self.rows]),
            target=np.array([r[2] for r in self.rows], float),
            t=np.array([r[3]["t"] for r in self.rows]),
            brightness=np.array([r[3]["brightness"] for r in self.rows]),
            feats_hi=stack("hi", "feats"), feats_lo=stack("lo", "feats"),
            bs_hi=stack("hi", "bs"), bs_lo=stack("lo", "bs"),
            raw_hi=stack("hi", "raw"), mat_hi=stack("hi", "mat"),
            face_w_hi=np.array([r[3]["hi"]["face_w"] for r in self.rows]),
            bs_names=np.array(self.bs_names or []),
            layout=np.array([[m.connector, m.x, m.y, m.width, m.height, m.width_mm, m.height_mm]
                             for m in self.layout.monitors], dtype=object),
        )
        print(f"Saved {len(self.rows)} samples ({self.frames} frames) to {path}")
        self.app.quit()


def main():
    app = Gtk.Application(application_id="com.gazeguard.diagnostics")
    st = {}
    app.connect("activate", lambda a: st.setdefault("r", Recorder(a, current_layout())))
    send_ipc_command("SUSPEND")
    try:
        app.run([sys.argv[0]])
    finally:
        send_ipc_command("UNSUSPEND")


if __name__ == "__main__":
    main()
