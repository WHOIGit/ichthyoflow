# Proposal

## Why

Flows currently run only as local Python calls, and the GPU models (sati
detection, SAM2 segmentation) cannot share a venv or image with the
orchestrator without carrying CUDA everywhere. The pipeline needs every flow
runnable from the Prefect UI, GPU work on dedicated workers, and model files
fetched from S3 once per machine, from one repo.

## What Changes

- One `ichthyoflow` repo is deployable in two roles: a job that registers
  deployments and work pools, and worker images (CPU, `[sati]`, `[sam2plus]`).
  The Prefect server and UI run as the official image; `ichthyoflow-deploy`
  assembles the stack.
- Every flow, including maintenance flows, is a Prefect deployment runnable
  from the UI.
- A runtime setting (`ICHTHYOFLOW_WORK_POOL`) configures which work pool a
  Prefect process worker polls (`cpu`, `gpu-sati`, or `gpu-sam2plus`); GPU
  flow modules import their extras lazily, and a worker fails fast at start-up
  when any flow targeting its pool needs an extra that is not installed.
- One work pool per image, each with a concurrency limit.
- GPU flows take a batch per run (one fullframe), since Prefect runs each flow
  run in a fresh subprocess and models reload per run.
- Model files under `s3://paleofishes/models/` are cached locally
  through amplify-storage-utils' `CachingStore`, with a filesystem cache that
  writes atomically, verifies SHA-256, and returns file paths.
- One Dockerfile with an `EXTRAS` build argument builds all worker images; the
  dev shell runs `uv sync --all-extras`.
- Workers read S3 and use the catalogue through the `ichthyolith-db`
  service; S3 write rules are unchanged.
- The separate worker repos (`ichthyoflow-sati-inference`,
  `ichthyoflow-roiseg-sam2plus`) are dropped; their GPU setup lives in the
  extras.

## Capabilities

### New Capabilities

- `flow-deployment`: how ichthyoflow's flows are packaged, registered, and
  served: roles, extras, flow selection, work pools, batching, and images.
- `model-file-cache`: how workers obtain verified local copies of model files
  from S3.

### Modified Capabilities

None. Contract changes that this relies on (fullframe-window segmentation,
model references, parameter hashing, the catalogue service) are amendments to
the unarchived `define-pipeline-data-contracts` change.

## Impact

- `pyproject.toml` extras `[sati]` and `[sam2plus]` (already added, with uv
  sources for `../sati`, `../sam2plus`, the cu128 torch index, and SAM2's
  mirrored build settings) and `flake.nix` (`uv sync --all-extras`, CUDA
  library path).
- New flow-serving entry point, `prefect.yaml` deployment definitions, and a
  Dockerfile.
- `stores/s3.py` gains amplify `ObjectStore` conformance; a new local cache
  store.
- Depends on `ichthyolith-db` (`IchthyolithImprovClient`) and, optionally, sati and sam2plus.
