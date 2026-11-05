"""Input and output contracts for multi-head morphotype classification."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .catalogue import (
    CatalogueIdentity,
    Checksum,
    Identifier,
    ProcessingProvenance,
    RoiStateRef,
    S3ObjectRef,
)
from .ingestion import RoiClass


class MorphotypeDomain(StrEnum):
    """The two classifier families supported by the pipeline."""

    TOOTH = "tooth"
    DENTICLE = "denticle"


class MorphotypeTarget(BaseModel):
    """A masked or raw ROI-object association eligible for classification.

    Inputs are catalogue recipes: the ROI state and, when masked, the mask
    geometry.  Results record these, so they survive a staging wipe.
    """

    model_config = ConfigDict(frozen=True)

    roi: RoiStateRef
    roi_class: RoiClass
    mask_sha256: Checksum | None = None

    @model_validator(mode="after")
    def validate_domain_class(self) -> "MorphotypeTarget":
        if self.roi_class not in {RoiClass.TOOTH, RoiClass.DENTICLE}:
            raise ValueError("morphotype targets must be teeth or denticles")
        return self


class MorphotypeClassificationRequest(BaseModel):
    """Flow/task input for one object classification inference.

    ``chip`` and ``masked`` are staged products returned by the
    materialization step for ``target``.
    """

    model_config = ConfigDict(frozen=True)

    target: MorphotypeTarget
    chip: S3ObjectRef
    masked: S3ObjectRef | None = None
    model_id: Identifier
    taxonomy_version: Identifier
    inference_parameter_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_materialized_mask(self) -> "MorphotypeClassificationRequest":
        if (self.masked is None) != (self.target.mask_sha256 is None):
            raise ValueError("masked must be supplied exactly when the target has a mask")
        return self


class HeadPrediction(BaseModel):
    """The winning class and confidence for one model output head."""

    model_config = ConfigDict(frozen=True)

    label: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


class MorphotypeInferenceResult(BaseModel):
    """Persistable output of a tooth or denticle multi-head classifier."""

    model_config = ConfigDict(frozen=True)

    target: MorphotypeTarget
    morphotype_revision_id: Identifier
    taxonomy_version: Identifier
    heads: dict[str, HeadPrediction] = Field(min_length=1)
    full_inference: dict[str, Any]
    embedding: list[float] = Field(min_length=1)
    embedding_model_id: Identifier
    embedding_dtype: str = Field(min_length=1)
    provenance: ProcessingProvenance


class HumanMorphotypeAnnotation(BaseModel):
    """Human labels, optionally seeded from a persisted inference revision."""

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    morphotype_revision_id: Identifier
    parent_morphotype_revision_id: Identifier | None = None
    taxonomy_version: Identifier
    labels_by_head: dict[str, str] = Field(min_length=1)
    reviewer_id: Identifier
    annotated_at: datetime
    provenance: ProcessingProvenance


class MorphotypeReviewImportRequest(BaseModel):
    """Input to asynchronous human morphotype-review import."""

    model_config = ConfigDict(frozen=True)

    roiid: Identifier
    objid: Identifier
    seed_morphotype_revision_id: Identifier | None = None
    export: S3ObjectRef
    reviewer_id: Identifier
    imported_at: datetime
