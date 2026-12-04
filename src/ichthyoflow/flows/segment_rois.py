"""GPU ROI mask segmentation flow (``gpu-sam2plus`` pool, ``[sam2plus]`` extra).

``sam2plus`` and ``torch`` are imported lazily inside the flow body so the CPU
worker image can import this module and the flow registry without GPU dependencies.
"""

from __future__ import annotations

from typing import Any

from prefect import flow

from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.core.recipes import inference_parameter_hash, resolve_sam2plus_options
from ichthyoflow.schemas.catalogue import ModelRef


@flow(name="segment-rois")
def segment_rois(
    ffid: str,
    model_ref: ModelRef,
    options: dict[str, Any] | None = None,
    auto_verify: bool = False,
) -> dict[str, Any]:
    """Run SAM2Plus segmentation for one registered fullframe's ROIs.

    Full GPU execution with ``CachingStore`` model fetching is wired in Step 6;
    parameter validation and lazy ``sam2plus`` import are active immediately.
    """
    parse_ffid(ffid)
    resolved = resolve_sam2plus_options(options)
    param_hash = inference_parameter_hash(resolved)
    import sam2plus  # noqa: F401  (lazy extra import)

    raise NotImplementedError(
        f"segment_rois GPU execution for {ffid} (model={model_ref.name}, "
        f"param_hash={param_hash[:12]}, auto_verify={auto_verify}) is implemented in Step 6"
    )
