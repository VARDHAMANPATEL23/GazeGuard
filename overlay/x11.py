"""
Minimal Xlib/XShape helpers via ctypes (no extra Python dependency).

Why X11 (XWayland) for the overlay on a Wayland session?
GNOME/Mutter does not implement wlr-layer-shell, so a native Wayland client
cannot keep a window above other windows, cannot position it on a specific
monitor and loses stacking as soon as the user clicks another app. An
override-redirect XWayland window is placed exactly where we ask, is stacked
above normal windows by Mutter, never takes keyboard focus, and an empty
XShape input region makes every click pass straight through to the apps below.
"""

import ctypes
import ctypes.util
import os

_x11 = None
_xext = None
_dpy = None

CW_OVERRIDE_REDIRECT = 1 << 9
SHAPE_INPUT = 2
SHAPE_SET = 0


class _XSetWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("background_pixmap", ctypes.c_ulong), ("background_pixel", ctypes.c_ulong),
        ("border_pixmap", ctypes.c_ulong), ("border_pixel", ctypes.c_ulong),
        ("bit_gravity", ctypes.c_int), ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int),
        ("event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int), ("colormap", ctypes.c_ulong),
        ("cursor", ctypes.c_ulong),
    ]


def _load():
    global _x11, _xext, _dpy
    if _dpy is not None:
        return True
    if not os.environ.get("DISPLAY"):
        return False
    try:
        _x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        _xext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
    except OSError:
        return False
    _x11.XOpenDisplay.restype = ctypes.c_void_p
    _x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    _x11.XChangeWindowAttributes.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.POINTER(_XSetWindowAttributes)]
    _x11.XMoveResizeWindow.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
    _x11.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    _x11.XFlush.argtypes = [ctypes.c_void_p]
    _x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _xext.XShapeCombineRectangles.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    _xext.XShapeGetRectangles.restype = ctypes.c_void_p
    _xext.XShapeGetRectangles.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int)]
    _x11.XFree.argtypes = [ctypes.c_void_p]
    dpy = _x11.XOpenDisplay(None)
    if not dpy:
        return False
    _dpy = dpy
    return True


def available():
    return _load()


def make_overlay(xid):
    """Call after realize() and before the window is mapped."""
    if not _load():
        return False
    attrs = _XSetWindowAttributes()
    attrs.override_redirect = 1
    _x11.XChangeWindowAttributes(_dpy, xid, CW_OVERRIDE_REDIRECT, ctypes.byref(attrs))
    set_click_through(xid)
    _x11.XSync(_dpy, 0)
    return True


def set_click_through(xid):
    if not _load():
        return False
    _xext.XShapeCombineRectangles(_dpy, xid, SHAPE_INPUT, 0, 0, None, 0, SHAPE_SET, 0)
    _x11.XFlush(_dpy)
    return True


def input_rect_count(xid):
    """Number of rectangles in the window's input shape (0 = fully click-through)."""
    if not _load():
        return -1
    count = ctypes.c_int(0)
    order = ctypes.c_int(0)
    ptr = _xext.XShapeGetRectangles(_dpy, xid, SHAPE_INPUT, ctypes.byref(count), ctypes.byref(order))
    if ptr:
        _x11.XFree(ptr)
    return count.value


def place(xid, x, y, w, h, raise_window=True):
    if not _load():
        return False
    _x11.XMoveResizeWindow(_dpy, xid, int(x), int(y), max(1, int(w)), max(1, int(h)))
    if raise_window:
        _x11.XRaiseWindow(_dpy, xid)
    _x11.XFlush(_dpy)
    return True


def raise_window(xid):
    if not _load():
        return False
    _x11.XRaiseWindow(_dpy, xid)
    _x11.XFlush(_dpy)
    return True
