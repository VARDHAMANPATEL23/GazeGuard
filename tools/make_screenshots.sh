#!/bin/bash
# Automated screenshots for the README and the extensions.gnome.org listing.
#
# Runs a hidden, isolated GNOME Shell (virtual monitor, throwaway XDG dirs and
# D-Bus session) with the GazeGuard extension and a demo document, drives it
# with the GazeGuard app in --simulate mode (no camera) and captures each scene
# from inside that shell. Your real desktop, settings and extensions are never
# touched, and none of your windows appear in the images. All data shown is fake.
#
# The published extension has no screenshot method; a debug-only copy with one
# is created in the temporary directory for this run.
#
# Usage:  tools/make_screenshots.sh            (about 1.5 minutes)
# Output: docs/images/01-before.png … 08-calibration.png
#         dist/gazeguard-store-screenshot.png  (same as 02-after.png)

set -euo pipefail
APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UUID=gazeguard@vardhamanpatel23.github.io
SIZE=1920x1080
IMG="$APP/docs/images"
T="$(mktemp -d /tmp/gazeguard-shot.XXXX)"

cleanup() {
  # the hidden session's document portal and gvfs leave FUSE mounts in the runtime dir
  for m in doc gvfs; do
    fusermount3 -u -z "$T/runtime/$m" 2>/dev/null || fusermount -u -z "$T/runtime/$m" 2>/dev/null || true
  done
  for _ in 1 2 3 4 5; do rm -rf "$T" 2>/dev/null && [ ! -e "$T" ] && break; sleep 1; done
}
trap cleanup EXIT

mkdir -p "$T/data/gnome-shell/extensions" "$T/config" "$T/runtime" "$T/gg" "$IMG" "$APP/dist"
chmod 700 "$T/runtime"
EXT="$T/data/gnome-shell/extensions/$UUID"
cp -r "$APP/gnome-extension/$UUID" "$EXT"

# Debug-only screenshot method, added to the temporary copy only.
python3 - "$EXT/extension.js" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
s = s.replace('<method name="Hide"/>', '''<method name="Hide"/>
    <method name="Screenshot"><arg type="s" direction="in" name="path"/><arg type="b" direction="out" name="ok"/></method>''')
i = s.rindex('}')
s = s[:i] + '''
    async ScreenshotAsync(params, invocation) {
        const [path] = params;
        const shooter = new Shell.Screenshot();
        const stream = Gio.File.new_for_path(path).replace(null, false, Gio.FileCreateFlags.REPLACE_DESTINATION, null);
        await new Promise((resolve, reject) => shooter.screenshot(false, stream, (o, res) => {
            try { o.screenshot_finish(res); resolve(); } catch (e) { reject(e); }
        }));
        stream.close(null);
        invocation.return_value(new GLib.Variant('(b)', [true]));
    }
''' + s[i:]
open(p, 'w').write(s)
PY

# Demo content (fake data): a confidential salary sheet.
cat > "$T/demo.py" <<'PY'
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

ROWS = [
    ("A. Sharma", "40-1187", "L5", "18,40,000", "21,10,000", "+14.7%", "Exceeds", "Promotion next cycle"),
    ("R. Mehta", "40-2216", "L4", "12,75,000", "13,90,000", "+9.0%", "Meets", "Wants platform team"),
    ("S. Iyer", "40-0932", "L6", "26,20,000", "29,00,000", "+10.7%", "Exceeds", "Retention risk: high"),
    ("K. Das", "40-3051", "L3", "8,90,000", "9,40,000", "+5.6%", "Below", "Improvement plan"),
    ("N. Kapoor", "40-1764", "L5", "19,10,000", "21,00,000", "+9.9%", "Meets", "Relocation approved"),
    ("P. Nair", "40-2488", "L4", "13,30,000", "15,20,000", "+14.3%", "Exceeds", "Lead for Q1 launch"),
    ("V. Rao", "40-0571", "L7", "34,80,000", "37,50,000", "+7.8%", "Meets", "Board visibility"),
    ("M. Khan", "40-3320", "L3", "9,10,000", "10,30,000", "+13.2%", "Exceeds", "Fast-track candidate"),
]
HEAD = ("Employee", "ID", "Grade", "Current", "Proposed", "Change", "Rating", "Manager notes")

