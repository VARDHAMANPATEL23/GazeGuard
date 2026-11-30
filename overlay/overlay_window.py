"""
Multi-monitor privacy overlay.

One click-through, always-on-top window per monitor. Each window masks its
monitor and cuts a feathered clear zone where the user is looking (the zone
can straddle two monitors). Full-screen shields are shown for bystanders
(multi-face), absence (Boss Mode) and camera loss.

Backend: XWayland override-redirect windows when available (see overlay/x11.py
for why), otherwise native fullscreen windows with an empty input region
(works, but GNOME may stack other windows above them).

NOTE: GDK_BACKEND must be chosen before `gi` is imported — main.py calls
core.session_detector.prepare_gdk_backend() first.
"""

from __future__ import annotations

import math
import sys
import time
import warnings
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk

sys.path.append(str(Path(__file__).parent.parent))
import config
from core.gaze_engine import Status
from core.screens import current_layout
from core.settings_manager import load_settings
from overlay import x11
from overlay.focus_region import MASK_RGB, layout_pieces, make_spec, sprite_bgra_premultiplied
from overlay.shell_blur import BLUR_LEVELS, ShellBlurClient, holes_for

warnings.filterwarnings("ignore", category=DeprecationWarning, module=__name__)

BANNERS = {
    Status.MULTI_FACE: ("Another person is looking — screen secured", (0.86, 0.16, 0.2)),
    Status.BOSS: ("You stepped away — screen secured", (0.3, 0.32, 0.5)),
    Status.CAMERA_LOST: ("Camera unavailable — screen secured (retrying every 5 s)", (0.85, 0.45, 0.05)),
    Status.NO_PROFILE: ("GazeGuard needs calibration — open the tray menu > Calibration", (0.85, 0.45, 0.05)),
    Status.STARTING: ("GazeGuard is starting the camera...", (0.3, 0.32, 0.5)),
}
SHIELD_STATES = {Status.MULTI_FACE, Status.BOSS, Status.CAMERA_LOST, Status.NO_PROFILE, Status.STARTING}


def _rect(x, y, w, h):
    r = Graphene.Rect()
    r.init(float(x), float(y), float(w), float(h))
    return r


def _rgba(r, g, b, a):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = r, g, b, a
    return c


class MaskView(Gtk.Widget):
    """Draws the mask for one monitor using GPU render nodes."""

    def __init__(self, overlay):
        super().__init__()
        self.overlay = overlay
        self.set_hexpand(True)
        self.set_vexpand(True)

    def do_snapshot(self, snapshot):
        self.overlay.render(snapshot, self.get_width(), self.get_height())


