"""Input and output contracts for fullframe ingestion, inbox configs, and ROI review."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ichthyolith_db.records import normalize_pixel_size_y
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .catalogue import (
    BoundingBox,
    CatalogueAction,
    CatalogueIdentity,
    DraftIdentity,
    Identifier,
    ModelRef,
    ProcessingProvenance,
    ProducerKind,
    RoiClass,
    RoiStateRecord,
    S3ObjectRef,
)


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


class InboxIngestRequest(BaseModel):
    """Metadata and source keys submitted with an inbox adoption."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_image_key: str = Field(min_length=1)
    raw_heightmap_key: str | None = None
    ffid: str = Field(min_length=1)
    site: str | None = None
    ssid: str | None = None
    zoom: str | None = None
    focus_area: int | None = Field(default=None, ge=1)
    instrument_id: str = Field(min_length=1)
    acquired_at: datetime | None = None
    pixel_size_um: float | None = Field(default=None, gt=0)
    pixel_size_y_um: float | None = Field(default=None, gt=0)
    slide_id: str | None = None
    ff_original_file: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def validate_pixel_size(self) -> "InboxIngestRequest":
        norm_y = normalize_pixel_size_y(self.pixel_size_um, self.pixel_size_y_um)
        if norm_y != self.pixel_size_y_um:
            object.__setattr__(self, "pixel_size_y_um", norm_y)
        return self


class FullframeIngestRequest(BaseModel):
    """Source files and metadata supplied to the fullframe ingestion flow."""

    model_config = ConfigDict(frozen=True)

    site: Identifier
    ssid: Identifier
    ffid: Identifier
    source_image: SourceRef
    source_heightmap: SourceRef | None = None
    acquired_at: datetime
    instrument: Identifier
    imaging_configuration_id: str | None = None
    pixel_size_um: float | None = Field(default=None, gt=0)
    pixel_size_y_um: float | None = Field(default=None, gt=0)
    slide_id: Identifier | None = None
    ff_original_file: str | None = None
    raw_done_key: str | None = None
    raw_done_sha256: str | None = None
    heightmap_done_key: str | None = None
    heightmap_done_sha256: str | None = None
    config_done_key: str | None = None
    config_done_sha256: str | None = None

    @model_validator(mode="after")
    def validate_ffid_lineage(self) -> "FullframeIngestRequest":
        if not self.ffid.startswith(self.ssid):
            raise ValueError("ffid must begin with ssid")
        norm_y = normalize_pixel_size_y(self.pixel_size_um, self.pixel_size_y_um)
        if norm_y != self.pixel_size_y_um:
            object.__setattr__(self, "pixel_size_y_um", norm_y)
        return self


class FullframeProducts(BaseModel):
    """Canonical products written by fullframe ingestion."""

    model_config = ConfigDict(frozen=True)

    ffid: Identifier
    fullres_png: S3ObjectRef
    heightmap_npz: S3ObjectRef | None = None
    labelstudio_webp: S3ObjectRef
    zarr: S3ObjectRef | None = None
    provenance: ProcessingProvenance


class DetectionSettings(BaseModel):
    """The immutable model configuration used by ROI detection."""

    model_config = ConfigDict(frozen=True)

    model_ref: ModelRef
    inference_parameter_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    score_threshold: float = Field(ge=0, le=1)
    options: dict[str, Any] = Field(default_factory=dict)
    auto_verify: bool = False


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


RoiRevisionInput = RoiStateRecord
"""Catalogue write contract for one ROI state (owned by ``ichthyolith-db``)."""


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
