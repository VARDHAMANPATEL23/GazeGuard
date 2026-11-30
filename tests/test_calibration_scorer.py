"""Calibration quality scoring (spec §14)."""

import config
from core.calibration_scorer import classify_error, overall_label, score_points, weak_points


def test_thresholds():
    assert classify_error(config.SCORE_GREEN_PX - 1) == "green"
    assert classify_error(config.SCORE_GREEN_PX + 1) == "yellow"
    assert classify_error(config.SCORE_YELLOW_PX + 1) == "red"


def test_overall_labels():
    assert overall_label(["green"] * 10) == "Excellent"
    assert overall_label(["green"] * 8 + ["yellow"] * 2) == "Good"
    assert overall_label(["green"] * 5 + ["red"] * 5) == "Fair"
    assert overall_label(["green"] * 2 + ["red"] * 8) == "Poor"


def test_score_points_known_errors():
    mid = (config.SCORE_GREEN_PX + config.SCORE_YELLOW_PX) // 2
    far = config.SCORE_YELLOW_PX + 50
    pts = [
        {"target": (100, 100), "predictions": [(110, 100)] * 10, "monitor": "A"},
        {"target": (500, 500), "predictions": [(500 + mid, 500)] * 10, "monitor": "A"},
        {"target": (900, 900), "predictions": [(900, 900 + far)] * 10, "monitor": "B"},
        {"target": (50, 50), "predictions": [], "monitor": "B"},
    ]
    r = score_points(pts)
    errs = [p["error"] for p in r["per_point"]]
    assert errs[:3] == [10.0, float(mid), float(far)] and errs[3] is None
    assert [p["color"] for p in r["per_point"]] == ["green", "yellow", "red", "red"]
    assert weak_points(r) == [1, 2, 3]
    assert config.FOCUS_SIZE_MIN <= r["recommended_focus_size"] <= config.FOCUS_SIZE_MAX


def test_recommended_size_grows_with_error():
    good = score_points([{"target": (0, 0), "predictions": [(20, 0)] * 20}])
    bad = score_points([{"target": (0, 0), "predictions": [(200, 0)] * 20}])
    assert bad["recommended_focus_size"] > good["recommended_focus_size"]
