#!/usr/bin/env python3
"""
Draw the GazeGuard icon: a shield with an eye whose centre is sharp and whose
surroundings fade, a nod to foveated rendering.

    python3 tools/make_icon.py        → docs/images/gazeguard-icon.svg / .png (256 px)
"""

import math
from pathlib import Path

import cairo

OUT = Path(__file__).resolve().parent.parent / "docs" / "images"
SIZE = 256


def shield_path(cr, s):
    """Classic shield: flat-ish top with rounded corners, pointed bottom."""
    m = s * 0.08
    top, left, right = m, m * 1.2, s - m * 1.2
    mid_y = s * 0.52
    cr.new_path()
    r = s * 0.07
    cr.move_to(left + r, top)
    cr.line_to(right - r, top)
    cr.curve_to(right, top, right, top, right, top + r)
    cr.line_to(right, mid_y)
    cr.curve_to(right, s * 0.78, s * 0.66, s * 0.88, s * 0.5, s - m * 0.6)
    cr.curve_to(s * 0.34, s * 0.88, left, s * 0.78, left, mid_y)
    cr.line_to(left, top + r)
    cr.curve_to(left, top, left, top, left + r, top)
    cr.close_path()


def draw(cr, s):
    # shield body
    shield_path(cr, s)
    g = cairo.LinearGradient(0, 0, 0, s)
    g.add_color_stop_rgb(0, 0.36, 0.55, 0.97)
    g.add_color_stop_rgb(1, 0.20, 0.29, 0.62)
    cr.set_source(g)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.18)
    cr.set_line_width(s * 0.025)
    cr.stroke()

    cx, cy = s * 0.5, s * 0.46
    ew, eh = s * 0.30, s * 0.17

    # soft "periphery" glow behind the eye
    glow = cairo.RadialGradient(cx, cy, s * 0.05, cx, cy, s * 0.36)
    glow.add_color_stop_rgba(0, 1, 1, 1, 0.30)
    glow.add_color_stop_rgba(1, 1, 1, 1, 0.0)
    cr.set_source(glow)
    cr.arc(cx, cy, s * 0.36, 0, 2 * math.pi)
    cr.fill()

    # eye outline (almond)
    cr.new_path()
    cr.move_to(cx - ew, cy)
    cr.curve_to(cx - ew * 0.5, cy - eh * 1.25, cx + ew * 0.5, cy - eh * 1.25, cx + ew, cy)
    cr.curve_to(cx + ew * 0.5, cy + eh * 1.25, cx - ew * 0.5, cy + eh * 1.25, cx - ew, cy)
    cr.close_path()
    cr.set_source_rgb(0.97, 0.98, 1.0)
    cr.fill_preserve()
    cr.save()
    cr.clip()

    # iris: blurred rings fading inward to a sharp pupil (foveation)
    ir = eh * 0.95
    iris = cairo.RadialGradient(cx, cy, ir * 0.35, cx, cy, ir * 1.35)
    iris.add_color_stop_rgba(0.0, 0.12, 0.18, 0.40, 1.0)
    iris.add_color_stop_rgba(0.55, 0.25, 0.42, 0.85, 0.95)
    iris.add_color_stop_rgba(1.0, 0.25, 0.42, 0.85, 0.0)
    cr.set_source(iris)
    cr.arc(cx, cy, ir * 1.35, 0, 2 * math.pi)
    cr.fill()
    cr.set_source_rgb(0.06, 0.08, 0.16)
    cr.arc(cx, cy, ir * 0.42, 0, 2 * math.pi)
    cr.fill()
    cr.set_source_rgba(1, 1, 1, 0.9)
    cr.arc(cx - ir * 0.16, cy - ir * 0.18, ir * 0.13, 0, 2 * math.pi)
    cr.fill()
    cr.restore()

    cr.new_path()
    cr.move_to(cx - ew, cy)
    cr.curve_to(cx - ew * 0.5, cy - eh * 1.25, cx + ew * 0.5, cy - eh * 1.25, cx + ew, cy)
    cr.curve_to(cx + ew * 0.5, cy + eh * 1.25, cx - ew * 0.5, cy + eh * 1.25, cx - ew, cy)
    cr.close_path()
    cr.set_source_rgba(0.08, 0.12, 0.30, 0.9)
    cr.set_line_width(s * 0.022)
    cr.stroke()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    svg = cairo.SVGSurface(str(OUT / "gazeguard-icon.svg"), SIZE, SIZE)
    draw(cairo.Context(svg), SIZE)
    svg.finish()
    png = cairo.ImageSurface(cairo.FORMAT_ARGB32, SIZE, SIZE)
    draw(cairo.Context(png), SIZE)
    png.write_to_png(str(OUT / "gazeguard-icon.png"))
    print(f"Icon: {OUT / 'gazeguard-icon.svg'} and .png ({SIZE}px)")


if __name__ == "__main__":
    main()
