"""Inbox pre-ingest and ingest flows end to end with moto + ichthyolith-db (tasks 5.1a, 5.1b)."""

import io
from pathlib import Path

import numpy as np
import pytest
import yaml
from moto import mock_aws
from PIL import Image
from prefect.testing.utilities import prefect_test_harness

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core.keys import fullframe_fullres, fullframe_heightmap, fullframe_labelstudio
from ichthyoflow.flows.inbox import ingest_inbox, prepare_inbox_ingest
from ichthyoflow.settings import Settings, override_catalogue_client
from ichthyoflow.stores.s3 import ImmutableKeyConflict

SITE = "ODP-1209"
FFID = "D016A__ODP-1209__C_11H_3W_130-132cm__N1of2_Z200"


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
        "ICHTHYOFLOW_S3_INBOX_PREFIX": "ichthyoflow_inbox/",
        "ICHTHYOFLOW_S3_INBOX_DONE_PREFIX": "ichthyoflow_inbox_done/",
        "ICHTHYOFLOW_OPS_DB_URL": f"sqlite:///{tmp_path / 'ops.sqlite'}",
        "ICHTHYOLITH_DB_URL": "http://testserver",
        "ICHTHYOLITH_DB_TOKEN": "test-token",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ICHTHYOFLOW_S3_ENDPOINT", raising=False)

    factory, tc, _ = build_in_process_catalogue(tmp_path / "ichthyolith_db")
    with mock_aws(), tc, override_catalogue_client(factory):
        settings = Settings.from_env()
        settings.bucket_store().client.create_bucket(Bucket="paleofishes")
        settings.provision()
        yield settings


