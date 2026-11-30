"""Privacy mask geometry: the clear zone is clear, everything else is masked."""

import pytest

from overlay.focus_region import layout_pieces, make_spec, mask_alpha_at, sprite_alpha

W, H = 1920, 1080


@pytest.mark.parametrize("shape", ["circle", "rectangle"])
@pytest.mark.parametrize("zone", ["small_sharp", "large_soft"])
def test_clear_at_gaze_masked_far_away(shape, zone):
    spec = make_spec(shape, 300, zone, 0.975)
    assert mask_alpha_at(spec, 800, 500, W, H, 800, 500) == pytest.approx(0.0)
    assert mask_alpha_at(spec, 800, 500, W, H, 800 + 120, 500) == pytest.approx(0.0)
    assert mask_alpha_at(spec, 800, 500, W, H, 1700, 100) == pytest.approx(0.975)
    assert mask_alpha_at(spec, 800, 500, W, H, 10, 1070) == pytest.approx(0.975)


def test_feather_is_monotonic():
    spec = make_spec("circle", 200, "large_soft", 1.0)
    a = sprite_alpha(spec)
    row = a[a.shape[0] // 2, a.shape[1] // 2:]
    assert all(row[i] <= row[i + 1] + 1e-9 for i in range(len(row) - 1))
    assert row[0] == 0.0 and row[-1] > 0.99


def test_strip_spans_full_width():
    spec = make_spec("strip", 120, "small_sharp", 1.0, monitor_width=W)
    for x in (0, 960, 1919):
        assert mask_alpha_at(spec, 300, 600, W, H, x, 600) == 0.0
        assert mask_alpha_at(spec, 300, 600, W, H, x, 300) == 1.0


def test_pieces_tile_the_window_exactly():
    spec = make_spec("circle", 300, "large_soft", 1.0)
    for gx, gy in [(960, 540), (10, 10), (1915, 1075), (-50, 500), (2100, 500)]:
        sprite, rects = layout_pieces(spec, gx, gy, W, H)
        area = sum(r[2] * r[3] for r in rects)
        if sprite:
            sx, sy, sw, sh = sprite
            area += (min(W, sx + sw) - max(0, sx)) * (min(H, sy + sh) - max(0, sy))
        assert area == pytest.approx(W * H)


def test_gaze_on_neighbour_monitor_edge_clears_this_edge():
    """Gaze 30px into the next monitor: the left edge of that monitor and the right
    edge of this one are both inside the clear zone (zone straddles the border)."""
    spec = make_spec("circle", 300, "small_sharp", 1.0)
    # this monitor is eDP-1 (0..1920); gaze at global x=1950 → local 1950
    assert mask_alpha_at(spec, 1950, 540, W, H, 1915, 540) == 0.0
    # on HDMI-1 the same gaze is local x=30
    assert mask_alpha_at(spec, 30, 540, W, H, 5, 540) == 0.0


def test_gaze_far_off_window_masks_everything():
    spec = make_spec("circle", 300, "small_sharp", 1.0)
    sprite, rects = layout_pieces(spec, 5000, 540, W, H)
    assert sprite is None and rects == [(0.0, 0.0, float(W), float(H))]
