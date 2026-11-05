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
    RoiStateRef,
    S3ObjectRef,
)


MaskHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}$")]


class MaskTarget(BaseModel):
    """A committed ROI state eligible for segmentation, by catalogue recipe."""

    model_config = ConfigDict(frozen=True)

    roi: RoiStateRef


class MaskSegmentationRequest(BaseModel):
    """Flow/task input for a single-ROI segmentation run.

    ``chip`` is the staged chip returned by the materialization step.
    """

    model_config = ConfigDict(frozen=True)

    target: MaskTarget
    chip: S3ObjectRef
    model_id: Identifier
    inference_parameter_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ObjectMask(BaseModel):
    """One object's mask, referenced by its catalogue geometry."""

    model_config = ConfigDict(frozen=True)

    objid: Identifier
    mask_sha256: Checksum

    @property
    def mask_hash(self) -> MaskHash:
        """The eight-character prefix used in staging product keys."""
        return self.mask_sha256[:8]


class MaskCandidate(ObjectMask):
    """A provisional binary mask emitted by a segmentation task."""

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


class MaskRevisionInput(BaseModel):
    """Catalogue write contract for accepted masks of one ROI state."""

    model_config = ConfigDict(frozen=True)

    target: MaskTarget
    roi_mask_mark: int = Field(ge=0)
    mask_revision_id: Identifier
    parent_mask_revision_id: Identifier | None = None
    masks: list[ObjectMask] = Field(min_length=1)
    provenance: ProcessingProvenance


class FeatureExtractionRequest(BaseModel):
    """Flow/task input for features of one masked object.

    ``masked`` and ``heightmap_masked`` are staged products returned by the
    materialization step for ``target`` and ``mask``.
    """

    model_config = ConfigDict(frozen=True)

    target: MaskTarget
    mask_revision_id: Identifier
    mask: ObjectMask
    masked: S3ObjectRef
    heightmap_masked: S3ObjectRef | None = None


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
