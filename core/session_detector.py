"""
Session detection and GDK backend selection.

On GNOME Wayland the overlay runs through XWayland (see overlay/x11.py).
Must be called before `gi` is imported anywhere in the process.
Set GAZEGUARD_BACKEND=wayland to force the native (non always-on-top) path.
"""

import os


def session_type():
    t = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if t in ("x11", "wayland"):
        return t
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def prepare_gdk_backend():
    """Returns the backend that will be used: 'x11' or 'wayland'."""
    forced = os.environ.get("GAZEGUARD_BACKEND", "").lower()
    if forced in ("x11", "wayland"):
        os.environ["GDK_BACKEND"] = forced
        return forced
    if os.environ.get("DISPLAY"):
        os.environ["GDK_BACKEND"] = "x11"
        return "x11"
    os.environ.setdefault("GDK_BACKEND", "wayland")
    return "wayland"
