"""Shared, storage-agnostic catalogue contracts.

These models validate stable identifiers and append-only metadata.  Concrete
coordinate encoders, object-key builders, and per-process revisions belong in
later schema modules so this module remains the common boundary.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    ),
]
"""A path-safe pipeline identifier without whitespace or path separators."""

Checksum = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[0-9a-f]{64}$",
    ),
]
"""A lowercase hexadecimal SHA-256 digest."""


class ProducerKind(StrEnum):
    """The actor type that produced a catalogue fact."""

    INFERENCE = "inference"
    HUMAN = "human"
    SYSTEM = "system"


class CatalogueAction(StrEnum):
    """Meaningful changes retained in append-only ROI history."""

    INFERRED = "inferred"
    ACCEPTED = "accepted"
    CORRECTED = "corrected"
    CREATED = "created"
    DELETED = "deleted"
    SPLIT = "split"
    MERGED = "merged"


class RecordType(StrEnum):
    """Scientific record kinds: Improv provenance `kind`s, each with its own index table."""

    ROI_STATE = "roi_state"
    MASK_STATE = "mask_state"
    MASK_FEATURES = "mask_features"
    MORPHOTYPE_TOOTH = "morphotype_tooth"
    MORPHOTYPE_DENTICLE = "morphotype_denticle"
    CANONICAL_PUBLICATION = "canonical_publication"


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


class CatalogueIdentity(BaseModel):
    """The identifier lineage for one ROI and its physical object."""

    model_config = ConfigDict(frozen=True)

    site: Identifier
    ssid: Identifier
    ffid: Identifier
    roiid: Identifier
    objid: Identifier

    @model_validator(mode="after")
    def validate_lineage(self) -> "CatalogueIdentity":
        if not self.ffid.startswith(self.ssid):
            raise ValueError("ffid must begin with ssid")
        if not self.roiid.startswith(self.ffid):
            raise ValueError("roiid must begin with ffid")
        if not self.objid.startswith(self.ssid):
            raise ValueError("objid must begin with ssid")
        return self


class DraftIdentity(BaseModel):
    """Identity of an unvalidated ROI: no ROI number, `roiid`, or `objid` yet.

    `draft_id` is `{ffid}__draft_{roi_coords}` of the draft's box.
    """

    model_config = ConfigDict(frozen=True)

    site: Identifier
    ssid: Identifier
    ffid: Identifier
    draft_id: Identifier

    @model_validator(mode="after")
    def validate_lineage(self) -> "DraftIdentity":
        if not self.ffid.startswith(self.ssid):
            raise ValueError("ffid must begin with ssid")
        if not self.draft_id.startswith(f"{self.ffid}__draft_"):
            raise ValueError("draft_id must be {ffid}__draft_{roi_coords}")
        return self

    @property
    def entity_id(self) -> str:
        return self.draft_id


def entity_id(identity: "CatalogueIdentity | DraftIdentity") -> str:
    """The id a record's history is kept under: the `roiid`, or the draft id."""
    return identity.draft_id if isinstance(identity, DraftIdentity) else identity.roiid


class S3ObjectRef(BaseModel):
    """An immutable object-store reference retained by the catalogue."""

    model_config = ConfigDict(frozen=True)

    bucket: Identifier
    key: str = Field(min_length=1)
    checksum_sha256: Checksum | None = None
    media_type: str | None = Field(default=None, min_length=1)

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        if value != value.strip() or value.startswith("/"):
            raise ValueError("S3 key must be relative and must not have whitespace")
        if "//" in value or any(part in {"", ".", ".."} for part in value.split("/")):
            raise ValueError("S3 key must not contain empty or traversal segments")
        return value


class ProcessingProvenance(BaseModel):
    """Who or what produced a revision, independent of storage location."""

    model_config = ConfigDict(frozen=True)

    producer_kind: ProducerKind
    producer_id: Identifier
    revision_id: Identifier
    recorded_at: datetime
    model_id: Identifier | None = None
    inference_parameter_hash: Checksum | None = None
    parent_revision_id: Identifier | None = None
    prefect_flow_run_id: str | None = Field(default=None, min_length=1)
    prefect_task_run_id: str | None = Field(default=None, min_length=1)


class MarkedRevision(BaseModel):
    """A generic append-only state revision ordered within one entity stream."""

    model_config = ConfigDict(frozen=True)

    entity_id: Identifier
    mark: int = Field(ge=0)
    action: CatalogueAction
    provenance: ProcessingProvenance


class RoiCatalogueRecord(MarkedRevision):
    """Shared catalogue state for an ROI before process-specific fields apply.

    The record holds the box, the recipe for its staged chip; staging keys are
    derived, never stored.
    """

    identity: CatalogueIdentity
    bbox: BoundingBox | None = None

    @model_validator(mode="after")
    def validate_entity_identity(self) -> "RoiCatalogueRecord":
        if self.entity_id != self.identity.roiid:
            raise ValueError("entity_id must equal identity.roiid")
        if self.action is CatalogueAction.DELETED:
            if self.bbox is not None:
                raise ValueError("deleted ROI records must not introduce a bounding box")
        elif self.bbox is None:
            raise ValueError("non-deleted ROI records require a bounding box")
        return self


class RoiStateRef(BaseModel):
    """Catalogue recipe for one ROI state: enough to derive its staged chip."""

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    roi_revision_id: Identifier
    roi_mark: int = Field(ge=0)
    bbox: BoundingBox


class CanonicalPublication(BaseModel):
    """Records which ROI and mask state was written to the canonical prefixes."""

    model_config = ConfigDict(frozen=True)

    identity: CatalogueIdentity
    roi_mark: int = Field(ge=0)
    roi_mask_mark: int | None = Field(default=None, ge=0)
    mask_sha256: Checksum | None = None
    provenance: ProcessingProvenance

    @model_validator(mode="after")
    def validate_mask_state(self) -> "CanonicalPublication":
        if (self.roi_mask_mark is None) != (self.mask_sha256 is None):
            raise ValueError("roi_mask_mark and mask_sha256 must be published together")
        return self
