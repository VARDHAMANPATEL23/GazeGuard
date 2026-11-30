#!/usr/bin/env python3
"""
GazeGuard — system tray (GNOME top bar) via AyatanaAppIndicator3 / GTK 3.
Talks to the overlay daemon over IPC.
"""

import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3, GLib, Gtk

sys.path.insert(0, str(Path(__file__).parent.parent))
import config
from core.ipc import send_ipc_command

APPINDICATOR_ID = "gazeguard-tray"

STATUS_TEXT = {
    "ACTIVE": ("GazeGuard: Guarding", "security-high"),
    "BOSS_BLUR": ("GazeGuard: Away — screen secured", "security-high"),
    "MULTI_FACE": ("GazeGuard: Bystander detected", "security-high"),
    "CAMERA_LOST": ("GazeGuard: Camera unavailable", "security-medium"),
    "NO_PROFILE": ("GazeGuard: Calibration needed", "security-medium"),
    "PAUSED": ("GazeGuard: Paused", "security-medium"),
    "UNBLURRED": ("GazeGuard: Revealed (temporary)", "security-medium"),
    "SUSPENDED": ("GazeGuard: Calibrating…", "security-medium"),
    "DISABLED": ("GazeGuard: Disabled", "security-low"),
    "STARTING": ("GazeGuard: Starting…", "security-medium"),
}


class GazeGuardTray:
    def __init__(self):
        self.indicator = AyatanaAppIndicator3.Indicator.new(
            APPINDICATOR_ID, "security-high",
            AyatanaAppIndicator3.IndicatorCategory.APPLICATION_STATUS)
        self.indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        self.indicator.set_title("GazeGuard")
        self.menu = Gtk.Menu()
        self._build_menu()
        self.indicator.set_menu(self.menu)
        GLib.timeout_add_seconds(2, self._periodic_check)

    def _item(self, label, cb, menu=None):
        it = Gtk.MenuItem(label=label)
        it.connect("activate", lambda w: cb())
        (menu or self.menu).append(it)
        return it

    def _build_menu(self):
        self.status_item = Gtk.MenuItem(label="GazeGuard: Checking…")
        self.status_item.set_sensitive(False)
        self.menu.append(self.status_item)
        self.menu.append(Gtk.SeparatorMenuItem())

        self.toggle_item = self._item("Disable", self._on_toggle)
        self._item(f"Reveal screen for {config.EMERGENCY_UNBLUR_SECONDS} s",
                   lambda: send_ipc_command(f"UNBLUR:{config.EMERGENCY_UNBLUR_SECONDS}"))

        pause = Gtk.MenuItem(label="Pause")
        sub = Gtk.Menu()
        self._item("10 minutes", lambda: send_ipc_command("PAUSE:600"), sub)
        self._item("30 minutes", lambda: send_ipc_command("PAUSE:1800"), sub)
        self._item("Until resumed", lambda: send_ipc_command("PAUSE:0"), sub)
        sub.append(Gtk.SeparatorMenuItem())
        self._item("Resume", lambda: send_ipc_command("RESUME"), sub)
        pause.set_submenu(sub)
        self.menu.append(pause)

        self._item("Toggle reading strip", lambda: send_ipc_command("TOGGLE_READING"))
        self._item("Toggle Boss Mode", lambda: send_ipc_command("TOGGLE_BOSS_MODE"))
        self.menu.append(Gtk.SeparatorMenuItem())

        self._item("Recentre (look at one dot, 2 s)",
                   lambda: self._launch("ui/continuous_calibration_ui.py", "--recenter"))
        cal = Gtk.MenuItem(label="Calibration")
        csub = Gtk.Menu()
        self._item("Full calibration (recommended)",
                   lambda: self._launch("ui/continuous_calibration_ui.py"), csub)
        self._item("Animated calibration (moving dot)",
                   lambda: self._launch("ui/continuous_calibration_ui.py", "--mode", "animated"), csub)
        self._item("Quick grid calibration", lambda: self._launch("ui/calibration_ui.py"), csub)
        csub.append(Gtk.SeparatorMenuItem())
        self._item("Camera setup…", lambda: self._launch("ui/setup_screen.py"), csub)
        cal.set_submenu(csub)
        self.menu.append(cal)

        self._item("Settings…", lambda: self._launch("ui/settings_window.py"))
        self.menu.append(Gtk.SeparatorMenuItem())
        self._item("Quit GazeGuard", self._on_quit)
        self.menu.show_all()
        self._update_status()

    def _periodic_check(self):
        self._update_status()
        return True

    def _set_icon(self, name):
        try:
            self.indicator.set_icon_full(name, name)
        except Exception:
            pass

    def _update_status(self):
        resp = send_ipc_command("STATUS")
        state = (resp or "").split(":")[0] if resp else None
        if state is None:
            self.status_item.set_label("GazeGuard: Not running")
            self.toggle_item.set_label("Start GazeGuard")
            self._set_icon("security-low")
            return
        text, icon = STATUS_TEXT.get(state, (f"GazeGuard: {state}", "security-high"))
        self.status_item.set_label(text)
        self.toggle_item.set_label("Enable" if state in ("DISABLED", "PAUSED") else "Disable")
        self._set_icon(icon)

    def _on_toggle(self):
        if send_ipc_command("PING") != "PONG":
            self._launch("main.py", "--no-tray")  # this tray is already running
        else:
            send_ipc_command("TOGGLE")
        self._update_status()

    def _launch(self, rel_path, *args):
        subprocess.Popen([sys.executable, str(config.BASE_DIR / rel_path), *args],
                         start_new_session=True)

    def _on_quit(self):
        send_ipc_command("QUIT")
        Gtk.main_quit()


def main():
    GazeGuardTray()
    Gtk.main()


if __name__ == "__main__":
    main()
