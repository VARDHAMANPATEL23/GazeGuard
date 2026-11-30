#!/usr/bin/env python3
"""
gazeguard ctl — control a running GazeGuard from the terminal or a shortcut.

    ctl.py status | info
    ctl.py start [--simulate]        start GazeGuard in the background
    ctl.py toggle | enable | disable | resume | quit
    ctl.py pause [MINUTES]           0 / omitted = until resumed
    ctl.py unblur [SECONDS]          emergency reveal (default 10 s)
    ctl.py reading | boss            toggle reading strip / Boss Mode
    ctl.py calibrate [--mode fixation|animated] | recenter | settings
    ctl.py hotkeys install|remove|list
    ctl.py profile save [NAME] | list | restore NAME   calibration fallbacks
    ctl.py extension install | status | remove         system-wide blur (GNOME Shell)
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import config
from core.ipc import is_service_running, send_ipc_command


def _send(cmd):
    resp = send_ipc_command(cmd)
    if resp is None:
        print("GazeGuard is not running.")
        return 1
    print(resp)
    return 0 if resp != "UNKNOWN_CMD" else 2


def _spawn(rel, *args):
    subprocess.Popen([sys.executable, str(config.BASE_DIR / rel), *args],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None):
    p = argparse.ArgumentParser(prog="ctl.py", description="Control GazeGuard")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "info", "toggle", "enable", "disable", "resume", "quit",
                 "reading", "boss", "recenter", "settings"):
        sub.add_parser(name)
    sp = sub.add_parser("start")
    sp.add_argument("--simulate", action="store_true")
    pp = sub.add_parser("pause")
    pp.add_argument("minutes", nargs="?", type=int, default=0)
    up = sub.add_parser("unblur")
    up.add_argument("seconds", nargs="?", type=int, default=config.EMERGENCY_UNBLUR_SECONDS)
    cp = sub.add_parser("calibrate")
    cp.add_argument("--mode", choices=("fixation", "animated", "sweep", "grid"), default="fixation")
    pr = sub.add_parser("profile")
    pr.add_argument("action", choices=("save", "list", "restore"))
    pr.add_argument("name", nargs="?")
    ep = sub.add_parser("extension")
    ep.add_argument("action", choices=("install", "status", "remove"))
    hp = sub.add_parser("hotkeys")
    hp.add_argument("action", choices=("install", "remove", "list"))
    a = p.parse_args(argv)

    simple = {"status": "STATUS", "info": "INFO", "toggle": "TOGGLE", "enable": "ENABLE",
              "disable": "DISABLE", "resume": "RESUME", "quit": "QUIT",
              "reading": "TOGGLE_READING", "boss": "TOGGLE_BOSS_MODE"}
    if a.cmd in simple:
        return _send(simple[a.cmd])
    if a.cmd == "pause":
        return _send(f"PAUSE:{a.minutes * 60}")
    if a.cmd == "unblur":
        return _send(f"UNBLUR:{a.seconds}")
    if a.cmd == "start":
        if is_service_running():
            print("GazeGuard is already running.")
            return 0
        _spawn("main.py", *(["--simulate"] if a.simulate else []))
        print("GazeGuard starting.")
        return 0
    if a.cmd == "calibrate":
        _spawn("ui/continuous_calibration_ui.py", "--mode", a.mode)
        return 0
    if a.cmd == "recenter":
        _spawn("ui/continuous_calibration_ui.py", "--recenter")
        return 0
    if a.cmd == "settings":
        _spawn("ui/settings_window.py")
        return 0
    if a.cmd == "profile":
        from core import profile_store

        if a.action == "save":
            print(f"Saved current profile + settings as '{profile_store.save(a.name)}'.")
        elif a.action == "list":
            for b in profile_store.list_backups():
                err = b.get("mean_error")
                print(f"  {b['name']:28s} saved {b.get('saved', '?')}  method {b.get('method') or '?':9s} "
                      f"quality {b.get('quality') or '?'}"
                      + (f" ({err:.0f}px)" if isinstance(err, (int, float)) else ""))
        else:
            if not a.name:
                print("Usage: ctl.py profile restore NAME  (see: ctl.py profile list)")
                return 1
            profile_store.restore(a.name)
            send_ipc_command("RELOAD_PROFILE")
            send_ipc_command("RELOAD_SETTINGS")
            print(f"Restored '{a.name}' (previous state saved as 'before-restore').")
        return 0
    if a.cmd == "extension":
        from overlay import shell_blur

        if a.action == "install":
            path = shell_blur.install()
            st = shell_blur.status()
            print(f"Installed to {path} (enabled: {st['enabled']}).")
            if not st["running"]:
                print("Log out and back in once - GNOME on Wayland loads new extensions at login.")
        elif a.action == "remove":
            print("Removed." if shell_blur.uninstall() else "Not installed.")
        else:
            st = shell_blur.status()
            print(f"installed={st['installed']} enabled={st['enabled']} running={st['running']}")
        return 0
    if a.cmd == "hotkeys":
        from hotkeys import hotkeys as hk

        if not hk.gnome_available():
            print("GNOME custom shortcuts are not available on this desktop.")
            return 1
        if a.action == "install":
            installed, conflicts = hk.install()
            for action, accel in installed:
                print(f"  installed {accel:28s} {hk.ACTIONS[action][1]}")
            for action, what in conflicts.items():
                print(f"  SKIPPED   {action}: already used by {what}")
            return 0
        if a.action == "remove":
            print(f"Removed {hk.uninstall()} GazeGuard shortcut(s).")
            return 0
        for name, binding, cmd in hk.installed_bindings():
            print(f"  {binding:28s} {name}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
