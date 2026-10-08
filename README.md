# Ichthyoflow pipeline

## Flow task contracts

The Prefect functions have not been implemented yet. This table records the
intended task boundaries and their Pydantic request/result contracts.

| Process | Task / function | Input schema | Output schema |
| --- | --- | --- | --- |
| Ingestion | `generate_fullframe_products` | `FullframeIngestRequest` | `FullframeProducts` |
| Ingestion | `detect_rois` | `RoiDetectionRequest` | `RoiDetectionResult` |
| Ingestion | `materialize_roi_revision` | `RoiRevisionInput` | `RoiCatalogueRecord` |
| Ingestion | `create_roi_review_task` | `RoiDetectionResult` or selected `RoiRevisionInput` records | `LabelStudioTaskRef` |
| Ingestion | `import_roi_review` | `RoiReviewImportRequest` | `list[RoiRevisionInput]` |
| Masks/features | `segment_roi` | `MaskSegmentationRequest` | `MaskInferenceResult` |
| Masks/features | `materialize_mask_products` | `MaskInferenceResult` | `MaskRevisionInput` |
| Masks/features | `extract_mask_features` | `MaskRevisionInput` / `MaskProduct` | `FeatureExtractionResult` |
| Masks/features | `create_mask_review_task` | selected `MaskInferenceResult` | `LabelStudioTaskRef` |
| Masks/features | `import_mask_review` | `MaskReviewImportRequest` | `MaskRevisionInput` |
| Morphotype | `classify_morphotype` | `MorphotypeClassificationRequest` | `MorphotypeInferenceResult` |
| Morphotype | `project_morphotype_index` | `MorphotypeInferenceResult` | `ToothMorphotypeIndex` or `DenticleMorphotypeIndex` |
| Morphotype | `create_morphotype_review_task` | selected `MorphotypeInferenceResult` | `LabelStudioTaskRef` |
| Morphotype | `import_morphotype_review` | `MorphotypeReviewImportRequest` | `HumanMorphotypeAnnotation` |

The asynchronous review-task creation and review-import result models above
are intended boundaries; the concrete Prefect tasks and any remaining wrapper
schemas are still to be implemented.
