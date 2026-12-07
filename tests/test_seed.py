"""Tests for the development fixture manifest and idempotent seeding entry point (tasks 1.5, 1.5a)."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest
from moto import mock_aws
from PIL import Image

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.core.keys import fullframe_fullres, fullframe_heightmap, fullframe_labelstudio
from ichthyoflow.schemas.catalogue import RecordType
from ichthyoflow.seed import (
    FixtureCategory,
    FixtureDelivery,
    load_manifest,
    seed_dev,
)
from ichthyoflow.settings import Settings, override_catalogue_client

BIG_FRAME_FFID = "D016A__ODP-1209__C_11H_3W_130-132cm__N1of2_Z200"
REPO_ROOT = Path(__file__).resolve().parents[1]


def test_dev_fixture_manifest_covers_all_required_categories_and_big_frame():
    manifest_path = REPO_ROOT / "tests" / "fixtures" / "dev_fixtures.yaml"
    assert manifest_path.is_file()
    manifest = load_manifest(manifest_path)

    assert manifest.categories_present() == {
        FixtureCategory.VERIFIED_ROIS,
        FixtureCategory.AUTOMORPH_ROIS,
        FixtureCategory.NO_ROIS,
    }
    assert manifest.deliveries_present() == {FixtureDelivery.INGEST, FixtureDelivery.INBOX}
    assert any(entry.ffid == BIG_FRAME_FFID for entry in manifest.fixtures)


def _populate_synthetic_source_dir(manifest, root: Path) -> Path:
    """Create tiny valid synthetic files for every entry in *manifest* plus a rois.csv."""
    rng = np.random.default_rng(7)
    rois_csv = root / "rois.csv"
    roi_rows: list[list[object]] = []

    for idx, entry in enumerate(manifest.fixtures):
        parts = parse_ffid(entry.ffid)
        img_target = root / entry.source_image
        img_target.parent.mkdir(parents=True, exist_ok=True)
        arr = rng.integers(0, 255, (40, 60, 3), dtype=np.uint8)
        fmt = "TIFF" if img_target.suffix.lower() in (".tif", ".tiff") else "PNG"
        Image.fromarray(arr).save(img_target, format=fmt)

        if entry.source_heightmap is not None:
            hm_target = root / entry.source_heightmap
            hm_target.parent.mkdir(parents=True, exist_ok=True)
            hm = np.full((40, 60), -1.0, dtype=np.float32)
            hm[5:15, 5:15] = 123.5
            if hm_target.suffix.lower() == ".csv":
                lines = [",".join(f"{v:.3f}" for v in row) for row in hm]
                hm_target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            elif hm_target.suffix.lower() == ".npz":
                np.savez_compressed(hm_target, heightmap=hm)
            else:
                np.save(hm_target, hm)

        if entry.import_rois:
            roi_rows.append(
                [
                    parts.site,
                    entry.ffid,
                    f"{parts.ssid}__obj{idx + 1:05d}",
                    f"{entry.ffid}__roi{idx + 1:05d}",
                    5,
                    5,
                    25,
                    25,
                    "tooth",
                ]
            )

    with rois_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["site", "ffid", "objid", "roiid", "x1", "y1", "x2", "y2", "class_label"])
        writer.writerows(roi_rows)
    return rois_csv


def test_seed_dev_populates_inbox_and_catalogue_and_is_idempotent(tmp_path, monkeypatch):
    manifest = load_manifest()
    source_dir = tmp_path / "fixture_sources"
    rois_csv = _populate_synthetic_source_dir(manifest, source_dir)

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
        first = seed_dev(manifest, source_dir=source_dir, rois_csv=rois_csv, settings=settings)

        # Inbox entries are in ichthyoflow_inbox/ (not ingested yet)
        bucket = settings.bucket_store()
        inbox_keys = bucket.list_keys("ichthyoflow_inbox/")
        assert "ichthyoflow_inbox/008__DSDP-386__35R_3W_112-114cm__N1of1_Z200.tif" in inbox_keys

        # Ingested entries (including BIG_FRAME_FFID) are in ichthyolith-db and imagery S3
        imagery = settings.store()
        with settings.catalogue_client() as client:
            ingested_entries = [e for e in manifest.fixtures if e.delivery is FixtureDelivery.INGEST]
            assert len(first.fullframes_registered) == len(ingested_entries)
            for entry in ingested_entries:
                parts = parse_ffid(entry.ffid)
                assert client.get_fullframe(entry.ffid) is not None
                assert imagery.head_sha256(fullframe_fullres(parts.site, entry.ffid)) is not None
                assert imagery.head_sha256(fullframe_labelstudio(parts.site, entry.ffid)) is not None
                if entry.source_heightmap is not None:
                    assert imagery.head_sha256(fullframe_heightmap(parts.site, entry.ffid)) is not None
                roi_rows = client.index_rows(RecordType.ROI_STATE, ffid=entry.ffid)
                assert len(roi_rows) == (1 if entry.import_rois else 0)

        # Second run is a complete no-op: no new objects, registrations, or records
        second = seed_dev(manifest, source_dir=source_dir, rois_csv=rois_csv, settings=settings)
        assert second.s3_objects_written == 0
        assert second.roi_states_written == 0
        assert second.inbox_uploaded == []
        assert second.fullframes_registered == []

        # Optional model fixture seeds idempotently once placed in source_dir/models/
        model_file = source_dir / "models" / "sam2.1_hiera_large.pt"
        model_file.parent.mkdir(parents=True, exist_ok=True)
        model_file.write_bytes(b"fake-sam2-checkpoint")
        third = seed_dev(manifest, source_dir=source_dir, rois_csv=rois_csv, settings=settings)
        assert len(third.models_registered) == 1
        assert third.s3_objects_written == 1
        fourth = seed_dev(manifest, source_dir=source_dir, rois_csv=rois_csv, settings=settings)
        assert fourth.models_registered == []
        assert fourth.s3_objects_written == 0

        # Replacing model bytes under the same fixture filename must fail with ImmutableKeyConflict
        # and must NOT register the new digest against the old bucket object.
        from ichthyoflow.stores.s3 import ImmutableKeyConflict

        model_file.write_bytes(b"different-sam2-checkpoint-bytes")
        with pytest.raises(ImmutableKeyConflict):
            seed_dev(manifest, source_dir=source_dir, rois_csv=rois_csv, settings=settings)
        with settings.catalogue_client() as client:
            assert len(client.list_models()) == 1
