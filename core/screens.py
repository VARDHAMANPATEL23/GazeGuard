"""
Multi-monitor geometry helpers.

All gaze coordinates in GazeGuard live in one *global desktop space*: the
logical-pixel coordinate system in which GDK reports monitor geometry
(e.g. laptop panel at (0, 0, 1920, 1080) and an external monitor at
(1920, 0, 1920, 1080)).

Calibration stores the monitor layout it was trained on. If the user later
re-arranges monitors, `remap_point()` translates a prediction made in the
calibration layout into the current layout by going through each monitor's
own normalised coordinates (monitors are matched by connector name).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Monitor:
    connector: str
    x: int
    y: int
    width: int
    height: int
    scale: int = 1
    # Area not covered by panels (GNOME top bar). Defaults to full geometry.
    work_x: int | None = None
    work_y: int | None = None
    work_width: int | None = None
    work_height: int | None = None
    model: str = ""
    width_mm: float = 0.0  # physical size reported by EDID (0 = unknown)
    height_mm: float = 0.0

    @property
    def rect(self):
        return (self.x, self.y, self.width, self.height)

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.x + self.width and self.y <= py < self.y + self.height

    def to_local_norm(self, px: float, py: float):
        return ((px - self.x) / self.width, (py - self.y) / self.height)

    def from_local_norm(self, nx: float, ny: float):
        return (self.x + nx * self.width, self.y + ny * self.height)

    def mm_per_px(self):
        """Physical pixel pitch; falls back to a typical 96-dpi panel when EDID has no size."""
        if self.width_mm and self.width_mm > 50:
            return self.width_mm / self.width
        return 25.4 / 96.0

    def mm_size(self):
        k = self.mm_per_px()
        return (self.width * k, self.height * k)

    def moved(self, x, y):
        from dataclasses import replace

        return replace(self, x=x, y=y)

    def top_panel_height(self) -> int:
        """Height of a panel docked at the top of this monitor (GNOME top bar)."""
        if self.work_y is None:
            return 0
        return max(0, min(self.height // 4, self.work_y - self.y))

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        return Monitor(**{k: d[k] for k in Monitor.__dataclass_fields__ if k in d})


@dataclass
class Layout:
    monitors: list[Monitor] = field(default_factory=list)

    def bounds(self):
        """(x0, y0, x1, y1) bounding box of the whole desktop."""
        if not self.monitors:
            return (0, 0, 1920, 1080)
        return (
            min(m.x for m in self.monitors),
            min(m.y for m in self.monitors),
            max(m.x + m.width for m in self.monitors),
            max(m.y + m.height for m in self.monitors),
        )

    def monitor_at(self, px, py):
        for m in self.monitors:
            if m.contains(px, py):
                return m
        return None

    def by_connector(self, connector):
        for m in self.monitors:
            if m.connector == connector:
                return m
        return None

    def nearest_monitor(self, px, py):
        """Monitor containing the point, or the one closest to it."""
        hit = self.monitor_at(px, py)
        if hit or not self.monitors:
            return hit

        def dist2(m):
            cx = min(max(px, m.x), m.x + m.width)
            cy = min(max(py, m.y), m.y + m.height)
            return (cx - px) ** 2 + (cy - py) ** 2

        return min(self.monitors, key=dist2)

    def clamp(self, px, py, overshoot=0.0):
        """
        Clamp a point onto the desktop. `overshoot` (pixels) lets a prediction
        sit slightly outside the screen edge (users do look at bezels/keyboard).
        """
        m = self.nearest_monitor(px, py)
        if m is None:
            return (px, py)
        cx = min(max(px, m.x - overshoot), m.x + m.width + overshoot)
        cy = min(max(py, m.y - overshoot), m.y + m.height + overshoot)
        return (cx, cy)

    def signature(self):
        return tuple(sorted((m.connector, m.x, m.y, m.width, m.height) for m in self.monitors))

    def to_list(self):
        return [m.to_dict() for m in self.monitors]

    @staticmethod
    def from_list(items):
        return Layout([Monitor.from_dict(d) for d in items or []])


def remap_point(px, py, src: Layout, dst: Layout):
    """
    Map a point from layout `src` (calibration time) to layout `dst` (now).
    Returns None when the monitor the point belongs to no longer exists.
    """
    if src.signature() == dst.signature():
        return (px, py)
    m_src = src.nearest_monitor(px, py)
    if m_src is None:
        return (px, py)
    m_dst = dst.by_connector(m_src.connector)
    if m_dst is None:
        return None
    nx, ny = m_src.to_local_norm(px, py)
    return m_dst.from_local_norm(nx, ny)


def current_layout(display=None) -> Layout:
    """Enumerate monitors through GDK (GTK must be initialised)."""
    import gi

    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk

    display = display or Gdk.Display.get_default()
    if display is None:
        return Layout([])
    mons = display.get_monitors()
    out = []
    for i in range(mons.get_n_items()):
        m = mons.get_item(i)
        g = m.get_geometry()
        wx = wy = ww = wh = None
        get_wa = getattr(m, "get_workarea", None)  # GdkX11Monitor only
        if get_wa is not None:
            try:
                wa = get_wa()
                wx, wy, ww, wh = wa.x, wa.y, wa.width, wa.height
            except Exception:
                pass
        out.append(
            Monitor(
                connector=m.get_connector() or f"monitor-{i}",
                x=g.x,
                y=g.y,
                width=g.width,
                height=g.height,
                scale=m.get_scale_factor(),
                work_x=wx,
                work_y=wy,
                work_width=ww,
                work_height=wh,
                model=m.get_model() or "",
                width_mm=float(m.get_width_mm() or 0),
                height_mm=float(m.get_height_mm() or 0),
            )
        )
    out.sort(key=lambda mm: (mm.x, mm.y))
    return Layout(out)


# ---------------------------------------------------------------------------
# Physical arrangement
#
# GNOME's display settings say where monitors are in *logical* desktop space,
# which is often not where they physically sit (e.g. an external monitor on
# the left of a laptop but configured on the right). Gaze tracking must work in
# physical space, so GazeGuard keeps its own arrangement: an axis ("x" = side by
# side, "y" = stacked) and an order (left→right / top→bottom).


@dataclass
class Arrangement:
    axis: str = "x"
    order: list = field(default_factory=list)
    source: str = "display"  # "display" | "auto" | "manual"
    confidence: float = 1.0

    def to_dict(self):
        return {"axis": self.axis, "order": list(self.order), "source": self.source,
                "confidence": float(self.confidence)}

    @staticmethod
    def from_dict(d):
        d = d or {}
        return Arrangement(d.get("axis", "x"), list(d.get("order", [])),
                           d.get("source", "display"), float(d.get("confidence", 1.0)))

    @staticmethod
    def from_display(layout: "Layout"):
        mons = layout.monitors
        if len(mons) < 2:
            return Arrangement("x", [m.connector for m in mons], "display")
        x0, y0, x1, y1 = layout.bounds()
        span_x = (x1 - x0) / max(m.width for m in mons)
        span_y = (y1 - y0) / max(m.height for m in mons)
        axis = "x" if span_x >= span_y else "y"
        key = (lambda m: (m.x, m.y)) if axis == "x" else (lambda m: (m.y, m.x))
        return Arrangement(axis, [m.connector for m in sorted(mons, key=key)], "display")

    @staticmethod
    def parse(spec: str, layout: "Layout"):
        """Settings value: "auto" | "display" | "x:HDMI-1,eDP-1" | "y:eDP-1,HDMI-1"."""
        if spec and ":" in spec:
            axis, names = spec.split(":", 1)
            order = [n for n in names.split(",") if n]
            if axis in ("x", "y") and order:
                return Arrangement(axis, order, "manual")
        return Arrangement.from_display(layout)

    def describe(self):
        if len(self.order) < 2:
            return "single monitor"
        sep = " | " if self.axis == "x" else " / "
        how = "left to right" if self.axis == "x" else "top to bottom"
        return f"{sep.join(self.order)}  ({how}, {self.source})"

    def differs_from_display(self, layout):
        d = Arrangement.from_display(layout)
        return (d.axis, d.order) != (self.axis, self._full_order(layout))

    def _full_order(self, layout):
        known = [c for c in self.order if layout.by_connector(c)]
        return known + [m.connector for m in layout.monitors if m.connector not in known]


def arrange(layout: Layout, arrangement: Arrangement, units="px") -> Layout:
    """
    Physical layout: monitors placed edge-to-edge in the arrangement order,
    centred on the cross axis. units="px" keeps each monitor's pixel size
    (the space the overlay and engine work in); units="mm" uses real sizes
    (the space the global gaze model is trained in).
    """
    order = arrangement._full_order(layout)
    mons = [layout.by_connector(c) for c in order]
    sizes = [m.mm_size() if units == "mm" else (m.width, m.height) for m in mons]
    cross = max((s[1] if arrangement.axis == "x" else s[0]) for s in sizes) if sizes else 0
    out, pos = [], 0.0
    for m, (w, h) in zip(mons, sizes):
        if arrangement.axis == "x":
            nm = m.moved(pos, (cross - h) / 2.0)
            pos += w
        else:
            nm = m.moved((cross - w) / 2.0, pos)
            pos += h
        if units == "mm":
            from dataclasses import replace

            nm = replace(nm, width=w, height=h, work_x=None, work_y=None)
        out.append(nm)
    return Layout(out)
