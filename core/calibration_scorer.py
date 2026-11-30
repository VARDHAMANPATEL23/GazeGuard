"""
Calibration quality scoring (spec §14).

Validation points are shown *after* the model is trained, so the error
reported here is an honest out-of-sample estimate, not training error.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).parent.parent))
import config


def euclidean_distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def classify_error(err_px):
    if err_px < config.SCORE_GREEN_PX:
        return "green"
    if err_px < config.SCORE_YELLOW_PX:
        return "yellow"
    return "red"


def overall_label(colors):
    n = len(colors)
    if n == 0:
        return "Unknown"
    g = colors.count("green")
    r = colors.count("red")
    if g == n:
        return "Excellent"
    if r == 0 and g >= 0.75 * n:
        return "Good"
    if g >= 0.5 * n:
        return "Fair"
    return "Poor"


def score_points(points):
    """
    points: list of dicts {"target": (x, y), "predictions": [(x, y), ...], "monitor": str}
    Returns a JSON-serialisable quality report.
    """
    per_point = []
    all_err = []
    for p in points:
        preds = np.asarray(p.get("predictions") or [], float)
        if len(preds) == 0:
            per_point.append({"target": list(p["target"]), "monitor": p.get("monitor"),
                              "error": None, "color": "red", "spread": None})
            continue
        center = np.median(preds, axis=0)
        err = euclidean_distance(center, p["target"])
        spread = float(np.median(np.linalg.norm(preds - center, axis=1)))
        errs = np.linalg.norm(preds - np.asarray(p["target"], float), axis=1)
        all_err.extend(errs.tolist())
        per_point.append({
            "target": [float(v) for v in p["target"]],
            "monitor": p.get("monitor"),
            "predicted": [float(center[0]), float(center[1])],
            "error": float(err),
            "spread": spread,
            "color": classify_error(err),
        })

    colors = [pp["color"] for pp in per_point]
    valid = [pp["error"] for pp in per_point if pp["error"] is not None]
    report = {
        "per_point": per_point,
        "mean_error": float(np.mean(valid)) if valid else None,
        "label": overall_label(colors),
    }
    if all_err:
        p90 = float(np.percentile(all_err, 90))
        report["p90_error"] = p90
        # Clear zone diameter that still contains the true gaze point ~90% of the time.
        size = 2.0 * p90 + 80.0
        report["recommended_focus_size"] = int(
            min(max(size, config.FOCUS_SIZE_MIN), config.FOCUS_SIZE_MAX)
        )
    return report


def weak_points(report):
    return [i for i, p in enumerate(report.get("per_point", [])) if p["color"] != "green"]
