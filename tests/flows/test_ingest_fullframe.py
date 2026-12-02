"""ingest-fullframe flow end to end: Prefect test harness + moto S3 + local catalogue."""

import numpy as np
import pytest
from moto import mock_aws
from PIL import Image
from prefect.testing.utilities import prefect_test_harness

from ichthyoflow.core.keys import fullframe_fullres, fullframe_heightmap, fullframe_labelstudio
from ichthyoflow.flows.ingest_fullframe import ingest_fullframe
from ichthyoflow.schemas.ingestion import FullframeIngestRequest, LocalFileRef
from ichthyoflow.settings import Settings
from ichthyoflow.stores.s3 import ImmutableKeyConflict

SITE = "ODP-1260"
SSID = "137__ODP-1260__B_17R_7W_131-132cm__N1of1"
FFID = f"{SSID}_Z200"


@pytest.fixture(scope="module", autouse=True)
def prefect():
    with prefect_test_harness():
        yield


@pytest.fixture
def env(tmp_path, monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_DEFAULT_REGION": "us-east-1"}.items():
        monkeypatch.setenv(k, v)
    toml = tmp_path / "storage.toml"
    toml.write_text('[[storage]]\ntype = "s3"\nbucket = "paleofishes"\nroot_prefix = "ichthyolith_imagery/"\n')
    monkeypatch.setenv("ICHTHYOFLOW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ICHTHYOFLOW_STORAGE_TOML", str(toml))
    with mock_aws():
        settings = Settings.from_env()
        settings.store().client.create_bucket(Bucket="paleofishes")
        settings.provision()
        yield settings


def _sources(tmp_path, seed=0, size=(301, 201)):
    rng = np.random.default_rng(seed)
    img = tmp_path / f"ff{seed}.png"
    Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)).save(img)
    hm = tmp_path / f"h{seed}.npy"
    np.save(hm, rng.normal(size=(size[1], size[0])).astype(np.float32))
    return img, hm


def _request(img, hm=None):
    from datetime import datetime, timezone
    return FullframeIngestRequest(
        site=SITE, ssid=SSID, ffid=FFID, source_image=LocalFileRef(path=str(img)),
        source_heightmap=LocalFileRef(path=str(hm)) if hm else None,
        acquired_at=datetime(2025, 6, 1, tzinfo=timezone.utc), instrument="keyence-vhx7000",
    )


def test_ingest_writes_products_registration_and_image_record(env, tmp_path):
    img, hm = _sources(tmp_path)
    products = ingest_fullframe(_request(img, hm))
    store = env.store()
    assert products.fullres_png.key == fullframe_fullres(SITE, FFID)
    assert store.get(fullframe_fullres(SITE, FFID)) == img.read_bytes()  # PNG stored byte for byte
    assert store.head_sha256(fullframe_labelstudio(SITE, FFID)) == products.labelstudio_webp.checksum_sha256
    assert store.head_sha256(fullframe_heightmap(SITE, FFID)) is not None
    ff = env.registry().require_fullframe(FFID)
    assert (ff.width, ff.height, ff.heightmap_key) == (301, 201, fullframe_heightmap(SITE, FFID))
    assert env.registry().incomplete_operations() == []
    assert env.catalogue().images([FFID])[0].instrument == "keyence-vhx7000"
    assert products.provenance.prefect_flow_run_id is not None


def test_rerun_is_idempotent_and_keeps_the_revision(env, tmp_path):
    img, _ = _sources(tmp_path)
    first = ingest_fullframe(_request(img))
    second = ingest_fullframe(_request(img))
    assert second.provenance.revision_id == first.provenance.revision_id
    assert second.labelstudio_webp == first.labelstudio_webp
    assert second.heightmap_npz is None


def test_heightmap_can_be_added_by_a_later_run(env, tmp_path):
    img, hm = _sources(tmp_path)
    ingest_fullframe(_request(img))  # drive not mounted the first time
    products = ingest_fullframe(_request(img, hm))
    assert products.heightmap_npz is not None
    assert env.registry().require_fullframe(FFID).heightmap_key == fullframe_heightmap(SITE, FFID)


def test_a_different_image_for_the_same_ffid_fails_fast_and_stays_reconcilable(env, tmp_path):
    img, _ = _sources(tmp_path, seed=0)
    ingest_fullframe(_request(img))
    other, _ = _sources(tmp_path, seed=1)
    with pytest.raises(ImmutableKeyConflict):
        ingest_fullframe(_request(other))
    [op] = env.registry().incomplete_operations()
    assert op.status == "failed" and "ImmutableKeyConflict" in op.error
    assert env.store().get(fullframe_fullres(SITE, FFID)) == img.read_bytes()  # nothing overwritten
