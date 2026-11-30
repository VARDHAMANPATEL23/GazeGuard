# GazeGuard 👁️🛡️

<p align="center"><img src="docs/images/gazeguard-icon.png" alt="GazeGuard icon" width="112"></p>

> **Foveated privacy for your desktop — like eye-tracked foveated rendering in
> VR headsets, but with an ordinary webcam and for privacy instead of speed.**
> _You see what you are looking at. Everyone else sees a blur._

VR headsets with eye tracking render only the spot you look at in full detail
and let the periphery degrade, because your eye can't see detail there anyway.
GazeGuard applies the same idea to your Linux desktop: it tracks your gaze with
the webcam and keeps a **sharp fovea** where you look, a **soft falloff ring**,
and a **blurred periphery** across every window, the top bar, calendar and
icons, on every monitor. Bystanders see only blur; you read normally.

Everything runs locally. No camera frames are stored or sent anywhere.

## Screenshots

| Without GazeGuard | With GazeGuard — sharp only where you look |
| :---: | :---: |
| ![Document without GazeGuard](docs/images/01-before.png) | ![Foveated blur with a sharp circle at the gaze point](docs/images/02-after.png) |

| Bystander detected | Small vs. large clear zone |
| :---: | :---: |
| ![Bystander shield: everything blurred with a warning banner](docs/images/03-bystander.png) | ![Small sharp circle](docs/images/04-circle-small.png) ![Large sharp circle](docs/images/05-circle-large.png) |

| Dark-mask fallback (no extension) | Settings → Clear Zone | Calibration (head-motion step) |
| :---: | :---: | :---: |
| ![Dark mask style](docs/images/06-dark-mask.png) | ![Settings window, Clear Zone tab](docs/images/07-settings.png) | ![Calibration screen](docs/images/08-calibration.png) |

_All screenshots are generated automatically by `tools/make_screenshots.sh` in a
hidden GNOME Shell session with made-up data; the calibration shot uses
simulated eyes._

---

## Features

- 🌫️ **System-wide foveated blur** — the GazeGuard GNOME Shell extension blurs
  everything on screen (windows, top bar, notifications) on the GPU and keeps a
  sharp circle with a soft fade where you look. Sharp radius and fade width are
  configurable, or sized automatically from your measured calibration accuracy.
  Without the extension GazeGuard falls back to a dark mask. The extension fails
  open: if GazeGuard stops, the blur disappears within 3 s.
- 🎯 **Head-pose aware gaze model** — the iris is measured inside each eye relative
  to the eye corners and combined with 3-D head pose from MediaPipe. The model
  clamps its inputs to the calibrated range, so a posture change degrades
  accuracy gracefully instead of sending the circle off-screen.
- 🎓 **Two calibration styles** — _fixation_ (still dots) or _animated_ (a dot
  gliding along edges and diagonals), both with head-motion dots that teach the
  model how your head moves. A test afterwards measures real accuracy.
- 🎯 **2-second recentre** — after you change posture or the laptop lid angle,
  look at one dot to correct drift instead of recalibrating. GazeGuard notices
  when your head leaves the calibrated range and suggests it.
- 💾 **Calibration fallbacks** — every new calibration keeps the previous one as
  a backup; save and restore named versions any time.
- 🖥️ **Multi-monitor, physical arrangement** — GNOME's display settings often
  don't match the desk (e.g. an external monitor on the LEFT of the laptop,
  configured on the RIGHT). GazeGuard detects where each monitor really is from
  your eye movements during calibration (or you set it) and tracks gaze in that
  physical space, using each monitor's real size. The circle only spills onto a
  physically adjacent monitor. Unplugging/re-arranging monitors is detected.
- 👥 **Bystander shield** — every screen is secured when a second person is
  clearly visible (debounced, ignores tiny/background faces).
- 🚶 **Boss Mode** — screens are secured when you leave; they fade back when you return.
- 📖 **Reading strip** — detects line-by-line reading (dark-mask style).
- 🔋 **Lightweight** — 30 fps on mains, 15 fps on battery (always analysing the
  newest frame, so no added lag); the camera is switched off entirely while
  GazeGuard is paused or disabled. Laptop webcams that halve their frame rate in
  dim light are pinned to 30 fps while in use and restored afterwards.
- 📷 **Camera hand-off** — calibration and recentre can run while GazeGuard is
  running; it releases the camera and takes it back afterwards.
- 📷 **Camera-loss safe mode** — screens are secured, reconnect every 5 s.
- ⌨️ **Global shortcuts** (GNOME custom shortcuts — works on Wayland), a tray
  menu and the `ctl.py` command-line controller.

