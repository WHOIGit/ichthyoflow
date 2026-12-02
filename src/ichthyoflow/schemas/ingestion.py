"""Input and output contracts for fullframe ingestion and ROI review."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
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


class LocalFileRef(BaseModel):
    """A source file on the local filesystem (e.g. an instrument export awaiting ingest)."""

    model_config = ConfigDict(frozen=True)

    path: str = Field(min_length=1)

    @field_validator("path")
    @classmethod
    def validate_absolute(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("local source paths must be absolute")
        return value


SourceRef = S3ObjectRef | LocalFileRef
"""Where an ingest source lives: an S3 object or a local file."""


class FullframeIngestRequest(BaseModel):
    """Source files and metadata supplied to the fullframe ingestion flow.

    Registration facts (internal id, sample, Nof, zoom, focus area) are read
    from `ffid` itself (`core.ids.parse_ffid`); the request carries only what
    the id cannot encode.
    """

    model_config = ConfigDict(frozen=True)

    site: Identifier
    ssid: Identifier
    ffid: Identifier
    source_image: SourceRef
    """The authoritative image: a PNG is stored byte-for-byte; other formats are converted losslessly to PNG."""
    source_heightmap: SourceRef | None = None
    """Height export (2-D float32 `.npy`, or `.npz` with one array); stored as NPZ. Absent when acquired without one."""
    acquired_at: datetime
    instrument: Identifier
    pixel_size_um: float | None = Field(default=None, gt=0)
    slide_id: Identifier | None = None
    ff_original_file: str | None = None
    """Legacy export filename and tokens, kept as registration metadata only."""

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
    heightmap_npz: S3ObjectRef | None = None
    """``fullframe_heightmaps/{site}/{ffid}.heightmap.npz``; absent without height data."""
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
    """One ROI state that a commit task converts into catalogue records.

    `identity` is a `DraftIdentity` until the ROI is validated and numbered;
    validation appends a new state under the `roiid` with the draft state as parent.
    """

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity | DraftIdentity
    roi_mark: int = Field(ge=0)
    roi_revision_id: Identifier
    parent_roi_revision_id: Identifier | None = None
    action: CatalogueAction
    roi_class: RoiClass
    bbox: BoundingBox | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    provenance: ProcessingProvenance

    @model_validator(mode="after")
    def validate_action_assets(self) -> "RoiRevisionInput":
        if self.action is CatalogueAction.DELETED:
            if self.bbox is not None:
                raise ValueError("deleted ROI revisions cannot introduce a bounding box")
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