def cell(text, bold=False, size="19pt"):
    lbl = Gtk.Label(xalign=0)
    w = "bold" if bold else "normal"
    lbl.set_markup(f"<span size='{size}' weight='{w}'>{text}</span>")
    return lbl

app = Gtk.Application(application_id="com.gazeguard.storedemo")
def act(a):
    w = Gtk.ApplicationWindow(application=a, title="Salary Review Q4 - CONFIDENTIAL.ods")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    for side in ("start", "end", "top"):
        getattr(box, f"set_margin_{side}")(70)
    box.append(cell("Quarterly Salary Review - CONFIDENTIAL", True, "34pt"))
    box.append(cell("HR, Finance and department heads only.  Board password: orchid-Delta-77", False, "19pt"))
    grid = Gtk.Grid(column_spacing=54, row_spacing=26)
    for c, h in enumerate(HEAD):
        grid.attach(cell(h, True), c, 0, 1, 1)
    for r, row in enumerate(ROWS, start=1):
        for c, v in enumerate(row):
            grid.attach(cell(v), c, r, 1, 1)
    box.append(grid)
    box.append(cell("Salary credit account: 5012 3398 7741 0062  -  IFSC HDFC0001234  -  Medical: plan B family floater", False, "19pt"))
    w.set_child(box); w.maximize(); w.present()
app.connect("activate", act); app.run([])
PY

# Helper: change GazeGuard settings and tell the running app to reload them.
cat > "$T/set.py" <<'PY'
import json, os, sys
sys.path.insert(0, os.environ["APP"])
from core.ipc import send_ipc_command
path = os.path.join(os.environ["GAZEGUARD_CONFIG_DIR"], "settings.json")
s = json.load(open(path)) if os.path.exists(path) else {}
for arg in sys.argv[1:]:
    if arg.startswith("ipc="):
        send_ipc_command(arg[4:]); continue
    key, val = arg.split("=", 1)
    *parents, leaf = key.split(".")
    d = s
    for k in parents:
        d = d.setdefault(k, {})
    d[leaf] = json.loads(val) if val[:1] in "0123456789-tf[{\"" else val
json.dump(s, open(path, "w"), indent=2)
send_ipc_command("RELOAD_SETTINGS")
PY

cat > "$T/gg/settings.json" <<'JSON'
{"overlay": {"style": "blur"},
 "focus": {"auto_size": false, "inner_radius": 190, "fade": 120, "size": 380, "shape": "circle", "zone_mode": "large_soft"},
 "blur": {"intensity": "medium", "smoothing": "medium"}}
JSON

export XDG_DATA_HOME="$T/data" XDG_CONFIG_HOME="$T/config" XDG_RUNTIME_DIR="$T/runtime"
export GAZEGUARD_CONFIG_DIR="$T/gg" GAZEGUARD_NO_NOTIFY=1
export T APP UUID SIZE IMG
unset WAYLAND_DISPLAY DISPLAY

