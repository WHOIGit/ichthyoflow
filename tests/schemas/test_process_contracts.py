from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ichthyoflow.core.ids import draft_id
from ichthyoflow.schemas.catalogue import (
    BoundingBox,
    CatalogueIdentity,
    DraftIdentity,
    ModelRef,
    ProcessingProvenance,
    ProducerKind,
    RoiStateRef,
    S3ObjectRef,
)
from ichthyoflow.schemas.ingestion import (
    FullframeProducts,
    InboxIngestRequest,
    RoiClass,
    RoiRevisionInput,
)
from ichthyoflow.schemas.masks_features import MaskCandidate, MaskTarget, ObjectMask
from ichthyoflow.schemas.morphotype import (
    HeadPrediction,
    HumanMorphotypeAnnotation,
    MorphotypeClassificationRequest,
    MorphotypeInferenceResult,
    MorphotypeTarget,
)
from ichthyoflow.schemas.staging import MaterializeRequest, StagedProduct, StagingRecipe


def identity() -> CatalogueIdentity:
    return CatalogueIdentity(
        site="TN449-3GC",
        ssid="TN449-3GC__104-106cm__N1of1",
        ffid="TN449-3GC__104-106cm__N1of1_Z200",
        roiid="TN449-3GC__104-106cm__N1of1_Z200__roi00042",
        objid="TN449-3GC__104-106cm__N1of1__obj00042",
    )


def model_ref(name: str = "tooth_classifier_v1.pt") -> ModelRef:
    return ModelRef(name=name, sha256="c" * 64)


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


def roi_state(ffid_identity: CatalogueIdentity | DraftIdentity | None = None) -> RoiStateRef:
    return RoiStateRef(
        identity=ffid_identity or identity(),
        roi_revision_id="roi_revision_1",
        roi_mark=0,
        bbox=BoundingBox(x1=1, y1=2, x2=11, y2=22),
    )


def test_mask_target_is_a_recipe_not_a_staging_key() -> None:
    target = MaskTarget(roi=roi_state())

    assert target.roi.identity.roiid.endswith("0042")
    assert set(MaskTarget.model_fields) == {"roi"}


def test_morphotype_target_rejects_non_morphotype_class_and_drafts() -> None:
    with pytest.raises(ValidationError):
        MorphotypeTarget(roi=roi_state(), roi_class=RoiClass.FRAGMENT)

    box = BoundingBox(x1=1, y1=2, x2=11, y2=22)
    draft_ident = DraftIdentity(
        site="ODP-1260",
        ssid="137__ODP-1260__B_17R_7W_131-132cm__N1of1",
        ffid="137__ODP-1260__B_17R_7W_131-132cm__N1of1_Z200",
        draft_id=draft_id("137__ODP-1260__B_17R_7W_131-132cm__N1of1_Z200", box),
    )
    with pytest.raises(ValidationError, match="draft"):
        MorphotypeTarget(roi=roi_state(draft_ident), roi_class=RoiClass.TOOTH)


def test_fullframe_products_are_reference_only() -> None:
    products = FullframeProducts(
        ffid=identity().ffid,
        fullres_png=object_ref("fullframes/image.png"),
        heightmap_npz=object_ref("fullframe_heightmaps/whoi/ffid.heightmap.npz"),
        labelstudio_webp=object_ref("fullframes/labelstudio.webp"),
        provenance=provenance(),
    )

    assert products.fullres_png.key.endswith("image.png")


def test_fullframe_without_height_data_has_no_heightmap() -> None:
    products = FullframeProducts(
        ffid=identity().ffid,
        fullres_png=object_ref("fullframe_fullres/whoi/ffid.png"),
        labelstudio_webp=object_ref("fullframe_labelstudio/whoi/ffid.labelstudio.webp"),
        provenance=provenance(),
    )

    assert products.heightmap_npz is None