class MonitorOverlay:
    def __init__(self, manager, monitor, gdk_monitor, use_x11):
        self.manager = manager
        self.monitor = monitor
        self.use_x11 = use_x11
        self.xid = None
        self._texture = None
        self._texture_key = None

        win = Gtk.Window()
        win.set_title(f"GazeGuard overlay {monitor.connector}")
        win.set_decorated(False)
        win.set_resizable(False)
        win.set_default_size(monitor.width, monitor.height)
        win.add_css_class("gazeguard-overlay")
        win.set_focusable(False)
        win.set_can_target(False)
        self.view = MaskView(self)
        self.view.set_can_target(False)
        win.set_child(self.view)
        self.window = win

        win.realize()
        surface = win.get_surface()
        if use_x11:
            self.xid = surface.get_xid()
            x11.make_overlay(self.xid)
        else:
            import cairo

            surface.set_input_region(cairo.Region())
            win.fullscreen_on_monitor(gdk_monitor)

    def show(self):
        self.window.set_visible(True)
        if self.xid:
            m = self.monitor
            x11.place(self.xid, m.x, m.y, m.width, m.height)
            # GTK may apply its own size on first map; enforce geometry again.
            GLib.timeout_add(150, self._replace)

    def _replace(self):
        m = self.monitor
        if self.xid and self.window.get_visible():
            x11.place(self.xid, m.x, m.y, m.width, m.height)
        return False

    def hide(self):
        self.window.set_visible(False)

    def destroy(self):
        self.window.destroy()

    def queue_draw(self):
        self.view.queue_draw()

    # ------------------------------------------------------------------
    def _sprite_texture(self, spec):
        if self._texture_key != spec:
            data, stride = sprite_bgra_premultiplied(spec)
            self._texture = Gdk.MemoryTexture.new(
                spec.sprite_w, spec.sprite_h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                GLib.Bytes.new(data), stride,
            )
            self._texture_key = spec
        return self._texture

    def render(self, snapshot, w, h):
        st = self.manager.render_state
        if st is None or w <= 0 or h <= 0:
            return
        m = self.monitor
        top = m.top_panel_height() if st["reveal_top_bar"] else 0
        if top:
            snapshot.push_clip(_rect(0, top, w, h - top))

        status = st["status"]
        alpha = st["alpha"]
        mask = _rgba(*MASK_RGB, alpha)
        if status in SHIELD_STATES:
            snapshot.append_color(_rgba(*MASK_RGB, max(alpha, 0.985)), _rect(0, 0, w, h))
        else:
            gaze = st["gaze"]
            if status == Status.TRACKING and gaze is not None:
                spec = make_spec(st["shape"], st["size"], st["zone_mode"], alpha, w)
                # Gaze lives in *physical* space: use where this monitor really sits,
                # so the circle only spills onto a physically adjacent screen.
                pm = st["physical"].by_connector(m.connector) or m
                lx, ly = gaze[0] - pm.x, gaze[1] - pm.y
                sprite, rects = layout_pieces(spec, lx, ly, w, h)
                for r in rects:
                    snapshot.append_color(mask, _rect(*r))
                if sprite is not None:
                    snapshot.append_texture(self._sprite_texture(spec), _rect(*sprite))
            else:
                snapshot.append_color(mask, _rect(0, 0, w, h))
            fade = st["boss_fade"]
            if fade > 0.0:
                snapshot.append_color(_rgba(*MASK_RGB, fade * 0.985), _rect(0, 0, w, h))

        if top:
            snapshot.pop()

        banner = BANNERS.get(status)
        if banner:
            self._draw_banner(snapshot, w, top, *banner)
        elif st.get("notice"):
            self._draw_hint(snapshot, w, h, st["notice"])
        elif status == Status.NO_GAZE and st["no_gaze_hint"]:
            self._draw_hint(snapshot, w, h, "GazeGuard · looking for your eyes")

    def _draw_banner(self, snapshot, w, top, text, color):
        bh = 44
        cr = snapshot.append_cairo(_rect(0, top, w, bh))
        cr.set_source_rgba(*color, 0.95)
        cr.rectangle(0, top, w, bh)
        cr.fill()
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(17)
        ext = cr.text_extents(text)
        cr.set_source_rgb(1, 1, 1)
        cr.move_to((w - ext.width) / 2 - ext.x_bearing, top + bh / 2 - ext.height / 2 - ext.y_bearing)
        cr.show_text(text)

    def _draw_hint(self, snapshot, w, h, text):
        cr = snapshot.append_cairo(_rect(0, h - 48, w, 34))
        cr.select_font_face("Sans", 0, 0)
        cr.set_font_size(13)
        ext = cr.text_extents(text)
        bw = ext.width + 28
        x0 = w - 20 - bw
        cr.set_source_rgba(0.2, 0.22, 0.32, 0.85)
        r, y0, bh = 15, h - 48, 30
        cr.new_sub_path()
        cr.arc(x0 + bw - r, y0 + r, r, -math.pi / 2, math.pi / 2)
        cr.arc(x0 + r, y0 + r, r, math.pi / 2, 3 * math.pi / 2)
        cr.close_path()
        cr.fill()
        cr.set_source_rgba(0.85, 0.87, 1.0, 0.9)
        cr.move_to(x0 + 14 - ext.x_bearing, y0 + bh / 2 - ext.height / 2 - ext.y_bearing)
        cr.show_text(text)


