"""End-to-end tests for the ``detect_rois`` SATI GPU flow (tasks 1.3, 4.3, 2.3, 1.3d)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import torch
from moto import mock_aws
from PIL import Image
from prefect.testing.utilities import prefect_test_harness
from sati.backends import SliceDetection
from sati.checkpoints import build_inference_contract, finalize_checkpoint
from sati.errors import CheckpointContractError, PreprocessingOverrideRefused

from _catalogue_helper import build_in_process_catalogue
from ichthyoflow.core import keys
from ichthyoflow.core.ids import draft_id, parse_ffid
from ichthyoflow.core.recipes import resolve_sati_options
from ichthyoflow.flows import detect_rois as det_mod
from ichthyoflow.flows.detect_rois import (
    _build_sati_config,
    detect_rois,
    final_detections_to_detected_rois,
)
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
    FullframeRegistration,
    ModelRef,
    ModelRegistration,
    ModelTask,
    ProcessingProvenance,
    ProducerKind,
    RoiClass,
    RoiStateRecord,
)
from ichthyoflow.settings import Settings, override_catalogue_client

SITE = "ODP-1260"
SSID = "137__ODP-1260__B_17R_7W_131-132cm__N1of1"
FFID = f"{SSID}_Z200"
CLASS_MAP = {0: "tooth", 1: "denticle", 2: "fragment", 3: "other"}


@dataclass(frozen=True)
class _FakeFinalDet:
    bbox_fullres_xyxy: tuple[float, float, float, float]
    score: float
    class_id: int


class _DeterministicBackend:
    """Fake SATI Backend returning fixed detections on every emitted slice."""

    def __init__(self, slice_dets: list[SliceDetection]) -> None:
        self._slice_dets = list(slice_dets)
        self.load_calls = 0
        self.loaded_path: Path | None = None
        self.predict_calls = 0
        self.last_kwargs: dict[str, object] = {}

    def train(self, data_yaml, cfg, *, resume_from=None):
        raise NotImplementedError

    def load(self, model_ref: Path | str) -> None:
        self.load_calls += 1
        self.loaded_path = Path(model_ref)

    def predict(
        self,
        slices: list[np.ndarray],
        *,
        imgsz: int,
        confidence_threshold: float,
        iou: float,
        agnostic_nms: bool,
        device: str | None = None,
    ) -> list[list[SliceDetection]]:
        self.predict_calls += 1
        self.last_kwargs = {
            "imgsz": imgsz,
            "confidence_threshold": confidence_threshold,
            "iou": iou,
            "agnostic_nms": agnostic_nms,
            "device": device,
        }
        kept = [d for d in self._slice_dets if d.score >= confidence_threshold]
        return [list(kept) for _ in slices]

    def export(self, checkpoint, *, fmt: str, imgsz: int) -> Path:
        raise NotImplementedError


def _make_finalized_sati_checkpoint(tmp_path: Path, *, nominal_slice_size: int = 1024) -> Path:
    """Create a minimal real PyTorch file carrying SATI's embedded InferenceContract."""
    resolved = resolve_sati_options({"nominal_slice_size": nominal_slice_size})
    cfg = _build_sati_config(resolved, batch_size=16, device="cpu")
    cfg.model.num_classes = len(CLASS_MAP)
    cfg.model.ultralytics.architecture.name = "yolo26s"
    contract = build_inference_contract(cfg, class_mapping=CLASS_MAP, command="train")

    native = tmp_path / "native_best.pt"
    torch.save({"model": {"dummy": torch.tensor([1.0])}}, native)
    artifact, _digest = finalize_checkpoint(
        native,
        role="best",
        output_dir=tmp_path / "finalized",
        contract=contract,
    )
    return artifact