def test_morphotype_inference_and_human_revision_preserve_lineage() -> None:
    target = MorphotypeTarget(roi=roi_state(), roi_class=RoiClass.TOOTH)
    inference = MorphotypeInferenceResult(
        target=target,
        morphotype_revision_id="morphology_inference_1",
        taxonomy_version="tooth_v1",
        heads={"Z1": HeadPrediction(label="Z1.1", confidence=0.99)},
        full_inference={"Z1": {"scores": [0.99, 0.01]}},
        embedding=[0.1, 0.2],
        embedding_model_ref=model_ref(),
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
        roi_revision_id="detector_v1_abc123",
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
    assert roi_revision(roi_revision_id="roi_human_1", provenance=human).confidence is None
    with pytest.raises(ValidationError):
        roi_revision(roi_revision_id="roi_human_1", provenance=human, confidence=0.5)


MASK_SHA256 = "a1b2c3d4" + "0" * 56


def test_mask_records_reference_geometry_by_sha256() -> None:
    candidate = MaskCandidate(objid=identity().objid, mask_sha256=MASK_SHA256, confidence=0.9)
    accepted = ObjectMask(objid=identity().objid, mask_sha256=MASK_SHA256)

    assert candidate.mask_sha256 == accepted.mask_sha256
    assert accepted.mask_hash == "a1b2c3d4"
    with pytest.raises(ValidationError):
        MaskCandidate(objid=identity().objid, mask_sha256="a1b2c3d4")


def test_inbox_ingest_request_pixel_size_y_validation() -> None:
    def make(**pixel_size: float) -> InboxIngestRequest:
        return InboxIngestRequest(
            raw_image_key="raw_inbox/img.tif",
            ffid="U1553C__10R-4W_100-102cm__N1of1_Z200",
            instrument_id="whoi_keyence",
            **pixel_size,
        )

    assert make(pixel_size_um=0.52).pixel_size_y_um is None
    assert make(pixel_size_um=0.52, pixel_size_y_um=0.52).pixel_size_y_um is None
    rect = make(pixel_size_um=0.5, pixel_size_y_um=0.6)
    assert (rect.pixel_size_um, rect.pixel_size_y_um) == (0.5, 0.6)
    with pytest.raises(ValidationError):
        make(pixel_size_y_um=0.5)


def test_morphotype_request_needs_masked_product_exactly_when_target_is_masked() -> None:
    masked_target = MorphotypeTarget(
        roi=roi_state(), roi_class=RoiClass.TOOTH, mask_sha256=MASK_SHA256
    )
    request = dict(
        model_ref=model_ref(),
        taxonomy_version="tooth_v1",
        inference_parameter_hash="b" * 64,
        chip=object_ref("roi_staging/chip.png"),
    )

    MorphotypeClassificationRequest(
        target=masked_target, masked=object_ref("roi_staging/masked.png"), **request
    )
    with pytest.raises(ValidationError):
        MorphotypeClassificationRequest(target=masked_target, **request)


@pytest.mark.parametrize(
    ("product", "mask_sha256"),
    [(StagedProduct.MASKED, None), (StagedProduct.CHIP, MASK_SHA256), (StagedProduct.HEIGHTMAP, MASK_SHA256)],
)
def test_staging_recipe_takes_a_mask_only_for_mask_products(
    product: StagedProduct, mask_sha256: str | None
) -> None:
    with pytest.raises(ValidationError):
        StagingRecipe(roi=roi_state(), product=product, mask_sha256=mask_sha256)


def test_inbox_submission_requires_registration_fields() -> None:
    with pytest.raises(ValidationError, match="ffid"):
        InboxIngestRequest.model_validate({"raw_image_key": "ichthyoflow_inbox/scan.tif"})


def test_materialize_request_batches_by_ffid() -> None:
    other = CatalogueIdentity(
        site="TN449-3GC",
        ssid="TN449-3GC__104-106cm__N1of1",
        ffid="TN449-3GC__104-106cm__N1of1_Z150",
        roiid="TN449-3GC__104-106cm__N1of1_Z150__roi00007",
        objid="TN449-3GC__104-106cm__N1of1__obj00042",
    )
    request = MaterializeRequest(
        recipes=[
            StagingRecipe(roi=roi_state(), product=StagedProduct.CHIP),
            StagingRecipe(roi=roi_state(other), product=StagedProduct.CHIP),
            StagingRecipe(
                roi=roi_state(), product=StagedProduct.MASKED, mask_sha256=MASK_SHA256
            ),
        ]
    )

    groups = request.by_ffid()
    assert {ffid: len(recipes) for ffid, recipes in groups.items()} == {
        identity().ffid: 2,
        other.ffid: 1,
    }
