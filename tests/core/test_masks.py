"""Mask geometry: COCO RLE over the tight fullframe box, and mask identity
(spec: mask-geometry-contracts)."""

import hashlib

import numpy as np
import pycocotools.mask as coco
import pytest

from ichthyoflow.core.masks import MaskGeometry, from_bitmap, from_coco_rle, mask_sha256
from ichthyoflow.schemas.catalogue import BoundingBox

FFID = "TN449-3GC__104-106cm__N1of1_Z200"

# non-square and asymmetric, so a transpose or flip would be caught
SHAPE = np.array(
    [
        [0, 1, 1, 0, 0],
        [0, 1, 0, 0, 0],
        [1, 1, 1, 1, 0],
    ],
    dtype=bool,
)


def padded(bitmap, top=2, left=3, bottom=4, right=1):
    return np.pad(bitmap, ((top, bottom), (left, right)))


# --- tight box ----------------------------------------------------------------

def test_mbox_is_the_tight_box_in_fullframe_coordinates():
    # bitmap placed at fullframe (100, 50), with empty margins around the shape
    geom = from_bitmap(FFID, padded(SHAPE), origin=(100, 50))
    # shape occupies rows 2..4, cols 3..6 of the padded array; last column is empty
    assert geom.mbox == BoundingBox(x1=103, y1=52, x2=107, y2=55)


def test_tight_box_has_set_pixels_on_every_edge():
    bitmap = geom_bitmap = from_bitmap(FFID, padded(SHAPE)).decode()
    assert bitmap[0].any() and bitmap[-1].any() and bitmap[:, 0].any() and bitmap[:, -1].any()
    assert geom_bitmap.shape == (3, 4)


def test_empty_mask_is_rejected():
    with pytest.raises(ValueError, match="empty"):
        from_bitmap(FFID, np.zeros((4, 4), dtype=bool))


def test_bitmap_must_be_two_dimensional():
    with pytest.raises(ValueError):
        from_bitmap(FFID, np.ones((2, 2, 3), dtype=bool))


def test_nonzero_values_count_as_set():
    assert from_bitmap(FFID, SHAPE.astype(np.uint8) * 255) == from_bitmap(FFID, SHAPE)


# --- COCO RLE encoding ----------------------------------------------------------

def test_geometry_decodes_losslessly():
    geom = from_bitmap(FFID, padded(SHAPE), origin=(7, 9))
    assert np.array_equal(geom.decode(), SHAPE[:, :4])  # tight-boxed: empty last column dropped


def test_rle_is_the_pycocotools_compressed_string():
    geom = from_bitmap(FFID, SHAPE[:, :4])
    expected = coco.encode(np.asfortranarray(SHAPE[:, :4].astype(np.uint8)))["counts"].decode("ascii")
    assert isinstance(geom.rle, str) and geom.rle == expected


def test_random_masks_round_trip():
    rng = np.random.default_rng(0)
    for _ in range(200):
        h, w = rng.integers(1, 40, size=2)
        bitmap = rng.random((h, w)) < rng.random()
        if not bitmap.any():
            continue
        geom = from_bitmap(FFID, bitmap, origin=(int(rng.integers(0, 5000)), int(rng.integers(0, 5000))))
        rows, cols = np.flatnonzero(bitmap.any(1)), np.flatnonzero(bitmap.any(0))
        tight = bitmap[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1]
        assert np.array_equal(geom.decode(), tight)
        assert geom.area_px == int(bitmap.sum())


def test_stored_geometry_must_match_its_box():
    geom = from_bitmap(FFID, SHAPE[:, :4])
    wrong_box = BoundingBox(x1=0, y1=0, x2=3, y2=3)
    with pytest.raises(ValueError):
        MaskGeometry(ffid=FFID, mbox=wrong_box, rle=geom.rle)


def test_stored_geometry_must_be_tight():
    loose = np.pad(SHAPE[:, :4], 1)
    rle = coco.encode(np.asfortranarray(loose.astype(np.uint8)))["counts"].decode("ascii")
    with pytest.raises(ValueError, match="tight"):
        MaskGeometry(ffid=FFID, mbox=BoundingBox(x1=0, y1=0, x2=6, y2=5), rle=rle)


# --- normalizing COCO inputs (part of 4a.1b) --------------------------------------

