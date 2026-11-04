"""Input and output contracts for fullframe ingestion and ROI review."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .catalogue import (
    CatalogueAction,
    CatalogueIdentity,
    Identifier,
    ProcessingProvenance,
    ProducerKind,
    S3ObjectRef,
)


class RoiClass(StrEnum):
    """The coarse class that routes downstream ROI processing."""

    TOOTH = "tooth"
    DENTICLE = "denticle"
    FRAGMENT = "fragment"
    OTHER = "other"


class BoundingBox(BaseModel):
    """Pixel bounds with top-left-inclusive and bottom-right-exclusive edges."""

    model_config = ConfigDict(frozen=True)

    x1: int = Field(ge=0)
    y1: int = Field(ge=0)
    x2: int = Field(gt=0)
    y2: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_extent(self) -> "BoundingBox":
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("bounding box must have positive width and height")
        return self


class FullframeIngestRequest(BaseModel):
    """Source files and metadata supplied to the fullframe ingestion flow."""

    model_config = ConfigDict(frozen=True)

    site: Identifier
    ssid: Identifier
    ffid: Identifier
    source_tiff: S3ObjectRef
    source_heightmap_csv: S3ObjectRef
    acquired_at: datetime
    instrument: Identifier
    pixel_size_um: float = Field(gt=0)

    @model_validator(mode="after")
    def validate_ffid_lineage(self) -> "FullframeIngestRequest":
        if not self.ffid.startswith(self.ssid):
            raise ValueError("ffid must begin with ssid")
        return self


class FullframeProducts(BaseModel):
    """Canonical products written by fullframe ingestion."""

    model_config = ConfigDict(frozen=True)

    ffid: Identifier
    fullres_png: S3ObjectRef
    heightmap_npy: S3ObjectRef
    labelstudio_webp: S3ObjectRef
    zarr: S3ObjectRef | None = None
    provenance: ProcessingProvenance


class DetectionSettings(BaseModel):
    """The immutable model configuration used by ROI detection."""

    model_config = ConfigDict(frozen=True)

    model_id: Identifier
    inference_parameter_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    score_threshold: float = Field(ge=0, le=1)


class DetectedRoi(BaseModel):
    """An uncommitted ROI candidate returned by a detector."""

    model_config = ConfigDict(frozen=True)

    bbox: BoundingBox
    roi_class: RoiClass
    confidence: float = Field(ge=0, le=1)


class RoiDetectionRequest(BaseModel):
    """Flow/task input for detecting ROIs in one canonical fullframe."""

    model_config = ConfigDict(frozen=True)

    products: FullframeProducts
    settings: DetectionSettings


class RoiDetectionResult(BaseModel):
    """Persistable detection output, before optional human review."""

    model_config = ConfigDict(frozen=True)

    ffid: Identifier
    inference_roi_revision_id: Identifier
    candidates: list[DetectedRoi]
    provenance: ProcessingProvenance


class RoiRevisionInput(BaseModel):
    """One ROI state that a commit task converts into catalogue records."""

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    roi_mark: int = Field(ge=0)
    roi_revision_id: Identifier
    parent_roi_revision_id: Identifier | None = None
    action: CatalogueAction
    roi_class: RoiClass
    bbox: BoundingBox | None = None
    chip: S3ObjectRef | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    provenance: ProcessingProvenance

    @model_validator(mode="after")
    def validate_action_assets(self) -> "RoiRevisionInput":
        if self.action is CatalogueAction.DELETED:
            if self.bbox is not None or self.chip is not None:
                raise ValueError("deleted ROI revisions cannot introduce geometry or a chip")
        elif self.bbox is None:
            raise ValueError("non-deleted ROI revisions require a bounding box")
        if self.confidence is not None and self.provenance.producer_kind is ProducerKind.HUMAN:
            raise ValueError("human ROI revisions cannot carry a detection confidence")
        return self


class LabelStudioTaskRef(BaseModel):
    """Durable handoff returned when a review flow creates a task."""

    model_config = ConfigDict(frozen=True)

    project_id: Identifier
    task_id: Identifier
    seed_revision_id: Identifier | None = None


class RoiReviewImportRequest(BaseModel):
    """Input to the later, asynchronous import of a Label Studio ROI export."""

    model_config = ConfigDict(frozen=True)

    task: LabelStudioTaskRef
    export: S3ObjectRef
    imported_at: datetime
    reviewer_id: Identifier

