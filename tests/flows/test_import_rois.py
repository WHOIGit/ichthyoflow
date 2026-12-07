"""import-catalogue-rois: keep interim numbers, stage chips, render the annotated fullframe."""

import csv
from datetime import datetime, timezone

import numpy as np
import pytest
from moto import mock_aws
from PIL import Image
from prefect.testing.utilities import prefect_test_harness

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core.ids import draft_id
from ichthyoflow.core.keys import fullframe_annotated
from ichthyoflow.flows.import_rois import import_catalogue_rois, render_fullframe_annotated
from ichthyoflow.flows.ingest_fullframe import ingest_fullframe
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    DraftIdentity,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiClass,
    RoiStateRecord,
)
from ichthyoflow.schemas.ingestion import FullframeIngestRequest, LocalFileRef
from ichthyoflow.settings import Settings, override_catalogue_client

SITE = "ODP-1260"
SSID = "137__ODP-1260__B_17R_7W_131-132cm__N1of1"
FFID = f"{SSID}_Z200"
COLUMNS = ["site", "ffid", "objid", "roiid", "x1", "y1", "x2", "y2", "class_label"]
ROWS = [
    (1, 10, 10, 60, 50, "fragment"),
    (2, 100, 20, 160, 90, "tooth"),
    (4, 30, 120, 90, 180, "denticle"),
    (10, 200, 150, 280, 195, "other"),
]


@pytest.fixture(scope="module", autouse=True)
def prefect():
    with prefect_test_harness():
        yield


@pytest.fixture
def env(tmp_path, monkeypatch):
    for k, v in {
        "AWS_ACCESS_KEY_ID": "t",
        "AWS_SECRET_ACCESS_KEY": "t",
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
        img = tmp_path / "ff.png"
        Image.fromarray(
            np.random.default_rng(0).integers(0, 255, (201, 301, 3), dtype=np.uint8)
        ).save(img)
        ingest_fullframe(
            FullframeIngestRequest(
                site=SITE,
                ssid=SSID,
                ffid=FFID,
                source_image=LocalFileRef(path=str(img)),
                acquired_at=datetime(2025, 6, 1, tzinfo=timezone.utc),
                instrument="whoi_keyence",
            )
        )
        rois_csv = tmp_path / "rois.csv"
        with open(rois_csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(COLUMNS)
            w.writerow(
                [SITE, "other_ffid_Z200", "x__obj00001", "other_ffid_Z200__roi00001", 1, 1, 5, 5, "tooth"]
            )
            for n, x1, y1, x2, y2, cls in ROWS:
                w.writerow([SITE, FFID, f"{SSID}__obj{n:05d}", f"{FFID}__roi{n:05d}", x1, y1, x2, y2, cls])
        yield settings, rois_csv


def test_import_keeps_numbers_stages_chips_and_renders_annotated(env):
    settings, rois_csv = env
    result = import_catalogue_rois(FFID, rois_csv)
    with settings.catalogue_client() as client:
        current = client.current_roi_states(FFID)
        assert sorted(current) == [f"{FFID}__roi{n:05d}" for n in (1, 2, 4, 10)]
        assert all(r.producer_kind == "human" and r.action == "created" for r in current.values())
        assert client.numbering_history(SSID).next_free() == 11
    assert [p.rendered for p in result.products] == [True] * 4
    assert settings.store().head_sha256(fullframe_annotated(SITE, FFID)) is not None


def test_reimport_is_idempotent(env):
    settings, rois_csv = env
    import_catalogue_rois(FFID, rois_csv)
    again = import_catalogue_rois(FFID, rois_csv)
    assert [p.rendered for p in again.products] == [False] * 4
    with settings.catalogue_client() as client:
        assert len(client.index_rows(RecordType.ROI_STATE, ffid=FFID)) == 4


def test_reimport_with_changed_box_is_rejected_before_writing(env):
    settings, rois_csv = env
    import_catalogue_rois(FFID, rois_csv)

    # Edit ROI 1's x1 coordinate while keeping the same ROI numbers
    lines = rois_csv.read_text(encoding="utf-8").splitlines()
    edited = []
    for line in lines:
        if f"{FFID}__roi00001" in line:
            parts = line.split(",")
            parts[4] = "15"  # was 10
            line = ",".join(parts)
        edited.append(line)
    rois_csv.write_text("\n".join(edited) + "\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="changed since initial import"):
        import_catalogue_rois(FFID, rois_csv)

    with settings.catalogue_client() as client:
        rows = client.index_rows(RecordType.ROI_STATE, ffid=FFID)
        assert len(rows) == 4
        roi1 = next(r for r in rows if r.roiid == f"{FFID}__roi00001")
        assert roi1.x1 == 10


def test_annotated_render_includes_drafts(env):
    settings, rois_csv = env
    import_catalogue_rois(FFID, rois_csv)
    box = BoundingBox(x1=220, y1=20, x2=290, y2=80)
    with settings.catalogue_client() as client:
        client.write_roi_state(
            RoiStateRecord(
                identity=DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=draft_id(FFID, box)),
                action=CatalogueAction.INFERRED,
                roi_class=RoiClass.TOOTH,
                bbox=box,
                confidence=0.8,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.INFERENCE,
                    producer_id="yolo26s",
                    revision_id="det-1",
                    recorded_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
                ),
            )
        )
    before = settings.store().head_sha256(fullframe_annotated(SITE, FFID))
    ref = render_fullframe_annotated(FFID)
    assert ref.checksum_sha256 != before