class OverlayManager:
    """Owns the per-monitor windows and the user-facing on/off/pause state."""

    def __init__(self, engine, application=None):
        self.engine = engine
        self.application = application
        self.use_x11 = x11.available() and type(Gdk.Display.get_default()).__name__ == "X11Display"
        self.overlays: list[MonitorOverlay] = []
        self.enabled = True
        self.paused_until = 0.0  # -1 = until resumed
        self.unblur_until = 0.0
        self.suspended = False  # e.g. while calibration runs
        self.forced_reading = None  # None = follow settings/auto
        self.render_state = None
        self._disp = None
        self._no_gaze_since = None
        self._visible = False
        self._rebuild_pending = False
        self.blur_client = ShellBlurClient()
        self.style = "mask"
        self._last_sent = None
        self._last_send_t = 0.0

        css = Gtk.CssProvider()
        css.load_from_data(b"window.gazeguard-overlay { background: transparent; box-shadow: none; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 10)

        self.reload_settings()
        self._monitors_model = Gdk.Display.get_default().get_monitors()
        self._monitors_model.connect("items-changed", self._on_monitors_changed)
        self._build()
        if self.application is not None:
            self.application.hold()
        self._tick_id = GLib.timeout_add(int(1000 / config.OVERLAY_FPS), self._tick)
        self._raise_id = GLib.timeout_add_seconds(2, self._keep_on_top)

    # ------------------------------------------------------------------ setup
    def reload_settings(self):
        s = load_settings()
        self.settings = s
        if hasattr(self.engine, "reload_settings"):
            self.engine.reload_settings()
        self._choose_style()

    def _choose_style(self):
        """'blur' = GNOME Shell extension (system-wide blur incl. top bar), else 'mask'."""
        want = self.settings.get("overlay", {}).get("style", "blur")
        style = "blur" if want == "blur" and self.blur_client.available(refresh=True) else "mask"
        if style != self.style:
            if self.style == "blur":
                self.blur_client.hide()
            elif self._visible:
                for o in self.overlays:
                    o.hide()
            # Reset so the next sync shows the new style's surfaces (previously a
            # blur -> mask switch left _visible=True and the mask never appeared).
            self._visible = False
            self.style = style
            self._last_sent = None
            print(f"GazeGuard overlay style: {style}"
                  + ("" if style == want else " (blur extension not running - using dark mask)"))

    def _build(self):
        for o in self.overlays:
            o.destroy()
        layout = current_layout()
        self.engine.set_layout(layout)
        gdk_mons = self._monitors_model
        by_conn = {}
        for i in range(gdk_mons.get_n_items()):
            gm = gdk_mons.get_item(i)
            by_conn[gm.get_connector()] = gm
        self.overlays = [MonitorOverlay(self, m, by_conn.get(m.connector), self.use_x11)
                         for m in layout.monitors]
        print("GazeGuard overlay: " + ", ".join(
            f"{m.connector} {m.width}x{m.height}+{m.x}+{m.y}" for m in layout.monitors)
            + (" [XWayland always-on-top]" if self.use_x11 else " [native fallback]"))
        self._visible = False
        self._sync_visibility()

    def _on_monitors_changed(self, *_):
        if not self._rebuild_pending:
            self._rebuild_pending = True
            GLib.timeout_add(800, self._rebuild_after_hotplug)

    def _rebuild_after_hotplug(self):
        self._rebuild_pending = False
        print("GazeGuard overlay: monitor configuration changed, rebuilding.")
        self._build()
        return False

    # ------------------------------------------------------------------ control
    def is_paused(self):
        if self.paused_until == -1:
            return True
        if self.paused_until and time.time() >= self.paused_until:
            self.paused_until = 0.0
        return self.paused_until > 0

    def is_unblurred(self):
        if self.unblur_until and time.time() >= self.unblur_until:
            self.unblur_until = 0.0
        return self.unblur_until > 0

    def should_show(self):
        return self.enabled and not self.suspended and not self.is_paused() and not self.is_unblurred()

    def pause(self, seconds=0):
        self.paused_until = -1.0 if not seconds else time.time() + float(seconds)
        self._sync_visibility()

    def resume(self):
        self.paused_until = 0.0
        self.unblur_until = 0.0
        self.enabled = True
        self._sync_visibility()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self._sync_visibility()

    def toggle(self):
        if not self.enabled or self.is_paused():
            self.resume()
        else:
            self.set_enabled(False)

    def emergency_unblur(self, seconds=config.EMERGENCY_UNBLUR_SECONDS):
        if self.is_unblurred():
            self.unblur_until = 0.0  # pressing again re-arms immediately
        else:
            self.unblur_until = time.time() + seconds
        self._sync_visibility()

    def set_suspended(self, suspended):
        self.suspended = bool(suspended)
        self._sync_visibility()

    def toggle_reading(self):
        current = self.render_state["reading"] if self.render_state else False
        self.forced_reading = not current
        return self.forced_reading

    def status_string(self):
        if not self.enabled:
            return "DISABLED"
        if self.suspended:
            return "SUSPENDED"
        if self.is_paused():
            return "PAUSED"
        if self.is_unblurred():
            return "UNBLURRED"
        snap = self.engine.snapshot()
        return {
            Status.BOSS: "BOSS_BLUR", Status.MULTI_FACE: "MULTI_FACE",
            Status.CAMERA_LOST: "CAMERA_LOST", Status.NO_PROFILE: "NO_PROFILE",
        }.get(snap.status, "ACTIVE")

    def input_rect_total(self):
        """Sum of X input-shape rectangles over all overlay windows (0 = click-through)."""
        if not self.use_x11:
            return 0
        return sum(max(0, x11.input_rect_count(o.xid)) for o in self.overlays if o.xid)

    def camera_needed(self):
        """The camera runs only while GazeGuard is actually guarding (an emergency
        unblur keeps it running so the guard resumes instantly)."""
        return self.enabled and not self.suspended and not self.is_paused()

    def _sync_visibility(self):
        need = self.camera_needed()
        if need != getattr(self, "_camera_on", None):
            self._camera_on = need
            if hasattr(self.engine, "set_camera_paused"):
                self.engine.set_camera_paused(not need)
        want = self.should_show()
        if self.style == "blur":
            if not want and self._visible:
                self.blur_client.hide()
                self._last_sent = None
            self._visible = want
            return
        if want and not self._visible:
            for o in self.overlays:
                o.show()
        elif not want and self._visible:
            for o in self.overlays:
                o.hide()
        self._visible = want

    def _keep_on_top(self):
        if self._visible and self.use_x11:
            for o in self.overlays:
                if o.xid:
                    x11.raise_window(o.xid)
        return True

    # ------------------------------------------------------------------ frame
    def _effective_size(self, profile):
        f = self.settings.get("focus", {})
        size = float(f.get("size", config.DEFAULT_FOCUS_SIZE))
        if f.get("auto_size", True) and profile is not None:
            rec = profile.recommended_focus_size()
            if rec:
                size = float(rec)
        return size

    def _tick(self):
        self._sync_visibility()
        if not self._visible:
            return True
        # On battery, update the overlay at 30 instead of 60 Hz (the camera runs at 15).
        self._tick_n = getattr(self, "_tick_n", 0) + 1
        if self._tick_n % 2 and getattr(self.engine.pipeline, "on_battery", False):
            return True
        snap = self.engine.snapshot()
        now = time.monotonic()

        if snap.gaze is not None:
            gx, gy = snap.gaze
            if self._disp is None:
                self._disp = [gx, gy]
            else:
                dx, dy = gx - self._disp[0], gy - self._disp[1]
                k = min(0.55, 0.22 + math.hypot(dx, dy) * 0.0006)
                self._disp[0] += dx * k
                self._disp[1] += dy * k
            self._no_gaze_since = None
        else:
            if self._no_gaze_since is None:
                self._no_gaze_since = now
            self._disp = None

        s = self.settings
        reading = snap.reading if self.forced_reading is None else self.forced_reading
        shape = s["focus"].get("shape", "circle")
        size = self._effective_size(self.engine.profile)
        if reading:
            shape = "strip"
            size = float(s["reading_mode"].get("strip_height", config.READING_MODE_STRIP_HEIGHT_DEFAULT))
        new_state = {
            "status": snap.status,
            "gaze": tuple(self._disp) if self._disp else None,
            "alpha": config.MASK_ALPHA.get(s["blur"].get("intensity", "medium"), 0.93),
            "shape": shape,
            "size": int(round(size)),
            "zone_mode": s["focus"].get("zone_mode", config.DEFAULT_ZONE_MODE),
            "boss_fade": snap.boss_fade if snap.status == Status.TRACKING else 0.0,
            "reveal_top_bar": s.get("overlay", {}).get("reveal_top_bar", True),
            "reading": reading,
            "physical": self.engine.physical,
            "notice": snap.notice,
            "no_gaze_hint": self._no_gaze_since is not None and now - self._no_gaze_since > 1.5,
        }
        if self.style == "blur":
            self._send_blur(new_state, now)
            return True
        if new_state != self.render_state:
            self.render_state = new_state
            for o in self.overlays:
                o.queue_draw()
        return True

    def clear_zone_radii(self):
        """(sharp radius, fade-out radius) in px. Auto mode uses the measured calibration error."""
        f = self.settings.get("focus", {})
        r_in = float(f.get("inner_radius", config.DEFAULT_FOCUS_SIZE / 2))
        if f.get("auto_size", True) and self.engine.profile is not None:
            rec = self.engine.profile.recommended_focus_size()
            if rec:
                r_in = rec / 2.0
        fade = float(f.get("fade", 90))
        return r_in, r_in + max(fade, 1.0)

    def _send_blur(self, st, now):
        # The blur extension has no hint area: surface notices (monitor change,
        # posture drift) as one desktop notification each.
        notice = st.get("notice")
        if notice and notice != getattr(self, "_notified", None):
            from core.gaze_pipeline import send_notification

            send_notification("GazeGuard", notice)
        self._notified = notice
        r_in, r_out = self.clear_zone_radii()
        level = self.settings["blur"].get("intensity", "medium")
        blur, brightness = BLUR_LEVELS.get(level, BLUR_LEVELS["medium"])
        status = st["status"]
        shield = ""
        holes = []
        if status in SHIELD_STATES:
            shield = BANNERS.get(status, ("Screen secured", None))[0]
        elif status == Status.TRACKING and st["gaze"] is not None:
            holes = holes_for(st["gaze"], self.engine.physical, self.engine.layout, r_out)
        msg = (tuple(round(v, 1) for h in holes for v in h), round(r_in), round(r_out), blur,
               brightness, shield)
        # send on change, plus a 1 s keep-alive (the extension fails open after 3 s of silence)
        if msg != self._last_sent or now - self._last_send_t > 1.0:
            self.blur_client.update(True, holes, r_in, r_out, blur, brightness, shield)
            self._last_sent, self._last_send_t = msg, now
            if not self.blur_client.available():  # extension vanished → fall back to the mask
                self._choose_style()

    def shutdown(self):
        if self.style == "blur":
            self.blur_client.hide()
        GLib.source_remove(self._tick_id)
        GLib.source_remove(self._raise_id)
        for o in self.overlays:
            o.destroy()
        self.overlays = []
        if self.application is not None:
            self.application.release()
