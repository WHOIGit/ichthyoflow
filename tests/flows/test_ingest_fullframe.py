"""ingest-fullframe flow end to end: Prefect test harness + moto S3 + ichthyolith-db service."""

from datetime import datetime, timezone

import numpy as np
import pytest
from moto import mock_aws
from PIL import Image
from prefect.testing.utilities import prefect_test_harness

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core.keys import fullframe_fullres, fullframe_heightmap, fullframe_labelstudio
from ichthyoflow.flows.ingest_fullframe import ingest_fullframe
from ichthyoflow.schemas.ingestion import FullframeIngestRequest, LocalFileRef
from ichthyoflow.settings import Settings, override_catalogue_client
from ichthyoflow.stores.catalogue import require_fullframe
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
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
        "ICHTHYOFLOW_S3_BUCKET": "paleofishes",
        "ICHTHYOFLOW_S3_ROOT_PREFIX": "ichthyolith_imagery/",
        "ICHTHYOFLOW_OPS_DB_URL": f"sqlite:///{tmp_path / 'ops.sqlite'}",
        "ICHTHYOLITH_DB_URL": "http://testserver",
        "ICHTHYOLITH_DB_TOKEN": "test-token",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ICHTHYOFLOW_S3_ENDPOINT", raising=False)

    factory, tc, _ = build_in_process_catalogue(tmp_path / "ichthyolith_db")
    with mock_aws(), tc, override_catalogue_client(factory):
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
    return FullframeIngestRequest(
        site=SITE,
        ssid=SSID,
        ffid=FFID,
        source_image=LocalFileRef(path=str(img)),
        source_heightmap=LocalFileRef(path=str(hm)) if hm else None,
        acquired_at=datetime(2025, 6, 1, tzinfo=timezone.utc),
        instrument="whoi_keyence",
    )


def test_ingest_writes_products_registration_and_provenance(env, tmp_path):
    img, hm = _sources(tmp_path)
    products = ingest_fullframe(_request(img, hm))
    store = env.store()
    assert products.fullres_png.key == fullframe_fullres(SITE, FFID)
    assert store.get(fullframe_fullres(SITE, FFID)) == img.read_bytes()
    assert store.head_sha256(fullframe_labelstudio(SITE, FFID)) == products.labelstudio_webp.checksum_sha256
    assert store.head_sha256(fullframe_heightmap(SITE, FFID)) is not None

    with env.catalogue_client() as client:
        ff = require_fullframe(client, FFID)
        assert (ff.width, ff.height, ff.heightmap_key, ff.instrument_id) == (
            301,
            201,
            fullframe_heightmap(SITE, FFID),
            "whoi_keyence",
        )
    assert env.ops_ledger().incomplete_operations() == []
    assert products.provenance.prefect_flow_run_id is not None


def test_rerun_is_idempotent_and_prefect_ids_do_not_change_s3_identity(env, tmp_path):
    img, _ = _sources(tmp_path)
    first = ingest_fullframe(_request(img))
    second = ingest_fullframe(_request(img))
    assert second.provenance.revision_id == first.provenance.revision_id
    assert second.provenance.prefect_flow_run_id != first.provenance.prefect_flow_run_id
    assert second.fullres_png == first.fullres_png
    assert second.labelstudio_webp == first.labelstudio_webp
    assert second.heightmap_npz is None


def test_heightmap_can_be_added_by_a_later_run(env, tmp_path):
    img, hm = _sources(tmp_path)
    ingest_fullframe(_request(img))
    products = ingest_fullframe(_request(img, hm))
    assert products.heightmap_npz is not None
    with env.catalogue_client() as client:
        assert require_fullframe(client, FFID).heightmap_key == fullframe_heightmap(SITE, FFID)


def test_a_different_image_for_the_same_ffid_fails_fast_and_stays_reconcilable(env, tmp_path):
    img, _ = _sources(tmp_path, seed=0)
    ingest_fullframe(_request(img))
    other, _ = _sources(tmp_path, seed=1)
    with pytest.raises(ImmutableKeyConflict):
        ingest_fullframe(_request(other))
    [op] = env.ops_ledger().incomplete_operations()
    assert op.status == "failed" and "ImmutableKeyConflict" in op.error
    assert env.store().get(fullframe_fullres(SITE, FFID)) == img.read_bytes()
