# Tasks

## 1. Dependencies and dev shell

- [x] 1.1 Add `[sati]` and `[sam2plus]` extras with uv sources (`../sati`, `../sam2plus` editable), the cu128 torch index, and SAM2's mirrored build settings; verify `uv lock` resolves both extras to one torch.
- [ ] 1.2 Switch the dev shell (flake.nix edited; venv not yet synced) to `uv sync --all-extras` with the CUDA and opencv library paths; verify `nix develop` imports `sati`, `sam2plus`, and `torch.cuda.is_available()` on a GPU host.
- [ ] 1.3 Fold in the dropped worker scaffolds' intent (`ichthyoflow-sati-inference`, `ichthyoflow-roiseg-sam2plus`): detection and segmentation flow modules under the extras; verify nothing else referenced those repos.

## 2. Stores and model cache

- [ ] 2.1 Make `stores/s3.ObjectStore` implement amplify's `storage.object.ObjectStore` (`get`, `put` → `put_immutable`, `exists`, `delete`, `keys(prefix=)`); verify with moto, without importing `storage.s3`.
- [ ] 2.2 Implement the cache store (subclass of `FilesystemStore`): temp file and rename, SHA-256 check against the model reference, `path(key)`; verify a corrupted entry is re-downloaded and two concurrent fetches never expose a partial file.
- [ ] 2.3 Wire `CachingStore(main=S3, cache=local)` for model references under `ICHTHYOFLOW_S3_MODELS_PREFIX` (default `models/`), caching into `ICHTHYOFLOW_CACHE_DIR` with the bucket's key layout (`models/x.pt` → `$ICHTHYOFLOW_CACHE_DIR/models/x.pt`); verify a second run does not download.

## 3. Catalogue access

- [ ] 3.1 Replace Improv-as-library catalogue code in flows and stores with `IchthyolithImprovClient` calls (with `define-pipeline-data-contracts` task 4.4); verify flows run against a local `ichthyolith-db` service.

## 4. Flow registry and serving

- [ ] 4.1 Add a flow registry mapping each flow to its work pool (`cpu`, `gpu-sati`, `gpu-sam2plus`) and required extra (none, `sati`, `sam2plus`) with lazy imports; verify the CPU environment imports every flow module.
- [ ] 4.2 Add the worker entry point: a Prefect process worker polling `ICHTHYOFLOW_WORK_POOL` (not `flow.serve`) that reads the settings variables (including `ICHTHYOFLOW_OPS_DB_URL` and `ICHTHYOFLOW_S3_PATH_STYLE`) and fails at start-up on a missing extra for its pool or a missing required variable; verify those scenarios.
- [ ] 4.3 Make GPU flows take one fullframe per run (its ROIs for segmentation, the fullframe for detection) and load models once per run; verify forty ROI states load SAM2 once and three detection requests create three runs.

## 5. Deployments and images

- [ ] 5.1 Define every flow in `prefect.yaml` using installed-package entrypoints (no git pull step) with one work pool per image (`cpu` for every non-GPU flow, `gpu-sati`, `gpu-sam2plus`) and concurrency limits from `ICHTHYOFLOW_POOL_LIMIT_CPU` (required), `ICHTHYOFLOW_POOL_LIMIT_GPU_SATI`, and `ICHTHYOFLOW_POOL_LIMIT_GPU_SAM2PLUS` (default 1); verify each deployment starts from the UI with validated parameters.
- [ ] 5.2 Add the idempotent registration job, which creates the work pools and deployments (ichthyoflow-deploy only supplies the settings); verify a second run leaves the same pools and deployments.
- [ ] 5.3 Add the Dockerfile with `EXTRAS` and `uv sync --frozen`, built with the ichthyoflow-deploy root as context (ichthyoflow-deploy's `scripts/images` builds it); verify the sati image lacks SAM2 and the CPU image lacks torch.
