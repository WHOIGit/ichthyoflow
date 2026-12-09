# Single Dockerfile for all ichthyoflow images (cpu, sati, sam2plus) and the registration job.
#
# Build with the ichthyoflow-deploy root (parent of ichthyoflow/, ichthyolith-db/,
# sati/, sam2plus/) as build context so sibling path sources resolve cleanly:
#
#   docker build -f ichthyoflow/Dockerfile --build-arg EXTRAS="" -t ichthyoflow:cpu .
#   docker build -f ichthyoflow/Dockerfile --build-arg EXTRAS="sati" -t ichthyoflow:sati .
#   docker build -f ichthyoflow/Dockerfile --build-arg EXTRAS="sam2plus" -t ichthyoflow:sam2plus .

FROM python:3.12-slim

ARG EXTRAS=""
ARG ICHTHYOFLOW_COMMIT=""
ARG SAM2PLUS_COMMIT=""
ARG SATI_COMMIT=""

ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    ICHTHYOFLOW_COMMIT="${ICHTHYOFLOW_COMMIT}" \
    SAM2PLUS_COMMIT="${SAM2PLUS_COMMIT}" \
    SATI_COMMIT="${SATI_COMMIT}" \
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

# Copy sibling checkouts in the SIBERT / ichthyoflow-deploy layout.
COPY ichthyolith-db/pyproject.toml ichthyolith-db/README.md ./ichthyolith-db/
COPY ichthyolith-db/src ./ichthyolith-db/src

COPY sati/pyproject.toml ./sati/
COPY sati/src ./sati/src

COPY sam2plus/pyproject.toml sam2plus/README.md ./sam2plus/
COPY sam2plus/src ./sam2plus/src

COPY ichthyoflow/pyproject.toml ichthyoflow/uv.lock ichthyoflow/README.md ./ichthyoflow/
COPY ichthyoflow/docker-entrypoint.sh /usr/local/bin/ichthyoflow-entrypoint

WORKDIR /workspace/ichthyoflow

# 1) Install all locked third-party + sibling dependencies BEFORE copying ichthyoflow/src
#    so edits to ichthyoflow/src reuse the cached PyTorch/SAM2/Prefect layer.
RUN set -eu; \
    EXTRA_FLAGS=""; \
    for extra in $(printf '%s' "${EXTRAS}" | tr ',' ' '); do \
        if [ -n "${extra}" ]; then \
            EXTRA_FLAGS="${EXTRA_FLAGS} --extra ${extra}"; \
        fi; \
    done; \
    uv sync --frozen --no-dev --no-install-project ${EXTRA_FLAGS}; \
    chmod +x /usr/local/bin/ichthyoflow-entrypoint

# 2) Copy ichthyoflow source and install the project offline from the cached venv.
COPY ichthyoflow/prefect.yaml ./
COPY ichthyoflow/src ./src
RUN set -eu; \
    EXTRA_FLAGS=""; \
    for extra in $(printf '%s' "${EXTRAS}" | tr ',' ' '); do \
        if [ -n "${extra}" ]; then \
            EXTRA_FLAGS="${EXTRA_FLAGS} --extra ${extra}"; \
        fi; \
    done; \
    uv sync --frozen --no-dev --offline ${EXTRA_FLAGS}

ENTRYPOINT ["/usr/local/bin/ichthyoflow-entrypoint"]
CMD ["worker"]
