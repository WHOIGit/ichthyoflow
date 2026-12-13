# Single multi-stage Dockerfile for all ichthyoflow images (cpu, sati, sam2plus)
# and the registration job.
#
# Build with the ichthyoflow-deploy root (parent of ichthyoflow/, ichthyolith-db/,
# sati/, sam2plus/) as build context so sibling path sources resolve cleanly:
#
#   docker build -f ichthyoflow/Dockerfile --build-arg EXTRAS="" -t ichthyoflow:cpu .
#   docker build -f ichthyoflow/Dockerfile --build-arg EXTRAS="sati" -t ichthyoflow:sati .
#   docker build -f ichthyoflow/Dockerfile --build-arg EXTRAS="sam2plus" -t ichthyoflow:sam2plus .
#
# Layer-sharing layout:
#   base        : python:3.12-slim + apt OS deps + uv + locked CPU third-party deps
#   env-cpu     : alias of base (no torch)
#   gpu-base    : base + locked torch/torchvision/CUDA wheels (shared by sati & sam2plus)
#   env-sati    : gpu-base + locked sati[ultralytics] third-party deps (no sam2)
#   env-sam2plus: gpu-base + locked sam2plus[model] third-party deps (no sati/ultralytics)
#   final       : copies sibling */src, installs editable local packages, sets commit ENV

ARG EXTRAS=""

FROM docker.io/library/python:3.12-slim AS base

ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/workspace/ichthyoflow/.venv/bin:/usr/local/bin:/usr/bin:/bin"

# System libraries needed for pillow, pycocotools, git-based deps, and opencv (for GPU extras).
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        git \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /workspace

# Copy only package metadata & lockfile first so source edits in any sibling repo
# never invalidate the third-party / PyTorch dependency layers.
COPY ichthyolith-db/pyproject.toml ichthyolith-db/README.md ./ichthyolith-db/
COPY sati/pyproject.toml ./sati/
COPY sam2plus/pyproject.toml sam2plus/README.md ./sam2plus/
COPY ichthyoflow/pyproject.toml ichthyoflow/uv.lock ichthyoflow/README.md ./ichthyoflow/

WORKDIR /workspace/ichthyoflow

# Shared CPU third-party dependencies (cached mount keeps /root/.cache/uv out of image layers).
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --no-install-local

# --- Variant stages ---------------------------------------------------------

FROM base AS env-cpu

# Shared GPU base layer: install the exact locked torch + torchvision + CUDA closure
# from uv.lock once so ichthyoflow-sati and ichthyoflow-sam2plus share the ~6.8 GiB
# PyTorch/CUDA layer instead of duplicating it.
FROM base AS gpu-base
RUN --mount=type=cache,target=/root/.cache/uv \
    python3 - <<'PY' \
    | xargs -r uv pip install --python .venv/bin/python --no-deps \
        --extra-index-url https://download.pytorch.org/whl/cu128 \
        --index-strategy unsafe-best-match
import importlib.metadata, platform, sys, tomllib
from pathlib import Path

installed = {d.metadata["Name"].lower().replace("_", "-") for d in importlib.metadata.distributions()}
lock = tomllib.loads(Path("uv.lock").read_text())
by_name = {}
for p in lock["package"]:
    by_name.setdefault(p["name"], []).append(p)

arch = platform.machine().lower()
skip_tokens = ["win32", "darwin"]
if arch in ("x86_64", "amd64"):
    skip_tokens += ["aarch64", "arm64"]
elif arch in ("aarch64", "arm64"):
    skip_tokens += ["x86_64", "amd64"]

seen, specs = set(), {}
stack = [("torch", None), ("torchvision", None)]
while stack:
    name, extra = stack.pop()
    if (name, extra) in seen:
        continue
    seen.add((name, extra))
    for p in by_name.get(name, []):
        if extra is None:
            ver = p.get("version")
            if ver and name.lower().replace("_", "-") not in installed:
                specs[name] = ver
            deps = p.get("dependencies", [])
        else:
            deps = p.get("optional-dependencies", {}).get(extra, [])
        for d in deps:
            marker = d.get("marker", "")
            if marker and any(tok in marker for tok in skip_tokens):
                continue
            dn = d["name"]
            stack.append((dn, None))
            for dex in d.get("extra", []):
                stack.append((dn, dex))

for n, v in sorted(specs.items()):
    print(f"{n}=={v}")
PY

FROM gpu-base AS env-sati
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --no-install-local --extra sati

FROM gpu-base AS env-sam2plus
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --no-install-local --extra sam2plus

# --- Final stage: local editable sibling sources + runtime metadata ---------

FROM env-${EXTRAS:-cpu} AS final

ARG EXTRAS=""

WORKDIR /workspace

COPY ichthyolith-db/src ./ichthyolith-db/src
COPY sati/src ./sati/src
COPY sam2plus/src ./sam2plus/src
COPY ichthyoflow/prefect.yaml ./ichthyoflow/
COPY ichthyoflow/src ./ichthyoflow/src
COPY ichthyoflow/docker-entrypoint.sh /usr/local/bin/ichthyoflow-entrypoint

WORKDIR /workspace/ichthyoflow

# Install editable local sibling packages on top of the already-synced third-party layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    set -eu; \
    EXTRA_FLAGS=""; \
    for extra in $(printf '%s' "${EXTRAS}" | tr ',' ' '); do \
        if [ -n "${extra}" ]; then \
            EXTRA_FLAGS="${EXTRA_FLAGS} --extra ${extra}"; \
        fi; \
    done; \
    uv sync --frozen --no-dev ${EXTRA_FLAGS}; \
    chmod +x /usr/local/bin/ichthyoflow-entrypoint

# Commit-hash ARGs/ENVs stay at the bottom so bumping commits never busts install layers.
ARG ICHTHYOFLOW_COMMIT=""
ARG SAM2PLUS_COMMIT=""
ARG SATI_COMMIT=""

ENV ICHTHYOFLOW_COMMIT="${ICHTHYOFLOW_COMMIT}" \
    SAM2PLUS_COMMIT="${SAM2PLUS_COMMIT}" \
    SATI_COMMIT="${SATI_COMMIT}"

ENTRYPOINT ["/usr/local/bin/ichthyoflow-entrypoint"]
CMD ["worker"]
