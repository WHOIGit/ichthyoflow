"""End-to-end tests for the batched ``segment_rois`` GPU flow (tasks 5.2, 4.3, 4a.3, 2.3)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from moto import mock_aws
from PIL import Image
from prefect.testing.utilities import prefect_test_harness
from sam2plus.segmenter import Segmenter

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core import keys
from ichthyoflow.core.masks import from_bitmap
from ichthyoflow.flows import segment_rois as seg_mod
from ichthyoflow.flows.segment_rois import infer_sam2_config, segment_rois
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
    FullframeRegistration,
    MaskStateRecord,
    ModelRef,
    ModelRegistration,
    ModelTask,
    ProcessingProvenance,
    ProducerKind,
    RecordType,
    RoiClass,
    RoiStateRecord,
    RoiStateRef,
)
from ichthyoflow.settings import Settings, override_catalogue_client
from ichthyoflow.stores.catalogue import get_geometry, put_geometry

SITE = "ODP-1260"
SSID = "137__ODP-1260__B_17R_7W_131-132cm__N1of1"
FFID = f"{SSID}_Z200"


class _FakeSAM2Predictor:
    """Deterministic in-memory SAM2 predictor that fills the prompted box (inset by 1 px)."""

    def __init__(self) -> None:
        self.set_image_calls = 0
        self.predict_calls = 0
        self._shape: tuple[int, int] = (0, 0)

    def set_image(self, image: np.ndarray) -> None:
        self.set_image_calls += 1
        self._shape = (int(image.shape[0]), int(image.shape[1]))

    def predict(self, *, point_coords=None, point_labels=None, box=None, multimask_output=False):
        assert multimask_output is False
        self.predict_calls += 1
        h, w = self._shape
        mask = np.zeros((h, w), dtype=bool)
        if box is not None:
            x1, y1, x2, y2 = [int(round(v)) for v in box]
            ix1, iy1 = max(0, x1 + 1), max(0, y1 + 1)
            ix2, iy2 = min(w, x2 - 1), min(h, y2 - 1)
            if ix2 > ix1 and iy2 > iy1:
                mask[iy1:iy2, ix1:ix2] = True
        return np.expand_dims(mask, axis=0), np.array([0.93], dtype=np.float32), None


@pytest.fixture(scope="module", autouse=True)
def prefect():
    with prefect_test_harness():
        yield


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cache_dir = tmp_path / "model_cache"
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
        "ICHTHYOFLOW_S3_BUCKET": "paleofishes",
        "ICHTHYOFLOW_S3_ROOT_PREFIX": "ichthyolith_imagery/",
        "ICHTHYOFLOW_S3_MODELS_PREFIX": "models/",
        "ICHTHYOFLOW_OPS_DB_URL": f"sqlite:///{tmp_path / 'ops.sqlite'}",
        "ICHTHYOFLOW_CACHE_DIR": str(cache_dir),
        "ICHTHYOLITH_DB_URL": "http://testserver",
        "ICHTHYOLITH_DB_TOKEN": "test-token",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ICHTHYOFLOW_S3_ENDPOINT", raising=False)

    factory, tc, _ = build_in_process_catalogue(tmp_path / "ichthyolith_db")
    with mock_aws(), tc, override_catalogue_client(factory):
        settings = Settings.from_env()
        bucket = settings.bucket_store()
        bucket.client.create_bucket(Bucket="paleofishes")
        settings.provision()

        # Upload a synthetic checkpoint under models/ and register it in ichthyolith-db
        ckpt_bytes = b"synthetic-sam2.1-hiera-large-weights" * 1024
        ckpt_sha = hashlib.sha256(ckpt_bytes).hexdigest()
        model_ref = ModelRef(name="sam2.1_hiera_large.pt", sha256=ckpt_sha)
        bucket.put_immutable(f"models/{model_ref.name}", ckpt_bytes)

        # Upload a 1200x1000 fullframe PNG and register the fullframe
        ff_w, ff_h = 1200, 1000
        ff_img = np.random.default_rng(11).integers(0, 255, (ff_h, ff_w, 3), dtype=np.uint8)
        ff_file = tmp_path / "ff.png"
        Image.fromarray(ff_img).save(ff_file, "PNG")
        ff_key = keys.fullframe_fullres(SITE, FFID)
        settings.store().put_immutable_file(ff_key, ff_file, content_type="image/png")

        with settings.catalogue_client() as client:
            client.register_model(
                ModelRegistration(
                    name=model_ref.name,
                    sha256=model_ref.sha256,
                    size_bytes=len(ckpt_bytes),
                    task=ModelTask.SEGMENTER,
                    framework="sam2plus",
                    s3_key=f"models/{model_ref.name}",
                )
            )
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
                    width=ff_w,
                    height=ff_h,
                    ff_key=ff_key,
                )
            )

        yield settings, model_ref


def test_infer_sam2_config():
    assert infer_sam2_config("sam2.1_hiera_large.pt") == "configs/sam2.1/sam2.1_hiera_l.yaml"
    assert infer_sam2_config("sam2.1_hiera_b+_finetuned.pt") == "configs/sam2.1/sam2.1_hiera_b+.yaml"
    assert infer_sam2_config("sam2_hiera_tiny.pt") == "configs/sam2/sam2_hiera_t.yaml"
    with pytest.raises(ValueError, match="cannot infer"):
        infer_sam2_config("custom_weights.pt")


def test_segment_rois_batches_40_rois_loads_model_and_fullframe_once_and_caches_model(
    env, monkeypatch: pytest.MonkeyPatch
):
    settings, model_ref = env

    # Seed 40 numbered ROIs on one fullframe (arranged in an 8x5 grid inside 1200x1000)
    roi_records = []
    for i in range(40):
        col, row = i % 8, i // 8
        x1, y1 = 40 + col * 140, 40 + row * 180
        box = BoundingBox(x1=x1, y1=y1, x2=x1 + 80, y2=y1 + 60)
        n = i + 1
        roi_records.append(
            RoiStateRecord(
                identity=CatalogueIdentity(
                    site=SITE,
                    ssid=SSID,
                    ffid=FFID,
                    roiid=f"{FFID}__roi{n:05d}",
                    objid=f"{SSID}__obj{n:05d}",
                ),
                action=CatalogueAction.CREATED,
                roi_class=RoiClass.TOOTH,
                bbox=box,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN,
                    producer_id="tester",
                    revision_id=f"roi-seed-{n:05d}",
                    recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                ),
            )
        )
    with settings.catalogue_client() as client:
        client.write_roi_states(roi_records)

    load_count = 0
    predictors: list[_FakeSAM2Predictor] = []

    def fake_factory(model_config, checkpoint_path, *, device="cpu", expected_sha256=None):
        nonlocal load_count
        load_count += 1
        pred = _FakeSAM2Predictor()
        predictors.append(pred)
        return Segmenter(
            model_config,
            checkpoint_path,
            device=device,
            expected_sha256=expected_sha256,
            _predictor=pred,
        )

    monkeypatch.setattr(seg_mod, "_TEST_SEGMENTER_FACTORY", fake_factory)

    # Spy on S3 downloads to count checkpoint & fullframe downloads
    dl_keys: list[str] = []
    from ichthyoflow.stores.s3 import ObjectStore

    orig_get_file = ObjectStore.get_file

    def spy_get_file(self, key, path, *, verify=True):
        dl_keys.append(self.full_key(key))
        return orig_get_file(self, key, path, verify=verify)

    with patch.object(ObjectStore, "get_file", spy_get_file):
        # Run 1: segments all 40 ROIs with defaults (auto_verify=False)
        out1 = segment_rois(ffid=FFID, model_ref=model_ref, render_annotated=True)

        assert load_count == 1, "SAM2 model must load exactly once for all 40 ROIs"
        assert predictors[0].predict_calls == 40
        assert dl_keys.count(f"models/{model_ref.name}") == 1
        # Fullframe downloaded once for segmentation + once for render_annotated
        assert dl_keys.count(f"ichthyolith_imagery/{keys.fullframe_fullres(SITE, FFID)}") == 2
        assert out1["targets"] == 40
        assert out1["masks_written"] == 40
        assert out1["geometries_written"] == 40
        assert out1["geometries_skipped"] == 0
        assert out1["masks_empty"] == 0
        assert out1["masks_failed"] == 0
        assert out1["annotated_key"] == keys.fullframe_annotated(SITE, FFID)
        assert settings.store().exists(out1["annotated_key"])

        # Verify masks landed in fullframe coordinates in mask_geometry & mask_state
        with settings.catalogue_client() as client:
            first_roi = f"{FFID}__roi00001"
            states = client.current_mask_states(first_roi)
            assert len(states) == 1
            st = states[0]
            assert st.review_status == "inferred"
            assert st.model_name == model_ref.name
            assert st.model_sha256 == model_ref.sha256
            assert st.inference_parameter_hash == out1["inference_parameter_hash"]
            geom = get_geometry(client, st.mask_sha256)
            assert geom is not None
            # ROI 1 box is [40..120, 40..100], fake predictor insets 1px -> [41..119, 41..99]
            assert geom.mbox == BoundingBox(x1=41, y1=41, x2=119, y2=99)

        # Run 2: auto_verify=True with the same model -> MUST NOT re-download checkpoint,
        # MUST NOT insert duplicate mask_geometry rows, MUST append higher roi_mask_mark as verified
        dl_keys.clear()
        out2 = segment_rois(
            ffid=FFID, model_ref=model_ref, auto_verify=True, render_annotated=False
        )
        assert dl_keys.count(f"models/{model_ref.name}") == 0, "second run must use cached model"
        assert dl_keys.count(f"ichthyolith_imagery/{keys.fullframe_fullres(SITE, FFID)}") == 1
        assert out2["geometries_written"] == 0
        assert out2["geometries_skipped"] == 40
        assert out2["masks_written"] == 40

        with settings.catalogue_client() as client:
            st2 = client.current_mask_states(f"{FFID}__roi00001")[0]
            assert st2.review_status == "verified"
            assert st2.roi_mask_mark > st.roi_mask_mark
            assert st2.mask_sha256 == st.mask_sha256


def test_segment_rois_drafts_and_human_precedence(env, monkeypatch: pytest.MonkeyPatch):
    settings, model_ref = env

    # Seed 1 numbered ROI (with an existing human mask) + 1 draft ROI
    roi_box = BoundingBox(x1=50, y1=50, x2=150, y2=130)
    draft_box = BoundingBox(x1=300, y1=200, x2=420, y2=310)
    roi_ident = CatalogueIdentity(
        site=SITE, ssid=SSID, ffid=FFID, roiid=f"{FFID}__roi00001", objid=f"{SSID}__obj00001"
    )
    draft_ident = DraftIdentity(
        site=SITE, ssid=SSID, ffid=FFID, draft_id=keys.draft_id(FFID, draft_box)
    )
    with settings.catalogue_client() as client:
        alloc = client.write_roi_states(
            [
                RoiStateRecord(
                    identity=roi_ident,
                    action=CatalogueAction.CREATED,
                    roi_class=RoiClass.TOOTH,
                    bbox=roi_box,
                    provenance=ProcessingProvenance(
                        producer_kind=ProducerKind.HUMAN,
                        producer_id="reviewer",
                        revision_id="roi-human-1",
                        recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                    ),
                ),
                RoiStateRecord(
                    identity=draft_ident,
                    action=CatalogueAction.CREATED,
                    roi_class=RoiClass.DENTICLE,
                    bbox=draft_box,
                    confidence=0.88,
                    provenance=ProcessingProvenance(
                        producer_kind=ProducerKind.INFERENCE,
                        producer_id="sati",
                        revision_id="draft-det-1",
                        recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                        model_ref=model_ref,
                        inference_parameter_hash="1" * 64,
                        tool_versions={"sati": "0.1.0"},
                    ),
                ),
            ]
        )
        roi_mark = int(alloc[0].mark or 0)

        # Write a human mask state on roi00001
        human_bm = np.ones((40, 40), dtype=bool)
        human_geom = from_bitmap(FFID, human_bm, origin=(60, 60))
        put_geometry(client, human_geom, site=SITE, ssid=SSID)
        client.write_mask_state(
            MaskStateRecord(
                roi=RoiStateRef(
                    identity=roi_ident, roi_revision_id="roi-human-1", roi_mark=roi_mark, bbox=roi_box
                ),
                objid=roi_ident.objid,
                mask_sha256=human_geom.mask_sha256,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN,
                    producer_id="reviewer",
                    revision_id="mask-human-1",
                    recorded_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
                ),
            )
        )

    monkeypatch.setattr(
        seg_mod,
        "_TEST_SEGMENTER_FACTORY",
        lambda cfg, ckpt, *, device="cpu", expected_sha256=None: Segmenter(
            cfg, ckpt, device=device, expected_sha256=expected_sha256, _predictor=_FakeSAM2Predictor()
        ),
    )

    out = segment_rois(ffid=FFID, model_ref=model_ref, render_annotated=False)
    assert out["targets"] == 2
    assert out["masks_written"] == 2

    with settings.catalogue_client() as client:
        # Draft mask recorded with objid=None
        draft_states = client.current_mask_states(draft_ident.draft_id)
        assert len(draft_states) == 1
        assert draft_states[0].objid is None
        assert draft_states[0].review_status == "inferred"

        # Human mask on roi00001 remains current even though inference state was appended
        all_roi_masks = client.mask_states(roi_ident.roiid)
        assert len(all_roi_masks) == 2
        current_roi_mask = client.current_mask_states(roi_ident.roiid)[0]
        assert current_roi_mask.mask_sha256 == human_geom.mask_sha256
        assert current_roi_mask.producer_kind == ProducerKind.HUMAN.value


def test_segment_rois_rejects_invalid_inputs_before_io(env):
    _settings, model_ref = env
    with pytest.raises(ValueError):
        segment_rois(ffid="not-a-valid-ffid", model_ref=model_ref)
    with pytest.raises(ValueError, match="multimask_output=False"):
        segment_rois(ffid=FFID, model_ref=model_ref, options={"multimask_output": True})
    with pytest.raises(LookupError, match="not registered"):
        segment_rois(
            ffid=FFID,
            model_ref=ModelRef(name="sam2.1_hiera_large.pt", sha256="f" * 64),
        )
