"""Tests for mask normalization (4a.1b, 4a.5), product rendering (4a.4), and full staging (4b.1, 4b.2)."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from unittest.mock import patch

import boto3
import numpy as np
import pycocotools.mask as coco
import pytest
from moto import mock_aws
from PIL import Image

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core import keys
from ichthyoflow.core.fullframe import write_heightmap_npz
from ichthyoflow.core.masks import (
    encode_labelstudio_brush,
    from_bitmap,
    from_coco_polygons,
    from_coco_rle,
    from_coco_segmentation,
    from_labelstudio_brush,
    from_png,
    render_heightmap_masked,
    render_mask_crop,
    render_mask_png,
    render_masked_png,
)
from ichthyoflow.ops.staging import materialize
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueIdentity,
    FullframeRegistration,
    RoiStateRef,
)
from ichthyoflow.schemas.staging import MaterializeRequest, StagedProduct, StagingRecipe
from ichthyoflow.stores.catalogue import put_geometry
from ichthyoflow.stores.s3 import ImmutableKeyConflict, ObjectStore

SITE = "ODP-1260"
SSID = "137__ODP-1260__B_17R_7W_131-132cm__N1of1"
FFID = f"{SSID}_Z200"
ROIID = f"{FFID}__roi00001"
OBJID = f"{SSID}__obj00001"


# --- Task 4a.1b & 4a.5: All incoming mask formats normalize to identical rle & mask_sha256 ---


def test_all_mask_input_formats_produce_same_rle_and_sha256(tmp_path):
    # Two rectangles in a 60x80 (H x W) frame, placed at origin (10, 20)
    h, w = 60, 80
    poly1 = [10, 5, 30, 5, 30, 20, 10, 20]
    poly2 = [25, 15, 45, 15, 45, 35, 25, 35]

    # Reference via pycocotools polygon rasterization
    g_poly = from_coco_polygons(FFID, [poly1, poly2], height=h, width=w, origin=(10, 20))
    # Reconstruct full-frame-of-crop bitmap from pycocotools directly
    rles = coco.frPyObjects([poly1, poly2], h, w)
    merged = coco.merge(rles)
    bitmap = coco.decode(merged).astype(bool)

    g_bitmap = from_bitmap(FFID, bitmap, origin=(10, 20))

    # Grayscale PNG
    buf_l = io.BytesIO()
    Image.fromarray(bitmap.astype(np.uint8) * 255, mode="L").save(buf_l, "PNG")
    g_png_l = from_png(FFID, buf_l.getvalue(), origin=(10, 20))

    # RGBA PNG (alpha > 0)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[bitmap] = (12, 34, 56, 200)
    buf_rgba = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf_rgba, "PNG")
    g_png_rgba = from_png(FFID, buf_rgba.getvalue(), origin=(10, 20))

    # Full-frame compressed COCO RLE
    g_rle_full = from_coco_rle(FFID, merged, origin=(10, 20))

    # Uncompressed integer-list COCO RLE (column-major runs starting with 0)
    flat_f = bitmap.ravel(order="F")
    counts: list[int] = []
    cur = False
    run = 0
    for px in flat_f:
        if bool(px) == cur:
            run += 1
        else:
            counts.append(run)
            cur = not cur
            run = 1
    counts.append(run)
    g_rle_list = from_coco_rle(FFID, {"size": [h, w], "counts": counts}, origin=(10, 20))

    # Generic COCO segmentation dispatcher (polygons & list of RLEs)
    g_seg_poly = from_coco_segmentation(FFID, [poly1, poly2], height=h, width=w, origin=(10, 20))
    g_seg_rles = from_coco_segmentation(FFID, rles, origin=(10, 20))

    # Label Studio brush RLE (non-square asymmetric bitmap round-trip)
    ls_rle = encode_labelstudio_brush(bitmap)
    g_ls = from_labelstudio_brush(
        FFID, ls_rle, height=h, width=w, origin=(10, 20), expected_fullframe_scale=(w, h)
    )

    for candidate in (
        g_bitmap,
        g_png_l,
        g_png_rgba,
        g_rle_full,
        g_rle_list,
        g_seg_poly,
        g_seg_rles,
        g_ls,
    ):
        assert candidate.mbox == g_poly.mbox
        assert candidate.rle == g_poly.rle
        assert candidate.mask_sha256 == g_poly.mask_sha256

    # Reduced-resolution LS brush task image must be rejected
    with pytest.raises(ValueError, match="1:1 full-resolution"):
        from_labelstudio_brush(
            FFID, ls_rle, height=h, width=w, origin=(10, 20), expected_fullframe_scale=(w * 2, h * 2)
        )


# --- Task 4a.4: Render mask.png, masked.png, and heightmap_masked with clipping ---


def test_render_mask_products_pixel_exact_and_clips_out_of_crop():
    # Mask spans [10..30, 15..35], while ROI crop is [15..25, 20..40] (clips left/right/top)
    full = np.zeros((50, 50), dtype=bool)
    full[15:35, 10:30] = True
    full[22:25, 18:22] = False  # interior hole to verify pixel-exact preservation
    geom = from_bitmap(FFID, full)
    crop = BoundingBox(x1=15, y1=20, x2=25, y2=40)

    expected = full[20:40, 15:25]
    assert np.array_equal(render_mask_crop(geom, crop), expected)

    # mask.png
    mask_png = render_mask_png(geom, crop)
    with Image.open(io.BytesIO(mask_png)) as im:
        assert im.mode == "L"
        assert np.array_equal(np.asarray(im) > 0, expected)

    # masked.png
    chip_arr = np.full((20, 10, 3), 123, dtype=np.uint8)
    masked_png = render_masked_png(Image.fromarray(chip_arr), geom, crop)
    with Image.open(io.BytesIO(masked_png)) as im:
        assert im.mode == "RGBA"
        rgba = np.asarray(im)
        assert np.array_equal(rgba[..., 3] > 0, expected)
        assert np.all(rgba[expected, :3] == 123)
        assert np.all(rgba[~expected] == 0)

    # heightmap_masked
    hm = np.full((20, 10), 42.5, dtype=np.float32)
    hm_masked = render_heightmap_masked(hm, geom, crop)
    assert hm_masked.dtype == np.float32
    assert np.all(hm_masked[expected] == 42.5)
    assert np.all(hm_masked[~expected] == -1.0)


# --- Tasks 4b.1, 4b.2, 2.2: Batched staging of all 5 products, version bump & collision check ---


def test_materialize_all_five_products_reuses_rebuilds_and_checks_renderer_version(tmp_path):
    factory, tc, _ = build_in_process_catalogue(tmp_path / "db")
    with mock_aws(), tc:
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="paleofishes")
        store = ObjectStore(s3, "paleofishes", root_prefix="ichthyolith_imagery/")

        # Write 80x60 fullframe PNG + matching heightmap NPZ
        img_arr = np.random.default_rng(7).integers(0, 255, (60, 80, 3), dtype=np.uint8)
        img_path = tmp_path / "ff.png"
        Image.fromarray(img_arr).save(img_path, "PNG")
        ff_key = keys.fullframe_fullres(SITE, FFID)
        store.put_immutable_file(ff_key, img_path, content_type="image/png")

        hm_arr = np.arange(60 * 80, dtype=np.float32).reshape(60, 80)
        hm_npy = tmp_path / "hm.npy"
        np.save(hm_npy, hm_arr)
        hm_npz = tmp_path / "hm.npz"
        write_heightmap_npz(hm_npy, hm_npz)
        hm_key = keys.fullframe_heightmap(SITE, FFID)
        store.put_immutable_file(hm_key, hm_npz, content_type="application/x-npz")

        client = factory()
        client.register_fullframe(
            FullframeRegistration(
                site=SITE,
                sample="B_17R_7W_131-132cm",
                nof="N1of1",
                internal_id="137",
                ffid=FFID,
                zoom="Z200",
                instrument_id="whoi_keyence",
                acquired_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                width=80,
                height=60,
                ff_key=ff_key,
                heightmap_key=hm_key,
            )
        )

        # Store one mask geometry
        bm = np.zeros((60, 80), dtype=bool)
        bm[12:28, 14:34] = True
        geom = from_bitmap(FFID, bm)
        assert put_geometry(client, geom, site=SITE, ssid=SSID) is True
        # Insert-if-absent: writing identical geometry again skips
        assert put_geometry(client, geom, site=SITE, ssid=SSID) is False

        roi_ref = RoiStateRef(
            identity=CatalogueIdentity(site=SITE, ssid=SSID, ffid=FFID, roiid=ROIID, objid=OBJID),
            roi_revision_id="rev-1",
            roi_mark=0,
            bbox=BoundingBox(x1=10, y1=10, x2=40, y2=30),
        )
        recipes = [
            StagingRecipe(roi=roi_ref, product=StagedProduct.CHIP),
            StagingRecipe(roi=roi_ref, product=StagedProduct.HEIGHTMAP),
            StagingRecipe(roi=roi_ref, product=StagedProduct.MASK, mask_sha256=geom.mask_sha256),
            StagingRecipe(roi=roi_ref, product=StagedProduct.MASKED, mask_sha256=geom.mask_sha256),
            StagingRecipe(
                roi=roi_ref, product=StagedProduct.HEIGHTMAP_MASKED, mask_sha256=geom.mask_sha256
            ),
        ]
        req = MaterializeRequest(recipes=recipes)

        # First call reads fullframe once and heightmap once for all 5 products
        get_file_calls: list[str] = []
        orig_get_file = store.get_file

        def spy_get_file(key, *args, **kwargs):
            get_file_calls.append(key)
            return orig_get_file(key, *args, **kwargs)

        with patch.object(store, "get_file", side_effect=spy_get_file):
            res1 = materialize(req, store, client, renderer_version=1)
        assert res1.renderer_version == 1
        assert len(res1.products) == 5
        assert all(p.rendered for p in res1.products)
        assert get_file_calls.count(ff_key) == 1
        assert get_file_calls.count(hm_key) == 1

        # Second call reuses every staged product without reading fullframe or heightmap
        get_file_calls.clear()
        with patch.object(store, "get_file", side_effect=spy_get_file):
            res2 = materialize(req, store, client, renderer_version=1)
        assert all(not p.rendered for p in res2.products)
        assert get_file_calls == []

        # Renderer version 2 never reuses v1 products
        res_v2 = materialize(req, store, client, renderer_version=2)
        assert res_v2.renderer_version == 2
        assert all(p.rendered for p in res_v2.products)
        assert all(p.object.key.startswith("roi_staging/v2/") for p in res_v2.products)

        # Wiping staging rebuilds at identical keys
        store.delete_prefix("roi_staging/v1/")
        res_rebuilt = materialize(req, store, client, renderer_version=1)
        assert all(p.rendered for p in res_rebuilt.products)
        assert [p.object.key for p in res_rebuilt.products] == [p.object.key for p in res1.products]

        # Prefix collision detection: tamper stored mask-sha256 metadata to a different full hash
        # sharing the same 8-hex prefix -> materialize must NOT silently reuse it
        mask_key = [p.object.key for p in res1.products if p.recipe.product is StagedProduct.MASK][0]
        fake_sha = geom.mask_sha256[:8] + ("f" if geom.mask_sha256[8] != "f" else "0") + "0" * 55
        store.put_replaceable(mask_key, b"other-mask", metadata={"mask-sha256": fake_sha})
        with pytest.raises(ImmutableKeyConflict):
            materialize(
                MaterializeRequest(
                    recipes=[
                        StagingRecipe(
                            roi=roi_ref, product=StagedProduct.MASK, mask_sha256=geom.mask_sha256
                        )
                    ]
                ),
                store,
                client,
                renderer_version=1,
            )
