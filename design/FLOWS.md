# Flows

The pipeline runs as four Prefect processes. Each persists its inference
before any human review. Review is asynchronous: a flow creates a Label Studio
task and ends, and a separate import flow later appends the human revision.

Diagram sources are in `diagrams/`. Re-render them with
`mmdc -i <name>.mmd -o <name>.png -s 4 -b white`. Contract classes are drawn
in `SCHEMAS.md`; storage keys are in `S3-STRUCTURE.md`.

## Overview

![Pipeline overview](diagrams/flows_overview.png)

Source: [`diagrams/flows_overview.mmd`](diagrams/flows_overview.mmd)

## Process A · Ingestion and ROIs

Generates the canonical fullframe products, detects ROIs, numbers them in
sweep-line reading order (AutoMorph and re-imaged objects keep their
numbers), and routes them to optional ROI review in Label Studio.

![Process A: ingestion and ROIs](diagrams/flows_ingestion-and-rois.png)

Source: [`diagrams/flows_ingestion-and-rois.mmd`](diagrams/flows_ingestion-and-rois.mmd)

| Task / function | Input schema | Output schema |
| --- | --- | --- |
| `generate_fullframe_products` | `FullframeIngestRequest` | `FullframeProducts` |
| `detect_rois` | `RoiDetectionRequest` | `RoiDetectionResult` |
| `commit_roi_revision` | `RoiRevisionInput` | `RoiCatalogueRecord` |
| `create_roi_review_task` | `RoiDetectionResult` or selected `RoiRevisionInput` records | `LabelStudioTaskRef` |
| `import_roi_review` | `RoiReviewImportRequest` | `list[RoiRevisionInput]` |

## Process B1 · Masks

Segments each ROI, records mask geometry and mask revisions, renders mask
products, and routes selected masks to review.

![Process B1: masks](diagrams/flows_masks.png)

Source: [`diagrams/flows_masks.mmd`](diagrams/flows_masks.mmd)

| Task / function | Input schema | Output schema |
| --- | --- | --- |
| `segment_rois` | `MaskSegmentationRequest` (one fullframe, its ROI states) | `list[MaskInferenceResult]` |
| `commit_mask_revision` | `MaskInferenceResult` | `MaskRevisionInput` |
| `create_mask_review_task` | selected `MaskInferenceResult` | `LabelStudioTaskRef` |
| `import_mask_review` | `MaskReviewImportRequest` | `MaskRevisionInput` |

## Process B3 · Feature extraction

Measures accepted masks on CPU with an external feature-extractor library
(interface: [`feature_extractor_interface.py`](feature_extractor_interface.py)).
It is separate from B1 because B1 runs on GPU without heightmaps or pixel
sizes, while feature extraction needs both and the extractor updates on its own
schedule: a new extractor version re-measures existing masks without new mask
states. The worker calls the extractor's `extract_features(inputs, options)`
interface directly (no redundant internal request schemas) after materializing
each object's staged `mask.png` and unmasked `heightmap.npy` and reading the
fullframe's `pixel_size_um` (and optional `pixel_size_y_um` when non-square).

![Process B3: feature extraction](diagrams/flows_features.png)

Source: [`diagrams/flows_features.mmd`](diagrams/flows_features.mmd)

| Task / function | Input | Output |
| --- | --- | --- |
| `extract_features` | accepted mask recipes + optional extractor `options` | persisted `FeatureExtractionResult` records + unpersisted failure summary |

Each measured object gets one `mask_features` record (`FeatureExtractionResult`)
with its features, warnings, resolved `options` (hashed as
`inference_parameter_hash`), and extractor version (in `tool_versions`).
Batch-level feature descriptions (`feature_list`) stay on the batch/run summary
rather than being duplicated per object; objects the extractor fails on are
reported in the flow summary and not persisted.

## Process B2 · Morphotype classification

Routes teeth and denticles to their multi-head classifiers, records head
winners, full output and embeddings, and routes selected results to review.

![Process B2: morphotype classification](diagrams/flows_morphotype-classification.png)

Source: [`diagrams/flows_morphotype-classification.mmd`](diagrams/flows_morphotype-classification.mmd)

| Task / function | Input schema | Output schema |
| --- | --- | --- |
| `classify_morphotype` | `MorphotypeClassificationRequest` | `MorphotypeInferenceResult` |
| `project_morphotype_index` | `MorphotypeInferenceResult` | `ToothMorphotypeIndex` or `DenticleMorphotypeIndex` |
| `create_morphotype_review_task` | selected `MorphotypeInferenceResult` | `LabelStudioTaskRef` |
| `import_morphotype_review` | `MorphotypeReviewImportRequest` | `HumanMorphotypeAnnotation` |

## Shared steps

| Task / function | Input schema | Output schema |
| --- | --- | --- |
| `materialize_staging` | `MaterializeRequest` | `MaterializeResult` |
| `publish_canonical` | ROI state and accepted mask | `CanonicalPublication` |

Targets (`MaskTarget`, `MorphotypeTarget`) name their inputs by catalogue
recipe: an ROI state (`RoiStateRef`) and, where used, `mask_sha256`. Before any
task that reads staged pixels (`extract_features`,
`classify_morphotype`), `materialize_staging` checks
`roi_staging/v{renderer_version}/`, renders missing products in per-`ffid`
batches, and supplies the `S3ObjectRef`s that the task request carries.
These tasks read the tight ROI box; only canonical products use the margin
crop (default box margin 0.21, or a mask-based margin around a non-draft mask).

`segment_rois` is the exception: it reads the canonical fullframe and lets
sam2plus cut a window (default 1024 px) around each ROI box, so SAM sees
context around the object. One run segments one fullframe's ROI states and
loads the model once; the window options are part of the inference parameter
hash.

`publish_canonical` writes the canonical ROI products and appends a
`canonical_publication` record naming the published ROI and mask state, the
canonical crop and each file's SHA-256.

## Maintenance flows (planned)

These change identity or replace inputs, so each is its own explicit flow, never
a side effect of ingestion.

| Flow | Does |
| --- | --- |
| `replace_fullframe` | Replaces the image of an existing `ffid` (same-zoom re-image): writes the new fullframe, purges `roi_staging/*/{site}/{ffid}/` for every renderer version, and re-runs detection or object matching and downstream products. |
| `apply_naming_rules` | Development only: when ID rules change (e.g. the `_fa{n}` position), computes old → new IDs, moves S3 keys, rewrites catalogue IDs, and purges affected staging. |

## Rules that apply to every flow

- **ROI numbers wait for a person.** Detection appends drafts
  (`{ffid}__draft_{roi_coords}`); boxes are numbered only when a review import
  or force-validation validates them. Re-detection or a re-image drafts only
  boxes matching no validated ROI or object. Mask inference may run on drafts;
  morphotype inference waits for a `roiid`.
- **Ambiguous correspondences block.** An AutoMorph or cross-image match that
  the rules cannot decide blocks numbering of its FFID until a person resolves it.
- **Human states win.** The current ROI, mask, or morphotype state is the
  latest human state when one exists; later inference is kept but does not
  replace it until a reviewer validates it.
- **Inference runs where the user asks.** Re-running inference on a reviewed
  fullframe appends inference states; human states stay current.
- **Results record recipes, not staging keys**, plus the renderer version of
  the staged products they read, so they stay valid after staging is wiped.
- **Writes are reconcilable.** An SQL ingest or import record is created
  before S3 and columnar writes and marked complete only after they succeed.

The Prefect functions are not implemented yet; the task names above are the
intended boundaries.
