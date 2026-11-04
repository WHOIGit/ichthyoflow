"""Input and output contracts for segmentation, mask products, and features."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .catalogue import (
    CatalogueIdentity,
    Checksum,
    Identifier,
    ProcessingProvenance,
    S3ObjectRef,
)
from .ingestion import BoundingBox


MaskHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}$")]


class MaskTarget(BaseModel):
    """A committed ROI state eligible for segmentation."""

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    roi_revision_id: Identifier
    roi_mark: int = Field(ge=0)
    bbox: BoundingBox
    chip: S3ObjectRef
    fullframe_heightmap: S3ObjectRef


class MaskSegmentationRequest(BaseModel):
    """Flow/task input for a single-ROI segmentation run."""

    model_config = ConfigDict(frozen=True)

    target: MaskTarget
    model_id: Identifier
    inference_parameter_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class MaskCandidate(BaseModel):
    """A provisional binary mask emitted by a segmentation task."""

    model_config = ConfigDict(frozen=True)

    objid: Identifier
    mask_sha256: Checksum
    confidence: float | None = Field(default=None, ge=0, le=1)


class MaskInferenceResult(BaseModel):
    """Persistable set of inference candidates for one ROI state."""

    model_config = ConfigDict(frozen=True)

    target: MaskTarget
    mask_revision_id: Identifier
    candidates: list[MaskCandidate] = Field(min_length=1)
    provenance: ProcessingProvenance

    @model_validator(mode="after")
    def validate_object_links(self) -> "MaskInferenceResult":
        objids = [candidate.objid for candidate in self.candidates]
        if len(set(objids)) != len(objids):
            raise ValueError("a mask inference result may contain one candidate per objid")
        return self


class MaskProduct(BaseModel):
    """Immutable mask and derived assets linked to one physical object."""

    model_config = ConfigDict(frozen=True)

    objid: Identifier
    mask_sha256: Checksum
    mask: S3ObjectRef
    masked_image: S3ObjectRef
    masked_heightmap: S3ObjectRef

    @property
    def mask_hash(self) -> MaskHash:
        """The eight-character prefix used in staging product keys."""
        return self.mask_sha256[:8]


class MaskRevisionInput(BaseModel):
    """Catalogue write contract for accepted mask products of one ROI."""

    model_config = ConfigDict(frozen=True)

    target: MaskTarget
    roi_mask_mark: int = Field(ge=0)
    mask_revision_id: Identifier
    parent_mask_revision_id: Identifier | None = None
    products: list[MaskProduct] = Field(min_length=1)
    provenance: ProcessingProvenance


class FeatureExtractionResult(BaseModel):
    """The current intentionally-open feature payload for one masked object."""

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    mask_revision_id: Identifier
    mask_sha256: Checksum
    features: dict[str, Any]
    provenance: ProcessingProvenance


class MaskReviewImportRequest(BaseModel):
    """Input to asynchronous human mask-review import."""

    model_config = ConfigDict(frozen=True)

    roiid: Identifier
    seed_mask_revision_id: Identifier
    export: S3ObjectRef
    reviewer_id: Identifier
    imported_at: datetime
