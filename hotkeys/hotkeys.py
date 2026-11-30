"""
Global hotkeys via GNOME custom keyboard shortcuts.

The original plan used the `keyboard` Python package, which needs root and
cannot see key events at all on Wayland. GNOME's own custom-shortcut mechanism
works system-wide on both X11 and Wayland: each binding runs
`<venv python> ctl.py <action>`, which talks to the running overlay over IPC.

Bindings are stored in settings.json (key "hotkeys") and written to the GNOME
schema `org.gnome.settings-daemon.plugins.media-keys` only when the user
explicitly installs them (Settings → Hotkeys, or `ctl.py hotkeys install`).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
import config

MEDIA_KEYS = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_SCHEMA = MEDIA_KEYS + ".custom-keybinding"
PATH_PREFIX = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
OUR_PREFIX = PATH_PREFIX + "gazeguard-"

ACTIONS = {
    # setting key: (ctl.py arguments, human label)
    "toggle_gazeguard": ("toggle", "GazeGuard: toggle on/off"),
    "emergency_unblur": ("unblur", "GazeGuard: reveal screen for 10 s"),
    "pause_10m": ("pause 10", "GazeGuard: pause 10 minutes"),
    "toggle_reading_mode": ("reading", "GazeGuard: toggle reading strip"),
    "toggle_boss_mode": ("boss", "GazeGuard: toggle Boss Mode"),
}

CONFLICT_SCHEMAS = (
    "org.gnome.desktop.wm.keybindings",
    "org.gnome.shell.keybindings",
    "org.gnome.mutter.keybindings",
    "org.gnome.mutter.wayland.keybindings",
    MEDIA_KEYS,
)

_MOD_ALIASES = {
    "ctrl": "control", "control": "control", "primary": "control",
    "shift": "shift", "alt": "alt", "mod1": "alt",
    "super": "super", "meta": "super", "win": "super", "mod4": "super",
}


def normalize_accel(accel: str) -> str | None:
    """
    Canonical form for comparing accelerators. Accepts GNOME syntax
    ("<Control><Shift>g") and the legacy "ctrl+shift+g" syntax.
    Returns e.g. "control+shift+g", or None if unparsable/empty.
    """
    if not accel:
        return None
    accel = accel.strip()
    mods = set()
    if "<" in accel:
        for m in re.findall(r"<([^>]+)>", accel):
            mods.add(_MOD_ALIASES.get(m.lower(), m.lower()))
        key = re.sub(r"<[^>]+>", "", accel)
    else:
        parts = [p for p in accel.replace(" ", "").split("+") if p]
        if not parts:
            return None
        key = parts[-1]
        for m in parts[:-1]:
            mods.add(_MOD_ALIASES.get(m.lower(), m.lower()))
    key = key.lower()
    if not key:
        return None
    order = ["control", "shift", "alt", "super"]
    ordered = [m for m in order if m in mods] + sorted(mods - set(order))
    return "+".join(ordered + [key])


def to_gnome_accel(accel: str) -> str | None:
    """Convert any accepted syntax into GNOME's "<Control><Shift>g" form."""
    norm = normalize_accel(accel)
    if norm is None:
        return None
    *mods, key = norm.split("+")
    names = {"control": "Control", "shift": "Shift", "alt": "Alt", "super": "Super"}
    return "".join(f"<{names.get(m, m.title())}>" for m in mods) + key


def command_for(action_key: str, python=None) -> str:
    args = ACTIONS[action_key][0]
    py = python or sys.executable
    return f'"{py}" "{config.BASE_DIR / "ctl.py"}" {args}'


# ---------------------------------------------------------------------- GNOME
def _gio():
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio

    return Gio


def gnome_available() -> bool:
    try:
        Gio = _gio()
        src = Gio.SettingsSchemaSource.get_default()
        return src is not None and src.lookup(CUSTOM_SCHEMA, True) is not None
    except Exception:
        return False


