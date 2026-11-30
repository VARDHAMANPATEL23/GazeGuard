"""Shared camera utilities for GazeGuard."""

import glob
import os
import shutil
import subprocess

import cv2

# Many laptop webcams halve their frame rate in dim light (exposure_dynamic_framerate=1),
# which doubles gaze latency. While GazeGuard holds the camera we pin the frame rate and
# restore the user's original value on release.
_saved_controls = {}


def _restore_all():
    for dev in list(_saved_controls):
        restore_frame_rate(dev)


import atexit  # noqa: E402

atexit.register(_restore_all)  # also covers exits that skip release_camera()


def _install_sigterm_restore():
    """A plain `kill` skips atexit; restore the camera control before dying."""
    import signal
    import threading

    if threading.current_thread() is not threading.main_thread():
        return
    if signal.getsignal(signal.SIGTERM) in (signal.SIG_DFL, None):
        def _handler(signum, frame):
            _restore_all()
            os._exit(128 + signum)

        signal.signal(signal.SIGTERM, _handler)


_install_sigterm_restore()


def _v4l2(device, *args):
    if not shutil.which("v4l2-ctl") or not str(device).startswith("/dev/video"):
        return None
    try:
        r = subprocess.run(["v4l2-ctl", "-d", str(device), *args], capture_output=True,
                           text=True, timeout=2)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def pin_frame_rate(device):
    out = _v4l2(device, "-C", "exposure_dynamic_framerate")
    if not out or ":" not in out:
        return False
    current = out.split(":")[-1].strip()
    if current == "0":
        return True
    if _v4l2(device, "-c", "exposure_dynamic_framerate=0") is not None:
        _saved_controls[device] = current
        return True
    return False


def restore_frame_rate(device):
    val = _saved_controls.pop(device, None)
    if val is not None:
        _v4l2(device, "-c", f"exposure_dynamic_framerate={val}")


def get_real_cameras():
    """Enumerate physical V4L2 video capture devices using sysfs."""
    cameras = []
    seen_names = set()
    for path in sorted(glob.glob("/sys/class/video4linux/video*")):
        dev_node = "/dev/" + os.path.basename(path)
        try:
            with open(os.path.join(path, "name"), "r") as f:
                name = f.read().strip()
            if "Metadata" in name or "Processing" in name:
                continue
            if name not in seen_names:
                seen_names.add(name)
                cameras.append({"node": dev_node, "display": f"{name} ({dev_node})"})
        except Exception:
            if "/dev/video" not in seen_names:
                cameras.append({"node": dev_node, "display": dev_node})
                seen_names.add("/dev/video")
    if not cameras:
        cameras.append(
            {"node": "/dev/video0", "display": "Default Camera (/dev/video0)"}
        )
    return cameras


def open_camera(device="/dev/video0", full_frame_rate=True):
    """
    Open a V4L2 camera, preferring MJPG 1280x720@30 (16:9 = wider horizontal view, so
    the face stays tracked when you turn towards a side monitor; processed at 640x360).
    Falls back to 640x480 if the camera cannot do that at 30 fps.
    Two driver buffers: one buffer makes many UVC webcams drop to ~20 fps, more
    buffers let stale frames queue up (latency).
    """
    if full_frame_rate:
        pin_frame_rate(device)  # must happen before streaming starts to take effect
    cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap = cv2.VideoCapture(device)
    if cap.isOpened():
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        if cap.get(cv2.CAP_PROP_FRAME_WIDTH) != 1280 or cap.get(cv2.CAP_PROP_FPS) < 25:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 30)
    return cap


def release_camera(cap, device=None):
    """
    Release the camera while suppressing the V4L2 ioctl(VIDIOC_QBUF) warning.
    That warning is a kernel driver artefact and carries no actionable info.
    """
    if device is not None:
        restore_frame_rate(device)
    if cap is None:
        return
    devnull = os.open(os.devnull, os.O_WRONLY)
    saved = os.dup(2)
    os.dup2(devnull, 2)
    try:
        cap.release()
    finally:
        os.dup2(saved, 2)
        os.close(saved)
        os.close(devnull)
