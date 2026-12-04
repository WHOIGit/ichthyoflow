"""GPU ROI detection flow (``gpu-sati`` pool, ``[sati]`` extra).

``sati`` and ``torch`` are imported lazily inside the flow body so the CPU worker
image can import this module and the flow registry without GPU dependencies.
"""

from __future__ import annotations

from typing import Any

from prefect import flow

from ichthyoflow.core.ids import parse_ffid
from ichthyoflow.core.recipes import inference_parameter_hash, resolve_sati_options
from ichthyoflow.schemas.catalogue import ModelRef


@flow(name="detect-rois")
def detect_rois(
    ffid: str,
    model_ref: ModelRef,
    options: dict[str, Any] | None = None,
    auto_verify: bool = False,
) -> dict[str, Any]:
    """Run SATI detection on one registered fullframe.

    Full GPU execution with ``CachingStore`` model fetching is wired in Step 6;
    parameter validation and lazy ``sati`` import are active immediately.
    """
    parse_ffid(ffid)
    resolved = resolve_sati_options(options)
    param_hash = inference_parameter_hash(resolved)
    import sati  # noqa: F401  (lazy extra import)

    raise NotImplementedError(
        f"detect_rois GPU execution for {ffid} (model={model_ref.name}, "
        f"param_hash={param_hash[:12]}, auto_verify={auto_verify}) is implemented in Step 6"
    )