def _existing_bindings(exclude_ours=True):
    """{normalized accel: description} for shortcuts already used by GNOME."""
    Gio = _gio()
    src = Gio.SettingsSchemaSource.get_default()
    used = {}
    for schema_id in CONFLICT_SCHEMAS:
        schema = src.lookup(schema_id, True)
        if schema is None:
            continue
        s = Gio.Settings.new(schema_id)
        for key in schema.list_keys():
            v = s.get_value(key)
            vals = []
            if v.get_type_string() == "as":
                vals = v.unpack()
            elif v.get_type_string() == "s" and key not in ("custom-keybindings",):
                vals = [v.unpack()]
            for a in vals:
                n = normalize_accel(a)
                if n:
                    used[n] = f"{schema_id.split('.')[-1]}: {key}"
    media = Gio.Settings.new(MEDIA_KEYS)
    for path in media.get_strv("custom-keybindings"):
        if exclude_ours and path.startswith(OUR_PREFIX):
            continue
        c = Gio.Settings.new_with_path(CUSTOM_SCHEMA, path)
        n = normalize_accel(c.get_string("binding"))
        if n:
            used[n] = f"custom shortcut: {c.get_string('name')}"
    return used


def find_conflicts(bindings: dict) -> dict:
    """{action_key: what it collides with} for the requested bindings."""
    used = _existing_bindings()
    out = {}
    seen = {}
    for action, accel in bindings.items():
        n = normalize_accel(accel)
        if not n:
            continue
        if n in used:
            out[action] = used[n]
        if n in seen:
            out[action] = f"also bound to {seen[n]}"
        seen[n] = action
    return out


def install(bindings: dict | None = None, python=None, skip_conflicts=True):
    """
    Register GazeGuard shortcuts with GNOME. Returns (installed: list, conflicts: dict).
    Conflicting bindings are skipped (the existing GNOME shortcut keeps working).
    """
    from core.settings_manager import load_settings

    Gio = _gio()
    bindings = dict(bindings or load_settings().get("hotkeys", config.DEFAULT_HOTKEYS))
    conflicts = find_conflicts(bindings) if skip_conflicts else {}
    media = Gio.Settings.new(MEDIA_KEYS)
    paths = [p for p in media.get_strv("custom-keybindings") if not p.startswith(OUR_PREFIX)]
    installed = []
    for action, accel in bindings.items():
        if action not in ACTIONS or action in conflicts:
            continue
        gaccel = to_gnome_accel(accel)
        if not gaccel:
            continue
        path = f"{OUR_PREFIX}{action.replace('_', '-')}/"
        c = Gio.Settings.new_with_path(CUSTOM_SCHEMA, path)
        c.set_string("name", ACTIONS[action][1])
        c.set_string("command", command_for(action, python))
        c.set_string("binding", gaccel)
        paths.append(path)
        installed.append((action, gaccel))
    media.set_strv("custom-keybindings", paths)
    Gio.Settings.sync()
    return installed, conflicts


def uninstall():
    Gio = _gio()
    media = Gio.Settings.new(MEDIA_KEYS)
    paths = media.get_strv("custom-keybindings")
    ours = [p for p in paths if p.startswith(OUR_PREFIX)]
    for p in ours:
        c = Gio.Settings.new_with_path(CUSTOM_SCHEMA, p)
        for k in ("name", "command", "binding"):
            c.reset(k)
    media.set_strv("custom-keybindings", [p for p in paths if not p.startswith(OUR_PREFIX)])
    Gio.Settings.sync()
    return len(ours)


def installed_bindings():
    """[(name, binding, command)] for GazeGuard shortcuts currently registered."""
    Gio = _gio()
    media = Gio.Settings.new(MEDIA_KEYS)
    out = []
    for p in media.get_strv("custom-keybindings"):
        if p.startswith(OUR_PREFIX):
            c = Gio.Settings.new_with_path(CUSTOM_SCHEMA, p)
            out.append((c.get_string("name"), c.get_string("binding"), c.get_string("command")))
    return out


# ---------------------------------------------------------------------- dispatch
def handle_action(action_key: str, send=None):
    """Run the IPC command behind a hotkey (used by ctl.py and tests)."""
    if send is None:
        from core.ipc import send_ipc_command as send
    args = ACTIONS[action_key][0].split()
    cmd = {
        "toggle": "TOGGLE",
        "unblur": f"UNBLUR:{config.EMERGENCY_UNBLUR_SECONDS}",
        "pause": f"PAUSE:{int(args[1]) * 60 if len(args) > 1 else 600}",
        "reading": "TOGGLE_READING",
        "boss": "TOGGLE_BOSS_MODE",
    }[args[0]]
    return send(cmd)
