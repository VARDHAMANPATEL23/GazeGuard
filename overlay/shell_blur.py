"""
Client for the GazeGuard GNOME Shell extension (gnome-extension/gazeguard@vardhamanpatel23.github.io).

The extension renders a compositor-side blur over everything (windows, top bar,
notifications) with a sharp foveal circle; this client streams the gaze state to
it over D-Bus. If the extension is not loaded, available() is False and the
overlay falls back to the XWayland dark mask.
"""

import shutil
import subprocess
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

UUID = "gazeguard@vardhamanpatel23.github.io"
BUS_NAME = "org.gnome.Shell"
OBJ_PATH = "/io/github/vardhamanpatel23/GazeGuard"
IFACE = "io.github.vardhamanpatel23.GazeGuard"
SRC_DIR = Path(__file__).resolve().parent.parent / "gnome-extension" / UUID
INSTALL_DIR = Path.home() / ".local" / "share" / "gnome-shell" / "extensions" / UUID

BLUR_LEVELS = {  # mask strength setting → (blur radius px, brightness)
    "low": (14.0, 0.95),
    "medium": (28.0, 0.85),
    "high": (48.0, 0.72),
}


class ShellBlurClient:
    def __init__(self):
        self._bus = None
        self._ok = None

    def _conn(self):
        if self._bus is None:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return self._bus

    def available(self, refresh=False):
        if self._ok is not None and not refresh:
            return self._ok
        try:
            r = self._conn().call_sync(BUS_NAME, OBJ_PATH, IFACE, "Ping", None,
                                       GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 400, None)
            self._ok = bool(r.unpack()[0])
        except GLib.Error:
            self._ok = False
        return self._ok

    def _call(self, method, params=None):
        try:
            self._conn().call(BUS_NAME, OBJ_PATH, IFACE, method, params, None,
                              Gio.DBusCallFlags.NO_AUTO_START, 500, None, None, None)
        except GLib.Error:
            self._ok = False

    def update(self, visible, holes=(), r_in=120.0, r_out=200.0, blur=28.0, brightness=0.85,
               shield=""):
        state = {
            "visible": GLib.Variant("b", bool(visible)),
            "holes": GLib.Variant("a(dddddd)", [tuple(float(v) for v in h) for h in holes]),
            "r_in": GLib.Variant("d", float(r_in)),
            "r_out": GLib.Variant("d", float(r_out)),
            "blur": GLib.Variant("d", float(blur)),
            "brightness": GLib.Variant("d", float(brightness)),
            "shield": GLib.Variant("s", shield or ""),
        }
        self._call("Update", GLib.Variant("(a{sv})", (state,)))

    def hide(self):
        self._call("Hide")


def holes_for(gaze, physical, logical, r_out):
    """
    Translate a physical-space gaze point into per-monitor fovea centres in
    GNOME's logical (stage) coordinates. A circle near a physical border also
    appears on the physically adjacent monitor, never on a merely
    logically-adjacent one.  Returns [(cx, cy, mx, my, mw, mh), ...].
    """
    if gaze is None:
        return []
    gx, gy = gaze
    out = []
    for m in logical.monitors:
        pm = physical.by_connector(m.connector)
        if pm is None:
            continue
        lx, ly = gx - pm.x, gy - pm.y
        if -r_out <= lx <= m.width + r_out and -r_out <= ly <= m.height + r_out:
            out.append((m.x + lx, m.y + ly, m.x, m.y, m.width, m.height))
    return out


# ---------------------------------------------------------------------- install
def _shell_settings():
    src = Gio.SettingsSchemaSource.get_default()
    if src is None or src.lookup("org.gnome.shell", True) is None:
        return None
    return Gio.Settings.new("org.gnome.shell")


def _set_enabled(enabled):
    s = _shell_settings()
    if s is None:
        return False
    cur = list(s.get_strv("enabled-extensions"))
    if enabled and UUID not in cur:
        cur.append(UUID)
    if not enabled and UUID in cur:
        cur.remove(UUID)
    s.set_strv("enabled-extensions", cur)
    Gio.Settings.sync()
    return True


def install(enable=True):
    """Copy the extension into ~/.local/share/gnome-shell/extensions and enable it.
    On Wayland GNOME only discovers newly installed extensions at the next login,
    so it is added to org.gnome.shell enabled-extensions directly."""
    if INSTALL_DIR.exists():
        shutil.rmtree(INSTALL_DIR)
    shutil.copytree(SRC_DIR, INSTALL_DIR)
    if enable:
        ok = False
        if shutil.which("gnome-extensions"):
            ok = subprocess.run(["gnome-extensions", "enable", UUID],
                                capture_output=True).returncode == 0
        if not ok:
            _set_enabled(True)
    return INSTALL_DIR


def uninstall():
    if shutil.which("gnome-extensions"):
        subprocess.run(["gnome-extensions", "disable", UUID], capture_output=True)
    _set_enabled(False)
    if INSTALL_DIR.exists():
        shutil.rmtree(INSTALL_DIR)
        return True
    return False


def status():
    installed = INSTALL_DIR.exists()
    s = _shell_settings()
    enabled = bool(s is not None and UUID in s.get_strv("enabled-extensions"))
    return {"installed": installed, "enabled": enabled, "running": ShellBlurClient().available()}
