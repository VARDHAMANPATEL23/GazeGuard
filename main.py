#!/usr/bin/env python3
"""
GazeGuard — main entry point.

Starts the gaze engine, the multi-monitor overlay, the IPC server and the tray.
If no valid calibration profile exists, the calibration wizard runs first.

Usage:
    python main.py               normal run
    python main.py --simulate    drive the overlay with a simulated gaze (no camera)
    python main.py --no-tray     do not spawn the tray icon
    python main.py --calibrate   force a fresh calibration before starting
"""

import argparse
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from core.session_detector import prepare_gdk_backend

BACKEND = prepare_gdk_backend()  # must run before gi is imported

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

try:
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix

    _signal_add = GLibUnix.signal_add
except (ValueError, ImportError):
    _signal_add = GLib.unix_signal_add

import config
from core.calibration import profile_status
from core.ipc import IPCServer, is_service_running
from core.settings_manager import load_settings, save_settings


def run_calibration(mode="fixation"):
    script = str(config.BASE_DIR / "ui" / "continuous_calibration_ui.py")
    try:
        return subprocess.call([sys.executable, script, "--mode", mode]) == 0
    except OSError as e:
        print(f"Error launching calibration: {e}")
        return False


def parse_args(argv):
    p = argparse.ArgumentParser(description="GazeGuard privacy overlay")
    p.add_argument("--simulate", action="store_true", help="simulated gaze, no camera")
    p.add_argument("--no-tray", action="store_true", help="do not start the tray icon")
    p.add_argument("--calibrate", nargs="?", const="fixation", default=None,
                   choices=("fixation", "animated", "sweep", "grid"),
                   help="recalibrate before starting (optional mode, default: fixation)")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)

    if is_service_running():
        if args.calibrate:
            # The running instance releases the camera while calibration runs (SUSPEND).
            print("GazeGuard is running - starting calibration; it will pause meanwhile.")
            return 0 if run_calibration(args.calibrate) else 1
        print("GazeGuard is already running.")
        return 0

    if not args.simulate:
        ok, msg = profile_status()
        if args.calibrate or not ok:
            if not ok:
                print(f"Calibration needed: {msg}")
            print("Launching calibration wizard...")
            run_calibration(args.calibrate or "fixation")
            ok, msg = profile_status()
            if not ok:
                print("Calibration was not completed. Exiting.")
                return 1

    from gi.repository import Gdk

    Gtk.init_check()  # opens the display (PyGObject may report success even without one)
    if Gdk.Display.get_default() is None:
        hint = " or set GAZEGUARD_BACKEND=wayland" if BACKEND == "x11" else ""
        print(f"GazeGuard: cannot open the display (GDK backend '{BACKEND}'). "
              f"Run it inside a graphical session{hint}.")
        return 1

    from core.gaze_engine import GazeEngine
    from overlay.overlay_window import OverlayManager

    engine = GazeEngine()
    simulator = None
    if args.simulate:
        from core.simulator import GazeSimulator

        engine.require_profile = False
        simulator = GazeSimulator(engine)

    app = Gtk.Application(application_id="com.gazeguard.overlay")
    state = {"overlay": None, "tray": None}

    def on_overlay(fn):
        def run():
            if state["overlay"]:
                fn(state["overlay"])
            return False
        GLib.idle_add(run)
        return "OK"

    def ipc_handler(cmd):
        parts = cmd.strip().split(":")
        action = parts[0].upper()
        arg = parts[1] if len(parts) > 1 else ""
        ov = state["overlay"]

        if action == "PING":
            return "PONG"
        if action == "STATUS":
            return ov.status_string() if ov else "STARTING"
        if action == "INFO":
            snap = engine.snapshot()
            g = f"{snap.gaze[0]:.0f},{snap.gaze[1]:.0f}" if snap.gaze else "none"
            return (f"status={ov.status_string() if ov else 'STARTING'} engine={snap.status} "
                    f"gaze={g} faces={snap.face_count} fps={snap.fps:.1f} "
                    f"reading={int(snap.reading)} monitors={len(engine.layout.monitors)} "
                    f"arrangement=[{engine.arrangement_description()}] "
                    f"notice=[{snap.notice or ''}] "
                    f"battery={int(getattr(engine.pipeline, 'on_battery', False))} "
                    f"camera={'off' if getattr(engine.pipeline, 'paused', False) else 'on'} "
                    f"style={ov.style if ov else '?'} backend={BACKEND} input_rects={ov.input_rect_total() if ov else -1}")
        if action == "TOGGLE":
            return on_overlay(lambda o: o.toggle())
        if action == "ENABLE":
            return on_overlay(lambda o: o.set_enabled(True))
        if action == "DISABLE":
            return on_overlay(lambda o: o.set_enabled(False))
        if action == "PAUSE":
            secs = int(arg) if arg.isdigit() else 0
            return on_overlay(lambda o: o.pause(secs))
        if action == "RESUME":
            return on_overlay(lambda o: o.resume())
        if action == "UNBLUR":
            secs = int(arg) if arg.isdigit() else config.EMERGENCY_UNBLUR_SECONDS
            return on_overlay(lambda o: o.emergency_unblur(secs))
        if action == "SUSPEND":
            return on_overlay(lambda o: o.set_suspended(True))
        if action == "UNSUSPEND":
            return on_overlay(lambda o: o.set_suspended(False))
        if action == "TOGGLE_READING":
            return on_overlay(lambda o: o.toggle_reading())
        if action == "TOGGLE_BOSS_MODE":
            s = load_settings()
            new_val = not s["boss_mode"].get("enabled", True)
            s["boss_mode"]["enabled"] = new_val
            save_settings(s, notify_overlay=False)
            on_overlay(lambda o: o.reload_settings())
            return f"BOSS_MODE:{'ENABLED' if new_val else 'DISABLED'}"
        if action == "RELOAD_SETTINGS":
            return on_overlay(lambda o: o.reload_settings())
        if action == "RELOAD_PROFILE":
            return "OK" if engine.reload_profile() else "NO_PROFILE"
        if action == "SIM_GAZE" and simulator:
            if arg.lower() in ("", "tour"):
                simulator.pinned = None
            else:
                simulator.pinned = (float(parts[1]), float(parts[2]))
            return "OK"
        if action == "SIM_FACES" and simulator:
            simulator.faces = int(arg or 1)
            return "OK"
        if action == "QUIT":
            GLib.idle_add(app.quit)
            return "OK"
        return "UNKNOWN_CMD"

    ipc = IPCServer(command_handler=ipc_handler)
    if not ipc.start():
        print("Another GazeGuard instance is already running.")
        return 0

    def on_activate(application):
        if state["overlay"] is not None:
            return
        state["overlay"] = OverlayManager(engine, application=application)
        if simulator:
            simulator.start()
        else:
            engine.start()
        if not args.no_tray:
            try:
                state["tray"] = subprocess.Popen(
                    [sys.executable, str(config.BASE_DIR / "ui" / "tray.py")])
            except OSError as e:
                print(f"Note: could not start the tray icon: {e}")

    def on_shutdown(application):
        print("Shutting down GazeGuard...")
        if state["overlay"]:
            state["overlay"].shutdown()
        if simulator:
            simulator.stop()
        engine.stop()
        ipc.stop()
        tray = state["tray"]
        if tray and tray.poll() is None:
            tray.terminate()

    app.connect("activate", on_activate)
    app.connect("shutdown", on_shutdown)
    for sig in (signal.SIGINT, signal.SIGTERM):
        _signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: app.quit() or False)

    try:
        app.run([sys.argv[0]])
    finally:
        ipc.stop()
        engine.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
