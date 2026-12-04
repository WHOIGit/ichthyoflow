"""Flow registry, worker startup validation, prefect.yaml, and idempotent registration tests."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml
from prefect.client.orchestration import get_client
from prefect.testing.utilities import prefect_test_harness

from ichthyoflow.register import (
    parse_pool_limits,
    register_work_pools_and_deployments,
    validate_registration_environment,
)
from ichthyoflow.registry import (
    FLOW_REGISTRY,
    POOL_CPU,
    POOL_GPU_SAM2PLUS,
    POOL_GPU_SATI,
    WORK_POOLS,
    flows_for_pool,
    required_extras_for_pool,
    validate_pool_extras,
)
from ichthyoflow.worker import build_worker_command, validate_worker_environment

REPO_ROOT = Path(__file__).resolve().parents[1]


def _base_worker_env(pool: str = POOL_CPU) -> dict[str, str]:
    return {
        "ICHTHYOFLOW_WORK_POOL": pool,
        "PREFECT_API_URL": "http://127.0.0.1:4200/api",
        "ICHTHYOLITH_DB_URL": "http://127.0.0.1:8000",
        "ICHTHYOLITH_DB_TOKEN": "tok",
        "ICHTHYOFLOW_OPS_DB_URL": "sqlite:////tmp/ops.sqlite",
        "ICHTHYOFLOW_S3_ENDPOINT": "http://127.0.0.1:9000",
        "ICHTHYOFLOW_S3_BUCKET": "paleofishes",
        "ICHTHYOFLOW_S3_PATH_STYLE": "true",
    }


def test_every_flow_module_imports_lazily_without_gpu_extras():
    # Every flow in the registry must load even if sati/sam2plus/torch are not invoked.
    for spec in FLOW_REGISTRY:
        flow_obj = spec.load_flow()
        assert flow_obj is not None
        assert spec.work_pool in WORK_POOLS


def test_pool_extra_validation_catches_missing_gpu_extras():
    # CPU pool needs no optional extras
    validate_pool_extras(POOL_CPU, find_spec=lambda name: None)
    assert required_extras_for_pool(POOL_CPU) == set()
    assert required_extras_for_pool(POOL_GPU_SATI) == {"sati"}
    assert required_extras_for_pool(POOL_GPU_SAM2PLUS) == {"sam2plus"}

    # Missing sam2plus stops gpu-sam2plus worker at startup naming both pool and extra
    with pytest.raises(RuntimeError, match="gpu-sam2plus") as exc_info:
        validate_pool_extras(POOL_GPU_SAM2PLUS, find_spec=lambda name: None)
    assert "sam2plus" in str(exc_info.value)

    # Present sati + torch passes gpu-sati check
    validate_pool_extras(
        POOL_GPU_SATI,
        find_spec=lambda name: object() if name in {"sati", "torch"} else None,
    )


def test_worker_startup_validation_checks_required_env_and_extras():
    # Missing ICHTHYOLITH_DB_URL fails naming the missing variable
    env = _base_worker_env(POOL_CPU)
    del env["ICHTHYOLITH_DB_URL"]
    with pytest.raises(RuntimeError, match="ICHTHYOLITH_DB_URL"):
        validate_worker_environment(env, find_spec=lambda _: None)

    # GPU pool requires ICHTHYOFLOW_CACHE_DIR
    gpu_env = _base_worker_env(POOL_GPU_SATI)
    with pytest.raises(RuntimeError, match="ICHTHYOFLOW_CACHE_DIR"):
        validate_worker_environment(gpu_env, find_spec=lambda _: object())

    # GPU pool with cache dir but missing extra fails naming the extra
    gpu_env["ICHTHYOFLOW_CACHE_DIR"] = "/tmp/cache"
    with pytest.raises(RuntimeError, match="sati"):
        validate_worker_environment(gpu_env, find_spec=lambda _: None)

    # Valid CPU env succeeds even with no GPU packages installed
    settings = validate_worker_environment(_base_worker_env(POOL_CPU), find_spec=lambda _: None)
    assert settings.work_pool == POOL_CPU
    assert settings.s3_path_style is True

    # Worker command runs Prefect process worker (not flow.serve)
    cmd = build_worker_command(POOL_CPU)
    assert cmd[1:] == ["-m", "prefect", "worker", "start", "--pool", POOL_CPU, "--type", "process"]


def test_prefect_yaml_matches_flow_registry_with_no_git_pull():
    doc = yaml.safe_load((REPO_ROOT / "prefect.yaml").read_text())
    assert doc["pull"] == []
    by_name = {d["name"]: d for d in doc["deployments"]}
    assert set(by_name) == {spec.deployment_name for spec in FLOW_REGISTRY}
    for spec in FLOW_REGISTRY:
        entry = by_name[spec.deployment_name]
        assert entry["entrypoint"] == spec.entrypoint
        assert entry["work_pool"]["name"] == spec.work_pool


def test_registration_env_validation_and_defaults():
    with pytest.raises(RuntimeError, match="PREFECT_API_URL"):
        validate_registration_environment({"ICHTHYOFLOW_POOL_LIMIT_CPU": "4"})

    with pytest.raises(RuntimeError, match="ICHTHYOFLOW_POOL_LIMIT_CPU"):
        parse_pool_limits({})

    limits = parse_pool_limits({"ICHTHYOFLOW_POOL_LIMIT_CPU": "4"})
    assert limits == {POOL_CPU: 4, POOL_GPU_SATI: 1, POOL_GPU_SAM2PLUS: 1}


def test_registration_job_creates_pools_and_deployments_idempotently():
    env = {
        "ICHTHYOFLOW_POOL_LIMIT_CPU": "3",
        "ICHTHYOFLOW_POOL_LIMIT_GPU_SATI": "1",
        "ICHTHYOFLOW_POOL_LIMIT_GPU_SAM2PLUS": "1",
    }
    with prefect_test_harness():
        first = register_work_pools_and_deployments(env, require_api_url=False)
        second = register_work_pools_and_deployments(env, require_api_url=False)

        assert set(first["work_pools"]) == set(WORK_POOLS)
        assert first["work_pools"][POOL_CPU]["concurrency_limit"] == 3
        assert first["work_pools"][POOL_GPU_SATI]["concurrency_limit"] == 1
        assert first["work_pools"][POOL_GPU_SAM2PLUS]["concurrency_limit"] == 1
        assert second["work_pools"] == first["work_pools"]

        assert set(first["deployments"]) == {spec.deployment_name for spec in FLOW_REGISTRY}
        assert second["deployments"] == first["deployments"]

        async def _verify():
            async with get_client() as client:
                pools = await client.read_work_pools()
                deployments = await client.read_deployments()
                return len(pools), len(deployments)

        pool_count, dep_count = asyncio.run(_verify())
        assert pool_count == len(WORK_POOLS)
        assert dep_count == len(FLOW_REGISTRY)
