"""Staging materialization: chips, heightmaps, draft staging, and mismatched-heightmap skip (4.1c)."""

import io
import logging
from datetime import datetime, timezone

import boto3
import numpy as np
import pytest
from moto import mock_aws
from PIL import Image

from ichthyoflow.core.fullframe import write_heightmap_npz
from ichthyoflow.core.ids import draft_id
from ichthyoflow.ops.staging import materialize, staging_key
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueIdentity,
    DraftIdentity,
    FullframeRegistration,
    RoiStateRef,
)
from ichthyoflow.schemas.staging import MaterializeRequest, StagedProduct, StagingRecipe
from ichthyoflow.stores.s3 import ObjectStore

SITE = "ODP-1260"
SAMPLE = "B_17R_7W_131-132cm"
SSID = f"137__{SITE}__{SAMPLE}__N1of1"
FFID = f"{SSID}_Z200"
FFID_MISMATCH = f"{SSID}_Z100"


@pytest.fixture
def env(tmp_path, catalogue_client):
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="paleofishes")
        store = ObjectStore(s3, "paleofishes", root_prefix="ichthyolith_imagery/")
        img = np.random.default_rng(0).integers(0, 255, (300, 400, 3), dtype=np.uint8)
        ff_path = tmp_path / "ff.png"
        Image.fromarray(img).save(ff_path)
        ff_key = f"fullframe_fullres/{SITE}/{FFID}.png"
        store.put_immutable_file(ff_key, ff_path)

        hm = np.arange(300 * 400, dtype=np.float32).reshape(300, 400)
        hm_npy = tmp_path / "hm.npy"
        np.save(hm_npy, hm)
        hm_npz = tmp_path / "hm.npz"
        write_heightmap_npz(hm_npy, hm_npz)
        hm_key = f"fullframe_heightmaps/{SITE}/{FFID}.heightmap.npz"
        store.put_immutable_file(hm_key, hm_npz)

        catalogue_client.register_fullframe(
            FullframeRegistration(
                site=SITE,
                sample=SAMPLE,
                nof="N1of1",
                internal_id="137",
                ffid=FFID,
                zoom="Z200",
                instrument_id="whoi_keyence",
                acquired_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                width=400,
                height=300,
                ff_key=ff_key,
                heightmap_key=hm_key,
            )
        )

        # Second FFID with a mismatched fullframe heightmap shape (800x600 vs 400x300)
        ff2_key = f"fullframe_fullres/{SITE}/{FFID_MISMATCH}.png"
        store.put_immutable_file(ff2_key, ff_path)
        hm_big = np.ones((600, 800), dtype=np.float32)
        hm_big_npy = tmp_path / "hm_big.npy"
        np.save(hm_big_npy, hm_big)
        hm_big_npz = tmp_path / "hm_big.npz"
        write_heightmap_npz(hm_big_npy, hm_big_npz)
        hm2_key = f"fullframe_heightmaps/{SITE}/{FFID_MISMATCH}.heightmap.npz"
        store.put_immutable_file(hm2_key, hm_big_npz)
        catalogue_client.register_fullframe(
            FullframeRegistration(
                site=SITE,
                sample=SAMPLE,
                nof="N1of1",
                internal_id="137",
                ffid=FFID_MISMATCH,
                zoom="Z100",
                instrument_id="whoi_keyence",
                acquired_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                width=400,
                height=300,
                ff_key=ff2_key,
                heightmap_key=hm2_key,
            )
        )
        yield store, catalogue_client, img, hm


def _recipe(n: int, box: BoundingBox, *, product=StagedProduct.CHIP, ffid=FFID):
    ident = CatalogueIdentity(
        site=SITE, ssid=SSID, ffid=ffid, roiid=f"{ffid}__roi{n:05d}", objid=f"{SSID}__obj{n:05d}"
    )
    return StagingRecipe(
        roi=RoiStateRef(identity=ident, roi_revision_id=f"r{n}", roi_mark=0, bbox=box),
        product=product,
    )


