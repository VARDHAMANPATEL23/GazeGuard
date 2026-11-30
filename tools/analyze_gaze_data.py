#!/usr/bin/env python3
"""
Analyse a recording from tools/record_gaze_data.py.

For several candidate gaze signals it reports how much each one actually moves
with where you look (R²) and the leave-one-point-out accuracy per monitor:
the model is trained without a dot and must predict that dot, so the number is
an honest estimate of real tracking accuracy.

    venv/bin/python tools/analyze_gaze_data.py [recording.npz]   (default: newest)
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import config
from core.calibration import GazeModel

EYE_LOOK = ["eyeLookInLeft", "eyeLookOutLeft", "eyeLookUpLeft", "eyeLookDownLeft",
            "eyeLookInRight", "eyeLookOutRight", "eyeLookUpRight", "eyeLookDownRight"]
EYE_LID = ["eyeBlinkLeft", "eyeBlinkRight", "eyeSquintLeft", "eyeSquintRight",
           "eyeWideLeft", "eyeWideRight"]


def load(path):
    d = np.load(path, allow_pickle=True)
    return {k: d[k] for k in d.files}


def feature_sets(d):
    names = list(d["bs_names"])
    idx = lambda ns: [names.index(n) for n in ns if n in names]
    head = d["feats_hi"][:, 3:8]
    look = d["bs_hi"][:, idx(EYE_LOOK)] if d["bs_hi"].size else None
    lid = d["bs_hi"][:, idx(EYE_LID)] if d["bs_hi"].size else None
    sets = {
        "iris features @640x360 (current)": d["feats_lo"],
        "iris features @1280x720": d["feats_hi"],
    }
    if look is not None:
        sets["eyeLook blendshapes + head"] = np.hstack([look, head])
        sets["eyeLook + lids + head"] = np.hstack([look, lid, head])
        sets["iris@1280 + eyeLook + lids"] = np.hstack([d["feats_hi"], look, lid])
    return sets


def r2(x, y):
    if np.std(x) < 1e-12 or np.std(y) < 1e-12:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1] ** 2)


def _fit(X, Y, degree):
    m = GazeModel()
    if degree == 1:
        # linear: reuse GazeModel with squared terms disabled via tiny trick: fit on X only
        from sklearn.linear_model import RidgeCV

        mu, sd = X.mean(0), X.std(0)
        sd[sd < 1e-9] = 1
        reg = RidgeCV(alphas=(0.1, 1, 10, 100)).fit((X - mu) / sd, Y)
        return lambda Z: reg.predict((Z - mu) / sd)
    m.fit(X, Y)
    return m.predict_many


def lopo(X, Y, pid, degree=2):
    """Leave-one-point-out: per held-out dot, error of the median prediction (px)."""
    errs = []
    for p in np.unique(pid):
        tr, te = pid != p, pid == p
        if tr.sum() < 20 or te.sum() < 3:
            continue
        try:
            pred = _fit(X[tr], Y[tr], degree)(X[te])
        except Exception:
            continue
        errs.append(float(np.linalg.norm(np.median(pred, axis=0) - Y[te][0])))
    return np.array(errs)


def main():
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        files = sorted((config.CONFIG_DIR / "diagnostics").glob("gaze_record_*.npz"))
        if not files:
            print("No recordings found. Run tools/record_gaze_data.py first.")
            return 1
        path = files[-1]
    d = load(path)
    print(f"Recording: {path.name}   {len(d['t'])} samples")
    lay = {row[0]: row for row in d["layout"]}
    fw = np.median(d["face_w_hi"])
    raw = d["raw_hi"]
    eye_w = np.median(np.hypot(*(raw[:, 1] - raw[:, 0]).T))
    iris_d = np.median(np.hypot(*(raw[:, 5] - raw[:, 7]).T))
    tz = -np.median(d["feats_hi"][:, 7])
    print(f"Face width {fw:.0f}px @1280x720, eye width {eye_w:.1f}px, iris {iris_d:.1f}px, "
          f"MediaPipe head distance ~{tz:.0f} (cm, approx), brightness {np.mean(d['brightness']):.0f}/255")

    # How far does the iris actually travel inside the eye across each monitor?
    print("\nIris travel inside the eye (raw pixels @1280x720, left eye), per monitor:")
    for conn in np.unique(d["connector"]):
        sel = d["connector"] == conn
        pts = np.unique(d["point_index"][sel])
        cen = []
        for p in pts:
            s = sel & (d["point_index"] == p)
            iris = raw[s, 4] - (raw[s, 0] + raw[s, 1]) / 2
            cen.append(np.median(iris, axis=0))
        cen = np.array(cen)
        print(f"  {conn:8s} horizontal range {np.ptp(cen[:, 0]):5.2f}px  vertical range {np.ptp(cen[:, 1]):5.2f}px "
              f"(across {len(pts)} dots spanning the screen)")

    sets = feature_sets(d)
    print("\nHow strongly each signal follows the dot (R² with target x / y, within each monitor, best single feature):")
    for name, X in sets.items():
        rows = []
        for conn in np.unique(d["connector"]):
            sel = d["connector"] == conn
            tx, ty = d["target"][sel, 0], d["target"][sel, 1]
            bx = max(r2(X[sel, k], tx) for k in range(X.shape[1]))
            by = max(r2(X[sel, k], ty) for k in range(X.shape[1]))
            rows.append(f"{conn} x {bx:.2f} y {by:.2f}")
        print(f"  {name:34s} " + "   ".join(rows))

    print("\nLeave-one-point-out accuracy per monitor (median / worst dot error, px):")
    best = None
    for name, X in sets.items():
        parts, allerr = [], []
        for conn in np.unique(d["connector"]):
            sel = d["connector"] == conn
            for deg in (1, 2):
                e = lopo(X[sel], d["target"][sel], d["point_index"][sel], deg)
                if deg == 1:
                    e1 = e
            e2 = e
            e = e1 if np.median(e1) <= np.median(e2) else e2
            allerr.extend(e.tolist())
            parts.append(f"{conn} {np.median(e):4.0f}/{e.max():4.0f}")
        med = float(np.median(allerr))
        print(f"  {name:34s} " + "   ".join(parts))
        if best is None or med < best[1]:
            best = (name, med)
    print(f"\nBest signal: {best[0]}  (median {best[1]:.0f}px per held-out dot)")
    # drift: first vs repeated last point
    first, last = d["point_index"] == 0, d["point_index"] == d["point_index"].max()
    if first.any() and last.any():
        drift = np.linalg.norm(np.median(d["feats_hi"][first, :2], 0) - np.median(d["feats_hi"][last, :2], 0))
        print(f"Drift of iris features between first and repeated centre dot: {drift:.4f} (eye-width units)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
