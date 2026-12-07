from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CanonicalPublication,
    CatalogueAction,
    CatalogueIdentity,
    MarginMode,
    ModelRef,
    ProcessingProvenance,
    ProducerKind,
    PublishedFile,
    ResolvedMargin,
    RoiCatalogueRecord,
    S3ObjectRef,
)


def identity() -> CatalogueIdentity:
    return CatalogueIdentity(
        site="TN449-3GC",
        ssid="TN449-3GC__104-106cm__N1of1",
        ffid="TN449-3GC__104-106cm__N1of1_Z200",
        roiid="TN449-3GC__104-106cm__N1of1_Z200__roi00042",
        objid="TN449-3GC__104-106cm__N1of1__obj00042",
    )


def model_ref() -> ModelRef:
    return ModelRef(name="detector_v1.pt", sha256="b" * 64)


def provenance() -> ProcessingProvenance:
    return ProcessingProvenance(
        producer_kind=ProducerKind.INFERENCE,
        producer_id="detector",
        revision_id="detector_v1_abc123",
        model_ref=model_ref(),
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

    assert record.identity.objid == "TN449-3GC__104-106cm__N1of1__obj00042"
    assert record.mark == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("site", "ODP-1260"),
        ("ssid", "whoi/sample_N1of2"),
        ("ffid", "other__104-106cm__N1of1_Z200"),
        ("roiid", "TN449-3GC__104-106cm__N1of1_Z200__roi00042 bad"),
        ("objid", "other__104-106cm__N1of1__obj00042"),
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
    base_kwargs = dict(
        identity=identity(),
        roi_mark=2,
        margin=0.1,
        margin_mode=MarginMode.BOX_HWAVG_FRACTION,
        resolved_margin=ResolvedMargin(top=4, right=4, bottom=4, left=4),
        crop_box=BoundingBox(x1=96, y1=56, x2=204, y2=124),
        files={"chip": PublishedFile(key="roi_chips/whoi/s/r.chip.png", sha256="c" * 64)},
        provenance=provenance(),
    )
    roi_only = CanonicalPublication(**base_kwargs)
    with_mask = CanonicalPublication(
        **base_kwargs,
        roi_mask_mark=1,
        mask_sha256="a" * 64,
    )

    assert roi_only.mask_sha256 is None
    assert with_mask.roi_mask_mark == 1
    with pytest.raises(ValidationError):
        CanonicalPublication(**base_kwargs, roi_mask_mark=1)
