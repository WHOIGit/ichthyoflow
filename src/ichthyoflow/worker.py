"""Prefect process worker entrypoint for ``ichthyoflow`` (task 4.2).

Validates required environment variables and confirms every optional extra needed
by ``ICHTHYOFLOW_WORK_POOL`` is installed BEFORE polling Prefect. Launches a
Prefect process worker (``prefect worker start --pool <pool> --type process``);
never uses ``flow.serve``.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ichthyoflow.registry import POOL_GPU_SAM2PLUS, POOL_GPU_SATI, WORK_POOLS, validate_pool_extras
from ichthyoflow.settings import Settings

BASE_REQUIRED_ENV: tuple[str, ...] = (
    "ICHTHYOFLOW_WORK_POOL",
    "PREFECT_API_URL",
    "ICHTHYOLITH_DB_URL",
    "ICHTHYOLITH_DB_TOKEN",
    "ICHTHYOFLOW_OPS_DB_URL",
    "ICHTHYOFLOW_S3_ENDPOINT",
    "ICHTHYOFLOW_S3_BUCKET",
)

GPU_POOLS: frozenset[str] = frozenset({POOL_GPU_SATI, POOL_GPU_SAM2PLUS})


def validate_worker_environment(
    environ: Mapping[str, str] | None = None,
    *,
    find_spec: Callable[[str], Any] = importlib.util.find_spec,
) -> Settings:
    """Validate all required worker settings and pool extras; raise :class:`RuntimeError` on failure."""
    env = os.environ if environ is None else environ

    required = list(BASE_REQUIRED_ENV)
    pool = (env.get("ICHTHYOFLOW_WORK_POOL") or "").strip()
    if pool in GPU_POOLS:
        required.append("ICHTHYOFLOW_CACHE_DIR")

    missing = [name for name in required if not (env.get(name) or "").strip()]
    if missing:
        raise RuntimeError(
            "missing required worker environment variable(s): " + ", ".join(missing)
        )

    if pool not in WORK_POOLS:
        raise RuntimeError(
            f"invalid ICHTHYOFLOW_WORK_POOL={pool!r}; expected one of {', '.join(WORK_POOLS)}"
        )

    validate_pool_extras(pool, find_spec=find_spec)
    return Settings.from_env(env)


def build_worker_command(work_pool: str, extra_args: Sequence[str] = ()) -> list[str]:
    """Build the ``prefect worker start`` command for ``work_pool``."""
    return [
        sys.executable,
        "-m",
        "prefect",
        "worker",
        "start",
        "--pool",
        work_pool,
        "--type",
        "process",
        *extra_args,
    ]


def main(argv: Sequence[str] | None = None) -> None:
    try:
        settings = validate_worker_environment()
    except (RuntimeError, ValueError) as exc:
        print(f"ichthyoflow-worker: startup validation failed: {exc}", file=sys.stderr)
        sys.exit(2)

    assert settings.work_pool is not None
    # Ensure operational SQL tables exist before polling.
    settings.provision()
    cmd = build_worker_command(settings.work_pool, list(argv) if argv is not None else sys.argv[1:])
    result = subprocess.run(cmd, check=False)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
