"""
Privacy mask geometry.

The mask is drawn as: a pre-rendered "hole sprite" (opaque mask colour with a
feathered transparent clear zone in the middle) placed at the gaze point, plus
up to four solid rectangles covering the rest of the monitor. The sprite is
rebuilt only when the shape/size/strength changes, so each frame is just a
handful of GPU-composited nodes instead of a full-screen software repaint.

Everything here is pure Python/numpy so it can be unit-tested headlessly.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MASK_RGB = (0.035, 0.035, 0.07)


@dataclass(frozen=True)
class HoleSpec:
    shape: str  # "circle" | "rectangle" | "strip"
    size: int  # circle diameter / rectangle & strip height (clear zone)
    feather: int  # soft edge width outside the clear zone
    alpha: float  # mask opacity outside the clear zone
    width: int = 0  # strip only: full monitor width

    @property
    def clear_w(self):
        if self.shape == "rectangle":
            return int(self.size * 1.7)
        if self.shape == "strip":
            return self.width
        return self.size

    @property
    def clear_h(self):
        return self.size

    @property
    def sprite_w(self):
        return 1 if self.shape == "strip" else self.clear_w + 2 * self.feather

    @property
    def sprite_h(self):
        return self.clear_h + 2 * self.feather


def make_spec(shape, size, zone_mode, alpha, monitor_width=0):
    size = int(max(40, size))
    if zone_mode == "small_sharp":
        feather = max(6, int(size * 0.06))
    else:
        feather = max(24, int(size * 0.35))
    if shape not in ("circle", "rectangle", "strip"):
        shape = "circle"
    return HoleSpec(shape, size, feather, float(alpha), monitor_width if shape == "strip" else 0)


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / max(e1 - e0, 1e-6), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def sprite_alpha(spec: HoleSpec) -> np.ndarray:
    """(sprite_h, sprite_w) float array: 0 inside the clear zone → spec.alpha outside."""
    h, w = spec.sprite_h, spec.sprite_w
    ys = np.arange(h, dtype=float) + 0.5 - h / 2.0
    xs = np.arange(w, dtype=float) + 0.5 - w / 2.0
    X, Y = np.meshgrid(xs, ys)
    if spec.shape == "circle":
        sdf = np.hypot(X, Y) - spec.size / 2.0
    elif spec.shape == "strip":
        sdf = np.abs(Y) - spec.clear_h / 2.0
    else:  # rounded rectangle
        r = min(spec.clear_h, spec.clear_w) * 0.18
        qx = np.abs(X) - (spec.clear_w / 2.0 - r)
        qy = np.abs(Y) - (spec.clear_h / 2.0 - r)
        outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
        inside = np.minimum(np.maximum(qx, qy), 0)
        sdf = outside + inside - r
    return _smoothstep(0.0, spec.feather, sdf) * spec.alpha


def sprite_bgra_premultiplied(spec: HoleSpec, rgb=MASK_RGB) -> tuple[bytes, int]:
    """Bytes for Gdk.MemoryTexture (B8G8R8A8_PREMULTIPLIED) and the row stride."""
    a = sprite_alpha(spec)
    h, w = a.shape
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0] = np.round(rgb[2] * a * 255)
    out[..., 1] = np.round(rgb[1] * a * 255)
    out[..., 2] = np.round(rgb[0] * a * 255)
    out[..., 3] = np.round(a * 255)
    return out.tobytes(), w * 4


def layout_pieces(spec: HoleSpec, local_x, local_y, win_w, win_h):
    """
    Where to draw the sprite and the surrounding solid rectangles, in window
    coordinates. Returns (sprite_rect | None, [solid rects]); rect = (x, y, w, h).
    The sprite may extend past the window edge (gaze near a monitor border);
    the compositor clips it.
    """
    # Whole-pixel placement: a sub-pixel offset makes the GPU filter the sprite's
    # edge against transparency, leaving visible hairline seams around it.
    if spec.shape == "strip":
        sx, sw = 0.0, float(win_w)
    else:
        sx, sw = float(round(local_x - spec.sprite_w / 2.0)), float(spec.sprite_w)
    sy, sh = float(round(local_y - spec.sprite_h / 2.0)), float(spec.sprite_h)

    if sx >= win_w or sy >= win_h or sx + sw <= 0 or sy + sh <= 0:
        return None, [(0.0, 0.0, float(win_w), float(win_h))]

    rects = []
    top = max(0.0, sy)
    bottom = min(float(win_h), sy + sh)
    if top > 0:
        rects.append((0.0, 0.0, float(win_w), top))
    if bottom < win_h:
        rects.append((0.0, bottom, float(win_w), win_h - bottom))
    left = max(0.0, sx)
    right = min(float(win_w), sx + sw)
    if left > 0:
        rects.append((0.0, top, left, bottom - top))
    if right < win_w:
        rects.append((right, top, win_w - right, bottom - top))
    return (sx, sy, sw, sh), rects


def mask_alpha_at(spec: HoleSpec, local_x, local_y, win_w, win_h, px, py):
    """Reference implementation: mask opacity at window pixel (px, py). Used by tests."""
    sprite, rects = layout_pieces(spec, local_x, local_y, win_w, win_h)
    for rx, ry, rw, rh in rects:
        if rx <= px < rx + rw and ry <= py < ry + rh:
            return spec.alpha
    if sprite is None:
        return spec.alpha
    sx, sy, sw, sh = sprite
    if not (sx <= px < sx + sw and sy <= py < sy + sh):
        return spec.alpha
    a = sprite_alpha(spec)
    col = 0 if spec.shape == "strip" else int(px - sx)
    row = int(py - sy)
    row = min(max(row, 0), a.shape[0] - 1)
    col = min(max(col, 0), a.shape[1] - 1)
    return float(a[row, col])