def _seed_fullframe(
    settings: Settings,
    tmp_path: Path,
    *,
    ffid: str,
    width: int = 1200,
    height: int = 900,
) -> str:
    parts = parse_ffid(ffid)
    ff_img = np.random.default_rng(17).integers(0, 255, (height, width, 3), dtype=np.uint8)
    ff_file = tmp_path / f"{ffid}.png"
    Image.fromarray(ff_img).save(ff_file, "PNG")
    ff_key = keys.fullframe_fullres(parts.site, ffid)
    settings.store().put_immutable_file(ff_key, ff_file, content_type="image/png")

    with settings.catalogue_client() as client:
        client.register_fullframe(
            FullframeRegistration(
                site=parts.site,
                sample=parts.sample,
                nof=parts.nof,
                internal_id=parts.internal_id,
                ffid=ffid,
                zoom=parts.zoom,
                instrument_id="whoi_keyence",
                acquired_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                width=width,
                height=height,
                ff_key=ff_key,
            )
        )
    return ff_key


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

    ckpt_path = _make_finalized_sati_checkpoint(tmp_path)
    ckpt_bytes = ckpt_path.read_bytes()
    ckpt_sha = hashlib.sha256(ckpt_bytes).hexdigest()
    model_ref = ModelRef(name=ckpt_path.name, sha256=ckpt_sha)

    factory, tc, _ = build_in_process_catalogue(tmp_path / "ichthyolith_db")
    with mock_aws(), tc, override_catalogue_client(factory):
        settings = Settings.from_env()
        bucket = settings.bucket_store()
        bucket.client.create_bucket(Bucket="paleofishes")
        settings.provision()

        bucket.put_immutable(f"models/{model_ref.name}", ckpt_bytes)
        with settings.catalogue_client() as client:
            client.register_model(
                ModelRegistration(
                    name=model_ref.name,
                    sha256=model_ref.sha256,
                    size_bytes=len(ckpt_bytes),
                    task=ModelTask.DETECTOR,
                    framework="sati",
                    s3_key=f"models/{model_ref.name}",
                )
            )
        _seed_fullframe(settings, tmp_path, ffid=FFID, width=1200, height=900)
        yield settings, model_ref, tmp_path


# --- Coordinate rounding & label mapping tests --------------------------------


def test_final_detections_rounding_clamping_and_class_validation():
    dets = [
        _FakeFinalDet((10.9, 20.1, 50.1, 60.9), 0.87, 0),
        _FakeFinalDet((-3.4, -0.2, 1205.7, 902.1), 1.2, 1),
        _FakeFinalDet((1205.0, 10.0, 1210.0, 40.0), 0.5, 2),  # completely out of bounds -> skipped
    ]
    rois = final_detections_to_detected_rois(
        dets, class_mapping=CLASS_MAP, width=1200, height=900
    )
    assert len(rois) == 2
    assert rois[0].bbox == BoundingBox(x1=10, y1=20, x2=51, y2=61)
    assert rois[0].roi_class is RoiClass.TOOTH
    assert rois[0].confidence == pytest.approx(0.87)

    assert rois[1].bbox == BoundingBox(x1=0, y1=0, x2=1200, y2=900)
    assert rois[1].roi_class is RoiClass.DENTICLE
    assert rois[1].confidence == 1.0

    with pytest.raises(ValueError, match="class_id=99"):
        final_detections_to_detected_rois(
            [_FakeFinalDet((10.0, 10.0, 30.0, 30.0), 0.5, 99)],
            class_mapping=CLASS_MAP,
            width=100,
            height=100,
        )

    with pytest.raises(ValueError, match="not a supported RoiClass"):
        final_detections_to_detected_rois(
            [_FakeFinalDet((10.0, 10.0, 30.0, 30.0), 0.5, 0)],
            class_mapping={0: "jellyfish"},
            width=100,
            height=100,
        )


# --- End-to-end detection, caching, provenance & drafts -----------------------


