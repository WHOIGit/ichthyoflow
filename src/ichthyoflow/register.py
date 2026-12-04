"""Idempotent Prefect work-pool and deployment registration job (task 5.2).

Creates or updates the three process work pools (``cpu``, ``gpu-sati``, ``gpu-sam2plus``)
with concurrency limits from environment variables:
- ``ICHTHYOFLOW_POOL_LIMIT_CPU`` (required, positive integer)
- ``ICHTHYOFLOW_POOL_LIMIT_GPU_SATI`` (optional, default 1)
- ``ICHTHYOFLOW_POOL_LIMIT_GPU_SAM2PLUS`` (optional, default 1)

Then creates or updates one Prefect deployment for every flow in :data:`FLOW_REGISTRY`
using installed-package entrypoints (no runtime git pull step) and validated parameter
schemas so each deployment can be started from the Prefect UI.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Mapping
from typing import Any

from ichthyoflow.registry import (
    FLOW_REGISTRY,
    POOL_CPU,
    POOL_GPU_SAM2PLUS,
    POOL_GPU_SATI,
)


def parse_pool_limits(environ: Mapping[str, str] | None = None) -> dict[str, int]:
    """Read and validate work-pool concurrency limits from the environment."""
    env = os.environ if environ is None else environ

    def _positive_int(var_name: str, default: int | None = None) -> int:
        raw = (env.get(var_name) or "").strip()
        if not raw:
            if default is not None:
                return default
            raise RuntimeError(f"missing required registration environment variable: {var_name}")
        try:
            value = int(raw)
        except ValueError as exc:
            raise RuntimeError(f"{var_name} must be a positive integer, got {raw!r}") from exc
        if value < 1:
            raise RuntimeError(f"{var_name} must be >= 1, got {value}")
        return value

    return {
        POOL_CPU: _positive_int("ICHTHYOFLOW_POOL_LIMIT_CPU"),
        POOL_GPU_SATI: _positive_int("ICHTHYOFLOW_POOL_LIMIT_GPU_SATI", default=1),
        POOL_GPU_SAM2PLUS: _positive_int("ICHTHYOFLOW_POOL_LIMIT_GPU_SAM2PLUS", default=1),
    }


def validate_registration_environment(
    environ: Mapping[str, str] | None = None,
    *,
    require_api_url: bool = True,
) -> dict[str, int]:
    """Validate required registration environment variables and return pool limits."""
    env = os.environ if environ is None else environ
    if require_api_url and not (env.get("PREFECT_API_URL") or "").strip():
        raise RuntimeError("missing required registration environment variable: PREFECT_API_URL")
    return parse_pool_limits(env)


async def _register_async(pool_limits: Mapping[str, int]) -> dict[str, Any]:
    from prefect.client.orchestration import get_client
    from prefect.client.schemas.actions import WorkPoolCreate, WorkPoolUpdate
    from prefect.exceptions import ObjectAlreadyExists
    from prefect.utilities.callables import parameter_schema

    pools_summary: dict[str, dict[str, Any]] = {}
    deployments_summary: dict[str, dict[str, Any]] = {}

    async with get_client() as client:
        for pool_name, limit in pool_limits.items():
            try:
                pool = await client.create_work_pool(
                    WorkPoolCreate(
                        name=pool_name,
                        type="process",
                        concurrency_limit=limit,
                    )
                )
            except ObjectAlreadyExists:
                await client.update_work_pool(
                    work_pool_name=pool_name,
                    work_pool=WorkPoolUpdate(concurrency_limit=limit),
                )
                pool = await client.read_work_pool(pool_name)
            pools_summary[pool_name] = {
                "id": str(pool.id),
                "type": pool.type,
                "concurrency_limit": pool.concurrency_limit,
            }

        for spec in FLOW_REGISTRY:
            flow_obj = spec.load_flow()
            flow_id = await client.create_flow_from_name(flow_obj.name)
            schema = parameter_schema(flow_obj.fn).model_dump_for_openapi()
            deployment_id = await client.create_deployment(
                flow_id=flow_id,
                name=spec.deployment_name,
                work_pool_name=spec.work_pool,
                entrypoint=spec.entrypoint,
                description=spec.description,
                parameter_openapi_schema=schema,
                enforce_parameter_schema=True,
                pull_steps=[],
            )
            deployments_summary[spec.deployment_name] = {
                "id": str(deployment_id),
                "flow_name": flow_obj.name,
                "work_pool": spec.work_pool,
                "entrypoint": spec.entrypoint,
            }

    return {"work_pools": pools_summary, "deployments": deployments_summary}


def register_work_pools_and_deployments(
    environ: Mapping[str, str] | None = None,
    *,
    require_api_url: bool = True,
) -> dict[str, Any]:
    """Idempotently create/update work pools and deployments against Prefect."""
    pool_limits = validate_registration_environment(environ, require_api_url=require_api_url)
    return asyncio.run(_register_async(pool_limits))


def main() -> None:
    try:
        summary = register_work_pools_and_deployments()
    except (RuntimeError, ValueError) as exc:
        print(f"ichthyoflow-register: failed: {exc}", file=sys.stderr)
        sys.exit(2)

    print(
        f"registered {len(summary['work_pools'])} work pools and "
        f"{len(summary['deployments'])} deployments"
    )
    for name, info in summary["work_pools"].items():
        print(f"  pool        {name:14s}  type={info['type']}  limit={info['concurrency_limit']}")
    for name, info in summary["deployments"].items():
        print(f"  deployment  {name:26s}  pool={info['work_pool']:12s}  entrypoint={info['entrypoint']}")


if __name__ == "__main__":
    main()
