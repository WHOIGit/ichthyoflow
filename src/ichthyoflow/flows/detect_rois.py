"""GPU ROI detection flow (``gpu-sati`` pool, ``[sati]`` extra).

Implements ``deploy-flows-and-workers`` tasks 1.3 and 4.3 and the SATI detector
handoff contract:
- Runs one registered fullframe per Prefect flow run, loading the detached SATI
  PyTorch checkpoint once per run through :class:`ModelCache` (SHA-256 verified
  under ``ICHTHYOFLOW_CACHE_DIR``) and downloading the canonical fullframe PNG
  once per run.
- Validates the checkpoint's embedded ``sati_inference_contract`` (including
  pinned ``nominal_slice_size`` and ``image_format``) and resolves class labels
  from the contract's ``class_mapping``.
- Runs SATI's in-memory ``infer_frame`` pipeline (slice pyramid -> backend
  prediction -> two-stage ``covis_fusion`` recombination) with rendering off,
  consuming only ``final_detections`` (equivalent to ``final_merge`` rows).
- Converts full-resolution half-open float ``xyxy`` boxes to integer
  :class:`BoundingBox` coordinates using an explicit outward rounding rule:
  ``floor`` upper-left ``(x1, y1)`` and ``ceil`` lower-right ``(x2, y2)``,
  clamped to ``[0, width] x [0, height]`` with positive-area checks.
- Persists append-only ``roi_state`` records through :class:`IchthyolithImprovClient`
  using :func:`plan_detection_writes` (new/ambiguous boxes become drafts, strict
  one-to-one ``IoU >= 0.5`` matches append inference states to numbered ROIs,
  superseded unreviewed drafts are retired). When ``auto_verify=True``, force-
  validates and numbers active drafts in reading order via
  :func:`validate_and_number_drafts`.

``sati`` and ``torch`` are imported lazily inside the execution helpers so CPU
worker images can import this module and the flow registry without GPU
dependencies.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import logging
import math
import os
import subprocess
import tempfile
import uuid
import warnings
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ichthyolith_db.index import RoiStateIndex
from prefect import flow, get_run_logger, task
from prefect.runtime import flow_run, task_run

from ichthyoflow.core.drafts import (
    DraftValidationPlan,
    execute_draft_validation_plan,
    plan_detection_writes,
    plan_draft_validation,
)
from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.core.recipes import (
    inference_parameter_hash,
    recipe_identity,
    resolve_sati_options,
)
from ichthyoflow.flows.import_rois import render_annotated_task
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    ModelRef,
    ModelTask,
    ProcessingProvenance,
    ProducerKind,
    RoiClass,
    RoiStateRecord,
    RoiStateRef,
)
from ichthyoflow.schemas.ingestion import DetectedRoi
from ichthyoflow.settings import Settings
from ichthyoflow.stores.catalogue import require_fullframe

PRODUCER_ID = "ichthyoflow-sati"
SYSTEM_PRODUCER_ID = "ichthyoflow-sati-retire"
AUTOVERIFY_PRODUCER_ID = "ichthyoflow-sati-autoverify"
OP_KIND = "detect_rois"

_module_logger = logging.getLogger(__name__)

# Optional test hook: factory(checkpoint_path, device) -> SATI Backend-like.
_TEST_BACKEND_FACTORY: Callable[[Path, str | None], Any] | None = None


def _git_short_commit(repo_dir: Path) -> str | None:
    if not (repo_dir / ".git").exists():
        return None
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "--short=12", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
    except Exception:
        return None
    return out or None


def _pkg_version(name: str, default: str = "unknown") -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return default


def _commit_qualified_version(
    dist_name: str,
    env_var: str,
    repo_dir: Path | None,
    default: str = "unknown",
) -> str:
    base = _pkg_version(dist_name, default)
    if "+" in base:
        return base
    commit = (os.environ.get(env_var) or "").strip()
    if not commit and repo_dir is not None:
        commit = _git_short_commit(repo_dir) or ""
    if commit:
        return f"{base}+g{commit[:12]}"
    return base


def _sati_repo_dir() -> Path | None:
    try:
        import sati

        return Path(sati.__file__).resolve().parents[2]
    except Exception:
        return None


def _resolve_device(device: str | None) -> str:
    if device is not None:
        return device
    if _TEST_BACKEND_FACTORY is not None:
        return "cpu"
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def _sati_tool_versions() -> dict[str, str]:
    """Capture the installed software stack versions (with build commits) that affect SATI outputs."""
    return {
        "ichthyoflow": _commit_qualified_version(
            "ichthyoflow",
            "ICHTHYOFLOW_COMMIT",
            Path(__file__).resolve().parents[3],
            default="0.0.0",
        ),
        "sati": _commit_qualified_version(
            "sati",
            "SATI_COMMIT",
            _sati_repo_dir(),
            default="unknown",
        ),
        "ultralytics": _pkg_version("ultralytics"),
        "opencv-python": _pkg_version("opencv-python"),
        "torch": _pkg_version("torch"),
    }


def _clamp_confidence(score: float) -> float:
    return max(0.0, min(1.0, float(score)))


def _state_digest(current_rois: Mapping[str, RoiStateIndex]) -> str:
    h = hashlib.sha256()
    for entity_id in sorted(current_rois):
        row = current_rois[entity_id]
        h.update(f"{entity_id}|{row.revision_id}|{row.action}\n".encode("utf-8"))
    return h.hexdigest()[:12]


def _retry_transient_detection_error(_task: Any, _task_run: Any, state: Any) -> bool:
    """Retry transient I/O or service errors; never retry validation, lookup, or contract errors."""
    exc = state.result(raise_on_failure=False)
    if isinstance(exc, (ValueError, LookupError, TypeError, FileNotFoundError)):
        return False
    if exc is not None and type(exc).__module__.startswith("sati."):
        return False
    return True


def final_detections_to_detected_rois(
    final_detections: Sequence[Any],
    *,
    class_mapping: Mapping[int, str],
    width: int,
    height: int,
    logger: Any = None,
) -> list[DetectedRoi]:
    """Convert SATI ``FinalDetection`` objects into validated :class:`DetectedRoi` instances.

    Rounding rule (explicit handoff contract):
    - Upper-left coordinates ``(x1, y1)`` are floored (``math.floor``) and clamped
      to ``[0, width]`` / ``[0, height]``.
    - Lower-right coordinates ``(x2, y2)`` are ceiled (``math.ceil``) and clamped
      to ``[0, width]`` / ``[0, height]``.
    - Any degenerate box with non-positive area after clamping is skipped with a
      warning.
    - Class IDs are resolved through ``class_mapping`` and validated against
      :class:`RoiClass`; unknown class IDs or labels raise :class:`ValueError`.
    """
    log = logger or _module_logger
    out: list[DetectedRoi] = []
    for det in final_detections:
        cls_id = int(det.class_id)
        if cls_id not in class_mapping:
            raise ValueError(
                f"SATI detection references class_id={cls_id} absent from checkpoint "
                f"class_mapping {dict(class_mapping)!r}"
            )
        raw_label = str(class_mapping[cls_id]).strip().lower()
        try:
            roi_class = RoiClass(raw_label)
        except ValueError as err:
            raise ValueError(
                f"checkpoint class_mapping[{cls_id}]={class_mapping[cls_id]!r} "
                f"is not a supported RoiClass ({[c.value for c in RoiClass]})"
            ) from err

        fx1, fy1, fx2, fy2 = (float(v) for v in det.bbox_fullres_xyxy)
        x1 = max(0, min(width, math.floor(fx1)))
        y1 = max(0, min(height, math.floor(fy1)))
        x2 = max(0, min(width, math.ceil(fx2)))
        y2 = max(0, min(height, math.ceil(fy2)))

        if x2 <= x1 or y2 <= y1:
            log.warning(
                "skipping degenerate SATI detection bbox=%r after clamping to %dx%d",
                det.bbox_fullres_xyxy,
                width,
                height,
            )
            continue

        out.append(
            DetectedRoi(
                bbox=BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2),
                roi_class=roi_class,
                confidence=_clamp_confidence(det.score),
            )
        )
    return out


def _build_sati_config(
    resolved_options: Mapping[str, Any],
    *,
    batch_size: int,
    device: str | None,
) -> Any:
    """Build an in-memory SATI ``RootConfig`` from canonical ichthyoflow options."""
    from sati.config_schemas import (
        DataConfig,
        ExperimentConfig,
        ModelArchitectureConfig,
        ModelConfig,
        PredictionConfig,
        RawDataSourceConfig,
        RecombinationConfig,
        RenderingConfig,
        RootConfig,
        SlicingConfig,
        TrainingConfig,
        UltralyticsModelConfig,
    )

    slicing_cfg = SlicingConfig.model_validate(resolved_options["slicing"])
    prediction_cfg = PredictionConfig.model_validate(resolved_options["prediction"])
    recomb_cfg = RecombinationConfig.model_validate(resolved_options["recombination"])
    return RootConfig(
        experiment=ExperimentConfig(name="ichthyoflow-detect"),
        data=DataConfig(source=RawDataSourceConfig(format="coco", uri=Path("unused.json"))),
        slicing=slicing_cfg,
        model=ModelConfig(
            ultralytics=UltralyticsModelConfig(
                architecture=ModelArchitectureConfig(source="ultralytics", name="placeholder"),
            ),
            num_classes=1,
            imgsz=slicing_cfg.nominal_slice_size,
        ),
        training=TrainingConfig(batch=batch_size, device=device),
        recombination=recomb_cfg,
        prediction=prediction_cfg,
        rendering=RenderingConfig(enabled=False),
    )


def _build_sati_backend(checkpoint_path: Path, *, device: str | None) -> Any:
    """Construct the SATI inference backend (or injected test backend)."""
    if _TEST_BACKEND_FACTORY is not None:
        return _TEST_BACKEND_FACTORY(checkpoint_path, device)

    from sati.backends import SliceDetection, UltralyticsBackend

    if device is None:
        return UltralyticsBackend()

    import cv2

    class _DeviceUltralyticsBackend(UltralyticsBackend):
        def __init__(self, target_device: str) -> None:
            super().__init__()
            self._device = target_device

        def predict(
            self,
            slices: list[Any],
            *,
            imgsz: int,
            confidence_threshold: float,
            iou: float,
            agnostic_nms: bool,
        ) -> list[list[SliceDetection]]:
            if self._model is None:
                raise RuntimeError("call load() before predict()")
            bgr = [cv2.cvtColor(s, cv2.COLOR_RGB2BGR) for s in slices]
            results = self._model.predict(
                bgr,
                imgsz=imgsz,
                conf=confidence_threshold,
                iou=iou,
                agnostic_nms=agnostic_nms,
                device=self._device,
                verbose=False,
            )
            out: list[list[SliceDetection]] = []
            for result in results:
                boxes = result.boxes
                out.append(
                    [
                        SliceDetection(
                            bbox_xyxy=tuple(float(v) for v in xyxy),
                            score=float(conf),
                            class_id=int(cls),
                        )
                        for xyxy, conf, cls in zip(
                            boxes.xyxy.tolist(), boxes.conf.tolist(), boxes.cls.tolist()
                        )
                    ]
                )
            return out

    return _DeviceUltralyticsBackend(device)


@task(retries=2, retry_delay_seconds=5, retry_condition_fn=_retry_transient_detection_error)
def detect_fullframe(
    ffid: str,
    model_ref: ModelRef,
    resolved_options: dict[str, Any],
    param_hash: str,
    *,
    auto_verify: bool = False,
    batch_size: int = 16,
    device: str | None = None,
) -> dict[str, Any]:
    """Load the SATI checkpoint and canonical fullframe once, run detection, and commit ROI states."""
    logger = get_run_logger()
    settings = Settings.from_env()
    store = settings.store()

    # 1. Validate fullframe and registered detector model before touching GPU/S3.
    with settings.catalogue_client() as client:
        ff = require_fullframe(client, ffid)
        model_record = client.get_model(model_ref.sha256)
        if model_record is None:
            raise LookupError(
                f"model_ref {model_ref.name!r} ({model_ref.sha256[:12]}...) "
                "is not registered in ichthyolith-db; register it first"
            )
        if model_record.task is not ModelTask.DETECTOR:
            raise ValueError(
                f"model_ref {model_ref.name!r} has task {model_record.task.value!r}, "
                "expected 'detector'"
            )
        current_rois = client.current_roi_states(ffid)

    # 2. Record durable operation metadata so task retries reuse revision_ids, timestamps,
    #    and persisted write plans without re-planning against post-numbering state.
    effective_device = _resolve_device(device)
    tool_versions = _sati_tool_versions()
    rec_id = recipe_identity(model_ref, param_hash, tool_versions)

    ledger = settings.ops_ledger()
    if flow_run.id is not None:
        op_id = f"{OP_KIND}:{ffid}:{flow_run.id}"
    else:
        op_id = (
            f"{OP_KIND}:{ffid}:{rec_id[:12]}:{effective_device}:"
            f"{'verified' if auto_verify else 'inferred'}:{_state_digest(current_rois)}"
        )
    op = ledger.begin_operation(
        op_id,
        kind=OP_KIND,
        target=ffid,
        detail={
            "revision_prefix": f"sati-{uuid.uuid4().hex[:8]}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "device": effective_device,
            "batch_size": batch_size,
            "tool_versions": tool_versions,
            "recipe_identity": rec_id,
            "prefect_flow_run_id": flow_run.id,
            "prefect_task_run_id": task_run.id,
        },
    )

    try:
        rev_prefix = op.detail["revision_prefix"]
        recorded_at = datetime.fromisoformat(op.detail["recorded_at"])
        stored_flow_run_id = op.detail.get("prefect_flow_run_id")
        stored_task_run_id = op.detail.get("prefect_task_run_id")
        stored_device = op.detail.get("device", effective_device)
        stored_batch_size = int(op.detail.get("batch_size", batch_size))
        tool_versions = dict(op.detail.get("tool_versions") or tool_versions)
        rec_id = str(op.detail.get("recipe_identity") or rec_id)
        stored_options = {
            **resolved_options,
            "runtime": {
                "device": stored_device,
                "batch_size": stored_batch_size,
            },
        }

        # Phase 1: Run SATI inference & plan detection writes once, persisting the plan
        # before the first catalogue write so retries replay the exact original records.
        if not op.detail.get("detection_plan_saved"):
            # 3. Fetch verified local checkpoint through ModelCache (never loads bytes into RAM).
            checkpoint_path = settings.model_cache().fetch(model_ref)

            # 4. Lazy-import SATI, verify embedded checkpoint contract, and load backend ONCE.
            from sati.checkpoints import apply_inference_contract
            from sati.infer import infer_frame, warn_on_pyramid_divergence
            from sati.io import read_image

            cfg = _build_sati_config(
                resolved_options, batch_size=stored_batch_size, device=device
            )
            contract = apply_inference_contract(cfg, checkpoint_path, command="infer")
            class_mapping = {int(k): str(v) for k, v in contract.class_mapping.items()}

            backend = _build_sati_backend(checkpoint_path, device=device)
            backend.load(checkpoint_path)

            # 5. Download & decode canonical fullframe PNG ONCE.
            with tempfile.TemporaryDirectory() as tmp:
                ff_path = store.get_file(ff.ff_key, Path(tmp) / "fullres.png")
                pixels = read_image(ff_path)

            img_h, img_w = int(pixels.shape[0]), int(pixels.shape[1])
            if (img_w, img_h) != (ff.width, ff.height):
                raise ValueError(
                    f"{ffid}: decoded fullframe dimensions {img_w}x{img_h} disagree with "
                    f"registered dimensions {ff.width}x{ff.height}"
                )

            # 6. Run sliced inference + covis_fusion recombination in memory.
            inference = infer_frame(ffid, pixels, cfg, backend)
            divergence = warn_on_pyramid_divergence(cfg, contract)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                divergence.check(inference.plan)
            for warning_msg in caught:
                logger.warning("%s: %s", ffid, warning_msg.message)

            detections = final_detections_to_detected_rois(
                inference.final_detections,
                class_mapping=class_mapping,
                width=img_w,
                height=img_h,
                logger=logger,
            )

            def _inf_prov(_entity_id: str, det_idx: int) -> ProcessingProvenance:
                return ProcessingProvenance(
                    producer_kind=ProducerKind.INFERENCE,
                    producer_id=PRODUCER_ID,
                    revision_id=f"{rev_prefix}-det-{det_idx:05d}",
                    batch_id=rev_prefix,
                    recorded_at=recorded_at,
                    model_ref=model_ref,
                    inference_parameter_hash=param_hash,
                    tool_versions=tool_versions,
                    prefect_flow_run_id=stored_flow_run_id,
                    prefect_task_run_id=stored_task_run_id,
                )

            def _sys_prov(draft_entity_id: str, parent_rev: str) -> ProcessingProvenance:
                coords_suffix = draft_entity_id.rsplit("__draft_", 1)[-1]
                return ProcessingProvenance(
                    producer_kind=ProducerKind.SYSTEM,
                    producer_id=SYSTEM_PRODUCER_ID,
                    revision_id=f"{rev_prefix}-retire-{coords_suffix}",
                    parent_revision_id=parent_rev,
                    batch_id=rev_prefix,
                    recorded_at=recorded_at,
                    prefect_flow_run_id=stored_flow_run_id,
                    prefect_task_run_id=stored_task_run_id,
                )

            with settings.catalogue_client() as client:
                latest_rois = client.current_roi_states(ffid)
                plan = plan_detection_writes(
                    ffid=ffid,
                    site=ff.site,
                    ssid=ff.ssid,
                    detections=detections,
                    current_states=latest_rois,
                    inference_provenance=_inf_prov,
                    system_provenance=_sys_prov,
                    options=stored_options,
                )

            detection_records = plan.all_records()
            op = ledger.update_operation_detail(
                op.op_id,
                {
                    "detection_plan_saved": True,
                    "detection_records": [r.model_dump(mode="json") for r in detection_records],
                    "counts": {
                        "detections": len(detections),
                        "matched_rois_written": len(plan.matched_roi_writes),
                        "drafts_written": len(plan.new_draft_writes),
                        "drafts_retired": len(plan.retired_draft_writes),
                    },
                },
            )

        counts = dict(op.detail["counts"])
        allocated_marks: list[dict[str, Any]] = list(op.detail.get("allocated_marks") or [])
        auto_verified_refs: list[RoiStateRef] = []

        with settings.catalogue_client() as client:
            if not op.detail.get("detections_committed"):
                detection_records = [
                    RoiStateRecord.model_validate(item)
                    for item in op.detail["detection_records"]
                ]
                if detection_records:
                    allocated = client.write_roi_states(detection_records)
                    allocated_marks = [item.model_dump(mode="json") for item in allocated]
                op = ledger.update_operation_detail(
                    op.op_id,
                    {
                        "detections_committed": True,
                        "allocated_marks": allocated_marks,
                    },
                )

            # Phase 2: Auto-verify numbering + draft retirement + mask carry-over.
            # Persist the numbering plan before committing so a lost response after
            # write_roi_states replays the exact plan and finishes mask carry-over.
            if auto_verify:
                if op.detail.get("verify_plan") is not None:
                    val_plan = DraftValidationPlan.from_detail(op.detail["verify_plan"])
                else:
                    val_plan = plan_draft_validation(
                        client,
                        ffid,
                        reviewer_id=AUTOVERIFY_PRODUCER_ID,
                        recorded_at=recorded_at,
                        revision_prefix=f"{rev_prefix}-verify",
                        force_validate_all=True,
                    )
                    op = ledger.update_operation_detail(
                        op.op_id,
                        {"verify_plan": val_plan.to_detail()},
                    )
                auto_verified_refs = execute_draft_validation_plan(client, val_plan)

        ledger.complete_operation(op.op_id)
    except BaseException as error:
        ledger.fail_operation(op.op_id, repr(error)[:500])
        raise

    logger.info(
        "%s: detected %d ROIs -> %d matched numbered, %d drafts written, %d drafts retired, "
        "%d auto-verified",
        ffid,
        counts["detections"],
        counts["matched_rois_written"],
        counts["drafts_written"],
        counts["drafts_retired"],
        len(auto_verified_refs),
    )
    return {
        "ffid": ffid,
        "model_ref": model_ref.model_dump(mode="json"),
        "device": stored_device,
        "batch_size": stored_batch_size,
        "inference_parameter_hash": param_hash,
        "recipe_identity": rec_id,
        "tool_versions": tool_versions,
        "detections": counts["detections"],
        "matched_rois_written": counts["matched_rois_written"],
        "drafts_written": counts["drafts_written"],
        "drafts_retired": counts["drafts_retired"],
        "auto_verified_roiids": [ref.identity.roiid for ref in auto_verified_refs],
        "allocated_marks": allocated_marks,
    }


@flow(name="detect-rois")
def detect_rois(
    ffid: str,
    model_ref: ModelRef,
    options: dict[str, Any] | None = None,
    auto_verify: bool = False,
    batch_size: int = 16,
    device: str | None = None,
    render_annotated: bool = True,
) -> dict[str, Any]:
    """Run SATI ROI detection on one registered fullframe.

    Defaults follow the Ichthyolith Standard (``nominal_slice_size=1024``,
    ``overlap_ratio=0.1``, ``start_scale=1/3`` then ``/3`` per level,
    ``confidence_threshold=0.05``, backend ``iou=0.7``, class-agnostic
    ``covis_fusion`` recombination with interior tile-cut removal, and
    ``auto_verify=False`` so new detections land as drafts awaiting review).
    """
    parse_ffid(ffid)
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError(f"batch_size must be a positive integer, got {batch_size!r}")
    resolved = resolve_sati_options(options)
    param_hash = inference_parameter_hash(resolved)

    summary = detect_fullframe(
        ffid=ffid,
        model_ref=model_ref,
        resolved_options=resolved,
        param_hash=param_hash,
        auto_verify=auto_verify,
        batch_size=batch_size,
        device=device,
    )
    changed = (
        summary["matched_rois_written"]
        + summary["drafts_written"]
        + summary["drafts_retired"]
        + len(summary["auto_verified_roiids"])
    )
    if render_annotated and changed > 0:
        ref = render_annotated_task(ffid)
        summary["annotated_key"] = ref.key
    else:
        summary["annotated_key"] = None
    return summary
