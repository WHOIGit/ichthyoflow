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


class CatalogueIdentity(BaseModel):
    """The identifier lineage for one ROI and its physical object."""

    model_config = ConfigDict(frozen=True)

    site: Identifier
    szid: Identifier
    ffid: Identifier
    roiid: Identifier
    objid: Identifier

    @model_validator(mode="after")
    def validate_lineage(self) -> "CatalogueIdentity":
        if not self.ffid.startswith(self.szid):
            raise ValueError("ffid must begin with szid")
        if not self.roiid.startswith(self.ffid):
            raise ValueError("roiid must begin with ffid")
        if not self.objid.startswith(self.szid):
            raise ValueError("objid must begin with szid")
        return self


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
    """Shared catalogue state for an ROI before process-specific fields apply."""

    identity: CatalogueIdentity
    chip: S3ObjectRef | None = None

    @model_validator(mode="after")
    def validate_entity_identity(self) -> "RoiCatalogueRecord":
        if self.entity_id != self.identity.roiid:
            raise ValueError("entity_id must equal identity.roiid")
        if self.action is CatalogueAction.DELETED and self.chip is not None:
            raise ValueError("deleted ROI records must not introduce a chip reference")
        return self
