"""
Settings UI for GazeGuard.
GTK4 control surface: Camera, Clear Zone, Privacy, Modes, Profile and Hotkeys tabs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

sys.path.insert(0, str(Path(__file__).parent.parent))
import config
from core.ipc import send_ipc_command
from core.settings_manager import DEFAULT_SETTINGS, load_settings, save_settings
from utils.camera import get_real_cameras

CSS = b"""
window {
    background-color: #1a1b26;
    color: #c0caf5;
    font-family: system-ui, -apple-system, sans-serif;
}
notebook {
    background-color: #1a1b26;
}
notebook > header {
    background-color: #16161e;
    border-bottom: 2px solid #24283b;
    padding: 4px;
}
notebook > header > tabs > tab {
    padding: 10px 18px;
    font-weight: bold;
    font-size: 14px;
    color: #7982a9;
    border-radius: 6px 6px 0 0;
}
notebook > header > tabs > tab:checked {
    color: #7aa2f7;
    background-color: #1f2335;
    border-bottom: 2px solid #7aa2f7;
}
.tab-content {
    padding: 24px;
    background-color: #1a1b26;
}
.section-title {
    font-size: 18px;
    font-weight: bold;
    color: #7aa2f7;
    margin-bottom: 6px;
}
.section-desc {
    font-size: 13px;
    color: #a9b1d6;
    margin-bottom: 16px;
}
.card {
    background-color: #24283b;
    border-radius: 8px;
    padding: 16px;
    margin-bottom: 14px;
    border: 1px solid #2f334d;
}
.control-label {
    font-size: 14px;
    font-weight: 600;
    color: #c0caf5;
}
.hint-label {
    font-size: 12px;
    color: #565f89;
}
.btn-primary {
    background: linear-gradient(to right, #7aa2f7, #bb9af7);
    color: #1a1b26;
    font-weight: bold;
    font-size: 14px;
    border-radius: 6px;
    padding: 8px 18px;
    border: none;
}
.btn-primary:hover {
    background: linear-gradient(to right, #8ab2f7, #cbabf7);
}
.btn-secondary {
    background-color: #2f334d;
    color: #c0caf5;
    font-weight: bold;
    font-size: 14px;
    border-radius: 6px;
    padding: 8px 18px;
    border: 1px solid #414868;
}
.btn-secondary:hover {
    background-color: #414868;
}
.btn-danger {
    background-color: #f7768e;
    color: #1a1b26;
    font-weight: bold;
    font-size: 14px;
    border-radius: 6px;
    padding: 8px 18px;
    border: none;
}
.btn-danger:hover {
    background-color: #ff8b9e;
}
.badge-hotkey {
    background-color: #16161e;
    color: #7dcfff;
    border: 1px solid #3b4261;
    border-radius: 4px;
    padding: 4px 8px;
    font-family: monospace;
    font-weight: bold;
}
.status-msg {
    color: #9ece6a;
    font-weight: bold;
    font-size: 13px;
}
"""



def _label(text, css=None, xalign_start=True, wrap=False):
    lbl = Gtk.Label(label=text)
    if css:
        lbl.add_css_class(css)
    if xalign_start:
        lbl.set_halign(Gtk.Align.START)
        lbl.set_xalign(0)
    if wrap:
        lbl.set_wrap(True)
    return lbl


def _page(title, desc):
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    page.add_css_class("tab-content")
    page.append(_label(title, "section-title"))
    page.append(_label(desc, "section-desc", wrap=True))
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroller.set_child(page)
    return scroller, page


def _card(vertical=True):
    c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                spacing=12)
    c.add_css_class("card")
    return c


def _row(label, widget, hint=None):
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
    info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    info.append(_label(label, "control-label"))
    if hint:
        info.append(_label(hint, "hint-label", wrap=True))
    info.set_hexpand(True)
    row.append(info)
    widget.set_valign(Gtk.Align.CENTER)
    row.append(widget)
    return row


def _dropdown(options, current_key):
    keys = [k for k, _ in options]
    dd = Gtk.DropDown.new_from_strings([t for _, t in options])
    dd.set_selected(keys.index(current_key) if current_key in keys else 0)
    dd._keys = keys
    return dd


def _dd_value(dd):
    i = dd.get_selected()
    return dd._keys[i] if 0 <= i < len(dd._keys) else dd._keys[0]


def _switch(active):
    sw = Gtk.Switch()
    sw.set_active(bool(active))
    return sw


class SettingsWindow(Gtk.ApplicationWindow):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.set_title("GazeGuard — Settings")
        self.set_default_size(820, 700)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.settings = load_settings()
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(main_box)
        self.notebook = Gtk.Notebook()
        self.notebook.set_vexpand(True)
        main_box.append(self.notebook)

        self._build_camera_tab()
        self._build_focus_tab()
        self._build_privacy_tab()
        self._build_modes_tab()
        self._build_profile_tab()
        self._build_hotkeys_tab()
        self._build_bottom_bar(main_box)

    # ── Camera ────────────────────────────────────────────────────────────
    def _build_camera_tab(self):
        scroller, page = _page("Camera & Calibration",
                               "Choose the webcam and (re)calibrate. Calibration covers every "
                               "connected monitor.")
        card = _card()
        self.cameras = get_real_cameras()
        opts = [("", "Automatic (from Camera Setup, else /dev/video0)")]
        opts += [(c["node"], c["display"]) for c in self.cameras]
        self.cam_dropdown = _dropdown(opts, self.settings["camera"].get("device", ""))
        card.append(_row("Webcam", self.cam_dropdown))
        self.fps_switch = _switch(self.settings["camera"].get("full_frame_rate", True))
        card.append(_row("Keep the camera at full frame rate", self.fps_switch,
                         "Stops the webcam halving its frame rate in dim light (30 instead of "
                         "15 fps = half the delay). Restored when GazeGuard releases the camera."))
        page.append(card)

        card = _card()
        self.arr_dropdown = _dropdown(self._arrangement_options(),
                                      self.settings["calibration"].get("arrangement", "auto"))
        card.append(_row("Where are your monitors physically?", self.arr_dropdown,
                         "GazeGuard tracks your eyes in physical space, which may differ from "
                         "GNOME's display settings (e.g. a monitor on your left that is configured "
                         "on the right). Auto-detect figures it out from your eye movements during "
                         "calibration. Changing this requires recalibrating."))
        page.append(card)

        card = _card()
        card.append(_label("Calibration", "control-label"))
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        for text, css, script in (
            ("Full calibration (recommended)", "btn-primary", "ui/continuous_calibration_ui.py"),
            ("Quick grid calibration", "btn-secondary", "ui/calibration_ui.py"),
            ("Camera setup screen", "btn-secondary", "ui/setup_screen.py"),
        ):
            b = Gtk.Button(label=text)
            b.add_css_class(css)
            b.connect("clicked", lambda _b, s=script: self._launch_script(s))
            btns.append(b)
        card.append(btns)
        card.append(_label("Recalibrate after changing your seating position, the camera, or "
                           "the monitor arrangement.", "hint-label", wrap=True))
        page.append(card)
        self.notebook.append_page(scroller, Gtk.Label(label="Camera"))

    def _arrangement_options(self):
        from itertools import permutations

        from core.screens import current_layout

        opts = [("auto", "Auto-detect from my eye movements (recommended)"),
                ("display", "Same as GNOME display settings")]
        names = [m.connector for m in current_layout().monitors]
        if 2 <= len(names) <= 3:
            for perm in permutations(names):
                opts.append((f"x:{','.join(perm)}", "Left to right: " + "  |  ".join(perm)))
            for perm in permutations(names):
                opts.append((f"y:{','.join(perm)}", "Top to bottom: " + "  /  ".join(perm)))
        cur = self.settings["calibration"].get("arrangement", "auto")
        if cur not in [k for k, _ in opts]:
            opts.append((cur, f"Custom: {cur}"))
        return opts

    # ── Focus ─────────────────────────────────────────────────────────────
    def _build_focus_tab(self):
        scroller, page = _page("Clear Zone",
                               "The area around your gaze that stays readable. Everything else "
                               "on every monitor is masked.")
        f = self.settings["focus"]
        card = _card()
        self.style_dropdown = _dropdown(
            [("blur", "System-wide blur, sharp where you look (GNOME extension)"),
             ("mask", "Dark mask (works without the extension)")],
            self.settings["overlay"].get("style", "blur"))
        card.append(_row("Overlay style", self.style_dropdown,
                         "Blur covers every window and the top bar. Needs the GazeGuard GNOME "
                         "extension (ctl.py extension install, then log in again)."))
        self.inner_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 40, 500, 5)
        self.inner_scale.set_value(float(f.get("inner_radius", 150)))
        self.inner_scale.set_size_request(260, -1)
        card.append(_row("Sharp radius (px)", self.inner_scale,
                         "Fully sharp area around your gaze (used when automatic sizing is off)."))
        self.fade_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 400, 5)
        self.fade_scale.set_value(float(f.get("fade", 90)))
        self.fade_scale.set_size_request(260, -1)
        card.append(_row("Fade width (px)", self.fade_scale,
                         "Soft ring between sharp and fully blurred - like foveated rendering."))
        page.append(card)

        card = _card()
        card.append(_label("Shape (dark-mask style) and automatic sizing", "control-label"))
        self.shape_dropdown = _dropdown([("circle", "Circle"), ("rectangle", "Rounded rectangle")],
                                        f.get("shape", "circle"))
        card.append(_row("Shape", self.shape_dropdown))
        self.zone_dropdown = _dropdown(
            [("large_soft", "Soft edge (recommended)"), ("small_sharp", "Sharp edge")],
            f.get("zone_mode", config.DEFAULT_ZONE_MODE))
        card.append(_row("Edge", self.zone_dropdown))

        self.auto_size_switch = _switch(f.get("auto_size", True))
        rec = self._recommended_size()
        hint = (f"Uses your measured calibration accuracy (currently {rec}px)."
                if rec else "Available after calibration.")
        card.append(_row("Size automatically from calibration accuracy", self.auto_size_switch, hint))

        size_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.size_val_lbl = _label("", "control-label")
        size_box.append(self.size_val_lbl)
        self.size_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, config.FOCUS_SIZE_MIN, config.FOCUS_SIZE_MAX, 10)
        self.size_scale.set_value(float(f.get("size", config.DEFAULT_FOCUS_SIZE)))
        self.size_scale.connect("value-changed", lambda s: self._update_size_label())
        self.auto_size_switch.connect("notify::active", lambda *a: self._update_size_label())
        size_box.append(self.size_scale)
        card.append(size_box)
        self._update_size_label()
        page.append(card)
        self.notebook.append_page(scroller, Gtk.Label(label="Clear Zone"))

    def _recommended_size(self):
        try:
            from core.calibration import CalibrationProfile

            return CalibrationProfile.load().recommended_focus_size()
        except Exception:
            return None

    def _update_size_label(self):
        auto = self.auto_size_switch.get_active() and self._recommended_size()
        self.size_scale.set_sensitive(not auto)
        self.inner_scale.set_sensitive(not auto)
        val = int(self.size_scale.get_value())
        self.size_val_lbl.set_label(
            f"Manual size: {val} px" + ("  (ignored while automatic sizing is on)" if auto else ""))

    # ── Privacy ───────────────────────────────────────────────────────────
    def _build_privacy_tab(self):
        scroller, page = _page("Privacy & Smoothing",
                               "How strongly the masked area is hidden, and how the clear zone "
                               "follows your eyes.")
        card = _card()
        self.blur_dropdown = _dropdown(
            [("low", "Low — 90% opaque (faint outlines visible)"),
             ("medium", "Medium — 97.5% opaque (recommended)"),
             ("high", "High — fully opaque")],
            self.settings["blur"].get("intensity", "medium"))
        card.append(_row("Mask strength", self.blur_dropdown,
                         "Bright text on dark themes can stay legible below 97% opacity."))
        self.smooth_dropdown = _dropdown(
            [("low", "Light — fastest response"),
             ("medium", "Balanced (recommended)"),
             ("high", "Heavy — steadiest, slight lag")],
            self.settings["blur"].get("smoothing", "medium"))
        card.append(_row("Gaze smoothing", self.smooth_dropdown,
                         "Adaptive filter: steady while you fixate, fast during eye jumps."))
        self.topbar_switch = _switch(self.settings["overlay"].get("reveal_top_bar", True))
        card.append(_row("Keep the GNOME top bar visible", self.topbar_switch,
                         "Lets you reach the clock, tray icon and menus at any time."))
        page.append(card)
        self.notebook.append_page(scroller, Gtk.Label(label="Privacy"))

    # ── Modes ─────────────────────────────────────────────────────────────
    def _build_modes_tab(self):
        scroller, page = _page("Security & Modes",
                               "Automatic shields for bystanders and absence, and the reading strip.")
        card = _card()
        self.mf_switch = _switch(self.settings["security"].get("multi_face", True))
        card.append(_row("Bystander shield", self.mf_switch,
                         "Secures every screen when a second person is clearly visible to the camera."))
        page.append(card)

        card = _card()
        bm = self.settings["boss_mode"]
        self.boss_switch = _switch(bm.get("enabled", True))
        card.append(_row("Boss Mode (absence shield)", self.boss_switch,
                         "Secures every screen when you leave the camera's view."))
        self.grace_dropdown = _dropdown([(0, "Immediately"), (3, "After 3 seconds"),
                                         (5, "After 5 seconds"), (10, "After 10 seconds")],
                                        int(bm.get("grace_seconds", 3)))
        card.append(_row("Grace period", self.grace_dropdown))
        page.append(card)

        card = _card()
        rm = self.settings["reading_mode"]
        self.rm_auto_switch = _switch(rm.get("auto_detect", True))
        card.append(_row("Detect reading automatically", self.rm_auto_switch,
                         "Switches to a full-width line strip while your eyes sweep along text."))
        self.rm_switch = _switch(rm.get("enabled", False))
        card.append(_row("Always use the reading strip", self.rm_switch))
        self.strip_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 60, 400, 10)
        self.strip_scale.set_value(float(rm.get("strip_height", config.READING_MODE_STRIP_HEIGHT_DEFAULT)))
        self.strip_scale.set_size_request(260, -1)
        card.append(_row("Strip height (px)", self.strip_scale))
        page.append(card)
        self.notebook.append_page(scroller, Gtk.Label(label="Modes"))

    # ── Profile ───────────────────────────────────────────────────────────
    def _build_profile_tab(self):
        scroller, page = _page("Calibration Profile", "Your current calibration and its measured accuracy.")
        card = _card()
        self.profile_info_lbl = _label("", wrap=True)
        self.profile_info_lbl.set_selectable(True)
        card.append(self.profile_info_lbl)
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        recal = Gtk.Button(label="Recalibrate")
        recal.add_css_class("btn-primary")
        recal.connect("clicked", lambda b: self._launch_script("ui/continuous_calibration_ui.py"))
        btns.append(recal)
        delete = Gtk.Button(label="Delete profile")
        delete.add_css_class("btn-danger")
        delete.connect("clicked", self._on_delete_profile)
        btns.append(delete)
        card.append(btns)
        page.append(card)
        self._refresh_profile_info()
        self.notebook.append_page(scroller, Gtk.Label(label="Profile"))

    def _refresh_profile_info(self):
        from core.calibration import CalibrationProfile, ProfileError

        path = config.DEFAULT_PROFILE_FILE
        try:
            p = CalibrationProfile.load(path)
        except ProfileError as e:
            self.profile_info_lbl.set_label(f"No usable profile: {e}")
            return
        q = p.quality or {}
        mons = ", ".join(f"{m.connector} ({m.width}×{m.height} at {m.x},{m.y})" for m in p.layout.monitors)
        err = q.get("mean_error")
        lines = [
            f"Created: {p.created.replace('T', ' ')}",
            f"Monitors (display settings): {mons}",
            f"Physical arrangement: {p.arrangement.describe()}",
            f"Training samples: {p.n_samples}",
            f"Quality: {q.get('label', 'not measured')}"
            + (f" — average error {err:.0f}px, 90% within {q.get('p90_error', 0):.0f}px" if err else ""),
            f"Recommended clear zone: {q.get('recommended_focus_size', '—')}px",
            f"File: {path}",
        ]
        self.profile_info_lbl.set_label("\n".join(lines))

    def _on_delete_profile(self, btn):
        if config.DEFAULT_PROFILE_FILE.exists():
            config.DEFAULT_PROFILE_FILE.unlink()
            send_ipc_command("RELOAD_PROFILE")
        self._refresh_profile_info()
        self.status_lbl.set_label("Profile deleted — calibration required.")

    # ── Hotkeys ───────────────────────────────────────────────────────────
    def _build_hotkeys_tab(self):
        from hotkeys import hotkeys as hk

        scroller, page = _page("Keyboard Shortcuts",
                               "Global shortcuts are registered as GNOME custom shortcuts, so they "
                               "work in every app on Wayland and X11. Format: <Control><Shift>g")
        card = _card()
        self.hotkey_entries = {}
        current = self.settings.get("hotkeys", config.DEFAULT_HOTKEYS)
        for key, (_, label) in hk.ACTIONS.items():
            entry = Gtk.Entry()
            entry.set_text(hk.to_gnome_accel(current.get(key, config.DEFAULT_HOTKEYS[key])) or "")
            entry.set_width_chars(24)
            entry.add_css_class("badge-hotkey")
            self.hotkey_entries[key] = entry
            card.append(_row(label.replace("GazeGuard: ", "").capitalize(), entry))
        page.append(card)

        card = _card()
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        reg = Gtk.Button(label="Save & register with GNOME")
        reg.add_css_class("btn-primary")
        reg.connect("clicked", self._on_register_hotkeys)
        btns.append(reg)
        rem = Gtk.Button(label="Remove from GNOME")
        rem.add_css_class("btn-secondary")
        rem.connect("clicked", self._on_remove_hotkeys)
        btns.append(rem)
        card.append(btns)
        self.hotkey_status = _label("", "hint-label", wrap=True)
        card.append(self.hotkey_status)
        page.append(card)
        self._refresh_hotkey_status()
        self.notebook.append_page(scroller, Gtk.Label(label="Hotkeys"))

    def _collect_hotkeys(self):
        from hotkeys import hotkeys as hk

        out, bad = {}, []
        for key, entry in self.hotkey_entries.items():
            g = hk.to_gnome_accel(entry.get_text())
            if g:
                out[key] = g
            else:
                bad.append(key)
        return out, bad

    def _refresh_hotkey_status(self):
        from hotkeys import hotkeys as hk

        if not hk.gnome_available():
            self.hotkey_status.set_label("GNOME custom shortcuts are not available on this desktop. "
                                         "Use `ctl.py` with your desktop's shortcut settings instead.")
            return
        inst = hk.installed_bindings()
        self.hotkey_status.set_label(
            f"{len(inst)} GazeGuard shortcut(s) registered with GNOME." if inst
            else "Not registered with GNOME yet.")

    def _on_register_hotkeys(self, btn):
        from hotkeys import hotkeys as hk

        binds, bad = self._collect_hotkeys()
        self.settings["hotkeys"] = binds
        save_settings(self.settings, notify_overlay=False)
        installed, conflicts = hk.install(binds)
        msgs = [f"Registered {len(installed)} shortcut(s)."]
        msgs += [f"Skipped {k}: already used by {v}." for k, v in conflicts.items()]
        msgs += [f"Invalid shortcut for {k}." for k in bad]
        self._refresh_hotkey_status()
        self.hotkey_status.set_label(" ".join(msgs))

    def _on_remove_hotkeys(self, btn):
        from hotkeys import hotkeys as hk

        n = hk.uninstall()
        self.hotkey_status.set_label(f"Removed {n} GazeGuard shortcut(s) from GNOME.")

    # ── Bottom bar ────────────────────────────────────────────────────────
    def _build_bottom_bar(self, main_box):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        for side in ("start", "end"):
            getattr(bar, f"set_margin_{side}")(24)
        bar.set_margin_top(12)
        bar.set_margin_bottom(16)
        self.status_lbl = _label("", "status-msg")
        self.status_lbl.set_hexpand(True)
        bar.append(self.status_lbl)
        reset = Gtk.Button(label="Reset defaults")
        reset.add_css_class("btn-secondary")
        reset.connect("clicked", self._on_reset_defaults)
        bar.append(reset)
        save = Gtk.Button(label="Save changes")
        save.add_css_class("btn-primary")
        save.connect("clicked", self._on_save_clicked)
        bar.append(save)
        main_box.append(bar)

    def _on_save_clicked(self, btn):
        s = self.settings
        s["camera"]["device"] = _dd_value(self.cam_dropdown)
        s["camera"]["full_frame_rate"] = self.fps_switch.get_active()
        new_arr = _dd_value(self.arr_dropdown)
        arr_changed = new_arr != s["calibration"].get("arrangement", "auto")
        s["calibration"]["arrangement"] = new_arr
        s["focus"]["shape"] = _dd_value(self.shape_dropdown)
        s["focus"]["zone_mode"] = _dd_value(self.zone_dropdown)
        s["focus"]["size"] = int(self.size_scale.get_value())
        s["focus"]["auto_size"] = self.auto_size_switch.get_active()
        s["focus"]["inner_radius"] = int(self.inner_scale.get_value())
        s["focus"]["fade"] = int(self.fade_scale.get_value())
        s["overlay"]["style"] = _dd_value(self.style_dropdown)
        s["blur"]["intensity"] = _dd_value(self.blur_dropdown)
        s["blur"]["smoothing"] = _dd_value(self.smooth_dropdown)
        s["overlay"]["reveal_top_bar"] = self.topbar_switch.get_active()
        s["security"]["multi_face"] = self.mf_switch.get_active()
        s["boss_mode"]["enabled"] = self.boss_switch.get_active()
        s["boss_mode"]["grace_seconds"] = _dd_value(self.grace_dropdown)
        s["reading_mode"]["auto_detect"] = self.rm_auto_switch.get_active()
        s["reading_mode"]["enabled"] = self.rm_switch.get_active()
        s["reading_mode"]["strip_height"] = int(self.strip_scale.get_value())
        binds, _bad = self._collect_hotkeys()
        s["hotkeys"].update(binds)
        if save_settings(s, notify_overlay=True):
            self.status_lbl.set_label(
                "Saved. Recalibrate to apply the new monitor arrangement." if arr_changed
                else "Saved — the running overlay has been updated.")
            GLib.timeout_add_seconds(4, lambda: self.status_lbl.set_label("") or False)
        else:
            self.status_lbl.set_label("Failed to save settings.")

    def _on_reset_defaults(self, btn):
        save_settings(json.loads(json.dumps(DEFAULT_SETTINGS)), notify_overlay=True)
        self.status_lbl.set_label("Defaults restored.")
        win = SettingsWindow(application=self.get_application())
        win.present()
        self.destroy()

    def _launch_script(self, rel_path):
        subprocess.Popen([sys.executable, str(config.BASE_DIR / rel_path)], start_new_session=True)


TABS = ["camera", "clear-zone", "privacy", "modes", "profile", "hotkeys"]


def main():
    import argparse

    ap = argparse.ArgumentParser(description="GazeGuard settings")
    ap.add_argument("--tab", choices=TABS, default="camera", help="tab to open")
    args = ap.parse_args()

    def activate(a):
        win = SettingsWindow(application=a)
        win.notebook.set_current_page(TABS.index(args.tab))
        win.present()

    app = Gtk.Application(application_id="com.gazeguard.settings")
    app.connect("activate", activate)
    app.run([sys.argv[0]])


if __name__ == "__main__":
    main()
