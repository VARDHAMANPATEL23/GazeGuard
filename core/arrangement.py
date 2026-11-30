"""
Detect the *physical* monitor arrangement from calibration eye data.

During calibration every sample is known to be on a particular monitor at a
particular local position. Within each monitor we learn which direction in
(standardised) feature space corresponds to "looking further right" and
"looking further down". Averaged over monitors this gives a monitor-independent
"rightward" and "downward" direction. Projecting each monitor's samples onto
those directions tells us where the monitor really sits relative to the
others — regardless of what GNOME's display settings claim.

Separations are expressed in "monitor widths/heights" so the decision does not
depend on feature units: two side-by-side monitors are ~1 width apart on the
horizontal axis and ~0 apart vertically.
"""

from __future__ import annotations

import numpy as np

from core.screens import Arrangement, Layout

MIN_SAMPLES_PER_MONITOR = 40
MIN_SEPARATION = 0.35  # in monitor widths/heights; below this we cannot tell


def _fit_direction(Z, t):
    """Least-squares direction w with Z @ w ≈ t (centred). Returns (unit w, slope of projection per unit t)."""
    Zc = Z - Z.mean(axis=0)
    tc = t - t.mean()
    w, *_ = np.linalg.lstsq(Zc, tc, rcond=None)
    n = np.linalg.norm(w)
    if n < 1e-12:
        return None, 0.0
    w = w / n
    proj = Zc @ w
    slope = float(np.polyfit(tc, proj, 1)[0]) if np.std(tc) > 1e-9 else 0.0
    return w, slope


def detect_arrangement(X, connectors, local_norm, layout: Layout) -> Arrangement:
    """
    X:          (N, F) gaze features
    connectors: (N,) monitor connector of each sample's target
    local_norm: (N, 2) target position inside its monitor, 0..1
    """
    X = np.asarray(X, float)
    connectors = np.asarray(connectors)
    local_norm = np.asarray(local_norm, float)
    display = Arrangement.from_display(layout)
    names = [m.connector for m in layout.monitors
             if (connectors == m.connector).sum() >= MIN_SAMPLES_PER_MONITOR]
    if len(names) < 2:
        return display

    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd[sd < 1e-9] = 1.0
    Z = (X - mu) / sd

    dirs = {"x": [], "y": []}
    for name in names:
        sel = connectors == name
        for k, axis in enumerate(("x", "y")):
            w, slope = _fit_direction(Z[sel], local_norm[sel, k])
            if w is not None and slope > 0:
                dirs[axis].append(w)
    if not dirs["x"] or not dirs["y"]:
        return display

    result = {}
    for k, axis in enumerate(("x", "y")):
        d = np.mean(dirs[axis], axis=0)
        d /= np.linalg.norm(d)
        centres, spans = {}, []
        for name in names:
            sel = connectors == name
            proj = Z[sel] @ d
            t = local_norm[sel, k]
            slope, intercept = np.polyfit(t, proj, 1)
            centres[name] = slope * 0.5 + intercept  # projection at the monitor's middle
            spans.append(abs(slope))
        result[axis] = (centres, float(np.median(spans)) or 1.0)

    cx, span_x = result["x"]
    cy, span_y = result["y"]
    # Separation of the extreme monitors in monitor widths / heights
    sep_x = (max(cx.values()) - min(cx.values())) / span_x
    sep_y = (max(cy.values()) - min(cy.values())) / span_y
    if max(sep_x, sep_y) < MIN_SEPARATION:
        return display
    axis = "x" if sep_x >= sep_y else "y"
    centres = cx if axis == "x" else cy
    order = sorted(names, key=lambda n: centres[n])
    order += [m.connector for m in layout.monitors if m.connector not in order]
    sep = sep_x if axis == "x" else sep_y
    other = sep_y if axis == "x" else sep_x
    confidence = float(np.clip((sep - other) / max(sep, 1e-9), 0.0, 1.0))
    return Arrangement(axis, order, "auto", confidence)
