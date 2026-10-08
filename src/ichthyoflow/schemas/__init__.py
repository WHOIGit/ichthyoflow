"""Validated contracts shared by all pipeline stages."""

from .catalogue import (
    CatalogueAction,
    CatalogueIdentity,
    MarkedRevision,
    ProcessingProvenance,
    ProducerKind,
    RoiCatalogueRecord,
    S3ObjectRef,
)
from .ingestion import (
    BoundingBox,
    FullframeIngestRequest,
    FullframeProducts,
    RoiClass,
    RoiDetectionRequest,
    RoiDetectionResult,
)
from .masks_features import (
    FeatureExtractionResult,
    MaskInferenceResult,
    MaskRevisionInput,
    MaskSegmentationRequest,
)
from .morphotype import (
    HumanMorphotypeAnnotation,
    MorphotypeClassificationRequest,
    MorphotypeInferenceResult,
    MorphotypeTarget,
)

__all__ = [
    "CatalogueAction",
    "CatalogueIdentity",
    "MarkedRevision",
    "ProcessingProvenance",
    "ProducerKind",
    "RoiCatalogueRecord",
    "S3ObjectRef",
    "BoundingBox",
    "FeatureExtractionResult",
    "FullframeIngestRequest",
    "FullframeProducts",
    "HumanMorphotypeAnnotation",
    "MaskInferenceResult",
    "MaskRevisionInput",
    "MaskSegmentationRequest",
    "MorphotypeClassificationRequest",
    "MorphotypeInferenceResult",
    "MorphotypeTarget",
    "RoiClass",
    "RoiDetectionRequest",
    "RoiDetectionResult",
]