def test_detect_rois_writes_drafts_caches_model_and_renders_annotated(
    env, monkeypatch: pytest.MonkeyPatch
):
    settings, model_ref, _tmp = env
    # With 1200x900 and start_scale=1/3 -> single 400x300 level stretched to 1024x1024.
    # Slice boxes are mapped back linearly: x_full = x_slice * 1200/1024, y_full = y_slice * 900/1024.
    fake_dets = [
        SliceDetection(bbox_xyxy=(100.0, 100.0, 260.0, 220.0), score=0.91, class_id=0),
        SliceDetection(bbox_xyxy=(500.0, 400.0, 680.0, 560.0), score=0.77, class_id=1),
    ]
    backends: list[_DeterministicBackend] = []

    def factory(_ckpt: Path, _device: str | None) -> _DeterministicBackend:
        b = _DeterministicBackend(fake_dets)
        backends.append(b)
        return b

    monkeypatch.setattr(det_mod, "_TEST_BACKEND_FACTORY", factory)

    dl_keys: list[str] = []
    from ichthyoflow.stores.s3 import ObjectStore

    orig_get_file = ObjectStore.get_file

    def spy_get_file(self, key, path, *, verify=True):
        dl_keys.append(self.full_key(key))
        return orig_get_file(self, key, path, verify=verify)

    with patch.object(ObjectStore, "get_file", spy_get_file):
        out1 = detect_rois(ffid=FFID, model_ref=model_ref, render_annotated=True)

        assert len(backends) == 1
        assert backends[0].load_calls == 1
        assert backends[0].last_kwargs == {
            "imgsz": 1024,
            "confidence_threshold": 0.05,
            "iou": 0.7,
            "agnostic_nms": False,
            "device": None,
        }
        assert dl_keys.count(f"models/{model_ref.name}") == 1
        # Fullframe downloaded once for detection + once for render_annotated
        assert dl_keys.count(f"ichthyolith_imagery/{keys.fullframe_fullres(SITE, FFID)}") == 2

        assert out1["detections"] == 2
        assert out1["drafts_written"] == 2
        assert out1["matched_rois_written"] == 0
        assert out1["drafts_retired"] == 0
        assert out1["auto_verified_roiids"] == []
        assert out1["annotated_key"] == keys.fullframe_annotated(SITE, FFID)
        assert settings.store().exists(out1["annotated_key"])
        assert set(out1["tool_versions"]) >= {"ichthyoflow", "sati", "ultralytics", "opencv-python", "torch"}

        with settings.catalogue_client() as client:
            cur = client.current_roi_states(FFID)
            assert len(cur) == 2
            assert all(row.roiid is None for row in cur.values())
            assert client.numbering_history(SSID).roi_numbers == []
            classes = {row.roi_class for row in cur.values()}
            assert classes == {RoiClass.TOOTH.value, RoiClass.DENTICLE.value}
            for row in cur.values():
                assert row.model_name == model_ref.name
                assert row.model_sha256 == model_ref.sha256
                assert row.inference_parameter_hash == out1["inference_parameter_hash"]

        # Run 2 with one dropped detection and one new detection:
        # - MUST NOT re-download checkpoint (served from ModelCache)
        # - Retires the dropped draft and writes the new draft
        dl_keys.clear()
        fake_dets_2 = [
            fake_dets[0],
            SliceDetection(bbox_xyxy=(720.0, 200.0, 860.0, 340.0), score=0.84, class_id=3),
        ]
        monkeypatch.setattr(
            det_mod,
            "_TEST_BACKEND_FACTORY",
            lambda _ckpt, _dev: _DeterministicBackend(fake_dets_2),
        )
        out2 = detect_rois(ffid=FFID, model_ref=model_ref, render_annotated=False)
        assert dl_keys.count(f"models/{model_ref.name}") == 0, "second run must use cached model"
        assert dl_keys.count(f"ichthyolith_imagery/{keys.fullframe_fullres(SITE, FFID)}") == 1
        assert out2["drafts_written"] == 2
        assert out2["drafts_retired"] == 1
        assert out2["annotated_key"] is None

        with settings.catalogue_client() as client:
            cur2 = client.current_roi_states(FFID)
            assert len(cur2) == 2
            assert {row.roi_class for row in cur2.values()} == {
                RoiClass.TOOTH.value,
                RoiClass.OTHER.value,
            }