dbus-run-session -- bash -c '
  set -u
  gsettings set org.gnome.shell disable-user-extensions false
  gsettings set org.gnome.shell enabled-extensions "[\"$UUID\"]"
  gsettings set org.gnome.shell welcome-dialog-last-shown-version "999"
  # with XWayland: the dark-mask style uses click-through XWayland windows, as on a real desktop
  gnome-shell --headless --wayland --virtual-monitor "$SIZE" > "$T/shell.log" 2>&1 &
  SH=$!
  call() { gdbus call --session --dest org.gnome.Shell --object-path /io/github/vardhamanpatel23/GazeGuard \
           --method io.github.vardhamanpatel23.GazeGuard.$1 "${@:2}"; }
  shot() { call Screenshot "$IMG/$1" >/dev/null && echo "  $1"; }
  set_() { "$APP/venv/bin/python" "$T/set.py" "$@"; }
  for i in $(seq 1 60); do call Ping >/dev/null 2>&1 && break; sleep 0.5; done
  export WAYLAND_DISPLAY=$(ls "$T/runtime" | grep -m1 "^wayland-[0-9]*$")
  XDISP=$(grep -aoE "Using public X11 display :[0-9]+" "$T/shell.log" | grep -oE ":[0-9]+$" | head -1)
  cd "$APP"

  GDK_BACKEND=wayland python3 "$T/demo.py" > "$T/demo.log" 2>&1 &
  DEMO=$!
  sleep 3
  shot 01-before.png

  # XWayland only accepts clients with the cookie mutter created in the runtime dir
  XAUTH=$(ls "$T"/runtime/.mutter-Xwaylandauth.* 2>/dev/null | head -1)
  DISPLAY="$XDISP" XAUTHORITY="$XAUTH" venv/bin/python main.py --simulate --no-tray > "$T/app.log" 2>&1 &
  sleep 6
  set_ ipc=SIM_GAZE:900:560; sleep 2.5
  shot 02-after.png

  set_ ipc=SIM_FACES:2; sleep 2
  shot 03-bystander.png
  set_ ipc=SIM_FACES:1; sleep 3

  set_ focus.inner_radius=105 focus.fade=55; sleep 2
  shot 04-circle-small.png
  set_ focus.inner_radius=320 focus.fade=190; sleep 2
  shot 05-circle-large.png

  set_ focus.inner_radius=190 focus.fade=120 overlay.style=mask; sleep 3
  shot 06-dark-mask.png

  venv/bin/python ctl.py quit >/dev/null 2>&1 || true
  sleep 2
  set_ overlay.style=blur
  kill $DEMO 2>/dev/null || true

  GAZEGUARD_BACKEND=wayland GDK_BACKEND=wayland venv/bin/python ui/settings_window.py --tab clear-zone > "$T/settings.log" 2>&1 &
  SET=$!
  sleep 4
  shot 07-settings.png
  kill $SET 2>/dev/null || true
  sleep 1

  # simulated eyes; captured during the head-motion step (dot + yellow instructions),
  # not the results screen, which would show a meaningless simulated score
  GAZEGUARD_BACKEND=wayland venv/bin/python ui/continuous_calibration_ui.py --self-test > "$T/cal.log" 2>&1 &
  CAL=$!
  sleep 19.5
  shot 08-calibration.png
  kill $CAL 2>/dev/null || true
  sleep 1

  kill $SH 2>/dev/null; wait $SH 2>/dev/null || true
' > "$T/run.log" 2>&1 || true

grep "^  " "$T/run.log" || true

# Crop the settings shot to the window (it opens small, centred on the wallpaper).
"$APP/venv/bin/python" - "$IMG/07-settings.png" <<'PY' || true
import sys, cairo, numpy as np
p = sys.argv[1]
s = cairo.ImageSurface.create_from_png(p)
w, h = s.get_width(), s.get_height()
a = np.ndarray((h, w, 4), np.uint8, s.get_data(), strides=(s.get_stride(), 4, 1))
bg = np.array([0x26, 0x1b, 0x1a])  # settings window background #1a1b26 (BGRA order)
mask = (np.abs(a[:, :, :3].astype(int) - bg) <= 6).all(axis=2)
ys, xs = np.nonzero(mask)
if len(xs) > 1000:
    pad = 28
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad)
    y0, y1 = max(0, ys.min() - pad - 40), min(h, ys.max() + pad)
    o = cairo.ImageSurface(cairo.FORMAT_ARGB32, x1 - x0, y1 - y0)
    c = cairo.Context(o); c.set_source_surface(s, -x0, -y0); c.paint()
    o.write_to_png(p)
    print(f"  07-settings.png cropped to {x1 - x0}x{y1 - y0}")
PY
if [ -s "$IMG/02-after.png" ]; then
  cp "$IMG/02-after.png" "$APP/dist/gazeguard-store-screenshot.png"
  echo "Images in: $IMG"
else
  echo "Screenshots failed. Logs:" >&2
  tail -20 "$T/shell.log" "$T/app.log" "$T/run.log" >&2 || true
  exit 1
fi
