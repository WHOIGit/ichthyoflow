# Spec Delta

## Purpose

Defines how ichthyoflow's flows are packaged, registered, and served as
Prefect deployments from one repo, in worker images that carry only the
dependencies their flows need.

## ADDED Requirements

### Requirement: Every flow is a Prefect deployment
Every `ichthyoflow` flow, including maintenance flows (when implemented), SHALL
be registered as a Prefect deployment using installed-package entrypoints (no
runtime git pull) that can be started from the Prefect UI with validated
parameters.

#### Scenario: An ingest flow is started from the UI
- **WHEN** an operator starts `ingest_inbox` from the Prefect UI with a valid
  ingest config key
- **THEN** a worker of the `cpu` work pool SHALL run it, and the run SHALL
  appear in the UI with its parameters

#### Scenario: Invalid parameters are rejected before running
- **WHEN** a deployment is started with a malformed `ffid`
- **THEN** the run SHALL fail validation before any S3 or catalogue write

### Requirement: The repo deploys as a registration job or as workers
The ichthyoflow repo SHALL be deployable in two roles: a one-shot job that
registers work pools and deployments with a Prefect server, and a worker that
serves deployments. The Prefect server and UI SHALL be the official Prefect
image, not an ichthyoflow image.

#### Scenario: Registration is repeatable
- **WHEN** the registration job runs twice against the same server
- **THEN** the second run SHALL leave the same work pools and deployments

### Requirement: GPU flows are optional extras
GPU flows SHALL depend on extras: `[sati]` for detection and `[sam2plus]` for
segmentation. Flow modules SHALL import an extra's packages only inside the
flow or its tasks, so the package imports without them.

#### Scenario: A CPU image imports every flow module
- **WHEN** the CPU image, built without extras, imports the flow registry
- **THEN** the import SHALL succeed even though sati and sam2plus are absent

### Requirement: Workers are Prefect process workers, one per pool
Each worker SHALL be a Prefect process worker polling the work pool named in
`ICHTHYOFLOW_WORK_POOL` (`cpu`, `gpu-sati`, or `gpu-sam2plus`); flows SHALL NOT
run through `flow.serve`. At start-up, the worker SHALL verify that every extra
required by deployments targeting its configured pool is installed, and SHALL
exit before polling, naming the missing extra, if any is absent.

#### Scenario: A sati worker polls the gpu-sati pool
- **WHEN** a `sati` worker starts with `ICHTHYOFLOW_WORK_POOL=gpu-sati`
- **THEN** it SHALL verify the `sati` extra is installed and poll only the
  `gpu-sati` work pool

#### Scenario: A missing extra stops the worker at start-up
- **WHEN** a CPU image starts with `ICHTHYOFLOW_WORK_POOL=gpu-sam2plus`
- **THEN** the worker SHALL exit before polling, reporting that `gpu-sam2plus`
  needs the `sam2plus` extra

### Requirement: Each image has its own work pool
Each worker image (CPU, `sati`, `sam2plus`) SHALL poll its own work pool
(`cpu`, `gpu-sati`, `gpu-sam2plus`), and each pool SHALL have a concurrency
limit, so GPU models do not compete for one GPU by default. All non-GPU
flows, maintenance flows included, SHALL share the `cpu` pool. The
registration job SHALL create the pools with limits from
`ICHTHYOFLOW_POOL_LIMIT_CPU` (required), `ICHTHYOFLOW_POOL_LIMIT_GPU_SATI`,
and `ICHTHYOFLOW_POOL_LIMIT_GPU_SAM2PLUS` (default `1`).

#### Scenario: A CPU flow runs on the CPU pool
- **WHEN** `prepare_inbox_ingest` is started from the UI
- **THEN** it SHALL run on a worker polling the `cpu` pool

#### Scenario: Two segmentation runs are queued
- **WHEN** the sam2plus pool's concurrency limit is 1 and two segmentation runs
  are submitted
- **THEN** the second SHALL wait until the first finishes

### Requirement: GPU flow runs take a batch
A GPU flow run SHALL process one fullframe: its ROIs for segmentation, or the
fullframe itself for detection. It SHALL load its model once per run, because
Prefect runs each flow run in a fresh process.

#### Scenario: The model loads once per run
- **WHEN** a segmentation run receives forty ROI states of one fullframe
- **THEN** it SHALL load the SAM2 model once for all forty

#### Scenario: Detection takes one fullframe per run
- **WHEN** detection is requested for three fullframes
- **THEN** three detection runs SHALL be created, one per fullframe

### Requirement: Workers use the catalogue service and S3 directly
Workers SHALL read and write catalogue records, mask geometry, and the
registry through `IchthyolithImprovClient` and read and write images in S3
directly, using
the existing write rules: immutable keys are checked by HEAD and
`x-amz-meta-sha256`, never by `If-None-Match`.

#### Scenario: A worker on another machine commits a mask
- **WHEN** a sam2plus worker on a GPU host finishes a batch
- **THEN** it SHALL write mask products to S3 and commit mask states through
  the catalogue service, without access to the service's local store

### Requirement: Settings are named environment variables
Workers and the registration job SHALL read their settings from environment
variables with the names listed in this change's design ("Settings"), and
SHALL fail at start-up naming any required variable that is missing.

#### Scenario: A missing catalogue URL stops the worker
- **WHEN** a worker starts without `ICHTHYOLITH_DB_URL`
- **THEN** it SHALL exit before polling and name the missing variable

### Requirement: Worker images are built from one Dockerfile
All worker images SHALL be built from one Dockerfile with an `EXTRAS` build
argument and `uv sync --frozen`, without Nix, with the ichthyoflow-deploy
root (the parent of the sibling repos) as build context, because the path
sources `../sati`, `../sam2plus` and `../ichthyolith-db` resolve only there. GPU images SHALL run on hosts
with the NVIDIA container toolkit.

#### Scenario: Building the sati image
- **WHEN** the Dockerfile is built with `EXTRAS=sati`
- **THEN** the image SHALL contain sati and CUDA torch and SHALL NOT contain
  SAM2

### Requirement: The development shell carries every extra
The Nix development shell SHALL run `uv sync --all-extras`, so local runs can
serve any flow.

#### Scenario: Serving GPU flows locally
- **WHEN** a developer enters the dev shell on a GPU machine
- **THEN** a local worker SHALL be able to serve both `detect_rois` and
  `segment_rois`
