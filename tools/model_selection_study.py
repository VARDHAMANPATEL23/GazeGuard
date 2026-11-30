#!/usr/bin/env python3
"""
Compare gaze-model variants on REAL saved calibration data with leave-one-dot-out
cross-validation (all samples of a dot held out together — the honest test).

    venv/bin/python tools/model_selection_study.py [calibration_*.npz ...]
"""
import glob
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import PolynomialFeatures

import config


def groups_of(Y):
    _, g = np.unique(np.round(np.asarray(Y, float) / 5.0), axis=0, return_inverse=True)
    return g.ravel()


def make(degree, alpha, cols):
    def fit(X, Y):
        Xs = X[:, cols]
        mu, sd = Xs.mean(0), Xs.std(0)
        sd[sd < 1e-9] = 1
        Z = (Xs - mu) / sd
        pf = PolynomialFeatures(degree, include_bias=False).fit(Z)
        r = Ridge(alpha=alpha).fit(pf.transform(Z), Y)
        return lambda Xn: r.predict(pf.transform((Xn[:, cols] - mu) / sd))
    return fit


def lodo(X, Y, g, fitter):
    errs = []
    for k in np.unique(g):
        tr, te = g != k, g == k
        pred = fitter(X[tr], Y[tr])(X[te])
        errs.append(np.linalg.norm(np.median(pred, 0) - Y[te][0]))
    return np.array(errs)


FEATS = {"all 8": list(range(8)), "eye+rot (u,v,ap,yaw,pitch)": [0, 1, 2, 3, 4],
         "eye only (u,v,ap)": [0, 1, 2], "u,v only": [0, 1]}


def main():
    files = sys.argv[1:] or sorted(glob.glob(str(config.CONFIG_DIR / "diagnostics" / "calibration_*.npz")))
    for f in files:
        d = np.load(f, allow_pickle=True)
        for conn in np.unique(d["connector"]):
            sel = d["connector"] == conn
            X, Y = d["X"][sel], d["local_px"][sel]
            g = groups_of(Y)
            print(f"\n{Path(f).name}  {conn}: {len(X)} samples, {len(np.unique(g))} dots")
            rows = []
            for fname, cols in FEATS.items():
                for deg in (1, 2):
                    for alpha in (0.1, 1, 10, 100, 1000):
                        e = lodo(X, Y, g, make(deg, alpha, cols))
                        rows.append((np.median(e), np.mean(e), fname, deg, alpha))
            rows.sort()
            for med, mean, fname, deg, alpha in rows[:8]:
                print(f"  median {med:5.0f}px  mean {mean:5.0f}px   {fname:28s} degree {deg}  alpha {alpha}")
            cur = [r for r in rows if r[2] == "all 8" and r[3] == 2 and r[4] == 0.1][0]
            print(f"  (current model ≈ all 8, degree 2, small alpha: median {cur[0]:.0f}px mean {cur[1]:.0f}px)")


if __name__ == "__main__":
    main()