def test_detect_rois_matches_numbered_rois_preserves_human_and_auto_verifies(
    env, monkeypatch: pytest.MonkeyPatch
):
    settings, model_ref, _tmp = env
    # Seed 1 numbered ROI matching detection 1's projected box (~[117, 87, 305, 194])
    roi_box = BoundingBox(x1=117, y1=87, x2=305, y2=194)
    # Seed 1 human-rejected draft at detection 2's exact projected box
    # 500*1200/1024=585.9375 -> 585, 400*900/1024=351.5625 -> 351,
    # 680*1200/1024=796.875 -> 797, 560*900/1024=492.1875 -> 493
    rejected_box = BoundingBox(x1=585, y1=351, x2=797, y2=493)
    rejected_draft = draft_id(FFID, rejected_box)

    with settings.catalogue_client() as client:
        client.write_roi_states(
            [
                RoiStateRecord(
                    identity=CatalogueIdentity(
                        site=SITE,
                        ssid=SSID,
                        ffid=FFID,
                        roiid=f"{FFID}__roi00001",
                        objid=f"{SSID}__obj00001",
                    ),
                    action=CatalogueAction.CREATED,
                    roi_class=RoiClass.TOOTH,
                    bbox=roi_box,
                    provenance=ProcessingProvenance(
                        producer_kind=ProducerKind.HUMAN,
                        producer_id="reviewer",
                        revision_id="seed-human-1",
                        recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                    ),
                ),
                RoiStateRecord(
                    identity=DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=rejected_draft),
                    action=CatalogueAction.DELETED,
                    roi_class=RoiClass.DENTICLE,
                    bbox=None,
                    provenance=ProcessingProvenance(
                        producer_kind=ProducerKind.HUMAN,
                        producer_id="reviewer",
                        revision_id="seed-human-reject",
                        recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                    ),
                ),
            ]
        )

    dets = [
        SliceDetection(bbox_xyxy=(100.0, 100.0, 260.0, 220.0), score=0.92, class_id=0),  # matches roi00001
        SliceDetection(bbox_xyxy=(500.0, 400.0, 680.0, 560.0), score=0.81, class_id=1),  # human-rejected draft
        SliceDetection(bbox_xyxy=(720.0, 120.0, 860.0, 240.0), score=0.88, class_id=2),  # brand new box
    ]
    monkeypatch.setattr(
        det_mod, "_TEST_BACKEND_FACTORY", lambda _ckpt, _dev: _DeterministicBackend(dets)
    )

    out = detect_rois(ffid=FFID, model_ref=model_ref, auto_verify=True, render_annotated=False)
    assert out["detections"] == 3
    assert out["matched_rois_written"] == 1
    assert out["drafts_written"] == 2  # rejected_draft + new box
    # Only the brand-new box was active and gets auto-verified as roi00002;
    # human-rejected draft stays deleted!
    assert out["auto_verified_roiids"] == [f"{FFID}__roi00002"]

    with settings.catalogue_client() as client:
        cur = client.current_roi_states(FFID)
        assert set(cur) == {f"{FFID}__roi00001", f"{FFID}__roi00002"}
        # Human state on roi00001 still outranks the appended inference state
        assert cur[f"{FFID}__roi00001"].producer_kind == ProducerKind.HUMAN.value
        assert cur[f"{FFID}__roi00002"].roi_class == RoiClass.FRAGMENT.value
        assert rejected_draft not in cur


