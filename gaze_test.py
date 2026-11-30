#!/usr/bin/env python3
"""
Live gaze diagnostics (no overlay). Streams the engine state, the predicted
gaze point and which monitor it falls on. Ctrl+C to stop.

    venv/bin/python gaze_test.py [seconds]
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from core.session_detector import prepare_gdk_backend

prepare_gdk_backend()

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from core.gaze_engine import GazeEngine
from core.screens import current_layout


def main():
    Gtk.init()
    layout = current_layout()
    print("Monitors:", ", ".join(f"{m.connector} {m.width}x{m.height}+{m.x}+{m.y}" for m in layout.monitors))
    engine = GazeEngine(layout=layout)
    if engine.profile_error:
        print("Profile:", engine.profile_error)
    engine.start()
    end = time.monotonic() + (float(sys.argv[1]) if len(sys.argv) > 1 else 1e9)
    try:
        while time.monotonic() < end:
            s = engine.snapshot()
            if s.gaze:
                m = layout.monitor_at(*s.gaze)
                where = m.connector if m else "off-screen"
                g = f"({s.gaze[0]:6.0f}, {s.gaze[1]:6.0f}) on {where:8s}"
            else:
                g = "—"
            print(f"\r{s.status:11s} gaze {g:34s} faces {s.face_count}  {s.fps:4.1f} fps"
                  f"{'  READING' if s.reading else ''}     ", end="", flush=True)
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        print()
        engine.stop()


if __name__ == "__main__":
    main()