def _make_tiff_bytes(width: int = 80, height: int = 60, seed: int = 0) -> bytes:
    arr = np.random.default_rng(seed).integers(0, 255, (height, width, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="TIFF")
    return buf.getvalue()


def _make_csv_heightmap(width: int = 80, height: int = 60) -> tuple[bytes, np.ndarray]:
    arr = np.full((height, width), -1.0, dtype=np.float32)
    arr[5:15, 10:20] = 412.375
    lines = [",".join(f"{v:.3f}" for v in row) for row in arr]
    return ("\n".join(lines) + "\n").encode("utf-8"), arr


def test_prepare_inbox_ingest_prefills_parsable_flags_unparsable_and_registers_nothing(env):
    bucket = env.bucket_store()
    tif_bytes = _make_tiff_bytes()
    csv_bytes, _ = _make_csv_heightmap()

    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.tif", tif_bytes)
    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.csv", csv_bytes)
    bucket.put_immutable("ichthyoflow_inbox/scan_0042.tif", tif_bytes)

    configs = prepare_inbox_ingest()
    assert configs == [
        f"ichthyoflow_inbox/{FFID}.ingest-config.yaml",
        "ichthyoflow_inbox/scan_0042.ingest-config.yaml",
    ]

    # Parsable name is pre-filled and paired with its .csv
    parsable_cfg = yaml.safe_load(bucket.get(configs[0]).decode("utf-8"))
    assert parsable_cfg["ffid"] == FFID
    assert parsable_cfg["site"] == SITE
    assert parsable_cfg["raw_image_key"] == f"ichthyoflow_inbox/{FFID}.tif"
    assert parsable_cfg["raw_heightmap_key"] == f"ichthyoflow_inbox/{FFID}.csv"

    # Unparsable name has empty ffid and an explanatory note
    unparsable_cfg = yaml.safe_load(bucket.get(configs[1]).decode("utf-8"))
    assert unparsable_cfg["ffid"] is None
    assert unparsable_cfg["raw_heightmap_key"] is None
    assert unparsable_cfg["notes"] and "could not be parsed" in unparsable_cfg["notes"]

    # Nothing registered in ichthyolith-db and no canonical products written
    with env.catalogue_client() as client:
        assert client.list_fullframes() == []
    assert env.store().list_keys() == []


def test_ingest_inbox_refuses_incomplete_config_and_honours_skip(env):
    bucket = env.bucket_store()
    bucket.put_immutable("ichthyoflow_inbox/scan_0042.tif", _make_tiff_bytes())
    [cfg_key] = prepare_inbox_ingest()

    # Incomplete config fails validation before any S3 or catalogue write
    with pytest.raises(ValueError, match="incomplete"):
        ingest_inbox(cfg_key)
    assert bucket.exists("ichthyoflow_inbox/scan_0042.tif")
    with env.catalogue_client() as client:
        assert client.list_fullframes() == []

    # Marking skip=True succeeds as a no-op
    cfg = yaml.safe_load(bucket.get(cfg_key).decode("utf-8"))
    cfg["skip"] = True
    bucket.put_replaceable(cfg_key, yaml.safe_dump(cfg, sort_keys=False).encode("utf-8"))
    assert ingest_inbox(cfg_key) is None
    assert bucket.exists(cfg_key)
    with env.catalogue_client() as client:
        assert client.list_fullframes() == []


def test_ingest_inbox_converts_registers_moves_to_done_and_prevents_rerun(env):
    bucket = env.bucket_store()
    imagery = env.store()
    tif_bytes = _make_tiff_bytes(80, 60, seed=3)
    csv_bytes, hm_expected = _make_csv_heightmap(80, 60)

    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.tif", tif_bytes)
    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.csv", csv_bytes)
    [cfg_key] = prepare_inbox_ingest(default_instrument_id="whoi_keyence")

    products = ingest_inbox(cfg_key)
    assert products is not None
    assert products.ffid == FFID

    # Canonical fullframe products exist in imagery store
    assert imagery.head_sha256(fullframe_fullres(SITE, FFID)) == products.fullres_png.checksum_sha256
    assert imagery.head_sha256(fullframe_labelstudio(SITE, FFID)) == products.labelstudio_webp.checksum_sha256
    assert products.heightmap_npz is not None
    hm_npz_bytes = imagery.get(fullframe_heightmap(SITE, FFID))
    with np.load(io.BytesIO(hm_npz_bytes)) as reloaded:
        hm_actual = reloaded["heightmap"]
        assert hm_actual.dtype == np.float32
        assert np.array_equal(hm_actual, hm_expected)
        assert float(hm_actual[0, 0]) == -1.0  # -1 no-data preserved

    # Raw files and config moved out of inbox into done prefix
    assert not bucket.exists(f"ichthyoflow_inbox/{FFID}.tif")
    assert not bucket.exists(f"ichthyoflow_inbox/{FFID}.csv")
    assert not bucket.exists(cfg_key)
    assert bucket.exists(f"ichthyoflow_inbox_done/{FFID}.tif")
    assert bucket.exists(f"ichthyoflow_inbox_done/{FFID}.csv")
    assert bucket.exists(f"ichthyoflow_inbox_done/{FFID}.ingest-config.yaml")

    # Registration in ichthyolith-db records done keys and SHA-256s
    with env.catalogue_client() as client:
        ff = client.get_fullframe(FFID)
        assert ff is not None
        assert ff.raw_done_key == f"ichthyoflow_inbox_done/{FFID}.tif"
        assert ff.raw_done_sha256 == bucket.head_sha256(ff.raw_done_key)
        assert ff.heightmap_done_key == f"ichthyoflow_inbox_done/{FFID}.csv"
        assert ff.heightmap_done_sha256 == bucket.head_sha256(ff.heightmap_done_key)
        assert ff.config_done_key == f"ichthyoflow_inbox_done/{FFID}.ingest-config.yaml"
        assert ff.config_done_sha256 == bucket.head_sha256(ff.config_done_key)

    # Re-running with the inbox config key fails cleanly because config left inbox
    with pytest.raises(FileNotFoundError):
        ingest_inbox(cfg_key)


def test_ingest_inbox_conflict_in_done_prefix_keeps_inbox_files_intact(env):
    bucket = env.bucket_store()
    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.tif", _make_tiff_bytes(80, 60, seed=1))
    # Pre-populate a different object at the target done key
    bucket.put_immutable(f"ichthyoflow_inbox_done/{FFID}.tif", b"existing-different-object")
    [cfg_key] = prepare_inbox_ingest(default_instrument_id="whoi_keyence")

    with pytest.raises(ImmutableKeyConflict):
        ingest_inbox(cfg_key)

    # Inbox files stay untouched and nothing was overwritten in done
    assert bucket.exists(f"ichthyoflow_inbox/{FFID}.tif")
    assert bucket.exists(cfg_key)
    assert bucket.get(f"ichthyoflow_inbox_done/{FFID}.tif") == b"existing-different-object"
    with env.catalogue_client() as client:
        assert client.get_fullframe(FFID) is None


@pytest.mark.parametrize("fail_after_delete", [1, 2, 3])
def test_ingest_inbox_resumes_after_partial_delete_fault(env, monkeypatch, fail_after_delete):
    from ichthyoflow.stores.registry import OperationStatus
    from ichthyoflow.stores.s3 import ObjectStore

    bucket = env.bucket_store()
    tif_bytes = _make_tiff_bytes(80, 60, seed=5)
    csv_bytes, _ = _make_csv_heightmap(80, 60)

    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.tif", tif_bytes)
    bucket.put_immutable(f"ichthyoflow_inbox/{FFID}.csv", csv_bytes)
    [cfg_key] = prepare_inbox_ingest(default_instrument_id="whoi_keyence")

    orig_delete = ObjectStore.delete
    delete_count = 0

    def flaky_delete(self, key: str) -> None:
        nonlocal delete_count
        orig_delete(self, key)
        delete_count += 1
        if delete_count == fail_after_delete:
            raise RuntimeError(f"simulated crash after delete #{delete_count}")

    monkeypatch.setattr(ObjectStore, "delete", flaky_delete)
    with pytest.raises(RuntimeError, match="simulated crash"):
        ingest_inbox(cfg_key)

    op = env.ops_ledger().get_operation(f"ingest_inbox:{FFID}")
    assert op is not None and op.status == OperationStatus.FAILED

    # Restore healthy delete and retry: must resume from done/ and complete cleanup.
    monkeypatch.setattr(ObjectStore, "delete", orig_delete)
    products = ingest_inbox(cfg_key)
    assert products is not None and products.ffid == FFID

    assert not bucket.exists(f"ichthyoflow_inbox/{FFID}.tif")
    assert not bucket.exists(f"ichthyoflow_inbox/{FFID}.csv")
    assert not bucket.exists(cfg_key)
    assert bucket.exists(f"ichthyoflow_inbox_done/{FFID}.tif")
    assert bucket.exists(f"ichthyoflow_inbox_done/{FFID}.csv")
    assert bucket.exists(f"ichthyoflow_inbox_done/{FFID}.ingest-config.yaml")

    op_done = env.ops_ledger().get_operation(f"ingest_inbox:{FFID}")
    assert op_done is not None and op_done.status == OperationStatus.COMPLETE

    # Once complete, a further rerun still raises FileNotFoundError.
    with pytest.raises(FileNotFoundError):
        ingest_inbox(cfg_key)