def test_detect_rois_three_fullframes_create_three_runs_and_reuse_cached_model(
    env, monkeypatch: pytest.MonkeyPatch
):
    settings, model_ref, tmp_path = env
    ffid2 = "138__ODP-1260__B_17R_7W_131-132cm__N1of1_Z200"
    ffid3 = "139__ODP-1260__B_17R_7W_131-132cm__N1of1_Z200"
    _seed_fullframe(settings, tmp_path, ffid=ffid2, width=1200, height=900)
    _seed_fullframe(settings, tmp_path, ffid=ffid3, width=1200, height=900)

    load_count = 0

    def factory(_ckpt: Path, _dev: str | None) -> _DeterministicBackend:
        nonlocal load_count
        load_count += 1
        return _DeterministicBackend(
            [SliceDetection(bbox_xyxy=(100.0, 100.0, 260.0, 220.0), score=0.9, class_id=0)]
        )

    monkeypatch.setattr(det_mod, "_TEST_BACKEND_FACTORY", factory)

    dl_keys: list[str] = []
    from ichthyoflow.stores.s3 import ObjectStore

    orig_get_file = ObjectStore.get_file

    def spy_get_file(self, key, path, *, verify=True):
        dl_keys.append(self.full_key(key))
        return orig_get_file(self, key, path, verify=verify)

    with patch.object(ObjectStore, "get_file", spy_get_file):
        results = [
            detect_rois(ffid=fid, model_ref=model_ref, render_annotated=False)
            for fid in (FFID, ffid2, ffid3)
        ]

    assert len(results) == 3
    assert [r["ffid"] for r in results] == [FFID, ffid2, ffid3]
    assert load_count == 3, "each fullframe run loads its model once in its run"
    assert dl_keys.count(f"models/{model_ref.name}") == 1, "model downloaded once across all 3 runs"


def test_detect_rois_retries_transient_failure_without_duplicating_states(
    env, monkeypatch: pytest.MonkeyPatch
):
    settings, model_ref, _tmp = env
    monkeypatch.setattr(
        det_mod,
        "_TEST_BACKEND_FACTORY",
        lambda _ckpt, _dev: _DeterministicBackend(
            [SliceDetection(bbox_xyxy=(100.0, 100.0, 260.0, 220.0), score=0.91, class_id=0)]
        ),
    )

    # Simulate a transient network error AFTER write_roi_states commits on attempt 1
    from ichthyolith_db.client import IchthyolithImprovClient

    orig_write = IchthyolithImprovClient.write_roi_states
    calls = {"n": 0}

    def flaky_write(self, records):
        calls["n"] += 1
        result = orig_write(self, records)
        if calls["n"] == 1:
            raise RuntimeError("transient connection reset after commit")
        return result

    with patch.object(IchthyolithImprovClient, "write_roi_states", flaky_write):
        out = detect_rois(ffid=FFID, model_ref=model_ref, render_annotated=False)

    assert calls["n"] == 2
    assert out["drafts_written"] == 1
    with settings.catalogue_client() as client:
        rows = client.current_roi_states(FFID)
        assert len(rows) == 1
        (draft_ent,) = rows
        # Deduplicated to a single revision with mark 0 (no duplicate envelopes or extra mark)
        all_rows = client.roi_states(draft_ent)
        assert len(all_rows) == 1
        assert all_rows[0].roi_mark == 0


