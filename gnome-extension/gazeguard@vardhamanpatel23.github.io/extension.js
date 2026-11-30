// GazeGuard Foveated Blur — GNOME Shell extension.
//
// Draws a compositor-side, GPU blur over EVERYTHING on screen (all windows,
// the top bar, notifications) and keeps a sharp "fovea" where the user looks,
// with a soft fade into the blurred periphery — the same idea as eye-tracked
// foveated rendering in VR headsets, used here for privacy.
//
// The GazeGuard Python app does the eye tracking and pushes state over D-Bus:
//   object /io/github/vardhamanpatel23/GazeGuard on the session bus name org.gnome.Shell
//   Update(a{sv}): visible b, holes a(dddddd) [cx, cy, mon_x, mon_y, mon_w, mon_h]
//                  r_in d, r_out d, blur d, brightness d, shield s
//   Hide(), Ping() -> s
//
// Layers (on global.stage, above Main.uiGroup like the GNOME magnifier):
//   1. blur layer   — St.Widget + Shell.BlurEffect(mode BACKGROUND): blurs all below
//   2. fovea layers — one per monitor: Clutter.Clone of Main.uiGroup, cropped to
//                     the fovea box, with a GLSL radial alpha mask (sharp → blur)
//   3. banners      — shield messages (bystander, away, camera lost)
// Nothing is reactive: every click and key goes to the apps underneath.
// Fail-open: if the app stops sending updates for 3 s the blur is removed, so a
// crashed tracker can never lock the user out of their desktop.

import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const VERSION = '1';
const WATCHDOG_MS = 3000;

const IFACE = `
<node>
  <interface name="io.github.vardhamanpatel23.GazeGuard">
    <method name="Update"><arg type="a{sv}" direction="in" name="state"/></method>
    <method name="Hide"/>
    <method name="Ping"><arg type="s" direction="out" name="version"/></method>
  </interface>
</node>`;

const MASK_DECL = `
uniform vec2 box_size;
uniform vec2 center;
uniform float r_in;
uniform float r_out;
`;
// Alpha = 1 inside r_in (sharp), smooth falloff to 0 at r_out (fully blurred).
const MASK_CODE = `
vec2 p = cogl_tex_coord_in[0].xy * box_size;
float d = length(p - center);
float a = 1.0 - smoothstep(r_in, max(r_out, r_in + 1.0), d);
cogl_color_out *= a;
`;

const FoveaMaskEffect = GObject.registerClass(
class FoveaMaskEffect extends Shell.GLSLEffect {
    _init(params) {
        super._init(params);
        this._loc = {
            box_size: this.get_uniform_location('box_size'),
            center: this.get_uniform_location('center'),
            r_in: this.get_uniform_location('r_in'),
            r_out: this.get_uniform_location('r_out'),
        };
    }

    vfunc_build_pipeline() {
        // replace=false: run after the default texture lookup, only scaling alpha
        this.add_glsl_snippet(Cogl.SnippetHook.FRAGMENT, MASK_DECL, MASK_CODE, false);
    }

    setGeometry(w, h, cx, cy, rIn, rOut) {
        this.set_uniform_float(this._loc.box_size, 2, [w, h]);
        this.set_uniform_float(this._loc.center, 2, [cx, cy]);
        this.set_uniform_float(this._loc.r_in, 1, [rIn]);
        this.set_uniform_float(this._loc.r_out, 1, [rOut]);
        this.queue_repaint();
    }
});

class FoveaLayer {
    constructor(parent) {
        this.box = new St.Widget({reactive: false, clip_to_allocation: true, visible: false});
        this.clone = new Clutter.Clone({source: Main.uiGroup, reactive: false});
        this.box.add_child(this.clone);
        this.mask = new FoveaMaskEffect();
        this.box.add_effect(this.mask);
        parent.add_child(this.box);
    }

    // cx, cy: fovea centre in stage coords; (mx, my, mw, mh): the monitor it may draw on.
    update(cx, cy, mx, my, mw, mh, rIn, rOut) {
        const x0 = Math.max(mx, Math.floor(cx - rOut));
        const y0 = Math.max(my, Math.floor(cy - rOut));
        const x1 = Math.min(mx + mw, Math.ceil(cx + rOut));
        const y1 = Math.min(my + mh, Math.ceil(cy + rOut));
        if (x1 - x0 < 2 || y1 - y0 < 2) {
            this.box.hide();
            return;
        }
        this.box.set_position(x0, y0);
        this.box.set_size(x1 - x0, y1 - y0);
        this.clone.set_position(-x0, -y0);
        this.mask.setGeometry(x1 - x0, y1 - y0, cx - x0, cy - y0, rIn, rOut);
        this.box.show();
    }

    hide() {
        this.box.hide();
    }

