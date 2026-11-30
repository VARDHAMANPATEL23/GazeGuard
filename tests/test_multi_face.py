"""Debounced bystander detection."""

from core.multi_face import MultiFaceGuard


def test_single_glitch_frame_does_not_trigger():
    g = MultiFaceGuard(trigger_frames=4, release_seconds=1.0)
    assert g.update(2, 0.0) is False
    assert g.update(1, 0.03) is False


def test_persistent_second_face_triggers_and_releases_after_hold():
    g = MultiFaceGuard(trigger_frames=4, release_seconds=1.0)
    for i in range(4):
        g.update(2, i * 0.033)
    assert g.active
    assert g.update(1, 0.5) is True  # held
    assert g.update(1, 1.2) is False  # released