def test_detect_rois_rejects_invalid_inputs_and_bad_checkpoints_without_retrying(
    env, monkeypatch: pytest.MonkeyPatch
):
    settings, model_ref, tmp_path = env

    # Invalid FFID rejected before IO
    with pytest.raises(ValueError):
        detect_rois(ffid="not-a-valid-ffid", model_ref=model_ref)

    # Unsupported options rejected before IO
    with pytest.raises(ValueError, match="unknown sati options"):
        detect_rois(ffid=FFID, model_ref=model_ref, options={"max_det": 300})

    # Unregistered model fails immediately
    with pytest.raises(LookupError, match="not registered"):
        detect_rois(ffid=FFID, model_ref=ModelRef(name="missing.pt", sha256="f" * 64))

    # Wrong model task (segmenter) rejected
    seg_bytes = b"not-a-detector"
    seg_sha = hashlib.sha256(seg_bytes).hexdigest()
    seg_ref = ModelRef(name="sam2.1_hiera_large.pt", sha256=seg_sha)
    settings.bucket_store().put_immutable(f"models/{seg_ref.name}", seg_bytes)
    with settings.catalogue_client() as client:
        client.register_model(
            ModelRegistration(
                name=seg_ref.name,
                sha256=seg_ref.sha256,
                size_bytes=len(seg_bytes),
                task=ModelTask.SEGMENTER,
                framework="sam2plus",
                s3_key=f"models/{seg_ref.name}",
            )
        )
    with pytest.raises(ValueError, match="expected 'detector'"):
        detect_rois(ffid=FFID, model_ref=seg_ref)

    # Pinned nominal_slice_size mismatch fails immediately with PreprocessingOverrideRefused
    with pytest.raises(PreprocessingOverrideRefused):
        detect_rois(
            ffid=FFID,
            model_ref=model_ref,
            options={"nominal_slice_size": 512},
            render_annotated=False,
        )

    # Native checkpoint lacking embedded sati_inference_contract fails immediately
    native_path = tmp_path / "native_unfinalized.pt"
    torch.save({"model": {"dummy": torch.tensor([1.0])}}, native_path)
    native_bytes = native_path.read_bytes()
    native_ref = ModelRef(
        name="native_unfinalized.pt", sha256=hashlib.sha256(native_bytes).hexdigest()
    )
    settings.bucket_store().put_immutable(f"models/{native_ref.name}", native_bytes)
    with settings.catalogue_client() as client:
        client.register_model(
            ModelRegistration(
                name=native_ref.name,
                sha256=native_ref.sha256,
                size_bytes=len(native_bytes),
                task=ModelTask.DETECTOR,
                framework="sati",
                s3_key=f"models/{native_ref.name}",
            )
        )
    with pytest.raises(CheckpointContractError):
        detect_rois(ffid=FFID, model_ref=native_ref, render_annotated=False)


def test_detect_rois_autoverify_recovers_after_numbering_commit_with_mask_carryover(
    env, monkeypatch: pytest.MonkeyPatch
):
    from ichthyoflow.core.ids import draft_id
    from ichthyoflow.core.masks import from_bitmap
    from ichthyoflow.schemas.catalogue import (
        CatalogueAction,
        DraftIdentity,
        MaskStateRecord,
        ProcessingProvenance,
        ProducerKind,
        RoiClass,
        RoiStateRecord,
        RoiStateRef,
    )
    from ichthyoflow.stores.catalogue import put_geometry
    from ichthyolith_db.client import IchthyolithImprovClient

    settings, model_ref, _tmp = env

    # Seed an existing HUMAN active draft with a mask (so detection leaves it active for
    # auto-verify numbering + mask carry-over), alongside a new detection that becomes a second draft.
    existing_box = BoundingBox(x1=100, y1=100, x2=260, y2=220)
    existing_draft = draft_id(FFID, existing_box)
    draft_ident = DraftIdentity(site=SITE, ssid=SSID, ffid=FFID, draft_id=existing_draft)
    bmp = np.ones((40, 40), dtype=bool)
    geom = from_bitmap(FFID, bmp, origin=(120, 120))
    with settings.catalogue_client() as client:
        alloc = client.write_roi_state(
            RoiStateRecord(
                identity=draft_ident,
                action=CatalogueAction.CREATED,
                roi_class=RoiClass.TOOTH,
                bbox=existing_box,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.HUMAN,
                    producer_id="prior-reviewer",
                    revision_id="prior-draft-1",
                    recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                ),
            )
        )
        put_geometry(client, geom, site=SITE, ssid=SSID)
        client.write_mask_state(
            MaskStateRecord(
                roi=RoiStateRef(
                    identity=draft_ident,
                    roi_revision_id="prior-draft-1",
                    roi_mark=int(alloc.mark or 0),
                    bbox=existing_box,
                ),
                objid=None,
                mask_sha256=geom.mask_sha256,
                provenance=ProcessingProvenance(
                    producer_kind=ProducerKind.INFERENCE,
                    producer_id="sam2plus",
                    revision_id="prior-draft-mask-1",
                    recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                ),
            )
        )

    # Detector emits one new box (lifted from slice space) -> becomes a second draft before numbering.
    monkeypatch.setattr(
        det_mod,
        "_TEST_BACKEND_FACTORY",
        lambda _ckpt, _dev: _DeterministicBackend(
            [
                SliceDetection(bbox_xyxy=(140.0, 100.0, 220.0, 180.0), score=0.92, class_id=0),
            ]
        ),
    )

    orig_write = IchthyolithImprovClient.write_roi_states
    write_calls = {"n": 0}

    def flaky_write(self, records):
        write_calls["n"] += 1
        result = orig_write(self, records)
        # Call 1 = detection writes; Call 2 = numbering + draft retirement.
        # Inject lost response right after call 2 commits, BEFORE mask carry-over!
        if write_calls["n"] == 2:
            raise RuntimeError("lost response immediately after numbering committed")
        return result

    with patch.object(IchthyolithImprovClient, "write_roi_states", flaky_write):
        out = detect_rois(
            ffid=FFID, model_ref=model_ref, auto_verify=True, render_annotated=False
        )

    assert write_calls["n"] == 3, "call 1=det, call 2=numbering (lost resp), call 3=numbering replay"
    assert len(out["auto_verified_roiids"]) == 2
    with settings.catalogue_client() as client:
        current = client.current_roi_states(FFID)
        assert set(current) == set(out["auto_verified_roiids"])
        # Find the numbered ROI corresponding to existing_box and confirm its mask carried over.
        carried_roi = next(
            eid for eid, row in current.items() if row.x1 == existing_box.x1 and row.y1 == existing_box.y1
        )
        carried_masks = client.current_mask_states(carried_roi)
        assert len(carried_masks) == 1
        assert carried_masks[0].mask_sha256 == geom.mask_sha256