    destroy() {
        this.mask = null;
        this.clone?.destroy();
        this.clone = null;
        this.box?.destroy();
        this.box = null;
    }
}

export default class GazeGuardBlurExtension extends Extension {
    enable() {
        this._root = new St.Widget({reactive: false, name: 'gazeguard-overlay'});
        this._blur = new St.Widget({reactive: false});
        this._blurEffect = new Shell.BlurEffect({
            mode: Shell.BlurMode.BACKGROUND, radius: 30, brightness: 0.85,
        });
        this._blur.add_effect(this._blurEffect);
        this._root.add_child(this._blur);
        this._foveas = [];
        this._banners = [];
        this._bannerText = '';
        global.stage.add_child(this._root);
        this._root.hide();
        this._unredirectDisabled = false;
        this._lastUpdate = 0;

        this._monitorsId = Main.layoutManager.connect('monitors-changed', () => this._syncSize());
        this._syncSize();

        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/io/github/vardhamanpatel23/GazeGuard');

        this._watchdogId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 500, () => {
            if (this._root.visible && GLib.get_monotonic_time() / 1000 - this._lastUpdate > WATCHDOG_MS)
                this._setVisible(false);
            return GLib.SOURCE_CONTINUE;
        });
    }

    disable() {
        if (this._watchdogId)
            GLib.source_remove(this._watchdogId);
        this._watchdogId = 0;
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
        if (this._monitorsId)
            Main.layoutManager.disconnect(this._monitorsId);
        this._monitorsId = 0;
        this._setVisible(false);
        this._foveas.forEach(f => f.destroy());
        this._foveas = [];
        this._banners.forEach(b => b.destroy());
        this._banners = [];
        this._bannerText = '';
        this._blurEffect = null;
        this._blur?.destroy();
        this._blur = null;
        this._root?.destroy();
        this._root = null;
    }

    _syncSize() {
        const [w, h] = global.stage.get_size();
        this._blur.set_position(0, 0);
        this._blur.set_size(w, h);
    }

    _setVisible(visible) {
        if (!this._root)
            return;
        if (visible && !this._root.visible) {
            global.stage.set_child_above_sibling(this._root, null);
            this._root.show();
            if (!this._unredirectDisabled) {
                global.compositor.disable_unredirect();
                this._unredirectDisabled = true;
            }
        } else if (!visible && this._root.visible) {
            this._root.hide();
            if (this._unredirectDisabled) {
                global.compositor.enable_unredirect();
                this._unredirectDisabled = false;
            }
        }
    }

    _setBanners(text) {
        this._banners.forEach(b => b.destroy());
        this._banners = [];
        this._bannerText = text;
        if (!text)
            return;
        for (const m of Main.layoutManager.monitors) {
            const label = new St.Label({
                text,
                reactive: false,
                style: 'background-color: rgba(200,40,60,0.92); color: white; font-weight: bold; ' +
                       'font-size: 15pt; padding: 10px 24px; border-radius: 12px;',
            });
            this._root.add_child(label);
            label.connect('notify::width', () => {
                label.set_position(m.x + Math.round((m.width - label.width) / 2), m.y + 60);
            });
            label.set_position(m.x + Math.round(m.width / 2) - 200, m.y + 60);
            this._banners.push(label);
        }
    }

    // ---------------------------------------------------------------- D-Bus
    Ping() {
        return VERSION;
    }

    Hide() {
        this._setVisible(false);
    }

    Update(state) {
        const s = {};
        for (const [k, v] of Object.entries(state))
            s[k] = v.deepUnpack ? v.deepUnpack() : v;
        this._lastUpdate = GLib.get_monotonic_time() / 1000;

        if (!s.visible) {
            this._setVisible(false);
            return;
        }
        if (typeof s.blur === 'number')
            this._blurEffect.radius = Math.max(1, Math.round(s.blur));
        if (typeof s.brightness === 'number')
            this._blurEffect.brightness = Math.min(1, Math.max(0, s.brightness));

        const shield = s.shield || '';
        if (shield !== (this._bannerText || ''))
            this._setBanners(shield);

        const holes = shield ? [] : s.holes || [];
        const rIn = s.r_in ?? 120;
        const rOut = Math.max(rIn + 1, s.r_out ?? 200);
        while (this._foveas.length < holes.length)
            this._foveas.push(new FoveaLayer(this._root));
        this._foveas.forEach((f, i) => {
            if (i < holes.length) {
                const [cx, cy, mx, my, mw, mh] = holes[i];
                f.update(cx, cy, mx, my, mw, mh, rIn, rOut);
            } else {
                f.hide();
            }
        });
        // keep banners above the fovea clones
        this._banners.forEach(b => this._root.set_child_above_sibling(b, null));
        this._setVisible(true);
    }
}
