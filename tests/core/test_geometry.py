"""roi_coords encoding and margin crop rules (tasks 1.2, 4.7)."""

import pytest

from ichthyoflow.core.geometry import (
    canonical_crop_avg10,
    decode_roi_coords,
    encode_roi_coords,
    resolve_margin_crop,
    resolve_margin_pixels,
)
from ichthyoflow.schemas.catalogue import BoundingBox, MarginMode, ResolvedMargin


def box(x1, y1, x2, y2):
    return BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)


# --- roi_coords -------------------------------------------------------------


def test_spec_example_encodes_to_agreed_value():
    assert encode_roi_coords(box(9814, 960, 10197, 1288)) == "265603c027d50508"


@pytest.mark.parametrize(
    "b",
    [box(0, 0, 1, 1), box(0, 0, 0xFFFF, 0xFFFF), box(23303, 22500, 23304, 22501)],
)
def test_round_trip_at_bounds(b):
    coords = encode_roi_coords(b)
    assert len(coords) == 16
    assert decode_roi_coords(coords) == b


def test_equivalent_crop_gives_one_key():
    assert encode_roi_coords(box(1, 2, 3, 4)) == encode_roi_coords(box(1, 2, 3, 4))


def test_coordinate_beyond_four_hex_digits_is_rejected():
    with pytest.raises(ValueError):
        encode_roi_coords(box(0, 0, 0x10000, 10))


@pytest.mark.parametrize("bad", ["265603c027d5050", "265603C027D50508", "zzzz03c027d50508", "0000000000000000"])
def test_malformed_roi_coords_are_rejected(bad):
    with pytest.raises(ValueError):
        decode_roi_coords(bad)


# --- margins (task 4.7) -----------------------------------------------------


def test_default_box_hwavg_fraction_matches_spec_examples():
    # (100, 60, 200, 120): w=100, h=60 -> q = 0.1 * 160 / 4 = 4
    crop, resolved = resolve_margin_crop(box(100, 60, 200, 120), 10_000, 10_000)
    assert crop == box(96, 56, 204, 124)
    assert resolved == ResolvedMargin(top=4, right=4, bottom=4, left=4)
    assert canonical_crop_avg10(box(100, 60, 200, 120), 10_000, 10_000) == crop


def test_padding_is_clipped_at_the_fullframe_edge_and_records_uneven_resolved_pixels():
    crop, resolved = resolve_margin_crop(box(2, 10, 102, 70), 10_000, 10_000)
    assert crop == box(0, 6, 106, 74)
    assert resolved == ResolvedMargin(top=4, right=4, bottom=4, left=2)


def test_padding_is_clipped_at_the_far_edge():
    crop, resolved = resolve_margin_crop(box(100, 60, 200, 120), 202, 121)
    assert crop == box(96, 56, 202, 121)
    assert resolved == ResolvedMargin(top=4, right=2, bottom=1, left=4)


def test_half_pixel_padding_rounds_up():
    # w + h = 20 -> q = 0.5 -> rounds up to 1
    assert canonical_crop_avg10(box(10, 10, 20, 20), 100, 100) == box(9, 9, 21, 21)
    # w + h = 19 -> q = 0.475 -> rounds down to 0
    assert canonical_crop_avg10(box(10, 10, 20, 19), 100, 100) == box(10, 10, 20, 19)


def test_mask_hwavg_fraction_pads_mbox():
    roi_box = box(100, 60, 200, 120)
    mbox = box(110, 70, 190, 110)  # w_m=80, h_m=40 -> q = 0.1 * 120 / 4 = 3
    crop, resolved = resolve_margin_crop(
        roi_box, 10_000, 10_000, margin=0.1, margin_mode=MarginMode.MASK_HWAVG_FRACTION, mbox=mbox
    )
    assert crop == box(107, 67, 193, 113)
    assert resolved == ResolvedMargin(top=3, right=3, bottom=3, left=3)

    with pytest.raises(ValueError, match="mbox"):
        resolve_margin_crop(roi_box, 10_000, 10_000, margin=0.1, margin_mode=MarginMode.MASK_HWAVG_FRACTION)


def test_pixels_margin_accepts_integers_and_rejects_fractional_values():
    assert resolve_margin_pixels(5, MarginMode.PIXELS) == 5
    assert resolve_margin_pixels(5.0, MarginMode.PIXELS) == 5
    crop, resolved = resolve_margin_crop(box(10, 10, 20, 20), 100, 100, margin=3, margin_mode=MarginMode.PIXELS)
    assert crop == box(7, 7, 23, 23)
    assert resolved == ResolvedMargin(top=3, right=3, bottom=3, left=3)

    with pytest.raises(ValueError, match="whole-number"):
        resolve_margin_pixels(2.5, MarginMode.PIXELS)


def test_box_outside_fullframe_is_rejected():
    with pytest.raises(ValueError):
        canonical_crop_avg10(box(0, 0, 50, 50), 40, 40)
