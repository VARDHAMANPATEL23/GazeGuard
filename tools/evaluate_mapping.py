#!/usr/bin/env python3
"""
Compare gaze-mapping strategies on a synthetic user with a realistic physical
setup (see tests/synthetic_user.py). Prints validation error per strategy.

    venv/bin/python tools/evaluate_mapping.py [--side left|right] [--seeds 5]
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("GAZEGUARD_CONFIG_DIR", tempfile.mkdtemp(prefix="gg-eval-"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import numpy as np

from core.calibration import CalibrationProfile, CalibrationSession, GazeModel
from synthetic_user import SyntheticUser, calibration_samples, user_layout
from ui.continuous_calibration_ui import build_validation_plan


def session_from(X, Y):
    s = CalibrationSession()
    s.X, s.Y = list(X), list(Y)
    return s


def evaluate(side, seed):
    layout = user_layout()
    user = SyntheticUser(layout, external_side=side, seed=seed)
    X, Y = calibration_samples(user, layout)
    val = []
    for conn, p in build_validation_plan(layout.monitors):
        for _ in range(12):
            val.append((conn, p, user.observe_logical(*p)))

    results = {}
    # 1) previous build: one polynomial on GNOME's logical pixel layout
    old = GazeModel()
    old.fit(X, np.array(Y))
    errs = [np.hypot(*(np.array(old.predict(f)) - np.array(p))) for _, p, f in val]
    results["old: single model, display layout"] = (errs, "display")

    # 2) new mapper trusting display settings, 3) new mapper with auto-detected physical arrangement
    for name, arr in (("new: per-monitor, display layout", "display"),
                      ("new: per-monitor, AUTO physical", "auto")):
        mapper, _ = session_from(X, Y).train(layout, arr)
        prof = CalibrationProfile(mapper)
        phys = prof.physical_layout(layout)
        errs = []
        for conn, p, f in val:
            m = layout.by_connector(conn)
            pm = phys.by_connector(conn)
            tgt = (pm.x + p[0] - m.x, pm.y + p[1] - m.y)
            pred = prof.predict(f, layout)
            errs.append(9999.0 if pred is None else float(np.hypot(pred[0] - tgt[0], pred[1] - tgt[1])))
        results[name] = (errs, mapper.arrangement.describe())
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", default="left", choices=("left", "right"))
    ap.add_argument("--seeds", type=int, default=5)
    a = ap.parse_args()
    agg = {}
    arrs = {}
    for seed in range(a.seeds):
        for k, (errs, arr) in evaluate(a.side, seed).items():
            agg.setdefault(k, []).extend(errs)
            arrs.setdefault(k, set()).add(arr)
    print(f"External monitor physically on the {a.side.upper()}; display settings: HDMI-1 on the RIGHT")
    print(f"{'strategy':38s} {'median':>7s} {'mean':>7s} {'p90':>7s}  arrangement")
    for k, e in agg.items():
        e = np.array(e)
        print(f"{k:38s} {np.median(e):6.0f}px {e.mean():6.0f}px {np.percentile(e, 90):6.0f}px  {' / '.join(sorted(arrs[k]))}")


if __name__ == "__main__":
    main()