def test_uncompressed_integer_list_rle_is_normalized():
    h, w = SHAPE.shape
    # column-major runs starting with background, as an integer list
    flat = SHAPE.T.ravel().astype(int)
    runs, current, count = [], 0, 0
    for v in flat:
        if v == current:
            count += 1
        else:
            runs.append(count)
            current, count = v, 1
    runs.append(count)
    geom = from_coco_rle(FFID, {"size": [h, w], "counts": runs})
    assert geom == from_bitmap(FFID, SHAPE)


def test_full_image_rle_is_reboxed():
    full = padded(SHAPE, top=10, left=20, bottom=5, right=8)
    rle = coco.encode(np.asfortranarray(full.astype(np.uint8)))
    geom = from_coco_rle(FFID, rle)  # bytes counts, as pycocotools returns them
    assert geom.mbox == BoundingBox(x1=20, y1=10, x2=24, y2=13)
    assert geom == from_bitmap(FFID, full)


def test_chip_rle_is_offset_by_the_chip_origin():
    rle = coco.encode(np.asfortranarray(padded(SHAPE).astype(np.uint8)))
    rle["counts"] = rle["counts"].decode("ascii")  # str counts, as in COCO JSON
    geom = from_coco_rle(FFID, rle, origin=(1000, 2000))
    assert (geom.mbox.x1, geom.mbox.y1) == (1003, 2002)


# --- mask identity -----------------------------------------------------------------

def test_mask_sha256_is_sha256_of_the_canonical_string():
    geom = from_bitmap(FFID, SHAPE, origin=(100, 50))
    b = geom.mbox
    canonical = f"coco_rle:v1|{FFID}|{b.x1}|{b.y1}|{b.x2}|{b.y2}|{geom.rle}"
    assert geom.mask_sha256 == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert geom.mask_sha256 == mask_sha256(FFID, b, geom.rle)
    assert geom.mask_hash == geom.mask_sha256[:8]


def test_identical_bitmaps_from_different_sources_share_identity():
    # "inference" gives a chip-sized bitmap; "Label Studio" gives a full-image RLE
    inference = from_bitmap(FFID, padded(SHAPE), origin=(500, 400))
    full = np.zeros((600, 700), dtype=bool)
    full[402:405, 503:507] = SHAPE[:, :4]
    imported = from_coco_rle(FFID, coco.encode(np.asfortranarray(full.astype(np.uint8))))
    assert inference.mask_sha256 == imported.mask_sha256


def test_identity_is_independent_of_any_roi_box():
    # mask geometry takes no ROI box or roi_coords at all, so a bbox edit cannot change it
    a = from_bitmap(FFID, padded(SHAPE, top=0, left=0), origin=(100, 50))
    b = from_bitmap(FFID, padded(SHAPE, top=9, left=9), origin=(91, 41))
    assert a.mask_sha256 == b.mask_sha256


def test_transpose_has_a_different_identity():
    assert from_bitmap(FFID, SHAPE).mask_sha256 != from_bitmap(FFID, SHAPE.T).mask_sha256


def test_position_and_ffid_are_part_of_identity():
    base = from_bitmap(FFID, SHAPE, origin=(10, 10))
    assert base.mask_sha256 != from_bitmap(FFID, SHAPE, origin=(11, 10)).mask_sha256
    assert base.mask_sha256 != from_bitmap(f"{FFID}x", SHAPE, origin=(10, 10)).mask_sha256


# --- golden values: mask_sha256 depends on the exact RLE string -------------------
# If pycocotools ever changes its output, or is replaced, these must still pass;
# otherwise every stored mask_sha256 would silently stop matching.

def test_golden_rle_and_mask_sha256():
    # column-major runs [2, 5, 1, 1, 2, 1]; COCO string: first three plain, then
    # deltas from two back (-4, 1, 0), each in 6-bit chunks + 48 -> "251L10"
    geom = from_bitmap(FFID, SHAPE[:, :4], origin=(100, 50))
    assert geom.rle == "251L10"
    assert geom.mask_sha256 == "89205fc024ad9ffd90c4eff9d5b07c67c34d08be393d7a7cd8eb094d5e6a1b1b"


def test_golden_rle_with_multi_chunk_runs_and_a_hole():
    big = np.zeros((300, 200), dtype=bool)
    big[20:280, 30:170] = True
    big[100:150, 60:90] = False  # interior hole: inexpressible as one COCO polygon
    assert from_bitmap("F", big).rle == (
        "0Xf7b1Z`H000000000000000000000000000000000000000000000000000000000`Wd0"
    )
