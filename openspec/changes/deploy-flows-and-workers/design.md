# Design

## Context

`define-pipeline-data-contracts` defines what flows exchange. This change
defines how they run. Decisions taken 2026-12-02/03 with the user: Prefect
deployments for all flows; GPU flows as optional extras of the one repo (the
two separate worker repos were scaffolded and dropped); the catalogue as the
`ichthyolith-db` service; models under
`s3://paleofishes/models/` cached locally with
amplify-storage-utils; containers in production (Docker, possibly no Nix) and
podman compose locally; `ichthyoflow-deploy` holds the four repos
(ichthyoflow, ichthyolith-db, sati, sam2plus) as submodules in the
`SIBERT/` layout plus compose files and build scripts.

## Goals / Non-Goals

**Goals:**

- Run every flow from the Prefect UI.
- Keep CUDA and model libraries out of images that do not need them.
- Fetch each model file once per machine, safely under concurrency.

**Non-Goals:**

- The compose files and build scripts themselves (`ichthyoflow-deploy`).
- The catalogue service and its client (`ichthyolith-db`).
- Keeping models loaded across flow runs.

## Decisions

### One repo, roles chosen at deploy time

Core, contracts, and all flows share one dependency set, so splitting them
into repos only multiplied lock files and cross-repo changes; only the GPU
model libraries differ, and extras cover that. Images pick extras at build
time and `ICHTHYOFLOW_WORK_POOL` configures which work pool a Prefect process
worker polls at run time. Extras follow heavy dependency sets (`sati`,
`sam2plus`), not one per flow; CPU flows need none.

### Official Prefect server image plus a registration job

The server and UI need none of our code, so they run as `prefecthq/prefect`
(Postgres in production). `ichthyoflow` contributes a one-shot job that
registers work pools and deployments from `prefect.yaml` using installed-package
entrypoints (no git pull step, because production hosts have no source trees);
registration is idempotent.

### Batches instead of resident models

Prefect 3 runs each flow run in a fresh subprocess, so a worker does not keep
a model loaded between runs. Runs therefore take batches (a fullframe's ROIs),
and the disk cache makes the reload a local read. A resident model server was
rejected for now as extra infrastructure.

### amplify `CachingStore` with our own cache store

`CachingStore` already does read-through caching. Its `FilesystemStore`
writes in place (partial files under concurrency or crashes), cannot verify
content, and returns bytes. Our cache subclasses `FilesystemStore` to write
temp-then-rename, verify SHA-256 against the model reference, and expose
`path(key)`. Our S3 store implements amplify's `ObjectStore` so it can be the
main store without `storage.s3`, which needs aiobotocore.

### Lazy imports and fail-fast pool validation

Flow modules import `sati` or `sam2plus` inside the flow so a CPU image can
import the registry. A worker validates at start-up that every extra required
by flows targeting its `ICHTHYOFLOW_WORK_POOL` is installed, so a misconfigured
image fails immediately instead of on its first run.


### Settings

Workers and the registration job read only environment variables;
`ichthyoflow-deploy`'s `dotenv*` templates list every one.

| Variable | Meaning | Default |
|---|---|---|
| `PREFECT_API_URL` | Prefect server API | required |
| `ICHTHYOFLOW_WORK_POOL` | Prefect work pool this process worker polls (`cpu`, `gpu-sati`, `gpu-sam2plus`) | required for workers |
| `ICHTHYOLITH_DB_URL`, `ICHTHYOLITH_DB_TOKEN` | catalogue service and its token | required |
| `ICHTHYOFLOW_OPS_DB_URL` | `ichthyoflow` operational SQL database (dev: SQLite under `./vols/`; prod: `ichthyolith-db` Postgres instance) | required |
| `ICHTHYOFLOW_S3_ENDPOINT`, `ICHTHYOFLOW_S3_BUCKET`, `AWS_*` | S3 endpoint, bucket, and credentials | required |
| `ICHTHYOFLOW_S3_PATH_STYLE` | use path-style S3 addressing (required for VAST and RustFS) | `true` |
| `ICHTHYOFLOW_S3_ROOT_PREFIX` | imagery prefix | `ichthyolith_imagery/` |
| `ICHTHYOFLOW_S3_MODELS_PREFIX` | model files prefix | `models/` |
| `ICHTHYOFLOW_S3_INBOX_PREFIX` | raw fullframes awaiting ingest | `ichthyoflow_inbox/` |
| `ICHTHYOFLOW_S3_INBOX_DONE_PREFIX` | ingested raw files and their configs | `ichthyoflow_inbox_done/` |
| `ICHTHYOFLOW_CACHE_DIR` | local cache of S3 artifacts, mirroring the bucket's key layout | required for GPU workers |
| `ICHTHYOFLOW_POOL_LIMIT_CPU` | `cpu` pool concurrency | required for registration |
| `ICHTHYOFLOW_POOL_LIMIT_GPU_SATI`, `ICHTHYOFLOW_POOL_LIMIT_GPU_SAM2PLUS` | GPU pool concurrency | `1` |

## Risks / Trade-offs

- [Both GPU extras resolve in one lock and must agree on torch] → Today both
  resolve `torch 2.11.0+cu128`; if they diverge, declare them as conflicting
  extras (`[tool.uv] conflicts`).
- [SAM2's uv build settings are mirrored from sam2plus] → uv applies them only
  from the synced project; a comment ties the copies, and a sam2plus pin bump
  must update both.
- [One lock for all images means any dependency bump rebuilds every image] →
  Accepted; Docker layer caching keeps rebuilds cheap.
- [Two GPU flows on one GPU can exhaust memory] → Separate pools with
  concurrency limits; co-locating pools on one GPU is a deployment decision.
- [Model cache grows without bound] → No eviction in v1; cache directory is a
  volume that can be cleared.

## Migration Plan

1. Make the S3 store satisfy amplify's `ObjectStore`; add the cache store.
2. Add the flow registry, lazy GPU flow modules, and `ICHTHYOFLOW_WORK_POOL` start-up validation.
3. Add `prefect.yaml`, the registration job, and the Dockerfile.
4. Hand the images to `ichthyoflow-deploy`.

## Open Questions

- None currently. Detection takes one fullframe per run, and all non-GPU flows
  share the `cpu` pool, whose concurrency limit is a setting.
