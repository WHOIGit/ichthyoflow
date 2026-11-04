from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ichthyoflow.schemas.catalogue import (
    CatalogueIdentity,
    ProcessingProvenance,
    ProducerKind,
    S3ObjectRef,
)
from ichthyoflow.schemas.ingestion import (
    BoundingBox,
    FullframeProducts,
    RoiClass,
    RoiRevisionInput,
)
from ichthyoflow.schemas.masks_features import MaskCandidate, MaskProduct, MaskTarget
from ichthyoflow.schemas.morphotype import MorphotypeTarget
from ichthyoflow.schemas.morphotype import (
    HeadPrediction,
    HumanMorphotypeAnnotation,
    MorphotypeInferenceResult,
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
        recorded_at=datetime(2026, 10, 7, tzinfo=UTC),
    )


def object_ref(key: str) -> S3ObjectRef:
    return S3ObjectRef(bucket="ichthyolith", key=key)


def test_bounding_box_requires_positive_extent() -> None:
    with pytest.raises(ValidationError):
        BoundingBox(x1=10, y1=10, x2=10, y2=20)


def test_mask_target_is_a_durable_task_boundary() -> None:
    target = MaskTarget(
        identity=identity(),
        roi_revision_id="roi_revision_1",
        roi_mark=0,
        bbox=BoundingBox(x1=1, y1=2, x2=11, y2=22),
        chip=object_ref("rois/chip.png"),
        fullframe_heightmap=object_ref("fullframes/heightmap.npy"),
    )

    assert target.identity.roiid.endswith("0042")


def test_morphotype_target_rejects_non_morphotype_class() -> None:
    with pytest.raises(ValidationError):
        MorphotypeTarget(
            identity=identity(),
            roi_revision_id="roi_revision_1",
            roi_mark=0,
            chip=object_ref("rois/chip.png"),
            roi_class=RoiClass.FRAGMENT,
        )


def test_fullframe_products_are_reference_only() -> None:
    products = FullframeProducts(
        ffid=identity().ffid,
        fullres_png=object_ref("fullframes/image.png"),
        heightmap_npy=object_ref("fullframes/heightmap.npy"),
        labelstudio_webp=object_ref("fullframes/labelstudio.webp"),
        provenance=provenance(),
    )

    assert products.fullres_png.key.endswith("image.png")


def test_morphotype_inference_and_human_revision_preserve_lineage() -> None:
    target = MorphotypeTarget(
        identity=identity(),
        roi_revision_id="roi_revision_1",
        roi_mark=0,
        chip=object_ref("rois/chip.png"),
        roi_class=RoiClass.TOOTH,
    )
    inference = MorphotypeInferenceResult(
        target=target,
        morphotype_revision_id="morphology_inference_1",
        taxonomy_version="tooth_v1",
        heads={"Z1": HeadPrediction(label="Z1.1", confidence=0.99)},
        full_inference={"Z1": {"scores": [0.99, 0.01]}},
        embedding=[0.1, 0.2],
        embedding_model_id="tooth_classifier_v1",
        embedding_dtype="float32",
        provenance=provenance(),
    )
    human = HumanMorphotypeAnnotation(
        identity=identity(),
        morphotype_revision_id="morphology_human_1",
        parent_morphotype_revision_id=inference.morphotype_revision_id,
        taxonomy_version="tooth_v1",
        labels_by_head={"Z1": "Z1.1"},
        reviewer_id="reviewer_42",
        annotated_at=datetime(2026, 10, 7, tzinfo=UTC),
        provenance=ProcessingProvenance(
            producer_kind=ProducerKind.HUMAN,
            producer_id="reviewer_42",
            revision_id="morphology_human_1",
            recorded_at=datetime(2026, 10, 7, tzinfo=UTC),
            parent_revision_id=inference.morphotype_revision_id,
        ),
    )

    assert human.parent_morphotype_revision_id == inference.morphotype_revision_id


def roi_revision(**overrides) -> RoiRevisionInput:
    fields = dict(
        identity=identity(),
        roi_mark=0,
        roi_revision_id="roi_revision_1",
        action="inferred",
        roi_class=RoiClass.TOOTH,
        bbox=BoundingBox(x1=1, y1=2, x2=11, y2=22),
        provenance=provenance(),
    )
    return RoiRevisionInput(**(fields | overrides))


def test_roi_revision_records_optional_detection_confidence() -> None:
    assert roi_revision().confidence is None
    assert roi_revision(confidence=0.87).confidence == 0.87
    with pytest.raises(ValidationError):
        roi_revision(confidence=1.5)


def test_human_roi_revision_rejects_confidence() -> None:
    human = ProcessingProvenance(
        producer_kind=ProducerKind.HUMAN,
        producer_id="reviewer_42",
        revision_id="roi_human_1",
        recorded_at=datetime(2026, 10, 7, tzinfo=UTC),
    )
    assert roi_revision(provenance=human).confidence is None
    with pytest.raises(ValidationError):
        roi_revision(provenance=human, confidence=0.5)


MASK_SHA256 = "a1b2c3d4" + "0" * 56


def test_mask_records_reference_geometry_by_sha256() -> None:
    candidate = MaskCandidate(objid=identity().objid, mask_sha256=MASK_SHA256)
    product = MaskProduct(
        objid=identity().objid,
        mask_sha256=MASK_SHA256,
        mask=object_ref("roi_staging/mask.png"),
        masked_image=object_ref("roi_staging/masked.png"),
        masked_heightmap=object_ref("roi_staging/heightmap_masked.npy"),
    )

    assert candidate.mask_sha256 == product.mask_sha256
    assert product.mask_hash == "a1b2c3d4"
    with pytest.raises(ValidationError):
        MaskCandidate(objid=identity().objid, mask_sha256="a1b2c3d4")
