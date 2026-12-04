"""S3 key builders (spec: pipeline-data-contracts, storage requirements)."""

import pytest

from ichthyoflow.core import keys
from ichthyoflow.schemas.catalogue import BoundingBox

SITE = "TN449-3GC"
SSID = "TN449-3GC__104-106cm__N1of1"
FFID = f"{SSID}_Z200"
ROIID = f"{FFID}__roi00001"
BOX = BoundingBox(x1=9814, y1=960, x2=10197, y2=1288)
MASK_SHA = "a1b2c3d4" + "0" * 56


def test_fullframe_keys_are_flat_beneath_the_site():
    assert keys.fullframe_fullres(SITE, FFID) == f"fullframe_fullres/{SITE}/{FFID}.png"
    assert keys.fullframe_heightmap(SITE, FFID) == f"fullframe_heightmaps/{SITE}/{FFID}.heightmap.npz"
    assert keys.fullframe_labelstudio(SITE, FFID) == f"fullframe_labelstudio/{SITE}/{FFID}.labelstudio.webp"
    assert keys.fullframe_annotated(SITE, FFID) == f"fullframe_annotated/{SITE}/{FFID}.annotated.jpg"


def test_two_image_versions_coexist():
    assert keys.fullframe_fullres(SITE, f"{SSID}_Z150") != keys.fullframe_fullres(SITE, FFID)


def test_canonical_chip_key_matches_spec_example():
    assert keys.canonical_roi_product(SITE, SSID, ROIID, "chip") == (
        "roi_chips/TN449-3GC/TN449-3GC__104-106cm__N1of1/"
        "TN449-3GC__104-106cm__N1of1_Z200__roi00001.chip.png"
    )


def test_canonical_products_use_fixed_suffixes():
    got = {p: keys.canonical_roi_product(SITE, SSID, ROIID, p) for p in keys.CANONICAL_PRODUCTS}
    base = f"{SITE}/{SSID}/{ROIID}"
    assert got == {
        "chip": f"roi_chips/{base}.chip.png",
        "mask": f"roi_masks/{base}.mask.png",
        "masked": f"roi_masked/{base}.masked.png",
        "heightmap_masked": f"roi_heightmap_masked/{base}.heightmap_masked.csv",
        "heightmap": f"roi_heightmap_arrays/{base}.heightmap.csv",
    }


def test_canonical_key_rejects_roiid_from_another_ssid():
    with pytest.raises(ValueError):
        keys.canonical_roi_product(SITE, "TN449-3GC__4-6cm__N1of2", ROIID, "chip")


def test_staging_chip_key_matches_spec_example():
    assert keys.staging_product(SITE, ROIID, BOX, "chip", renderer_version=1) == (
        "roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/chip.png"
    )


def test_staging_key_defaults_to_current_renderer_version():
    from ichthyoflow.core.rendering import RENDERER_VERSION

    assert keys.staging_product(SITE, ROIID, BOX, "chip").startswith(f"roi_staging/v{RENDERER_VERSION}/")


def test_staged_ffid_is_the_directory_after_site():
    parts = keys.staging_product(SITE, ROIID, BOX, "chip", renderer_version=1).split("/")
    assert parts[3] == FFID


def test_mask_key_extends_the_staging_chip_directory():
    assert keys.staging_product(SITE, ROIID, BOX, "mask", mask_sha256=MASK_SHA, renderer_version=1) == (
        "roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/"
        "265603c027d50508/mask-a1b2c3d4/mask.png"
    )


def test_unmasked_heightmap_lives_beside_chip():
    # pipeline-storage-contracts: unmasked heightmap.npy sits directly under {roi_coords}/ beside chip.png
    key = keys.staging_product(SITE, ROIID, BOX, "heightmap", renderer_version=1)
    assert key == (
        "roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/"
        "265603c027d50508/heightmap.npy"
    )
    with pytest.raises(ValueError):
        keys.staging_product(SITE, ROIID, BOX, "heightmap", mask_sha256=MASK_SHA, renderer_version=1)


def test_masked_heightmap_lives_in_the_mask_directory():
    key = keys.staging_product(SITE, ROIID, BOX, "heightmap_masked", mask_sha256=MASK_SHA, renderer_version=1)
    assert key.endswith("/265603c027d50508/mask-a1b2c3d4/heightmap_masked.npy")


def test_mask_products_require_a_full_sha256():
    with pytest.raises(ValueError):
        keys.staging_product(SITE, ROIID, BOX, "masked", renderer_version=1)
    with pytest.raises(ValueError):
        keys.staging_product(SITE, ROIID, BOX, "masked", mask_sha256="a1b2c3d4", renderer_version=1)


def test_chip_takes_no_mask():
    with pytest.raises(ValueError):
        keys.staging_product(SITE, ROIID, BOX, "chip", mask_sha256=MASK_SHA, renderer_version=1)


def test_roi_number_parses_roiid():
    assert keys.roi_number(ROIID) == 1
    assert keys.roi_number(f"{SSID}_fa2_Z200__roi00042") == 42
    with pytest.raises(ValueError):
        keys.roi_number(f"{FFID}__roi1")


# --- drafts: unvalidated ROIs have no number ------------------------------------

DRAFT = f"{FFID}__draft_265603c027d50508"


def test_draft_id_is_ffid_plus_box_coords():
    assert keys.draft_id(FFID, BOX) == DRAFT
    assert keys.draft_ffid(DRAFT) == FFID
    assert keys.draft_box(DRAFT) == BOX


def test_draft_id_is_not_an_roiid():
    with pytest.raises(ValueError):
        keys.roi_number(DRAFT)
    with pytest.raises(ValueError):
        keys.draft_ffid(ROIID)


def test_draft_is_staged_without_a_number():
    assert keys.staging_product(SITE, DRAFT, BOX, "chip", renderer_version=1) == (
        "roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roiDRAFTS/265603c027d50508/chip.png"
    )


def test_draft_mask_extends_the_draft_crop_directory():
    padded = BoundingBox(x1=9800, y1=950, x2=10210, y2=1300)
    key = keys.staging_product(SITE, DRAFT, padded, "masked", mask_sha256=MASK_SHA, renderer_version=1)
    assert key == (
        f"roi_staging/v1/{SITE}/{FFID}/roiDRAFTS/{keys.encode_roi_coords(padded)}/mask-a1b2c3d4/masked.png"
    )


def test_draft_crops_sit_beside_numbered_rois():
    numbered = keys.staging_crop_dir(SITE, ROIID, BOX, renderer_version=1)
    draft = keys.staging_crop_dir(SITE, DRAFT, BOX, renderer_version=1)
    assert numbered.split("/")[:4] == draft.split("/")[:4]
    assert (numbered.split("/")[4], draft.split("/")[4]) == ("roi00001", "roiDRAFTS")


def test_canonical_products_need_a_real_roiid():
    with pytest.raises(ValueError):
        keys.canonical_roi_product(SITE, SSID, DRAFT, "chip")
