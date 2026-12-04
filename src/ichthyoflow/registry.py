"""Flow registry mapping every ``ichthyoflow`` flow to its work pool and optional extra.

Flow modules import optional GPU packages (``sati``, ``sam2plus``, ``torch``) lazily
inside the flow body so the CPU image can import this registry and every flow module
without GPU dependencies installed.
"""

from __future__ import annotations

import importlib
import importlib.util
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

POOL_CPU = "cpu"
POOL_GPU_SATI = "gpu-sati"
POOL_GPU_SAM2PLUS = "gpu-sam2plus"

WORK_POOLS: tuple[str, ...] = (POOL_CPU, POOL_GPU_SATI, POOL_GPU_SAM2PLUS)

# Importable top-level modules checked at worker startup for each optional extra.
EXTRA_MODULES: dict[str, tuple[str, ...]] = {
    "sati": ("sati", "torch"),
    "sam2plus": ("sam2plus", "torch"),
}


@dataclass(frozen=True)
class FlowSpec:
    """Deployment metadata for one Prefect flow."""

    deployment_name: str
    module: str
    attribute: str
    work_pool: str
    required_extra: str | None = None
    description: str = ""

    @property
    def entrypoint(self) -> str:
        """Installed-package entrypoint for Prefect deployments (no git pull)."""
        return f"{self.module}:{self.attribute}"

    def load_flow(self) -> Any:
        """Import and return the Prefect flow object (safe in CPU images due to lazy GPU imports)."""
        mod = importlib.import_module(self.module)
        return getattr(mod, self.attribute)


FLOW_REGISTRY: tuple[FlowSpec, ...] = (
    FlowSpec(
        deployment_name="prepare-inbox-ingest",
        module="ichthyoflow.flows.inbox",
        attribute="prepare_inbox_ingest",
        work_pool=POOL_CPU,
        required_extra=None,
        description="Scan ichthyoflow_inbox/ and propose one per-fullframe YAML ingest config.",
    ),
    FlowSpec(
        deployment_name="ingest-inbox",
        module="ichthyoflow.flows.inbox",
        attribute="ingest_inbox",
        work_pool=POOL_CPU,
        required_extra=None,
        description="Validate one inbox config, produce canonical fullframe products, register, and move raw files to done.",
    ),
    FlowSpec(
        deployment_name="ingest-fullframe",
        module="ichthyoflow.flows.ingest_fullframe",
        attribute="ingest_fullframe",
        work_pool=POOL_CPU,
        required_extra=None,
        description="Register one fullframe and produce canonical fullres PNG, Label Studio WebP, and heightmap NPZ.",
    ),
    FlowSpec(
        deployment_name="import-catalogue-rois",
        module="ichthyoflow.flows.import_rois",
        attribute="import_catalogue_rois",
        work_pool=POOL_CPU,
        required_extra=None,
        description="Import validated ROIs from an interim rois.csv, stage chips, and render fullframe_annotated.",
    ),
    FlowSpec(
        deployment_name="render-fullframe-annotated",
        module="ichthyoflow.flows.import_rois",
        attribute="render_fullframe_annotated",
        work_pool=POOL_CPU,
        required_extra=None,
        description="Regenerate fullframe_annotated JPEG from the current catalogue state.",
    ),
    FlowSpec(
        deployment_name="backfill-vast",
        module="ichthyoflow.flows.backfill_vast",
        attribute="backfill_vast",
        work_pool=POOL_CPU,
        required_extra=None,
        description="Backfill fullframes and interim ROIs from the VAST snapshot.",
    ),
    FlowSpec(
        deployment_name="detect-rois",
        module="ichthyoflow.flows.detect_rois",
        attribute="detect_rois",
        work_pool=POOL_GPU_SATI,
        required_extra="sati",
        description="Run SATI ROI detection on one registered fullframe.",
    ),
    FlowSpec(
        deployment_name="segment-rois",
        module="ichthyoflow.flows.segment_rois",
        attribute="segment_rois",
        work_pool=POOL_GPU_SAM2PLUS,
        required_extra="sam2plus",
        description="Run SAM2Plus mask segmentation for one fullframe's ROIs.",
    ),
)

FLOWS_BY_NAME: dict[str, FlowSpec] = {spec.deployment_name: spec for spec in FLOW_REGISTRY}


def flows_for_pool(work_pool: str) -> list[FlowSpec]:
    """Return every :class:`FlowSpec` targeting ``work_pool``."""
    if work_pool not in WORK_POOLS:
        raise ValueError(
            f"unknown work pool {work_pool!r}; expected one of {', '.join(WORK_POOLS)}"
        )
    return [spec for spec in FLOW_REGISTRY if spec.work_pool == work_pool]


def required_extras_for_pool(work_pool: str) -> set[str]:
    """Return the set of optional extras required by deployments targeting ``work_pool``."""
    return {
        spec.required_extra
        for spec in flows_for_pool(work_pool)
        if spec.required_extra is not None
    }


def validate_pool_extras(
    work_pool: str,
    *,
    find_spec: Callable[[str], Any] = importlib.util.find_spec,
) -> None:
    """Verify every extra required by ``work_pool`` is importable, or raise :class:`RuntimeError`."""
    extras = sorted(required_extras_for_pool(work_pool))
    missing: list[str] = []
    for extra in extras:
        modules = EXTRA_MODULES.get(extra, (extra,))
        absent = [mod for mod in modules if find_spec(mod) is None]
        if absent:
            missing.append(f"{extra} (missing: {', '.join(absent)})")
    if missing:
        raise RuntimeError(
            f"work pool {work_pool!r} needs extra(s) not installed in this environment: "
            + "; ".join(missing)
        )
