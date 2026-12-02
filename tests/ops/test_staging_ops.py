"""Chip materialization: render missing products once per FFID, reuse existing ones."""

from datetime import datetime, timezone

import boto3
import numpy as np
import pytest
from moto import mock_aws
from PIL import Image

from ichthyoflow.ops.staging import materialize, staging_key
from ichthyoflow.schemas.catalogue import BoundingBox, CatalogueIdentity, RoiStateRef
from ichthyoflow.schemas.staging import MaterializeRequest, StagedProduct, StagingRecipe
from ichthyoflow.stores.registry import Registry
from ichthyoflow.stores.s3 import ObjectStore

SSID = "137__ODP-1260__B_17R_7W_131-132cm__N1of1"
FFID = f"{SSID}_Z200"


@pytest.fixture
def env(tmp_path):
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="paleofishes")
        store = ObjectStore(client, "paleofishes", root_prefix="ichthyolith_imagery/")
        img = np.random.default_rng(0).integers(0, 255, (300, 400, 3), dtype=np.uint8)
        path = tmp_path / "ff.png"
        Image.fromarray(img).save(path)
        store.put_immutable_file("fullframe_fullres/ODP-1260/ff.png", path)
        reg = Registry.sqlite(tmp_path / "o.sqlite")
        reg.create_tables()
        reg.register_fullframe(site="ODP-1260", sample="B_17R_7W_131-132cm", nof="N1of1", internal_id="137",
                               ffid=FFID, zoom="Z200", instrument="k", acquired_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                               width=400, height=300, ff_key="fullframe_fullres/ODP-1260/ff.png")
        yield store, reg, img


def _recipe(n, box):
    ident = CatalogueIdentity(site="ODP-1260", ssid=SSID, ffid=FFID, roiid=f"{FFID}__roi{n:05d}", objid=f"{SSID}__obj{n:05d}")
    return StagingRecipe(roi=RoiStateRef(identity=ident, roi_revision_id=f"r{n}", roi_mark=0, bbox=box),
                         product=StagedProduct.CHIP)


def test_chips_are_rendered_once_then_reused(env):
    store, reg, img = env
    box = BoundingBox(x1=10, y1=20, x2=110, y2=70)
    req = MaterializeRequest(recipes=[_recipe(1, box), _recipe(2, BoundingBox(x1=0, y1=0, x2=5, y2=5))])
    first = materialize(req, store, reg)
    assert [p.rendered for p in first.products] == [True, True]
    chip = np.asarray(Image.open(__import__("io").BytesIO(store.get(first.products[0].object.key))))
    assert np.array_equal(chip, img[20:70, 10:110])
    assert first.products[0].object.key.endswith("/roi00001/000a0014006e0046/chip.png")
    second = materialize(req, store, reg)
    assert [p.rendered for p in second.products] == [False, False]
    assert second.products[0].object.checksum_sha256 == first.products[0].object.checksum_sha256


def test_wiped_staging_is_rebuilt_at_the_same_keys(env):
    store, reg, _ = env
    req = MaterializeRequest(recipes=[_recipe(1, BoundingBox(x1=10, y1=20, x2=110, y2=70))])
    key = materialize(req, store, reg).products[0].object.key
    store.delete_prefix("roi_staging/")
    again = materialize(req, store, reg).products[0]
    assert again.rendered and again.object.key == key == staging_key(req.recipes[0])


def test_mask_products_are_not_implemented_yet(env):
    store, reg, _ = env
    ref = _recipe(1, BoundingBox(x1=1, y1=1, x2=9, y2=9)).roi
    with pytest.raises(NotImplementedError):
        materialize(MaterializeRequest(recipes=[StagingRecipe(roi=ref, product=StagedProduct.MASK,
                                                              mask_sha256="a" * 64)]), store, reg)
