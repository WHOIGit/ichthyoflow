"""GPU ROI mask segmentation flow (``gpu-sam2plus`` pool, ``[sam2plus]`` extra).

Implements ``define-pipeline-data-contracts`` task 5.2 and
``deploy-flows-and-workers`` tasks 1.3 and 4.3:
- Batches one registered fullframe's current ROI states (numbered ROIs and/or
  drafts) in a single Prefect flow run.
- Loads the model checkpoint once per run through :class:`ModelCache`
  (verified by SHA-256 under ``ICHTHYOFLOW_CACHE_DIR``) and loads the canonical
  fullframe PNG once per run into memory.
- Runs ``sam2plus`` with ``multimask_output=False`` over windows of the
  canonical fullframe (never staged chips).
- Persists content-addressed ``mask_geometry`` rows first (insert-if-absent)
  and ``mask_state`` provenance envelopes second through
  :class:`IchthyolithImprovClient`, never copying RLEs into envelopes and never
  blocking on existing human states.

``sam2plus``, ``sam2``, and ``torch`` are imported lazily inside the execution
helper so CPU worker images can import this module and the flow registry without
GPU dependencies.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import os
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from ichthyolith_db.index import RoiStateIndex
from PIL import Image
from prefect import flow, get_run_logger, task
from prefect.runtime import flow_run, task_run

from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.core.masks import from_bitmap
from ichthyoflow.core.recipes import (
    inference_parameter_hash,
    recipe_identity,
    resolve_sam2plus_options,
)
from ichthyoflow.flows.import_rois import render_annotated_task
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueIdentity,
    DraftIdentity,
    MaskStateRecord,
    ModelRef,
    ProcessingProvenance,
    ProducerKind,
    RoiStateRef,
)
from ichthyoflow.settings import Settings
from ichthyoflow.stores.catalogue import geometry_to_row, require_fullframe
from ichthyoflow.stores.registry import OperationStatus

Image.MAX_IMAGE_PIXELS = None

PRODUCER_ID = "ichthyoflow-sam2plus"
OP_KIND = "segment_rois"

# Checkpoint filename prefix -> Hydra config name inside the installed `sam2` package.
_MODEL_CONFIG_PATTERNS: tuple[tuple[str, str], ...] = (
    ("sam2.1_hiera_large", "configs/sam2.1/sam2.1_hiera_l.yaml"),
    ("sam2.1_hiera_l", "configs/sam2.1/sam2.1_hiera_l.yaml"),
    ("sam2.1_hiera_base_plus", "configs/sam2.1/sam2.1_hiera_b+.yaml"),
    ("sam2.1_hiera_b+", "configs/sam2.1/sam2.1_hiera_b+.yaml"),
    ("sam2.1_hiera_small", "configs/sam2.1/sam2.1_hiera_s.yaml"),
    ("sam2.1_hiera_s", "configs/sam2.1/sam2.1_hiera_s.yaml"),
    ("sam2.1_hiera_tiny", "configs/sam2.1/sam2.1_hiera_t.yaml"),
    ("sam2.1_hiera_t", "configs/sam2.1/sam2.1_hiera_t.yaml"),
    ("sam2_hiera_large", "configs/sam2/sam2_hiera_l.yaml"),
    ("sam2_hiera_l", "configs/sam2/sam2_hiera_l.yaml"),
    ("sam2_hiera_base_plus", "configs/sam2/sam2_hiera_b+.yaml"),
    ("sam2_hiera_b+", "configs/sam2/sam2_hiera_b+.yaml"),
    ("sam2_hiera_small", "configs/sam2/sam2_hiera_s.yaml"),
    ("sam2_hiera_s", "configs/sam2/sam2_hiera_s.yaml"),
    ("sam2_hiera_tiny", "configs/sam2/sam2_hiera_t.yaml"),
    ("sam2_hiera_t", "configs/sam2/sam2_hiera_t.yaml"),
)

# Optional test hook: factory(model_config, checkpoint_path, device, expected_sha256) -> Segmenter-like.
_TEST_SEGMENTER_FACTORY: Callable[..., Any] | None = None


def infer_sam2_config(model_name: str) -> str:
    """Infer the SAM2 Hydra config path from a checkpoint filename (e.g. ``sam2.1_hiera_large.pt``)."""
    stem = Path(model_name).stem.lower()
    for token, cfg in _MODEL_CONFIG_PATTERNS:
        if stem == token or stem.startswith(f"{token}_") or stem.startswith(f"{token}-"):
            return cfg
    raise ValueError(
        f"cannot infer SAM2 config from checkpoint name {model_name!r}; "
        "pass sam2_config explicitly (e.g. 'configs/sam2.1/sam2.1_hiera_l.yaml')"
    )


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


def _ichthyoflow_version() -> str:
    try:
        base = importlib.metadata.version("ichthyoflow")
    except importlib.metadata.PackageNotFoundError:
        base = "0.0.0"
    if "+" in base:
        return base
    commit = (os.environ.get("ICHTHYOFLOW_COMMIT") or "").strip()
    if not commit:
        commit = _git_short_commit(Path(__file__).resolve().parents[3]) or ""
    if commit:
        return f"{base}+g{commit[:12]}"
    return base


def _clamp_confidence(score: float | None) -> float | None:
    if score is None:
        return None
    return max(0.0, min(1.0, float(score)))


def _roi_ref_from_index(row: RoiStateIndex) -> tuple[RoiStateRef, str | None]:
    if row.x1 is None or row.y1 is None or row.x2 is None or row.y2 is None:
        raise ValueError(f"ROI state {row.entity_id!r} has no bounding box")
    bbox = BoundingBox(x1=row.x1, y1=row.y1, x2=row.x2, y2=row.y2)
    if row.roiid is not None:
        if row.objid is None:
            raise ValueError(f"numbered ROI {row.roiid!r} is missing objid")
        identity: CatalogueIdentity | DraftIdentity = CatalogueIdentity(
            site=row.site,
            ssid=row.ssid,
            ffid=row.ffid,
            roiid=row.roiid,
            objid=row.objid,
        )
        target_objid: str | None = row.objid
    else:
        identity = DraftIdentity(
            site=row.site,
            ssid=row.ssid,
            ffid=row.ffid,
            draft_id=row.entity_id,
        )
        target_objid = None

    return (
        RoiStateRef(
            identity=identity,
            roi_revision_id=row.revision_id,
            roi_mark=row.roi_mark,
            bbox=bbox,
        ),
        target_objid,
    )


def _build_sam2plus_options(resolved: dict[str, Any]) -> Any:
    """Translate canonical ichthyoflow resolved options into ``sam2plus.SegmentOptions``."""
    from sam2plus import MarginMode, PostprocessOptions, SegmentOptions, SubpatchingOptions

    resize = resolved["fullframe_resize"]
    if isinstance(resize, (list, tuple)):
        resize_arg: tuple[int, int] | float | None = (int(resize[0]), int(resize[1]))
    elif resize is not None:
        # Resolved pixel sizes are always a 2-element [w, h] list, so any scalar
        # (even int 1 after JSON round-tripping of 1.0) is unambiguously a float scale.
        resize_arg = float(resize)
    else:
        resize_arg = None

    sub = resolved["subpatching"]
    sub_opts = (
        None
        if sub is None
        else SubpatchingOptions(
            patch_size=(int(sub["patch_size"][0]), int(sub["patch_size"][1])),
            mode=sub["mode"],
            padding_fill=(
                int(sub["padding_fill"][0]),
                int(sub["padding_fill"][1]),
                int(sub["padding_fill"][2]),
            ),
            allow_oversize=bool(sub["allow_oversize"]),
            oversize_padding=float(sub["oversize_padding"]),
        )
    )

    post = resolved["postprocess"]
    post_opts = PostprocessOptions(
        mask_size_threshold=float(post["mask_size_threshold"]),
        fill_holes=bool(post["fill_holes"]),
        margin=post["margin"],
        margin_mode=MarginMode(post["margin_mode"]),
    )
    return SegmentOptions(
        fullframe_resize=resize_arg,
        subpatching=sub_opts,
        postprocess=post_opts,
    )


def _resolve_device(device: str | None) -> str:
    if device is not None:
        return device
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def _target_digest(targets: Sequence[tuple[RoiStateRef, str | None]]) -> str:
    h = hashlib.sha256()
    for ref, objid in targets:
        h.update(f"{ref.identity.entity_id}|{objid or ''}|{ref.roi_revision_id}\n".encode("utf-8"))
    return h.hexdigest()[:12]


@task
def segment_fullframe_batch(
    ffid: str,
    model_ref: ModelRef,
    resolved_options: dict[str, Any],
    param_hash: str,
    *,
    sam2_config: str,
    entity_ids: list[str] | None = None,
    auto_verify: bool = False,
    device: str | None = None,
) -> dict[str, Any]:
    """Load the checkpoint and canonical fullframe once, segment all target ROIs, and commit."""
    logger = get_run_logger()
    settings = Settings.from_env()
    store = settings.store()

    # 1. Validate fullframe, registered model, and target ROI states before touching GPU/S3.
    with settings.catalogue_client() as client:
        ff = require_fullframe(client, ffid)
        if client.get_model(model_ref.sha256) is None:
            raise LookupError(
                f"model_ref {model_ref.name!r} ({model_ref.sha256[:12]}...) "
                "is not registered in ichthyolith-db; register it first"
            )
        current_rois = client.current_roi_states(ffid)

    if entity_ids is not None:
        missing_entities = [eid for eid in entity_ids if eid not in current_rois]
        if missing_entities:
            raise LookupError(
                f"{ffid}: requested entity_id(s) not active in current_roi_states: {missing_entities}"
            )
        selected_rows = [current_rois[eid] for eid in entity_ids]
    else:
        selected_rows = [current_rois[eid] for eid in sorted(current_rois)]

    targets: list[tuple[RoiStateRef, str | None]] = [
        _roi_ref_from_index(row)
        for row in selected_rows
        if row.x1 is not None and row.y1 is not None and row.x2 is not None and row.y2 is not None
    ]
    if not targets:
        logger.info("%s: no active ROI states to segment; skipping model and fullframe load", ffid)
        return {
            "ffid": ffid,
            "model_ref": model_ref.model_dump(mode="json"),
            "sam2_config": sam2_config,
            "device": device,
            "inference_parameter_hash": param_hash,
            "recipe_identity": None,
            "tool_versions": {},
            "targets": 0,
            "geometries_written": 0,
            "geometries_skipped": 0,
            "masks_written": 0,
            "masks_empty": 0,
            "masks_failed": 0,
            "allocated_marks": [],
        }

    # 2. Lazy-import sam2plus version helpers and resolve runtime/recipe identity BEFORE
    #    creating or resuming the durable operation so changed config/build/device gets
    #    a distinct op_id (and never reuses an earlier run's revision_ids).
    from sam2plus import OutcomeStatus, Prompt, SegmentRequest
    from sam2plus.segmenter import Segmenter, detect_sam2_commit, detect_sam2plus_version

    resolved_device = (device or "cpu") if _TEST_SEGMENTER_FACTORY is not None else _resolve_device(device)
    pre_tool_versions = {
        "ichthyoflow": _ichthyoflow_version(),
        "sam2plus": detect_sam2plus_version(),
        "sam2": detect_sam2_commit() or "unknown",
    }
    pre_rec_id = recipe_identity(model_ref, param_hash, pre_tool_versions)

    ledger = settings.ops_ledger()
    op_id = (
        f"{OP_KIND}:{ffid}:{pre_rec_id[:12]}:{resolved_device}:"
        f"{'verified' if auto_verify else 'inferred'}:{_target_digest(targets)}"
    )
    existing_op = ledger.get_operation(op_id)
    if existing_op is not None and existing_op.status == OperationStatus.COMPLETE:
        logger.info(
            "%s: segmentation operation %s already completed; skipping redundant inference",
            ffid,
            op_id,
        )
        return {
            "ffid": ffid,
            "op_id": op_id,
            "model_ref": model_ref.model_dump(mode="json"),
            "sam2_config": sam2_config,
            "device": resolved_device,
            "inference_parameter_hash": param_hash,
            "recipe_identity": pre_rec_id,
            "tool_versions": pre_tool_versions,
            "targets": len(targets),
            "geometries_written": 0,
            "geometries_skipped": 0,
            "masks_written": 0,
            "masks_empty": 0,
            "masks_failed": 0,
            "failed_reasons": {},
            "allocated_marks": [],
            "reused_completed_op": True,
            "any_masks_written": bool(existing_op.detail.get("any_masks_written", False)),
            "annotated_rendered": bool(existing_op.detail.get("annotated_rendered", False)),
        }

    op = ledger.begin_operation(
        op_id,
        kind=OP_KIND,
        target=ffid,
        detail={
            "revision_prefix": f"sam2plus-{uuid.uuid4().hex[:8]}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "sam2_config": sam2_config,
            "device": resolved_device,
            "recipe_identity": pre_rec_id,
            "completed_entities": [],
            "any_masks_written": False,
            "annotated_rendered": False,
            "prefect_flow_run_id": flow_run.id,
            "prefect_task_run_id": task_run.id,
        },
    )

    try:
        rev_prefix = op.detail["revision_prefix"]
        recorded_at = datetime.fromisoformat(op.detail["recorded_at"])
        stored_flow_run_id = op.detail.get("prefect_flow_run_id")
        stored_task_run_id = op.detail.get("prefect_task_run_id")
        completed_entities = set(op.detail.get("completed_entities") or [])
        prior_any_masks_written = bool(op.detail.get("any_masks_written", False))
        prior_annotated_rendered = bool(op.detail.get("annotated_rendered", False))

        pending_targets = [
            (orig_idx, roi_ref, objid)
            for orig_idx, (roi_ref, objid) in enumerate(targets)
            if roi_ref.identity.entity_id not in completed_entities
        ]

        if not pending_targets:
            ledger.complete_operation(op.op_id)
            return {
                "ffid": ffid,
                "op_id": op_id,
                "model_ref": model_ref.model_dump(mode="json"),
                "sam2_config": sam2_config,
                "device": resolved_device,
                "inference_parameter_hash": param_hash,
                "recipe_identity": pre_rec_id,
                "tool_versions": pre_tool_versions,
                "targets": len(targets),
                "geometries_written": 0,
                "geometries_skipped": 0,
                "masks_written": 0,
                "masks_empty": 0,
                "masks_failed": 0,
                "failed_reasons": {},
                "allocated_marks": [],
                "reused_completed_op": True,
                "any_masks_written": prior_any_masks_written,
                "annotated_rendered": prior_annotated_rendered,
            }

        # 3. Fetch verified local checkpoint through CachingStore (never loads bytes into RAM).
        checkpoint_path = settings.model_cache().fetch(model_ref)

        # 4. Build the segmenter ONCE for the pending targets.
        sam2_opts = _build_sam2plus_options(resolved_options)
        if _TEST_SEGMENTER_FACTORY is not None:
            segmenter = _TEST_SEGMENTER_FACTORY(
                sam2_config,
                checkpoint_path,
                device=resolved_device,
                expected_sha256=model_ref.sha256,
            )
        else:
            segmenter = Segmenter(
                sam2_config,
                checkpoint_path,
                device=resolved_device,
                expected_sha256=model_ref.sha256,
            )

        # 5. Download & decode canonical fullframe ONCE for the batch.
        with tempfile.TemporaryDirectory() as tmp:
            ff_path = store.get_file(ff.ff_key, Path(tmp) / "fullres.png")
            with Image.open(ff_path) as im:
                rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)

        prompts = tuple(
            Prompt(box=(ref.bbox.x1, ref.bbox.y1, ref.bbox.x2, ref.bbox.y2))
            for _orig_idx, ref, _objid in pending_targets
        )
        result = segmenter.segment(rgb, SegmentRequest(prompts=prompts, options=sam2_opts))

        prov = result.provenance
        tool_versions = {
            "ichthyoflow": _ichthyoflow_version(),
            "sam2plus": prov.sam2plus_version,
            "sam2": prov.sam2_commit or "unknown",
        }
        rec_id = recipe_identity(model_ref, param_hash, tool_versions)
        stored_options = {
            **resolved_options,
            "sam2_config": prov.model_config_name,
            "runtime": {
                "sam2_config": prov.model_config_name,
                "device": prov.device,
            },
        }

        # 6. Convert non-empty TightMasks to canonical MaskGeometry + MaskStateRecords.
        geom_rows_by_sha = {}
        mask_records: list[MaskStateRecord] = []
        succeeded_mask_entities: list[str] = []
        empty_entities: list[str] = []
        failed_entities: dict[str, str] = {}

        for (orig_idx, roi_ref, objid), outcome in zip(
            pending_targets, result.outcomes, strict=True
        ):
            ent = roi_ref.identity.entity_id
            if outcome.status is OutcomeStatus.EMPTY or outcome.mask is None:
                if outcome.status is OutcomeStatus.FAILED:
                    failed_entities[ent] = outcome.reason or "segmentation failed"
                    logger.warning("%s %s: segmentation failed: %s", ffid, ent, failed_entities[ent])
                else:
                    empty_entities.append(ent)
                    logger.warning("%s %s: segmentation produced empty mask", ffid, ent)
                continue

            tmask = outcome.mask
            geom = from_bitmap(
                ffid,
                tmask.bitmap,
                origin=(int(tmask.bbox[0]), int(tmask.bbox[1])),
            )
            if geom.mask_sha256 not in geom_rows_by_sha:
                geom_rows_by_sha[geom.mask_sha256] = geometry_to_row(
                    geom, site=ff.site, ssid=ff.ssid
                )

            rev_id = f"{rev_prefix}-{orig_idx:05d}"
            succeeded_mask_entities.append(ent)
            mask_records.append(
                MaskStateRecord(
                    roi=roi_ref,
                    objid=objid,
                    mask_revision_id=rev_id,
                    mask_sha256=geom.mask_sha256,
                    review_status="verified" if auto_verify else "inferred",
                    confidence=_clamp_confidence(outcome.score),
                    options=stored_options,
                    provenance=ProcessingProvenance(
                        producer_kind=ProducerKind.INFERENCE,
                        producer_id=PRODUCER_ID,
                        revision_id=rev_id,
                        batch_id=rev_prefix,
                        recorded_at=recorded_at,
                        model_ref=model_ref,
                        inference_parameter_hash=param_hash,
                        tool_versions=tool_versions,
                        prefect_flow_run_id=stored_flow_run_id,
                        prefect_task_run_id=stored_task_run_id,
                    ),
                )
            )

        # 7. Persist geometries first (insert-if-absent), then mask states via ichthyolith-db.
        geom_written = 0
        geom_skipped = 0
        allocated_marks: list[dict[str, Any]] = []
        with settings.catalogue_client() as client:
            if geom_rows_by_sha:
                geom_written, geom_skipped = client.put_geometries(list(geom_rows_by_sha.values()))
            if mask_records:
                allocated = client.write_mask_states(mask_records)
                allocated_marks = [item.model_dump(mode="json") for item in allocated]

        # Valid empty predictions and committed masks are terminal; failed predictions remain
        # pending so rerunning the identical request retries only the failed targets.
        updated_completed = sorted(completed_entities | set(succeeded_mask_entities) | set(empty_entities))
        any_masks_written = prior_any_masks_written or len(mask_records) > 0
        annotated_rendered = prior_annotated_rendered and len(mask_records) == 0
        ledger.update_operation_detail(
            op.op_id,
            {
                "completed_entities": updated_completed,
                "failed_entities": failed_entities,
                "any_masks_written": any_masks_written,
                "annotated_rendered": annotated_rendered,
            },
        )
        if failed_entities:
            ledger.fail_operation(
                op.op_id,
                f"{len(failed_entities)} target(s) failed segmentation",
            )
        else:
            ledger.complete_operation(op.op_id)
    except BaseException as error:
        ledger.fail_operation(op.op_id, repr(error)[:500])
        raise

    logger.info(
        "%s: segmented %d targets (%d pending) -> %d masks written (%d geom new, %d geom reused, %d empty, %d failed)",
        ffid,
        len(targets),
        len(pending_targets),
        len(mask_records),
        geom_written,
        geom_skipped,
        len(empty_entities),
        len(failed_entities),
    )
    return {
        "ffid": ffid,
        "op_id": op_id,
        "model_ref": model_ref.model_dump(mode="json"),
        "sam2_config": prov.model_config_name,
        "device": prov.device,
        "inference_parameter_hash": param_hash,
        "recipe_identity": rec_id,
        "tool_versions": tool_versions,
        "targets": len(targets),
        "geometries_written": geom_written,
        "geometries_skipped": geom_skipped,
        "masks_written": len(mask_records),
        "masks_empty": len(empty_entities),
        "masks_failed": len(failed_entities),
        "failed_reasons": failed_entities,
        "allocated_marks": allocated_marks,
        "any_masks_written": any_masks_written,
        "annotated_rendered": annotated_rendered,
    }


@flow(name="segment-rois")
def segment_rois(
    ffid: str,
    model_ref: ModelRef,
    options: dict[str, Any] | None = None,
    auto_verify: bool = False,
    sam2_config: str | None = None,
    entity_ids: list[str] | None = None,
    device: str | None = None,
    render_annotated: bool = True,
) -> dict[str, Any]:
    """Run SAM2Plus segmentation for one registered fullframe's current ROI states.

    Defaults: ``sam2.1_hiera_large`` config (inferred from ``model_ref.name``),
    patch size 1024, ``mask_size_threshold`` 1, ``fill_holes=False``,
    ``margin=0`` (``pixels``), ``multimask_output=False``, ``auto_verify=False``.
    """
    parse_ffid(ffid)
    resolved_config = sam2_config or infer_sam2_config(model_ref.name)
    resolved = resolve_sam2plus_options(options, sam2_config=resolved_config)
    if resolved["multimask_output"]:
        raise ValueError("segment_rois requires multimask_output=False")
    param_hash = inference_parameter_hash(resolved)

    summary = segment_fullframe_batch(
        ffid=ffid,
        model_ref=model_ref,
        resolved_options=resolved,
        param_hash=param_hash,
        sam2_config=resolved_config,
        entity_ids=entity_ids,
        auto_verify=auto_verify,
        device=device,
    )
    needs_render = render_annotated and (
        summary["masks_written"] > 0
        or (summary.get("any_masks_written", False) and not summary.get("annotated_rendered", False))
    )
    if needs_render:
        ref = render_annotated_task(ffid)
        summary["annotated_key"] = ref.key
        op_id = summary.get("op_id")
        if op_id:
            Settings.from_env().ops_ledger().update_operation_detail(
                op_id, {"annotated_rendered": True}
            )
            summary["annotated_rendered"] = True
    else:
        summary["annotated_key"] = None
    return summary
