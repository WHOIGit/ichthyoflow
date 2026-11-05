# Ichthyoflow pipeline

## Flow task contracts

The Prefect functions have not been implemented yet. This table records the
intended task boundaries and their Pydantic request/result contracts.

| Process | Task / function | Input schema | Output schema |
| --- | --- | --- | --- |
| Ingestion | `generate_fullframe_products` | `FullframeIngestRequest` | `FullframeProducts` |
| Ingestion | `detect_rois` | `RoiDetectionRequest` | `RoiDetectionResult` |
| Ingestion | `commit_roi_revision` | `RoiRevisionInput` | `RoiCatalogueRecord` |
| Ingestion | `create_roi_review_task` | `RoiDetectionResult` or selected `RoiRevisionInput` records | `LabelStudioTaskRef` |
| Ingestion | `import_roi_review` | `RoiReviewImportRequest` | `list[RoiRevisionInput]` |
| Masks/features | `segment_roi` | `MaskSegmentationRequest` | `MaskInferenceResult` |
| Masks/features | `commit_mask_revision` | `MaskInferenceResult` | `MaskRevisionInput` |
| Masks/features | `extract_mask_features` | `FeatureExtractionRequest` | `FeatureExtractionResult` |
| Masks/features | `create_mask_review_task` | selected `MaskInferenceResult` | `LabelStudioTaskRef` |
| Masks/features | `import_mask_review` | `MaskReviewImportRequest` | `MaskRevisionInput` |
| Morphotype | `classify_morphotype` | `MorphotypeClassificationRequest` | `MorphotypeInferenceResult` |
| Morphotype | `project_morphotype_index` | `MorphotypeInferenceResult` | `ToothMorphotypeIndex` or `DenticleMorphotypeIndex` |
| Morphotype | `create_morphotype_review_task` | selected `MorphotypeInferenceResult` | `LabelStudioTaskRef` |
| Morphotype | `import_morphotype_review` | `MorphotypeReviewImportRequest` | `HumanMorphotypeAnnotation` |
| Shared | `materialize_staging` | `MaterializeRequest` | `MaterializeResult` |
| Shared | `publish_canonical` | ROI state and accepted mask | `CanonicalPublication` |

The asynchronous review-task creation and review-import result models above
are intended boundaries; the concrete Prefect tasks and any remaining wrapper
schemas are still to be implemented.

Targets (`MaskTarget`, `MorphotypeTarget`) name their inputs by catalogue
recipe: an ROI state (`RoiStateRef`) and, where used, `mask_sha256`.
`roi_staging/` is a rebuildable cache, so the catalogue never stores staging
keys. Before any task that reads pixels (`segment_roi`,
`extract_mask_features`, `classify_morphotype`), `materialize_staging` checks
staging, renders missing products in per-`ffid` batches, and supplies the
`S3ObjectRef`s that the task request carries.
