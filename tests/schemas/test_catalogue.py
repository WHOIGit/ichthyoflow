from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CanonicalPublication,
    CatalogueAction,
    CatalogueIdentity,
    ProcessingProvenance,
    ProducerKind,
    RoiCatalogueRecord,
    S3ObjectRef,
)


def identity() -> CatalogueIdentity:
    return CatalogueIdentity(
        site="whoi",
        ssid="whoi_sample_N1of2",
        ffid="whoi_sample_N1of2_Z200_v1",
        roiid="whoi_sample_N1of2_Z200_v1_0042",
        objid="whoi_sample_N1of2_0042",
    )


def provenance() -> ProcessingProvenance:
    return ProcessingProvenance(
        producer_kind=ProducerKind.INFERENCE,
        producer_id="detector",
        revision_id="detector_v1_abc123",
        model_id="detector_v1",
        recorded_at=datetime(2026, 10, 7, tzinfo=UTC),
    )


def test_canonical_catalogue_record_validates() -> None:
    record = RoiCatalogueRecord(
        entity_id=identity().roiid,
        mark=0,
        action=CatalogueAction.INFERRED,
        provenance=provenance(),
        identity=identity(),
        bbox=BoundingBox(x1=9814, y1=960, x2=10197, y2=1288),
    )

    assert record.identity.objid == "whoi_sample_N1of2_0042"
    assert record.mark == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ssid", "whoi/sample_N1of2"),
        ("ffid", "other_sample_N1of2_Z200_v1"),
        ("roiid", "whoi_sample_N1of2_Z200_v1 bad"),
        ("objid", "other_sample_N1of2_0042"),
    ],
)
def test_malformed_identifier_or_lineage_is_rejected(field: str, value: str) -> None:
    data = identity().model_dump()
    data[field] = value

    with pytest.raises(ValidationError):
        CatalogueIdentity(**data)


def test_s3_reference_rejects_traversal() -> None:
    with pytest.raises(ValidationError):
        S3ObjectRef(bucket="ichthyolith", key="rois/../outside.png")


def test_deleted_record_cannot_introduce_a_box() -> None:
    with pytest.raises(ValidationError):
        RoiCatalogueRecord(
            entity_id=identity().roiid,
            mark=1,
            action=CatalogueAction.DELETED,
            provenance=provenance(),
            identity=identity(),
            bbox=BoundingBox(x1=1, y1=2, x2=11, y2=22),
        )


def test_roi_record_holds_a_recipe_not_a_staging_key() -> None:
    assert "chip" not in RoiCatalogueRecord.model_fields
    with pytest.raises(ValidationError):
        RoiCatalogueRecord(
            entity_id=identity().roiid,
            mark=0,
            action=CatalogueAction.INFERRED,
            provenance=provenance(),
            identity=identity(),
        )


def test_canonical_publication_pairs_mask_mark_and_geometry() -> None:
    roi_only = CanonicalPublication(identity=identity(), roi_mark=2, provenance=provenance())
    with_mask = CanonicalPublication(
        identity=identity(),
        roi_mark=2,
        roi_mask_mark=1,
        mask_sha256="a" * 64,
        provenance=provenance(),
    )

    assert roi_only.mask_sha256 is None
    assert with_mask.roi_mask_mark == 1
    with pytest.raises(ValidationError):
        CanonicalPublication(identity=identity(), roi_mark=2, roi_mask_mark=1, provenance=provenance())