def test_chips_and_heightmaps_are_rendered_once_then_reused(env):
    store, client, img, hm = env
    box = BoundingBox(x1=10, y1=20, x2=110, y2=70)
    req = MaterializeRequest(
        recipes=[
            _recipe(1, box, product=StagedProduct.CHIP),
            _recipe(1, box, product=StagedProduct.HEIGHTMAP),
            _recipe(2, BoundingBox(x1=0, y1=0, x2=5, y2=5), product=StagedProduct.CHIP),
        ]
    )
    first = materialize(req, store, client)
    assert [p.rendered for p in first.products] == [True, True, True]
    assert first.skipped == []

    chip = np.asarray(Image.open(io.BytesIO(store.get(first.products[0].object.key))))
    assert np.array_equal(chip, img[20:70, 10:110])
    assert first.products[0].object.key.endswith("/roi00001/000a0014006e0046/chip.png")

    hm_crop = np.load(io.BytesIO(store.get(first.products[1].object.key)))
    assert np.array_equal(hm_crop, hm[20:70, 10:110])
    assert first.products[1].object.key.endswith("/roi00001/000a0014006e0046/heightmap.npy")

    second = materialize(req, store, client)
    assert [p.rendered for p in second.products] == [False, False, False]
    assert second.products[0].object.checksum_sha256 == first.products[0].object.checksum_sha256


def test_wiped_staging_is_rebuilt_at_the_same_keys(env):
    store, client, _, _ = env
    req = MaterializeRequest(recipes=[_recipe(1, BoundingBox(x1=10, y1=20, x2=110, y2=70))])
    key = materialize(req, store, client).products[0].object.key
    store.delete_prefix("roi_staging/")
    again = materialize(req, store, client).products[0]
    assert again.rendered and again.object.key == key == staging_key(req.recipes[0])


def test_draft_chip_is_staged_under_roidrafts(env):
    store, client, _, _ = env
    box = BoundingBox(x1=10, y1=20, x2=50, y2=60)
    ident = DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=draft_id(FFID, box))
    recipe = StagingRecipe(
        roi=RoiStateRef(identity=ident, roi_revision_id="d1", roi_mark=0, bbox=box),
        product=StagedProduct.CHIP,
    )
    res = materialize(MaterializeRequest(recipes=[recipe]), store, client)
    assert "/roiDRAFTS/" in res.products[0].object.key


def test_mismatched_heightmap_shape_logs_error_skips_heightmap_and_keeps_chips(env, caplog):
    store, client, _, _ = env
    box = BoundingBox(x1=10, y1=20, x2=110, y2=70)
    chip_recipe = _recipe(1, box, product=StagedProduct.CHIP, ffid=FFID_MISMATCH)
    hm_recipe = _recipe(1, box, product=StagedProduct.HEIGHTMAP, ffid=FFID_MISMATCH)
    req = MaterializeRequest(recipes=[chip_recipe, hm_recipe])

    with caplog.at_level(logging.ERROR):
        result = materialize(req, store, client)

    # Chip was rendered; heightmap was skipped and never written to S3
    assert len(result.products) == 1
    assert result.products[0].recipe == chip_recipe
    assert result.skipped == [hm_recipe]
    assert store.head_sha256(staging_key(hm_recipe)) is None

    # Error log names ffid and both shapes
    messages = [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.ERROR]
    assert any(FFID_MISMATCH in m and "800x600" in m and "400x300" in m for m in messages)


def test_missing_mask_geometry_raises_lookup_error(env):
    store, client, _, _ = env
    ref = _recipe(1, BoundingBox(x1=1, y1=1, x2=9, y2=9)).roi
    with pytest.raises(LookupError, match="mask_geometry"):
        materialize(
            MaterializeRequest(
                recipes=[StagingRecipe(roi=ref, product=StagedProduct.MASK, mask_sha256="a" * 64)]
            ),
            store,
            client,
        )