def test_detect_rois_records_commit_versions_and_runtime_provenance(
    env, monkeypatch: pytest.MonkeyPatch
):
    from ichthyoflow.schemas.catalogue import RecordType

    settings, model_ref, _tmp = env
    backends: list[_DeterministicBackend] = []

    def _make_backend(_ckpt: Path, _dev: str | None) -> _DeterministicBackend:
        b = _DeterministicBackend(
            [SliceDetection(bbox_xyxy=(100.0, 100.0, 260.0, 220.0), score=0.9, class_id=0)]
        )
        backends.append(b)
        return b

    monkeypatch.setattr(det_mod, "_TEST_BACKEND_FACTORY", _make_backend)
    monkeypatch.setenv("ICHTHYOFLOW_COMMIT", "1111222233334444")
    monkeypatch.setenv("SATI_COMMIT", "5555666677778888")

    out1 = detect_rois(
        ffid=FFID,
        model_ref=model_ref,
        batch_size=8,
        device="cpu",
        render_annotated=False,
    )
    assert backends[0].last_kwargs["device"] == "cpu"
    assert "+g111122223333" in out1["tool_versions"]["ichthyoflow"]
    assert "+g555566667777" in out1["tool_versions"]["sati"]
    assert out1["device"] == "cpu"
    assert out1["batch_size"] == 8

    with settings.catalogue_client() as client:
        (draft_ent,) = client.current_roi_states(FFID)
        envs = client.provenance(draft_ent, kind=RecordType.ROI_STATE)
        assert len(envs) == 1
        assert envs[0]["data"]["options"]["runtime"] == {"device": "cpu", "batch_size": 8}

    monkeypatch.setenv("SATI_COMMIT", "9999aaaabbbbcccc")
    out2 = detect_rois(
        ffid=FFID,
        model_ref=model_ref,
        batch_size=8,
        device="cpu",
        render_annotated=False,
    )
    assert out2["recipe_identity"] != out1["recipe_identity"]
