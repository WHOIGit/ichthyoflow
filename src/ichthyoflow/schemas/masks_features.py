"""Input and output contracts for segmentation, mask products, and features."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .catalogue import (
    CatalogueIdentity,
    Checksum,
    Identifier,
    MaskHash,
    MaskStateRecord,
    ModelRef,
    ProcessingProvenance,
    RoiStateRef,
    S3ObjectRef,
)


class MaskTarget(BaseModel):
    """A committed ROI state eligible for segmentation, by catalogue recipe."""

    model_config = ConfigDict(frozen=True)

    roi: RoiStateRef


class MaskSegmentationRequest(BaseModel):
    """Flow/task input for batched per-fullframe segmentation (reads canonical fullframe)."""

    model_config = ConfigDict(frozen=True)

    ffid: Identifier
    fullframe_png: S3ObjectRef
    targets: list[MaskTarget] = Field(min_length=1)
    model_ref: ModelRef
    options: dict[str, Any] = Field(default_factory=dict)
    inference_parameter_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    auto_verify: bool = False


class ObjectMask(BaseModel):
    """One object's mask, referenced by its catalogue geometry."""

    model_config = ConfigDict(frozen=True)

    objid: Identifier | None = None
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


MaskRevisionInput = MaskStateRecord
"""Catalogue write contract for one ``(entity_id, objid)`` mask state (owned by ``ichthyolith-db``)."""


class FeatureExtractionResult(BaseModel):
    """Persistable ``mask_features`` payload for one masked object.

    ``features`` stays an open dictionary until the vocabulary settles.
    ``options`` are the resolved options reported by the external extractor
    (hashed as ``provenance.inference_parameter_hash``; extractor version
    is recorded in ``provenance.tool_versions``).
    """

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    mask_revision_id: Identifier
    mask_sha256: Checksum
    features: dict[str, float | int | None]
    warnings: list[str] = Field(default_factory=list)
    options: dict[str, Any] | None = None
    provenance: ProcessingProvenance


class MaskReviewImportRequest(BaseModel):
    """Input to asynchronous human mask-review import."""

    model_config = ConfigDict(frozen=True)

    roiid: Identifier
    seed_mask_revision_id: Identifier
    export: S3ObjectRef
    reviewer_id: Identifier
    imported_at: datetime