---

## Requirements

- Linux with GNOME (Wayland or X11). Developed and tested on **GNOME 50 (Wayland)**.
- The blur extension supports GNOME 50; on other desktops the dark-mask overlay is used.
- XWayland (default on GNOME) for the dark-mask fallback overlay.
- A webcam (V4L2) and Python 3.10+.

## Installation

```bash
git clone https://github.com/VARDHAMANPATEL23/GazeGuard.git
cd GazeGuard
./install.sh
```

`install.sh` installs the system packages (GTK 4, AppIndicator), creates
`venv/`, installs the Python dependencies, checks the bundled MediaPipe face
model, installs the blur extension and a desktop launcher.

**Log out and back in once** afterwards: GNOME on Wayland only loads newly
installed extensions at login.

### The blur extension

|        |                                                         |
| ------ | ------------------------------------------------------- |
| Name   | GazeGuard                                               |
| Store  | [extensions.gnome.org/extension/12065/gazeguard](https://extensions.gnome.org/extension/12065/gazeguard/) (in review) |
| UUID   | `gazeguard@vardhamanpatel23.github.io`                  |
| Source | `gnome-extension/gazeguard@vardhamanpatel23.github.io/` |

```bash
venv/bin/python ctl.py extension install   # copy + enable (then log in again)
venv/bin/python ctl.py extension status    # installed / enabled / running
venv/bin/python ctl.py extension remove
```

GNOME on Wayland only lets compositor code read other windows' pixels, so a real
blur of other apps must run inside GNOME Shell. The extension does the blur
(`Shell.BlurEffect`) and the sharp fovea (a clone of the desktop with a GLSL
radial mask). The GazeGuard app streams the gaze to it over D-Bus
(`io.github.vardhamanpatel23.GazeGuard` on the shell's bus name). The
extension only draws; it does nothing unless the GazeGuard app is running.

---

## Getting started

```bash
venv/bin/python main.py                       # first run starts calibration automatically
venv/bin/python main.py --calibrate           # recalibrate (fixation), then start
venv/bin/python main.py --calibrate animated  # recalibrate with the moving dot
venv/bin/python ui/settings_window.py         # settings
venv/bin/python gaze_test.py                  # live gaze diagnostics in the terminal
```

### Calibration

| Mode                 | What you do                                                               | Time per monitor |
| -------------------- | ------------------------------------------------------------------------- | ---------------- |
| `fixation` (default) | Look at each of 21 still dots until it jumps                              | ~48 s            |
| `animated`           | Follow a dot gliding along the edges and diagonals, pausing at key points | ~80 s            |

Both end with **5 head-motion dots** (yellow label): keep looking at the dot
while slowly moving your head a little. Then a short accuracy test; press
**Enter** to save, **R** to redo weak points, **A** to start over, **Esc** to
cancel. Calibration can be started while GazeGuard is running (tray →
Calibration, or `ctl.py calibrate --mode animated`).

Accuracy labels are scaled to what a laptop webcam can do: green < 120 px,
yellow < 220 px. Typical results are 80–150 px (about 1.5–2°), so the clear
circle is usually 300–400 px across. A dedicated infrared eye tracker (as in VR
headsets) is far more precise; GazeGuard sizes the circle from _your_ measured
accuracy so it still contains your gaze.

**Tips:** sit as you normally do, light your face evenly, recalibrate when you
connect/disconnect a monitor or change where you sit. For small posture
changes use **Recentre** (tray, or `ctl.py recenter`) — it takes 2 seconds.

### Calibration fallbacks

```bash
venv/bin/python ctl.py profile save my-best      # save the current profile + settings
venv/bin/python ctl.py profile list
venv/bin/python ctl.py profile restore my-best   # the replaced state is kept as 'before-restore'
```

Every new calibration automatically keeps the previous profile as `previous`.

### Control from the terminal

```bash
venv/bin/python ctl.py status           # ACTIVE / PAUSED / BOSS_BLUR / MULTI_FACE / ...
venv/bin/python ctl.py info             # gaze, fps, monitors, style (blur/mask), battery, camera
venv/bin/python ctl.py unblur 10        # reveal everything for 10 s
venv/bin/python ctl.py pause 10         # pause 10 minutes (0 = until resumed); camera turns off
venv/bin/python ctl.py toggle | resume | reading | boss | quit
venv/bin/python ctl.py calibrate [--mode fixation|animated] | recenter | settings
venv/bin/python ctl.py hotkeys install  # register global shortcuts with GNOME
```

### Default shortcuts (after `ctl.py hotkeys install` or Settings → Hotkeys)

| Shortcut           | Action                                             |
| ------------------ | -------------------------------------------------- |
| `Ctrl+Shift+G`     | Toggle GazeGuard on/off                            |
| `Ctrl+Shift+Space` | Reveal the screen for 10 s (press again to re-arm) |
| `Ctrl+Shift+P`     | Pause 10 minutes                                   |
| `Ctrl+Shift+R`     | Toggle reading strip                               |
| `Ctrl+Shift+B`     | Toggle Boss Mode                                   |

Conflicts with existing GNOME shortcuts are detected and skipped.

### Settings (Settings window or `~/.config/gazeguard/settings.json`)

- **Clear Zone:** overlay style (blur / dark mask), sharp radius, fade width,
  automatic sizing from calibration accuracy.
- **Privacy:** blur / mask strength, gaze smoothing, keep the top bar visible (mask style).
- **Camera:** webcam, full frame rate, physical monitor arrangement (auto-detect,
  same as display settings, or explicit order).
- **Modes:** bystander shield, Boss Mode grace period, reading strip.

---

## Uninstall

```bash
venv/bin/python ctl.py quit
venv/bin/python ctl.py extension remove
venv/bin/python ctl.py hotkeys remove      # only if you installed them
rm -rf ~/.config/gazeguard                  # settings, calibration profiles, fallbacks, diagnostics
rm -f ~/.local/share/applications/gazeguard.desktop
```

---

## Your data

| Where                               | What                                                                                       |
| ----------------------------------- | ------------------------------------------------------------------------------------------ |
| `~/.config/gazeguard/settings.json` | Settings                                                                                   |
| `~/.config/gazeguard/profiles/`     | Active calibration profile (model coefficients, not images)                                |
| `~/.config/gazeguard/backups/`      | Saved calibration fallbacks                                                                |
| `~/.config/gazeguard/diagnostics/`  | Raw calibration samples / recordings (eye & head measurements, no images) — safe to delete |

No camera images are ever written to disk. Nothing is sent over the network.

---

## How it works

```
webcam (1280x720 MJPG, 30 fps / 15 on battery, processed at 640x360)
  └─► FaceTracker (MediaPipe, 478 landmarks + head pose)
       └─► gaze features: iris-in-eye (u, v), eyelid aperture, yaw, pitch, head position
            └─► GazeMapper: global model (mm, physical arrangement) picks the monitor
                 + per-monitor local model (px), blended at physical borders
                 (eye terms quadratic, head terms linear, inputs clamped to the calibrated range)
                 └─► recentre offset ─► point in PHYSICAL layout
                      └─► One Euro smoother ─► reading detector
GazeEngine:      + Boss Mode + bystander guard + camera loss + posture notice → Snapshot
OverlayManager:  blur style → D-Bus → GNOME Shell extension (blur + sharp fovea)
                 mask style → one click-through XWayland window per monitor
```

| Path                                                                  | Role                                                                           |
| --------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `main.py`                                                             | Entry point: engine, overlay, IPC server, tray                                 |
| `ctl.py`                                                              | Command-line control (also used by the global shortcuts)                       |
| `config.py`                                                           | Constants and defaults                                                         |
| `core/face_tracker.py`                                                | Camera + MediaPipe, shared by calibration and runtime                          |
| `core/gaze_features.py`                                               | Head-pose-aware gaze features, blink detection                                 |
| `core/calibration.py`                                                 | Gaze model, mapper, profile (v6) persistence, sample association               |
| `core/calibration_scorer.py`                                          | Validation scoring and clear-zone sizing                                       |
| `core/arrangement.py`                                                 | Detects the physical monitor arrangement from calibration eye data             |
| `core/screens.py`                                                     | Multi-monitor geometry, physical arrangement, layout re-mapping                |
| `core/gaze_engine.py`, `core/gaze_pipeline.py`                        | Runtime state machine / camera thread                                          |
| `core/smoother.py`                                                    | One Euro filter                                                                |
| `core/multi_face.py`, `core/boss_mode.py`, `core/reading_detector.py` | Security & modes                                                               |
| `core/power.py`                                                       | Battery detection (frame-rate policy)                                          |
| `core/profile_store.py`                                               | Calibration fallbacks (save / list / restore)                                  |
| `core/settings_manager.py`, `core/ipc.py`, `core/session_detector.py` | Settings, local IPC socket, GDK backend choice                                 |
| `core/simulator.py`                                                   | Camera-free gaze simulator (`main.py --simulate`)                              |
| `overlay/shell_blur.py`                                               | D-Bus client + installer for the blur extension                                |
| `overlay/overlay_window.py`                                           | Overlay manager (blur or mask style), per-monitor mask windows                 |
| `overlay/focus_region.py`                                             | Mask/clear-zone geometry (pure, unit-tested)                                   |
| `overlay/x11.py`                                                      | Click-through + always-on-top via XWayland (mask style)                        |
| `gnome-extension/gazeguard@vardhamanpatel23.github.io/`               | GNOME Shell extension: GPU blur + sharp fovea                                  |
| `hotkeys/hotkeys.py`                                                  | GNOME custom-shortcut registration                                             |
| `ui/continuous_calibration_ui.py`                                     | Calibration wizard (all modes) and recentre (`calibration_ui.py` = quick grid) |
| `ui/settings_window.py`, `ui/tray.py`, `ui/setup_screen.py`           | Settings, tray, camera setup                                                   |
| `utils/camera.py`                                                     | Camera open/release, frame-rate pinning                                        |
| `tools/record_gaze_data.py`, `tools/analyze_gaze_data.py`             | Real-eye diagnostics recording and analysis                                    |
| `tools/model_selection_study.py`                                      | Compare model variants on saved calibration data                               |
| `tools/evaluate_mapping.py`                                           | Accuracy comparison on a synthetic user with a real-world desk layout          |
| `tools/make_screenshots.sh`, `tools/make_icon.py`                     | README / store screenshots (hidden GNOME Shell) and the icon                   |
| `core/mp_compat.py`                                                   | Imports MediaPipe without its audio stack (no PortAudio)                       |

### Why XWayland for the dark-mask fallback?

GNOME's compositor does not support the layer-shell protocol, so a native
Wayland window cannot stay on top, cannot be placed on a chosen monitor and
loses its stacking as soon as you click another app. An override-redirect
XWayland window with an empty input shape stays on top, sits exactly on its
monitor and passes every click through. Set `GAZEGUARD_BACKEND=wayland` to force
the native window instead. (The blur style does not need any of this — it is
drawn by GNOME Shell itself.)

---

## Development

### Tests

```bash
venv/bin/python -m pytest tests/ -v
```

123 tests. The suite runs against a temporary config directory, never touches
`~/.config/gazeguard` and never shows desktop notifications. It covers gaze
features (incl. head-motion invariance), model training, clamping and
serialisation, calibration plans and sample association, physical arrangement
detection, multi-monitor geometry, mask geometry, blur-extension placement and
naming, smoothing, reading detection, scoring, fallbacks, power detection,
camera release, hotkeys, settings, IPC and the engine state machine.

### Diagnosing accuracy with real eyes

```bash
venv/bin/python tools/record_gaze_data.py    # 1-minute dot recording (stays on this PC)
venv/bin/python tools/analyze_gaze_data.py   # how well each eye signal tracks your gaze
venv/bin/python tools/model_selection_study.py   # leave-one-dot-out comparison on saved calibrations
```

### Checks without a camera

```bash
venv/bin/python main.py --simulate          # overlay driven by a simulated gaze
venv/bin/python ctl.py info                 # style=blur when the extension is running
GAZEGUARD_CONFIG_DIR=/tmp/gg venv/bin/python ui/continuous_calibration_ui.py --self-test
```

`--self-test` runs the whole calibration flow with **simulated eyes** (no
camera) — useful for checking the wizard, not for judging accuracy.

Mapping accuracy on a simulated user (external monitor physically left of the
laptop while display settings say right, eyes 55 cm away):

```bash
venv/bin/python tools/evaluate_mapping.py --side left
```

| Strategy                                          | Median error | 90th percentile |
| ------------------------------------------------- | ------------ | --------------- |
| single model on GNOME's display layout            | 634 px       | 1516 px         |
| per-monitor models, display layout                | 140 px       | 1672 px         |
| per-monitor models, auto-detected physical layout | **119 px**   | **238 px**      |

### Packaging the extension

```bash
gnome-extensions pack gnome-extension/gazeguard@vardhamanpatel23.github.io --out-dir dist --force
```

Produces `dist/gazeguard@vardhamanpatel23.github.io.shell-extension.zip` for
upload to [extensions.gnome.org](https://extensions.gnome.org/upload/).

## License

MIT License — see [LICENSE](LICENSE).
