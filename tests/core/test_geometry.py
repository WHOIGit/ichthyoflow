"""roi_coords encoding and the avg10 canonical crop (spec: pipeline-data-contracts)."""

import pytest

from ichthyoflow.core.geometry import canonical_crop_avg10, decode_roi_coords, encode_roi_coords
from ichthyoflow.schemas.catalogue import BoundingBox


def box(x1, y1, x2, y2):
    return BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2)


# --- roi_coords -------------------------------------------------------------

def test_spec_example_encodes_to_agreed_value():
    # S3-STRUCTURE.md: (9814, 960, 10197, 1288) -> "265603c027d50508"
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
    # too short, uppercase, non-hex, zero-area box
    with pytest.raises(ValueError):
        decode_roi_coords(bad)


# --- avg10 canonical crop ---------------------------------------------------

def test_padding_averages_ten_percent_of_width_and_height():
    assert canonical_crop_avg10(box(100, 60, 200, 120), 10_000, 10_000) == box(96, 56, 204, 124)


def test_padding_is_clipped_at_the_fullframe_edge():
    assert canonical_crop_avg10(box(2, 10, 102, 70), 10_000, 10_000) == box(0, 6, 106, 74)


def test_padding_is_clipped_at_the_far_edge():
    assert canonical_crop_avg10(box(100, 60, 200, 120), 202, 121) == box(96, 56, 202, 121)


def test_half_pixel_padding_rounds_up():
    # w + h = 20 -> q = 0.5 -> rounds up to 1
    assert canonical_crop_avg10(box(10, 10, 20, 20), 100, 100) == box(9, 9, 21, 21)
    # w + h = 19 -> q = 0.475 -> rounds down to 0
    assert canonical_crop_avg10(box(10, 10, 20, 19), 100, 100) == box(10, 10, 20, 19)


def test_box_outside_fullframe_is_rejected():
    with pytest.raises(ValueError):
        canonical_crop_avg10(box(0, 0, 50, 50), 40, 40)
