"""
Physical monitor arrangement: detection from eye data, physical-space mapping,
and the overlay never opening the clear zone on a physically distant monitor.

Scenario from a real setup: an external monitor (HDMI-1) sits physically to the
LEFT of the laptop (eDP-1) while GNOME's display settings place it on the RIGHT.
"""

import numpy as np
import pytest

from core.calibration import CalibrationProfile, CalibrationSession
from core.screens import Arrangement, Layout, Monitor, arrange
from synthetic_user import SyntheticUser, calibration_samples, user_layout
from ui.continuous_calibration_ui import build_validation_plan


def _train(side, arrangement, seed=0, mode="sweep"):
    layout = user_layout()
    user = SyntheticUser(layout, external_side=side, seed=seed)
    X, Y = calibration_samples(user, layout, mode=mode)
    s = CalibrationSession()
    s.X, s.Y = list(X), list(Y)
    mapper, _ = s.train(layout, arrangement)
    return layout, user, CalibrationProfile(mapper)


def _validation_errors(layout, user, prof):
    phys = prof.physical_layout(layout)
    errs = []
    for conn, p in build_validation_plan(layout.monitors):
        m, pm = layout.by_connector(conn), phys.by_connector(conn)
        tgt = np.array([pm.x + p[0] - m.x, pm.y + p[1] - m.y])
        for _ in range(8):
            pred = prof.predict(user.observe_logical(*p), layout)
            errs.append(1e4 if pred is None else np.hypot(*(np.array(pred) - tgt)))
    return np.array(errs)


@pytest.mark.parametrize("seed,mode", [(0, "sweep"), (1, "sweep"), (2, "fixation"), (3, "fixation")])
def test_detects_monitor_physically_left_despite_display_settings(seed, mode):
    _, _, prof = _train("left", "auto", seed, mode)
    assert prof.arrangement.axis == "x"
    assert prof.arrangement.order == ["HDMI-1", "eDP-1"]
    assert prof.arrangement.source == "auto"


def test_detection_agrees_with_display_when_settings_are_right():
    layout, _, prof = _train("right", "auto")
    assert prof.arrangement.order == ["eDP-1", "HDMI-1"]
    assert not prof.arrangement.differs_from_display(layout)


def test_physical_mapping_beats_display_mapping_for_swapped_monitors():
    layout, user, auto = _train("left", "auto")
    _, _, display = _train("left", "display")
    e_auto = _validation_errors(layout, user, auto)
    e_disp = _validation_errors(layout, user, display)
    assert np.median(e_auto) < 180
    assert np.percentile(e_auto, 90) < 0.5 * np.percentile(e_disp, 90)


def test_manual_arrangement_spec():
    layout = user_layout()
    a = Arrangement.parse("x:HDMI-1,eDP-1", layout)
    assert a.order == ["HDMI-1", "eDP-1"] and a.source == "manual"
    assert Arrangement.parse("display", layout).order == ["eDP-1", "HDMI-1"]


def test_vertical_stack_detected():
    """Monitor physically ABOVE the laptop, while display settings put it on the right."""
    layout = user_layout()

    class Above(SyntheticUser):
        def point_3d(self, connector, lx, ly):
            p = super().point_3d("eDP-1", lx, ly)
            if connector == "HDMI-1":
                p = p + np.array([0.0, 260.0, 40.0])
            return p

    user = Above(layout, seed=4)
    X, Y = calibration_samples(user, layout)
    s = CalibrationSession()
    s.X, s.Y = list(X), list(Y)
    mapper, _ = s.train(layout, "auto")
    assert mapper.arrangement.axis == "y"
    assert mapper.arrangement.order == ["HDMI-1", "eDP-1"]


def test_physical_layout_places_monitors_by_arrangement():
    layout = user_layout()
    phys = arrange(layout, Arrangement("x", ["HDMI-1", "eDP-1"]), "px")
    assert phys.by_connector("HDMI-1").x == 0 and phys.by_connector("eDP-1").x == 1920
    mm = arrange(layout, Arrangement("x", ["HDMI-1", "eDP-1"]), "mm")
    assert mm.by_connector("eDP-1").x == pytest.approx(480, abs=1)


def test_overlay_never_spills_onto_physically_distant_monitor():
    """
    Looking at the LEFT edge of HDMI-1 (physically leftmost): in GNOME's layout that
    edge touches eDP-1's right edge, but eDP-1 is physically far away → no clear zone there.
    """
    from overlay.focus_region import make_spec, mask_alpha_at

    layout = user_layout()
    phys = arrange(layout, Arrangement("x", ["HDMI-1", "eDP-1"]), "px")
    gaze = (phys.by_connector("HDMI-1").x + 10, 540)  # physical coords
    spec = make_spec("circle", 300, "small_sharp", 1.0)
    edp = phys.by_connector("eDP-1")
    lx, ly = gaze[0] - edp.x, gaze[1] - edp.y
    assert mask_alpha_at(spec, lx, ly, 1920, 1080, 1915, 540) == 1.0  # eDP right edge stays masked
    hd = phys.by_connector("HDMI-1")
    assert mask_alpha_at(spec, gaze[0] - hd.x, 540, 1920, 1080, 12, 540) == 0.0


def test_profile_survives_monitor_being_moved_in_display_settings():
    """User later fixes GNOME's arrangement: the calibrated physical arrangement still applies."""
    layout, user, prof = _train("left", "auto")
    fixed = Layout([Monitor("HDMI-1", 0, 0, 1920, 1080, width_mm=480, height_mm=260),
                    Monitor("eDP-1", 1920, 0, 1920, 1080, width_mm=310, height_mm=170)])
    assert prof.physical_layout(fixed).signature() == prof.physical_layout(layout).signature()
